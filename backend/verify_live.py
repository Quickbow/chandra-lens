"""End-to-end verification of live NASA PDS ODE LRO-NAC, USGS WMS, and real matchers."""

from __future__ import annotations

import tempfile
from pathlib import Path

import cv2
import numpy as np

from backend.lroc_client import download_lroc_preview, fetch_usgs_wms_tile, query_lroc_nac_live
from backend.matcher import available_algorithms, run_match


def main() -> None:
    print("=== 1) Available matching engines ===")
    for a in available_algorithms():
        print("  -", a)

    print("\n=== 2) Live NASA PDS ODE CDRNAC4 search (-69.373, 32.319) ===")
    res = query_lroc_nac_live(-69.6, -69.1, 32.0, 32.6, limit=4)
    print(f"  source={res['source']} pt={res['product_type']} count={res['count']}")
    for p in res["products"]:
        print(f"   - {p['pds_id']} | res={p['resolution_m']} m/px | sunEl={p['sun_elevation']}° | inc={p['incidence_angle']}°")
        print(f"     label:  {p['label_url']}")
        print(f"     browse: {p['browse_url']}")

    if res["products"]:
        print("\n=== 3) Download real LRO-NAC browse image ===")
        path = download_lroc_preview(res["products"][0]["id"])
        print("  downloaded:", path, path.stat().st_size if path else 0, "bytes")

    print("\n=== 4) Live USGS Lunar WMS LROC_WAC tile (-69.373, 32.319) ===")
    wms = fetch_usgs_wms_tile(-69.373, 32.319, half_span_deg=0.5, width=512, height=512)
    print("  wms tile:", wms, wms.stat().st_size if wms else 0, "bytes")

    if wms and wms.exists():
        print("\n=== 5) Real matcher sanity test on real lunar LROC_WAC tile (warped + darkened copy) ===")
        img = cv2.imread(str(wms), cv2.IMREAD_GRAYSCALE)
        h, w = img.shape[:2]
        # Apply a known geometric rotation + scale + illumination change to verify real RMSE & inliers
        M = cv2.getRotationMatrix2D((w / 2, h / 2), 6.0, 0.94)
        warped = cv2.warpAffine(img, M, (w, h), borderMode=cv2.BORDER_REFLECT)
        warped = np.clip(warped.astype(np.float32) * 0.72 + 12.0, 0, 255).astype(np.uint8)
        with tempfile.TemporaryDirectory() as td:
            p2 = Path(td) / "warped.png"
            cv2.imwrite(str(p2), warped)
            for algo in ("sift_magsac", "akaze_magsac"):
                out = run_match(wms, p2, algorithm=algo, use_clahe=True, ref_gsd_m=100.0)
                print(
                    f"  {algo}: status={out.status} raw={out.raw_matches} inliers={out.inlier_matches} "
                    f"ratio={out.inlier_ratio}% rmse_px={out.rmse_px} spread={out.coverage_score}% "
                    f"score={out.confidence}% time={out.runtime_ms}ms"
                )


if __name__ == "__main__":
    main()
