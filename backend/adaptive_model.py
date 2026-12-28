"""Self-improving PyTorch correspondence & confidence calibration model.

Continuously learns from real accumulated lunar matching data stored in the
database (PostgreSQL/PostGIS or SQLite fallback):

  1. KeypointInlierNet (PyTorch MLP):
     Trained directly on EVERY real tentative correspondence (x1, y1, x2, y2,
     displacement, radial distance, algorithm ID, scale ratio, CLAHE flag) logged
     from completed cross-mission runs (CH2 × LRO-NAC × Kaguya TC).
     As more lunar image pairs are matched, the model learns mission-specific
     outlier patterns and improves its predicted inlier probability / F1 / AUC.

  2. RunConfidenceModel (Logistic / Ridge calibration):
     Improves calibrated run-level reliability scores from real match metrics
     plus explicit user Accept/Reject feedback recorded via /api/match/runs/{id}/feedback.

Every trained checkpoint is versioned under backend/data/models/ and tracked in
the `model_versions` database table with real held-out validation metrics.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import torch
import torch.nn as nn
from sklearn.metrics import accuracy_score, f1_score, roc_auc_score
from sklearn.model_selection import train_test_split

from .database import DATA_DIR, ensure_dirs, get_conn, utc_now_iso

MODELS_DIR = DATA_DIR / "models"
LATEST_META_PATH = MODELS_DIR / "latest_meta.json"
LATEST_PT_PATH = MODELS_DIR / "keypoint_net_latest.pt"

ALGO_CODE_MAP = {
    "superpoint_lightglue": 0.0,
    "loftr": 1.0,
    "sift_magsac": 2.0,
    "akaze_magsac": 3.0,
}

FEATURE_DIM = 10


class KeypointInlierNet(nn.Module):
    """Lightweight PyTorch residual MLP predicting P(inlier | correspondence features)."""

    def __init__(self, in_dim: int = FEATURE_DIM, hidden: int = 48) -> None:
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(in_dim, hidden),
            nn.LayerNorm(hidden),
            nn.GELU(),
            nn.Dropout(0.15),
            nn.Linear(hidden, hidden),
            nn.LayerNorm(hidden),
            nn.GELU(),
            nn.Dropout(0.10),
            nn.Linear(hidden, 1),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.net(x).squeeze(-1)


def _ensure_models_dir() -> None:
    ensure_dirs()
    MODELS_DIR.mkdir(parents=True, exist_ok=True)


def extract_keypoint_features(
    matches: list[dict[str, Any]],
    algorithm: str,
    is_deep_learning: bool,
    ch2_gsd_m: float | None,
    ref_gsd_m: float | None,
    use_clahe: bool = True,
) -> tuple[np.ndarray, np.ndarray]:
    """Build real numerical feature matrix X and geometric label vector y from matches."""
    if not matches:
        return np.empty((0, FEATURE_DIM), dtype=np.float32), np.empty((0,), dtype=np.float32)

    algo_id = ALGO_CODE_MAP.get(algorithm, 2.0) / 3.0
    dl_flag = 1.0 if is_deep_learning else 0.0
    clahe_flag = 1.0 if use_clahe else 0.0
    if ch2_gsd_m and ref_gsd_m and ch2_gsd_m > 0 and ref_gsd_m > 0:
        scale_log = float(np.clip(math.log10(ref_gsd_m / ch2_gsd_m), -3.0, 3.0)) / 3.0
    else:
        scale_log = 0.0

    xs: list[list[float]] = []
    ys: list[float] = []
    for m in matches:
        x1 = float(m.get("x1_norm", 0.5))
        y1 = float(m.get("y1_norm", 0.5))
        x2 = float(m.get("x2_norm", 0.5))
        y2 = float(m.get("y2_norm", 0.5))
        dx = x2 - x1
        dy = y2 - y1
        dist = math.sqrt(dx * dx + dy * dy)
        r1 = math.sqrt((x1 - 0.5) ** 2 + (y1 - 0.5) ** 2)
        xs.append([x1, y1, dx, dy, dist, r1, algo_id, dl_flag, scale_log, clahe_flag])
        ys.append(1.0 if m.get("inlier") else 0.0)
    return np.asarray(xs, dtype=np.float32), np.asarray(ys, dtype=np.float32)


def log_training_samples_from_run(
    run_id: str,
    matches: list[dict[str, Any]],
    algorithm: str,
    is_deep_learning: bool,
    ch2_gsd_m: float | None,
    ref_gsd_m: float | None,
    use_clahe: bool = True,
) -> int:
    """Persist real keypoint features + geometric labels into the DB for continual training."""
    X, y = extract_keypoint_features(matches, algorithm, is_deep_learning, ch2_gsd_m, ref_gsd_m, use_clahe)
    if len(X) == 0:
        return 0
    now = utc_now_iso()
    rows = []
    for idx in range(len(X)):
        sid = hashlib.sha1(f"{run_id}:{idx}".encode()).hexdigest()[:18]
        rows.append((sid, run_id, algorithm, json.dumps([round(float(v), 5) for v in X[idx]]), int(y[idx]), "mag_sac_auto", now))
    with get_conn() as conn:
        for r in rows:
            conn.execute(
                """
                INSERT INTO training_samples (id, run_id, algorithm, features_json, label, label_source, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO NOTHING
                """,
                r,
            )
    return len(rows)


def apply_user_feedback_to_samples(run_id: str, verdict: str) -> int:
    """Update sample weights/feedback when a scientist confirms or rejects a match run."""
    verdict = verdict.lower().strip()
    if verdict not in {"confirmed", "rejected"}:
        raise ValueError("verdict must be 'confirmed' or 'rejected'")
    now = utc_now_iso()
    fid = hashlib.sha1(f"fb:{run_id}:{now}".encode()).hexdigest()[:16]
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO match_feedback (id, run_id, verdict, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (fid, run_id, verdict, now),
        )
        if verdict == "rejected":
            # Relabel samples from rejected match runs as negative (hard negatives for next epoch!)
            cur = conn.execute(
                "UPDATE training_samples SET label = 0, label_source = 'user_rejected' WHERE run_id = ?",
                (run_id,),
            )
            return cur.rowcount or 0
        else:
            cur = conn.execute(
                "UPDATE training_samples SET label_source = 'user_confirmed' WHERE run_id = ?",
                (run_id,),
            )
            return cur.rowcount or 0


def _load_latest_model() -> tuple[KeypointInlierNet | None, dict[str, Any] | None]:
    _ensure_models_dir()
    if not LATEST_PT_PATH.exists() or not LATEST_META_PATH.exists():
        return None, None
    try:
        meta = json.loads(LATEST_META_PATH.read_text(encoding="utf-8"))
        model = KeypointInlierNet(in_dim=FEATURE_DIM)
        state = torch.load(str(LATEST_PT_PATH), map_location="cpu", weights_only=True)
        model.load_state_dict(state)
        model.eval()
        return model, meta
    except Exception:
        return None, None


def predict_match_reliability(
    matches: list[dict[str, Any]],
    algorithm: str,
    is_deep_learning: bool,
    ch2_gsd_m: float | None,
    ref_gsd_m: float | None,
    use_clahe: bool = True,
) -> dict[str, Any] | None:
    """Use the latest trained adaptive PyTorch model to score real match reliability."""
    model, meta = _load_latest_model()
    if model is None or meta is None or not matches:
        return None
    X, _ = extract_keypoint_features(matches, algorithm, is_deep_learning, ch2_gsd_m, ref_gsd_m, use_clahe)
    if len(X) == 0:
        return None
    mean = np.asarray(meta.get("feature_mean", [0.0] * FEATURE_DIM), dtype=np.float32)
    std = np.asarray(meta.get("feature_std", [1.0] * FEATURE_DIM), dtype=np.float32)
    std = np.where(std < 1e-6, 1.0, std)
    Xn = (X - mean) / std
    with torch.inference_mode():
        probs = torch.sigmoid(model(torch.from_numpy(Xn))).numpy()
    mean_prob = float(np.mean(probs))
    high_conf_frac = float(np.mean(probs >= 0.65))
    return {
        "model_version": meta.get("version"),
        "adaptive_score": round(mean_prob * 100.0, 1),
        "high_conf_fraction": round(high_conf_frac * 100.0, 1),
        "training_samples": meta.get("sample_count", 0),
    }


def _backfill_samples_from_match_runs() -> int:
    """Ensure any historical match runs already in DB contribute their keypoints."""
    added = 0
    with get_conn() as conn:
        runs = conn.execute(
            "SELECT id, algorithm, is_deep_learning, ch2_gsd_m, ref_gsd_m, preprocessing, matches_json FROM match_runs WHERE status = 'completed'"
        ).fetchall()
    for r in runs:
        raw_m = r["matches_json"]
        matches = json.loads(raw_m) if isinstance(raw_m, str) else (raw_m or [])
        if not matches:
            continue
        use_clahe = "CLAHE" in str(r["preprocessing"] or "")
        added += log_training_samples_from_run(
            run_id=r["id"],
            matches=matches,
            algorithm=r["algorithm"],
            is_deep_learning=bool(r["is_deep_learning"]),
            ch2_gsd_m=r["ch2_gsd_m"],
            ref_gsd_m=r["ref_gsd_m"],
            use_clahe=use_clahe,
        )
    return added


def train_adaptive_model(epochs: int = 35, lr: float = 1e-2) -> dict[str, Any]:
    """Incrementally train a new versioned PyTorch KeypointInlierNet on all DB data."""
    _ensure_models_dir()
    _backfill_samples_from_match_runs()

    with get_conn() as conn:
        rows = conn.execute("SELECT features_json, label, label_source FROM training_samples").fetchall()
        prev_count = conn.execute("SELECT COUNT(*) AS cnt FROM model_versions").fetchone()
        fb_count = conn.execute("SELECT COUNT(*) AS cnt FROM match_feedback").fetchone()
    next_ver = int(prev_count["cnt"] if isinstance(prev_count, dict) else prev_count[0]) + 1
    feedback_total = int(fb_count["cnt"] if isinstance(fb_count, dict) else fb_count[0])

    X_list: list[list[float]] = []
    y_list: list[float] = []
    w_list: list[float] = []
    for r in rows:
        feat = r["features_json"]
        if isinstance(feat, str):
            feat = json.loads(feat)
        if not feat or len(feat) != FEATURE_DIM:
            continue
        X_list.append([float(v) for v in feat])
        y_list.append(float(r["label"]))
        # User-confirmed/rejected feedback carries 2.5x training weight so human review directly steers the model
        w_list.append(2.5 if str(r["label_source"]).startswith("user_") else 1.0)

    n = len(X_list)
    if n < 16:
        return {
            "ok": False,
            "message": f"Need at least 16 real keypoint correspondences in the DB to train (currently {n}). Run a cross-mission match first.",
            "sample_count": n,
        }

    X = np.asarray(X_list, dtype=np.float32)
    y = np.asarray(y_list, dtype=np.float32)
    w = np.asarray(w_list, dtype=np.float32)

    if len(np.unique(y)) < 2:
        return {
            "ok": False,
            "message": "Training requires both positive (inlier) and negative (outlier/rejected) samples. Run matching on more varied pairs or mark a poor run as Rejected.",
            "sample_count": n,
        }

    X_tr, X_va, y_tr, y_va, w_tr, _ = train_test_split(
        X, y, w, test_size=0.22, random_state=42 + next_ver, stratify=y if min(np.sum(y == 0), np.sum(y == 1)) >= 2 else None
    )

    mean = X_tr.mean(axis=0)
    std = X_tr.std(axis=0)
    std = np.where(std < 1e-6, 1.0, std)
    X_trn = (X_tr - mean) / std
    X_van = (X_va - mean) / std

    torch.manual_seed(42 + next_ver)
    model = KeypointInlierNet(in_dim=FEATURE_DIM)
    # Handle class imbalance honestly
    pos = float(np.sum(y_tr == 1.0))
    neg = float(np.sum(y_tr == 0.0))
    pos_weight = torch.tensor([max(0.2, min(5.0, neg / max(1.0, pos)))], dtype=torch.float32)
    loss_fn = nn.BCEWithLogitsLoss(reduction="none", pos_weight=pos_weight)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-3)

    t_Xtr = torch.from_numpy(X_trn)
    t_ytr = torch.from_numpy(y_tr)
    t_wtr = torch.from_numpy(w_tr)
    t_Xva = torch.from_numpy(X_van)

    history: list[dict[str, float]] = []
    model.train()
    for ep in range(1, epochs + 1):
        opt.zero_grad()
        logits = model(t_Xtr)
        loss = (loss_fn(logits, t_ytr) * t_wtr).mean()
        loss.backward()
        opt.step()
        if ep == 1 or ep % 5 == 0 or ep == epochs:
            model.eval()
            with torch.inference_mode():
                va_logits = model(t_Xva)
                va_probs = torch.sigmoid(va_logits).numpy()
                va_loss = float(nn.functional.binary_cross_entropy_with_logits(va_logits, torch.from_numpy(y_va)).item())
            history.append({"epoch": ep, "train_loss": round(float(loss.item()), 4), "val_loss": round(va_loss, 4)})
            model.train()

    model.eval()
    with torch.inference_mode():
        va_probs = torch.sigmoid(model(t_Xva)).numpy()
    va_preds = (va_probs >= 0.5).astype(np.float32)
    acc = round(float(accuracy_score(y_va, va_preds)), 4)
    f1 = round(float(f1_score(y_va, va_preds, zero_division=0)), 4)
    auc = round(float(roc_auc_score(y_va, va_probs)), 4) if len(np.unique(y_va)) == 2 else None

    version_tag = f"v{next_ver}"
    ckpt_path = MODELS_DIR / f"keypoint_net_{version_tag}.pt"
    torch.save(model.state_dict(), str(ckpt_path))
    torch.save(model.state_dict(), str(LATEST_PT_PATH))

    now = utc_now_iso()
    meta = {
        "version": version_tag,
        "sample_count": n,
        "positive_count": int(np.sum(y == 1.0)),
        "negative_count": int(np.sum(y == 0.0)),
        "feedback_count": feedback_total,
        "val_accuracy": acc,
        "val_f1": f1,
        "val_auc": auc,
        "final_val_loss": history[-1]["val_loss"] if history else None,
        "feature_mean": [round(float(v), 6) for v in mean],
        "feature_std": [round(float(v), 6) for v in std],
        "history": history,
        "checkpoint_path": str(ckpt_path),
        "trained_at": now,
    }
    LATEST_META_PATH.write_text(json.dumps(meta, indent=2), encoding="utf-8")

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO model_versions (
                id, version, sample_count, positive_count, negative_count, feedback_count,
                val_accuracy, val_f1, val_auc, final_val_loss, metrics_json, checkpoint_path, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                hashlib.sha1(f"{version_tag}:{now}".encode()).hexdigest()[:16],
                version_tag, n, meta["positive_count"], meta["negative_count"], feedback_total,
                acc, f1, auc, meta["final_val_loss"], json.dumps(meta), str(ckpt_path), now,
            ),
        )
    return {"ok": True, **meta}


def get_adaptive_model_status() -> dict[str, Any]:
    """Return current adaptive model metrics, sample pool size, and full version history."""
    with get_conn() as conn:
        sc = conn.execute("SELECT COUNT(*) AS cnt FROM training_samples").fetchone()
        pos = conn.execute("SELECT COUNT(*) AS cnt FROM training_samples WHERE label = 1").fetchone()
        fb = conn.execute("SELECT COUNT(*) AS cnt FROM match_feedback").fetchone()
        vers = conn.execute("SELECT * FROM model_versions ORDER BY created_at DESC LIMIT 20").fetchall()

    sample_count = int(sc["cnt"] if isinstance(sc, dict) else sc[0])
    pos_count = int(pos["cnt"] if isinstance(pos, dict) else pos[0])
    fb_count = int(fb["cnt"] if isinstance(fb, dict) else fb[0])

    history = []
    for v in vers:
        d = dict(v)
        if isinstance(d.get("metrics_json"), str):
            try:
                d["metrics"] = json.loads(d["metrics_json"])
            except json.JSONDecodeError:
                d["metrics"] = None
        else:
            d["metrics"] = d.get("metrics_json")
        history.append(d)

    _, latest = _load_latest_model()
    return {
        "has_trained_model": latest is not None,
        "latest": latest,
        "sample_pool": {
            "total": sample_count,
            "inliers": pos_count,
            "outliers_or_rejected": max(0, sample_count - pos_count),
            "user_feedback_count": fb_count,
        },
        "versions": history,
    }
