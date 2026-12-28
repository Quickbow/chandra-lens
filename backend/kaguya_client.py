"""Live JAXA SELENE / Kaguya Terrain Camera STAC client.

Queries the public USGS Astrogeology Analysis-Ready Data STAC API
(https://stac.astrogeology.usgs.gov/api/search) derived from JAXA DARTS archives,
computes multi-resolution H3 spatial cells, caches metadata into PostgreSQL/PostGIS
(or local SQLite fallback), and downloads real preview thumbnails for matching.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import requests

from .database import LROC_DIR, ensure_dirs, get_conn, init_db, utc_now_iso
from .h3_index import compute_h3_cells

USGS_STAC_SEARCH = "https://stac.astrogeology.usgs.gov/api/search"
USER_AGENT = "ChandraLens-SIH26166/2.0 (Cross-mission lunar correspondence)"


def query_kaguya_tc_live(
    min_lat: float,
    max_lat: float,
    min_lon: float,
    max_lon: float,
    limit: int = 8,
    timeout: int = 20,
) -> dict[str, Any]:
    """Query USGS STAC live for real SELENE/Kaguya Terrain Camera observations."""
    ensure_dirs()
    bbox = f"{min_lon:.4f},{min_lat:.4f},{max_lon:.4f},{max_lat:.4f}"
    try:
        resp = requests.get(
            USGS_STAC_SEARCH,
            params={"bbox": bbox, "limit": str(max(1, min(limit, 25)))},
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
        )
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:
        return {"source": "usgs_stac_live", "count": 0, "products": [], "error": str(exc)}

    features = payload.get("features") or []
    products_out: list[dict[str, Any]] = []
    for feat in features:
        stac_id = str(feat.get("id") or "").strip()
        if not stac_id:
            continue
        col_id = str(feat.get("collection") or "kaguya")
        props = feat.get("properties") or {}
        f_bbox = feat.get("bbox") or [min_lon, min_lat, max_lon, max_lat]
        f_min_lon, f_min_lat, f_max_lon, f_max_lat = [float(x) for x in f_bbox[:4]]
        c_lat = round((f_min_lat + f_max_lat) / 2.0, 6)
        c_lon = round((f_min_lon + f_max_lon) / 2.0, 6)
        assets = feat.get("assets") or {}
        thumb = None
        cog = None
        for key, asset in assets.items():
            href = asset.get("href") if isinstance(asset, dict) else None
            roles = asset.get("roles") if isinstance(asset, dict) else []
            if not href:
                continue
            if not thumb and ("thumbnail" in key.lower() or (roles and "thumbnail" in roles)):
                thumb = href
            if not cog and href.lower().endswith((".tif", ".tiff")):
                cog = href

        gsd = props.get("gsd")
        if gsd is None:
            gsd = 10.0  # nominal SELENE/Kaguya Terrain Camera resolution (m/px)
        sun_el = props.get("view:sun_elevation")
        start_time = props.get("datetime") or props.get("start_datetime")
        cells = compute_h3_cells(c_lat, c_lon)
        kid = hashlib.sha1(f"kaguya:{stac_id}".encode()).hexdigest()[:16]
        rec = {
            "id": kid,
            "stac_id": stac_id,
            "collection_id": col_id,
            "instrument": "Kaguya TC" if "kaguya" in (col_id + stac_id).lower() else col_id,
            "center_lat": c_lat,
            "center_lon": c_lon,
            "min_lat": round(f_min_lat, 6),
            "max_lat": round(f_max_lat, 6),
            "min_lon": round(f_min_lon, 6),
            "max_lon": round(f_max_lon, 6),
            **cells,
            "resolution_m": float(gsd),
            "sun_elevation": float(sun_el) if sun_el is not None else None,
            "start_time": start_time,
            "thumbnail_url": thumb,
            "cog_url": cog,
            "metadata_json": json.dumps(props),
            "fetched_at": utc_now_iso(),
        }
        products_out.append(rec)

    if products_out:
        init_db()
        with get_conn() as conn:
            for r in products_out:
                conn.execute(
                    """
                    INSERT INTO kaguya_products (
                        id, stac_id, collection_id, instrument,
                        center_lat, center_lon, min_lat, max_lat, min_lon, max_lon,
                        h3_res4, h3_res6, h3_res8,
                        resolution_m, sun_elevation, start_time,
                        thumbnail_url, cog_url, local_preview_path, metadata_json, fetched_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        h3_res4=excluded.h3_res4,
                        h3_res6=excluded.h3_res6,
                        h3_res8=excluded.h3_res8,
                        thumbnail_url=excluded.thumbnail_url,
                        cog_url=excluded.cog_url,
                        fetched_at=excluded.fetched_at
                    """,
                    (
                        r["id"], r["stac_id"], r["collection_id"], r["instrument"],
                        r["center_lat"], r["center_lon"], r["min_lat"], r["max_lat"],
                        r["min_lon"], r["max_lon"], r["h3_res4"], r["h3_res6"], r["h3_res8"],
                        r["resolution_m"], r["sun_elevation"], r["start_time"],
                        r["thumbnail_url"], r["cog_url"], r["metadata_json"], r["fetched_at"],
                    ),
                )

    return {
        "source": "usgs_stac_live",
        "number_matched": payload.get("numberMatched", len(products_out)),
        "count": len(products_out),
        "products": [{k: v for k, v in r.items() if k != "metadata_json"} for r in products_out],
    }


def download_kaguya_preview(kaguya_id: str, timeout: int = 20) -> Path | None:
    """Download & cache the real Kaguya/SELENE STAC thumbnail image."""
    ensure_dirs()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM kaguya_products WHERE id = ?", (kaguya_id,)).fetchone()
    if not row:
        return None
    existing = row["local_preview_path"]
    if existing and Path(existing).exists():
        return Path(existing)
    url = row["thumbnail_url"]
    if not url:
        return None
    try:
        r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
        ctype = (r.headers.get("content-type") or "").lower()
        if r.status_code == 200 and len(r.content) > 1024 and ("image" in ctype or r.content[:4] in (b"\x89PNG", b"\xff\xd8\xff\xe0", b"\xff\xd8\xff\xe1")):
            ext = ".png" if r.content[:4] == b"\x89PNG" else ".jpg"
            out = LROC_DIR / f"kaguya_{kaguya_id}{ext}"
            out.write_bytes(r.content)
            with get_conn() as conn:
                conn.execute("UPDATE kaguya_products SET local_preview_path = ? WHERE id = ?", (str(out), kaguya_id))
            return out
    except Exception:
        return None
    return None
