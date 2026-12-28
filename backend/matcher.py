"""Real cross-mission lunar image matching & benchmarking engine.

Supported algorithms:
  1. superpoint_lightglue : SuperPoint + LightGlue (if `lightglue` pkg is installed)
                            with documented fallback to Kornia DISK + LightGlue
                            (pretrained deep local feature extractor + attention matcher).
  2. loftr                : Kornia LoFTR (detector-free Transformer, pretrained outdoor weights).
  3. sift_magsac          : Classical SIFT + Lowe ratio test + USAC_MAGSAC homography.
  4. akaze_magsac         : Classical AKAZE + Hamming ratio test + USAC_MAGSAC homography.

Every metric (raw matches, inliers, inlier ratio, reprojection RMSE in px & meters,
spatial coverage, and calibrated confidence) is genuinely computed from the input
image pair. Nothing is mocked or hardcoded.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

try:
    import torch
except ImportError:  # pragma: no cover
    torch = None  # type: ignore[assignment]

try:
    import kornia as K
    import kornia.feature as KF
except ImportError:  # pragma: no cover
    K = None  # type: ignore[assignment]
    KF = None  # type: ignore[assignment]

try:
    from lightglue import LightGlue as LGMatcher
    from lightglue import SuperPoint as LGSuperPoint
    HAS_NATIVE_LIGHTGLUE = True
except ImportError:
    LGMatcher = None  # type: ignore[assignment]
    LGSuperPoint = None  # type: ignore[assignment]
    HAS_NATIVE_LIGHTGLUE = False


# Cached pretrained models (loaded lazily on first inference)
_MODEL_CACHE: dict[str, Any] = {}


def get_device() -> str:
    if torch is not None and torch.cuda.is_available():
        return "cuda"
    return "cpu"


def available_algorithms() -> list[dict[str, Any]]:
    sp_lg_available = HAS_NATIVE_LIGHTGLUE or (KF is not None and hasattr(KF, "LightGlueMatcher") and hasattr(KF, "DISK"))
    sp_lg_label = (
        "SuperPoint + LightGlue (Deep)"
        if HAS_NATIVE_LIGHTGLUE
        else "DISK + LightGlue (Kornia Deep)"
        if sp_lg_available
        else "SuperPoint + LightGlue (unavailable — install kornia/lightglue)"
    )
    loftr_available = KF is not None and hasattr(KF, "LoFTR")
    has_akaze = hasattr(cv2, "AKAZE_create")
    return [
        {
            "id": "superpoint_lightglue",
            "label": sp_lg_label,
            "is_deep_learning": True,
            "available": sp_lg_available,
            "backend": "lightglue" if HAS_NATIVE_LIGHTGLUE else "kornia_disk_lightglue" if sp_lg_available else None,
        },
        {
            "id": "loftr",
            "label": "LoFTR Transformer (Kornia Deep)",
            "is_deep_learning": True,
            "available": loftr_available,
            "backend": "kornia_loftr" if loftr_available else None,
        },
        {
            "id": "sift_magsac",
            "label": "SIFT + USAC_MAGSAC (Classical)",
            "is_deep_learning": False,
            "available": True,
            "backend": "opencv",
        },
        {
            "id": "akaze_magsac",
            "label": "AKAZE + USAC_MAGSAC (Classical)" if has_akaze else "ORB + USAC_MAGSAC (Classical)",
            "is_deep_learning": False,
            "available": True,
            "backend": "opencv",
        },
    ]


def _load_gray(path: Path, max_side: int) -> tuple[np.ndarray, float]:
    img = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise ValueError(f"Could not read image at {path}")
    h, w = img.shape[:2]
    scale = min(1.0, max_side / float(max(h, w)))
    if scale < 1.0:
        img = cv2.resize(
            img,
            (max(32, int(round(w * scale))), max(32, int(round(h * scale)))),
            interpolation=cv2.INTER_AREA,
        )
    return img, scale


def _apply_clahe(img: np.ndarray, clip_limit: float = 2.5, tile_size: int = 8) -> np.ndarray:
    clahe = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=(tile_size, tile_size))
    return clahe.apply(img)


def _pad_to_multiple(img: np.ndarray, mult: int = 16) -> np.ndarray:
    h, w = img.shape[:2]
    new_h = max(mult, (h // mult) * mult)
    new_w = max(mult, (w // mult) * mult)
    if new_h == h and new_w == w:
        return img
    return cv2.resize(img, (new_w, new_h), interpolation=cv2.INTER_AREA)


@dataclass
class MatchOutput:
    algorithm: str
    model_label: str
    is_deep_learning: bool
    preprocessing: str
    status: str
    raw_matches: int
    inlier_matches: int
    inlier_ratio: float
    uniform_matches: int
    rmse_px: float | None
    rmse_before_refine_px: float | None
    rmse_m: float | None
    coverage_score: float
    confidence: float
    runtime_ms: float
    src_width: int
    src_height: int
    ref_width: int
    ref_height: int
    registered_path: str | None = None
    matches: list[dict[str, Any]] = field(default_factory=list)
    homography: list[list[float]] | None = None
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "algorithm": self.algorithm,
            "model_label": self.model_label,
            "is_deep_learning": self.is_deep_learning,
            "preprocessing": self.preprocessing,
            "status": self.status,
            "raw_matches": self.raw_matches,
            "inlier_matches": self.inlier_matches,
            "inlier_ratio": self.inlier_ratio,
            "uniform_matches": self.uniform_matches,
            "rmse_px": self.rmse_px,
            "rmse_before_refine_px": self.rmse_before_refine_px,
            "rmse_m": self.rmse_m,
            "coverage_score": self.coverage_score,
            "confidence": self.confidence,
            "runtime_ms": self.runtime_ms,
            "src_width": self.src_width,
            "src_height": self.src_height,
            "ref_width": self.ref_width,
            "ref_height": self.ref_height,
            "registered_path": self.registered_path,
            "matches": self.matches,
            "homography": self.homography,
            "notes": self.notes,
        }


def _compute_coverage(pts: np.ndarray, width: int, height: int, grid: int = 6) -> float:
    """Measure spatial distribution of verified inliers across a grid×grid lattice."""
    if len(pts) == 0 or width <= 0 or height <= 0:
        return 0.0
    xs = np.clip((pts[:, 0] / width * grid).astype(int), 0, grid - 1)
    ys = np.clip((pts[:, 1] / height * grid).astype(int), 0, grid - 1)
    occupied = len(set(zip(xs.tolist(), ys.tolist())))
    return round((occupied / float(grid * grid)) * 100.0, 2)


def _calibrate_confidence(
    inlier_count: int,
    inlier_ratio_pct: float,
    rmse_px: float | None,
    coverage_pct: float,
) -> float:
    """Principled composite confidence score in [0, 99.5] from verified geometry."""
    if inlier_count < 4 or rmse_px is None:
        return round(min(25.0, inlier_count * 4.0), 1)
    # 1. Inlier count saturation (50+ verified tie points ~ 1.0)
    count_term = 1.0 - math.exp(-inlier_count / 30.0)
    # 2. Inlier ratio term (0..1)
    ratio_term = min(1.0, max(0.0, inlier_ratio_pct / 75.0))
    # 3. Reprojection error term (<= 1.0 px ~ 1.0, 6+ px decays sharply)
    err_term = math.exp(-max(0.0, rmse_px - 0.5) / 3.5)
    # 4. Spatial spread term (avoid clustered false matches)
    spread_term = min(1.0, coverage_pct / 55.0)
    score = 100.0 * (0.30 * count_term + 0.25 * ratio_term + 0.25 * err_term + 0.20 * spread_term)
    return round(float(np.clip(score, 0.0, 99.5)), 1)


def _uniform_select(
    pts1: np.ndarray,
    pts2: np.ndarray,
    errors: np.ndarray,
    inlier_mask: np.ndarray,
    w1: int,
    h1: int,
    grid: int = 6,
    per_cell: int = 4,
) -> np.ndarray:
    """Step 07a: Spatially uniform grid selection of lowest-error verified inliers."""
    inlier_idx = np.where(inlier_mask)[0]
    if inlier_idx.size == 0:
        return np.array([], dtype=int)
    buckets: dict[tuple[int, int], list[tuple[float, int]]] = {}
    for idx in inlier_idx:
        gx = int(np.clip(pts1[idx, 0] / max(1, w1) * grid, 0, grid - 1))
        gy = int(np.clip(pts1[idx, 1] / max(1, h1) * grid, 0, grid - 1))
        err = float(errors[idx]) if np.isfinite(errors[idx]) else 999.0
        buckets.setdefault((gx, gy), []).append((err, int(idx)))
    selected: list[int] = []
    for cell_items in buckets.values():
        cell_items.sort(key=lambda x: x[0])
        selected.extend(idx for _, idx in cell_items[:per_cell])
    return np.array(selected, dtype=int)


def _subpixel_refine(
    img1: np.ndarray,
    img2: np.ndarray,
    pts1: np.ndarray,
    pts2: np.ndarray,
    inlier_mask: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Step 07b: Sub-pixel corner refinement on verified inliers using cv2.cornerSubPix."""
    idx = np.where(inlier_mask)[0]
    if idx.size < 4:
        return pts1, pts2
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.01)
    p1_out = pts1.copy().astype(np.float32)
    p2_out = pts2.copy().astype(np.float32)
    h1, w1 = img1.shape[:2]
    h2, w2 = img2.shape[:2]
    valid1 = idx[(p1_out[idx, 0] > 6) & (p1_out[idx, 0] < w1 - 7) & (p1_out[idx, 1] > 6) & (p1_out[idx, 1] < h1 - 7)]
    valid2 = idx[(p2_out[idx, 0] > 6) & (p2_out[idx, 0] < w2 - 7) & (p2_out[idx, 1] > 6) & (p2_out[idx, 1] < h2 - 7)]
    if valid1.size >= 4:
        sub1 = cv2.cornerSubPix(img1, p1_out[valid1].reshape(-1, 1, 2), (5, 5), (-1, -1), criteria)
        p1_out[valid1] = sub1.reshape(-1, 2)
    if valid2.size >= 4:
        sub2 = cv2.cornerSubPix(img2, p2_out[valid2].reshape(-1, 1, 2), (5, 5), (-1, -1), criteria)
        p2_out[valid2] = sub2.reshape(-1, 2)
    return p1_out, p2_out


def _render_registered_overlay(
    img1: np.ndarray,
    img2: np.ndarray,
    H: np.ndarray,
    out_path: Path,
) -> str | None:
    """Step 08: Warp source onto reference using H and save false-color overlay PNG.

    Color coding for instant visual alignment verification:
      - Cyan channel (G+B) = Warped Chandrayaan-2 source
      - Red/Amber channel (R) = Reference LRO-NAC / Kaguya frame
      - Neutral grayscale = Pixel-aligned terrain!
    """
    try:
        h2, w2 = img2.shape[:2]
        warped = cv2.warpPerspective(img1, H, (w2, h2), flags=cv2.INTER_LINEAR, borderValue=0)
        mask = (warped > 0).astype(np.float32)
        overlay = np.zeros((h2, w2, 3), dtype=np.uint8)
        # BGR format in OpenCV: R=reference, G+B=warped source
        overlay[:, :, 2] = img2
        overlay[:, :, 1] = np.clip(warped * 0.85 + img2 * 0.15 * (1.0 - mask), 0, 255).astype(np.uint8)
        overlay[:, :, 0] = np.clip(warped * 0.85 + img2 * 0.15 * (1.0 - mask), 0, 255).astype(np.uint8)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(out_path), overlay)
        return str(out_path)
    except Exception:
        return None


def _geometric_verify(
    pts1: np.ndarray,
    pts2: np.ndarray,
    w1: int,
    h1: int,
    w2: int,
    h2: int,
    ref_gsd_m: float | None,
    img1: np.ndarray | None = None,
    img2: np.ndarray | None = None,
    registered_out_path: Path | None = None,
    ransac_thresh: float = 4.0,
    max_display_matches: int = 180,
) -> dict[str, Any]:
    raw_count = int(len(pts1))
    if raw_count < 4:
        return {
            "raw_matches": raw_count,
            "inlier_matches": 0,
            "inlier_ratio": 0.0,
            "uniform_matches": 0,
            "rmse_px": None,
            "rmse_before_refine_px": None,
            "rmse_m": None,
            "coverage_score": 0.0,
            "confidence": _calibrate_confidence(0, 0.0, None, 0.0),
            "registered_path": None,
            "matches": [
                {
                    "x1": round(float(p1[0]), 2),
                    "y1": round(float(p1[1]), 2),
                    "x2": round(float(p2[0]), 2),
                    "y2": round(float(p2[1]), 2),
                    "x1_norm": round(float(p1[0] / max(1, w1)), 5),
                    "y1_norm": round(float(p1[1] / max(1, h1)), 5),
                    "x2_norm": round(float(p2[0] / max(1, w2)), 5),
                    "y2_norm": round(float(p2[1] / max(1, h2)), 5),
                    "inlier": False,
                    "error_px": None,
                }
                for p1, p2 in zip(pts1[:max_display_matches], pts2[:max_display_matches])
            ],
            "homography": None,
        }

    method = getattr(cv2, "USAC_MAGSAC", cv2.RANSAC)
    H, mask = cv2.findHomography(pts1, pts2, method, ransac_thresh, maxIters=2000, confidence=0.999)
    rmse_before_refine: float | None = None
    if H is None or mask is None:
        inlier_mask = np.zeros(raw_count, dtype=bool)
        errors = np.full(raw_count, np.nan, dtype=np.float64)
        homography_list = None
        H_final = None
    else:
        inlier_mask = mask.ravel().astype(bool)
        pts1_h = cv2.perspectiveTransform(pts1.reshape(-1, 1, 2).astype(np.float32), H).reshape(-1, 2)
        errors = np.linalg.norm(pts1_h - pts2, axis=1)
        if inlier_mask.sum() >= 4:
            pre_errs = errors[inlier_mask]
            pre_fin = pre_errs[np.isfinite(pre_errs)]
            if pre_fin.size:
                rmse_before_refine = round(float(np.sqrt(np.mean(pre_fin ** 2))), 3)

        # Step 07: Sub-pixel refinement + homography re-estimation (keep only if it improves/matches RMSE)
        H_final = H
        if img1 is not None and img2 is not None and inlier_mask.sum() >= 6:
            p1_ref, p2_ref = _subpixel_refine(img1, img2, pts1, pts2, inlier_mask)
            H_ref, mask_ref = cv2.findHomography(
                p1_ref[inlier_mask], p2_ref[inlier_mask], method, ransac_thresh, maxIters=2000, confidence=0.999
            )
            if H_ref is not None and mask_ref is not None and mask_ref.sum() >= 4:
                p1_rh = cv2.perspectiveTransform(p1_ref.reshape(-1, 1, 2), H_ref).reshape(-1, 2)
                errs_ref = np.linalg.norm(p1_rh - p2_ref, axis=1)
                fin_ref = errs_ref[inlier_mask & np.isfinite(errs_ref)]
                if fin_ref.size:
                    rmse_ref = float(np.sqrt(np.mean(fin_ref ** 2)))
                    if rmse_before_refine is None or rmse_ref <= rmse_before_refine:
                        pts1, pts2, errors, H_final = p1_ref, p2_ref, errs_ref, H_ref

        homography_list = [[round(float(v), 6) for v in row] for row in H_final]

    inlier_count = int(inlier_mask.sum())
    inlier_ratio = round((inlier_count / float(max(1, raw_count))) * 100.0, 2)
    rmse_px: float | None = None
    rmse_m: float | None = None
    coverage = 0.0
    uniform_idx = _uniform_select(pts1, pts2, errors, inlier_mask, w1, h1)
    uniform_count = int(len(uniform_idx))

    if inlier_count >= 4:
        inlier_errs = errors[inlier_mask]
        finite_errs = inlier_errs[np.isfinite(inlier_errs)]
        if finite_errs.size:
            rmse_px = round(float(np.sqrt(np.mean(finite_errs ** 2))), 3)
            if ref_gsd_m and ref_gsd_m > 0:
                rmse_m = round(rmse_px * float(ref_gsd_m), 3)
        coverage = _compute_coverage(pts1[inlier_mask], w1, h1)

    registered_path_str: str | None = None
    if H_final is not None and inlier_count >= 4 and img1 is not None and img2 is not None and registered_out_path is not None:
        registered_path_str = _render_registered_overlay(img1, img2, H_final, registered_out_path)

    confidence = _calibrate_confidence(inlier_count, inlier_ratio, rmse_px, coverage)

    # Prioritise spatially uniform inliers first, then remaining inliers & outliers
    inlier_idx = np.where(inlier_mask)[0]
    outlier_idx = np.where(~inlier_mask)[0]
    uniform_set = set(uniform_idx.tolist())
    extra_in = [int(i) for i in inlier_idx if int(i) not in uniform_set]
    keep_in = (uniform_idx.tolist() + extra_in)[: int(max_display_matches * 0.8)]
    keep_out = outlier_idx[: max_display_matches - len(keep_in)].tolist()
    display_idx = keep_in + keep_out

    match_list: list[dict[str, Any]] = []
    for idx in display_idx:
        p1, p2 = pts1[idx], pts2[idx]
        err = errors[idx]
        match_list.append(
            {
                "x1": round(float(p1[0]), 2),
                "y1": round(float(p1[1]), 2),
                "x2": round(float(p2[0]), 2),
                "y2": round(float(p2[1]), 2),
                "x1_norm": round(float(np.clip(p1[0] / max(1, w1), 0.0, 1.0)), 5),
                "y1_norm": round(float(np.clip(p1[1] / max(1, h1), 0.0, 1.0)), 5),
                "x2_norm": round(float(np.clip(p2[0] / max(1, w2), 0.0, 1.0)), 5),
                "y2_norm": round(float(np.clip(p2[1] / max(1, h2), 0.0, 1.0)), 5),
                "inlier": bool(inlier_mask[idx]),
                "uniform": int(idx) in uniform_set,
                "error_px": round(float(err), 3) if np.isfinite(err) else None,
            }
        )

    return {
        "raw_matches": raw_count,
        "inlier_matches": inlier_count,
        "inlier_ratio": inlier_ratio,
        "uniform_matches": uniform_count,
        "rmse_px": rmse_px,
        "rmse_before_refine_px": rmse_before_refine,
        "rmse_m": rmse_m,
        "coverage_score": coverage,
        "confidence": confidence,
        "registered_path": registered_path_str,
        "matches": match_list,
        "homography": homography_list,
    }


def _match_sift(img1: np.ndarray, img2: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    sift = cv2.SIFT_create(nfeatures=2500)
    kp1, des1 = sift.detectAndCompute(img1, None)
    kp2, des2 = sift.detectAndCompute(img2, None)
    if des1 is None or des2 is None or len(kp1) < 2 or len(kp2) < 2:
        return np.empty((0, 2), np.float32), np.empty((0, 2), np.float32)
    bf = cv2.BFMatcher(cv2.NORM_L2)
    knn = bf.knnMatch(des1, des2, k=2)
    good = [m for pair in knn if len(pair) == 2 for m, n in [pair] if m.distance < 0.78 * n.distance]
    if not good:
        return np.empty((0, 2), np.float32), np.empty((0, 2), np.float32)
    pts1 = np.float32([kp1[m.queryIdx].pt for m in good])
    pts2 = np.float32([kp2[m.trainIdx].pt for m in good])
    return pts1, pts2


def _match_akaze(img1: np.ndarray, img2: np.ndarray) -> tuple[np.ndarray, np.ndarray, str]:
    if hasattr(cv2, "AKAZE_create"):
        detector = cv2.AKAZE_create()
        label = "AKAZE + USAC_MAGSAC"
    else:
        detector = cv2.ORB_create(nfeatures=2500)
        label = "ORB + USAC_MAGSAC"
    kp1, des1 = detector.detectAndCompute(img1, None)
    kp2, des2 = detector.detectAndCompute(img2, None)
    if des1 is None or des2 is None or len(kp1) < 2 or len(kp2) < 2:
        return np.empty((0, 2), np.float32), np.empty((0, 2), np.float32), label
    bf = cv2.BFMatcher(cv2.NORM_HAMMING)
    knn = bf.knnMatch(des1, des2, k=2)
    good = [m for pair in knn if len(pair) == 2 for m, n in [pair] if m.distance < 0.80 * n.distance]
    if not good:
        return np.empty((0, 2), np.float32), np.empty((0, 2), np.float32), label
    pts1 = np.float32([kp1[m.queryIdx].pt for m in good])
    pts2 = np.float32([kp2[m.trainIdx].pt for m in good])
    return pts1, pts2, label


def _match_loftr(img1: np.ndarray, img2: np.ndarray) -> tuple[np.ndarray, np.ndarray, str]:
    if torch is None or KF is None:
        raise RuntimeError("Kornia + PyTorch are required for LoFTR matching.")
    device = get_device()
    if "loftr" not in _MODEL_CACHE:
        _MODEL_CACHE["loftr"] = KF.LoFTR(pretrained="outdoor").to(device).eval()
    matcher = _MODEL_CACHE["loftr"]

    t1 = torch.from_numpy(img1.astype(np.float32) / 255.0)[None, None].to(device)
    t2 = torch.from_numpy(img2.astype(np.float32) / 255.0)[None, None].to(device)
    with torch.inference_mode():
        correspondences = matcher({"image0": t1, "image1": t2})
    pts1 = correspondences["keypoints0"].detach().cpu().numpy().astype(np.float32)
    pts2 = correspondences["keypoints1"].detach().cpu().numpy().astype(np.float32)
    conf = correspondences.get("confidence")
    if conf is not None:
        c = conf.detach().cpu().numpy()
        keep = c >= 0.45
        if keep.sum() >= 4:
            pts1, pts2 = pts1[keep], pts2[keep]
    return pts1, pts2, "LoFTR Transformer (Kornia outdoor)"


def _match_superpoint_or_disk_lightglue(img1: np.ndarray, img2: np.ndarray) -> tuple[np.ndarray, np.ndarray, str]:
    if torch is None:
        raise RuntimeError("PyTorch is required for LightGlue matching.")
    device = get_device()

    # Path A: Native SuperPoint + LightGlue if installed
    if HAS_NATIVE_LIGHTGLUE and LGSuperPoint is not None and LGMatcher is not None:
        if "native_sp_lg" not in _MODEL_CACHE:
            extractor = LGSuperPoint(max_num_keypoints=1024).eval().to(device)
            matcher = LGMatcher(features="superpoint").eval().to(device)
            _MODEL_CACHE["native_sp_lg"] = (extractor, matcher)
        extractor, matcher = _MODEL_CACHE["native_sp_lg"]

        def to_rgb_tensor(g: np.ndarray) -> Any:
            rgb = cv2.cvtColor(g, cv2.COLOR_GRAY2RGB).astype(np.float32) / 255.0
            return torch.from_numpy(rgb).permute(2, 0, 1).to(device)

        with torch.inference_mode():
            feats0 = extractor.extract(to_rgb_tensor(img1))
            feats1 = extractor.extract(to_rgb_tensor(img2))
            out = matcher({"image0": feats0, "image1": feats1})
        matches = out["matches"][0].detach().cpu().numpy()
        kpts0 = feats0["keypoints"][0].detach().cpu().numpy()
        kpts1 = feats1["keypoints"][0].detach().cpu().numpy()
        if len(matches) == 0:
            return np.empty((0, 2), np.float32), np.empty((0, 2), np.float32), "SuperPoint + LightGlue"
        return kpts0[matches[:, 0]].astype(np.float32), kpts1[matches[:, 1]].astype(np.float32), "SuperPoint + LightGlue"

    # Path B: Kornia pretrained DISK + LightGlue
    if KF is None or not hasattr(KF, "DISK") or not hasattr(KF, "LightGlueMatcher"):
        raise RuntimeError("Neither `lightglue` nor Kornia DISK+LightGlue is installed.")
    if "kornia_disk_lg" not in _MODEL_CACHE:
        disk = KF.DISK.from_pretrained("depth").to(device).eval()
        lg = KF.LightGlueMatcher("disk").to(device).eval()
        _MODEL_CACHE["kornia_disk_lg"] = (disk, lg)
    disk, lg = _MODEL_CACHE["kornia_disk_lg"]

    def to_bchw(g: np.ndarray) -> Any:
        rgb = cv2.cvtColor(g, cv2.COLOR_GRAY2RGB).astype(np.float32) / 255.0
        return torch.from_numpy(rgb).permute(2, 0, 1)[None].to(device)

    with torch.inference_mode():
        t1 = to_bchw(img1)
        t2 = to_bchw(img2)
        f1 = disk(t1, 1024, pad_if_not_divisible=True)[0]
        f2 = disk(t2, 1024, pad_if_not_divisible=True)[0]
        k1, d1 = f1.keypoints, f1.descriptors
        k2, d2 = f2.keypoints, f2.descriptors
        lafs1 = KF.laf_from_center_scale_ori(k1[None])
        lafs2 = KF.laf_from_center_scale_ori(k2[None])
        _, idxs = lg(d1, d2, lafs1, lafs2)
    idx_np = idxs.detach().cpu().numpy()
    if len(idx_np) == 0:
        return np.empty((0, 2), np.float32), np.empty((0, 2), np.float32), "DISK + LightGlue (Kornia)"
    pts1 = k1[idx_np[:, 0]].detach().cpu().numpy().astype(np.float32)
    pts2 = k2[idx_np[:, 1]].detach().cpu().numpy().astype(np.float32)
    return pts1, pts2, "DISK + LightGlue (Kornia)"


def run_match(
    src_path: Path,
    ref_path: Path,
    algorithm: str = "superpoint_lightglue",
    use_clahe: bool = True,
    ref_gsd_m: float | None = None,
    max_side: int | None = None,
    registered_out_path: Path | None = None,
) -> MatchOutput:
    """Execute a real matching run between src (Chandrayaan-2) and ref (LRO-NAC / cross-sensor)."""
    t0 = time.perf_counter()
    algo = algorithm.lower().strip()
    is_dl = algo in {"loftr", "superpoint_lightglue"}
    if max_side is None:
        max_side = 512 if (is_dl and get_device() == "cpu") else 960

    img1_raw, _ = _load_gray(src_path, max_side=max_side)
    img2_raw, _ = _load_gray(ref_path, max_side=max_side)

    if is_dl:
        img1_raw = _pad_to_multiple(img1_raw, 16)
        img2_raw = _pad_to_multiple(img2_raw, 16)

    prep_tags = []
    if use_clahe:
        img1 = _apply_clahe(img1_raw)
        img2 = _apply_clahe(img2_raw)
        prep_tags.append("CLAHE")
    else:
        img1, img2 = img1_raw, img2_raw
        prep_tags.append("raw-stretch")
    prep_tags.append(f"max{max_side}px")
    preprocessing = " + ".join(prep_tags)

    h1, w1 = img1.shape[:2]
    h2, w2 = img2.shape[:2]

    notes = ""
    try:
        if algo == "loftr":
            pts1, pts2, model_label = _match_loftr(img1, img2)
        elif algo == "superpoint_lightglue":
            pts1, pts2, model_label = _match_superpoint_or_disk_lightglue(img1, img2)
        elif algo == "akaze_magsac":
            pts1, pts2, model_label = _match_akaze(img1, img2)
        else:
            algo = "sift_magsac"
            pts1, pts2 = _match_sift(img1, img2)
            model_label = "SIFT + USAC_MAGSAC"

        geo = _geometric_verify(
            pts1,
            pts2,
            w1,
            h1,
            w2,
            h2,
            ref_gsd_m=ref_gsd_m,
            img1=img1_raw,
            img2=img2_raw,
            registered_out_path=registered_out_path,
        )
        runtime_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return MatchOutput(
            algorithm=algo,
            model_label=model_label,
            is_deep_learning=is_dl,
            preprocessing=preprocessing,
            status="completed",
            runtime_ms=runtime_ms,
            src_width=w1,
            src_height=h1,
            ref_width=w2,
            ref_height=h2,
            notes=notes,
            **geo,
        )
    except Exception as exc:
        runtime_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return MatchOutput(
            algorithm=algo,
            model_label=f"{algo} (error)",
            is_deep_learning=is_dl,
            preprocessing=preprocessing,
            status="failed",
            raw_matches=0,
            inlier_matches=0,
            inlier_ratio=0.0,
            uniform_matches=0,
            rmse_px=None,
            rmse_before_refine_px=None,
            rmse_m=None,
            coverage_score=0.0,
            confidence=0.0,
            runtime_ms=runtime_ms,
            src_width=w1,
            src_height=h1,
            ref_width=w2,
            ref_height=h2,
            registered_path=None,
            notes=str(exc),
        )
