"""Chandra Lens FastAPI backend.

Provides real endpoints for:
  - Ingesting Chandrayaan-2 PDS4 products (OHRC, TMC-2, IIRS) via upload or local folder scan
  - Live NASA PDS ODE REST API queries for overlapping LRO-NAC frames + browse caching
  - Live USGS Astrogeology Lunar WMS reference tile fetching
  - Real cross-mission deep-learning + classical image matching:
      * SuperPoint + LightGlue (or Kornia DISK + LightGlue)
      * LoFTR Transformer (Kornia outdoor pretrained weights)
      * SIFT + USAC_MAGSAC
      * AKAZE + USAC_MAGSAC
  - Real IIRS hyperspectral band-depth analysis (0.8–5.0 µm)
  - Real SQLite-backed analytics & exportable JSON/PDF dossiers
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
import zipfile
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .database import (
    CH2_DIR,
    LROC_DIR,
    PREVIEWS_DIR,
    REGISTERED_DIR,
    UPLOADS_DIR,
    active_db_info,
    ensure_dirs,
    get_conn,
    init_db,
    row_to_dict,
    sync_postgis_geom,
    utc_now_iso,
)
from .adaptive_model import (
    apply_user_feedback_to_samples,
    get_adaptive_model_status,
    log_training_samples_from_run,
    predict_match_reliability,
    train_adaptive_model,
)
from .h3_index import compute_h3_cells, get_neighbor_cells, h3_column_for_resolution
from .kaguya_client import download_kaguya_preview, query_kaguya_tc_live
from .pradan_auth import (
    attach_pradan_cookie,
    get_accounts_status,
    login_pradan,
    logout_pradan,
    query_pradan_if_authenticated,
)
from .lroc_client import (
    build_usgs_wms_url,
    compute_aspect_corrected_bbox,
    download_lroc_preview,
    fetch_lroc_iipt_codes,
    fetch_usgs_wms_tile,
    query_lroc_nac_live,
    select_dem_layer,
)
from .matcher import available_algorithms, get_device, run_match
from .pds4_parser import (
    DEFAULT_GSD_M,
    extract_geotiff_bounds,
    generate_preview_png,
    infer_instrument,
    parse_pds4_xml,
)
from .spectral import extract_iirs_spectrum

app = FastAPI(
    title="Chandra Lens API",
    description="Real Chandrayaan-2 (OHRC, TMC-2, IIRS) vs LRO-NAC cross-mission correspondence backend",
    version="2.0.0",
)

PRADAN_AUTH_ENABLED = os.environ.get("ENABLE_PRADAN_AUTH", "true").strip().lower() in {
    "1",
    "true",
    "yes",
}

cors_origins = [
    origin.strip()
    for origin in os.environ.get(
        "CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def _startup() -> None:
    init_db()
    ensure_dirs()


# Ensure static mounts work even when tested via TestClient without lifespan
ensure_dirs()
init_db()
app.mount("/files/previews", StaticFiles(directory=str(PREVIEWS_DIR)), name="previews")
app.mount("/files/lroc", StaticFiles(directory=str(LROC_DIR)), name="lroc")
app.mount("/files/registered", StaticFiles(directory=str(REGISTERED_DIR)), name="registered")


def _accounts_status() -> dict[str, Any]:
    status = get_accounts_status()
    if not PRADAN_AUTH_ENABLED:
        for portal in status["portals"]:
            if portal["id"] == "pradan":
                portal.update(
                    authenticated=False,
                    session_active=False,
                    username=None,
                    last_login_at=None,
                    login_mode=None,
                    message="PRADAN sign-in is disabled on this public service.",
                )
    return status


def _require_pradan_auth_enabled() -> None:
    if not PRADAN_AUTH_ENABLED:
        raise HTTPException(
            status_code=503,
            detail="PRADAN sign-in is disabled on this public service.",
        )


def _preview_url_for_path(path: Path | None) -> str | None:
    if not path:
        return None
    p = path.resolve()
    for folder, prefix in (
        (PREVIEWS_DIR, "/files/previews/"),
        (LROC_DIR, "/files/lroc/"),
        (REGISTERED_DIR, "/files/registered/"),
    ):
        try:
            rel = p.relative_to(folder.resolve())
            return f"{prefix}{rel.as_posix()}"
        except ValueError:
            pass
    return None


def _safe_filename(name: str) -> str:
    base = Path(name).name
    return "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in base) or "file"


def _ingest_ch2_bundle(
    data_path: Path,
    label_path: Path | None = None,
    instrument_override: str | None = None,
    source_type: str = "pds4_upload",
    center_lat_override: float | None = None,
    center_lon_override: float | None = None,
    gsd_override: float | None = None,
    spectral_csv_path: Path | None = None,
) -> dict[str, Any]:
    """Parse, preview, analyze, and index a real Chandrayaan-2 product into SQLite."""
    meta: dict[str, Any] = {}
    if label_path and label_path.exists():
        try:
            meta = parse_pds4_xml(label_path)
        except Exception as exc:
            meta = {"xml_parse_warning": str(exc)}

    instrument = (instrument_override or meta.get("instrument") or infer_instrument(data_path.name)).upper()
    if instrument not in {"OHRC", "TMC-2", "IIRS"}:
        instrument = infer_instrument(instrument)

    # Check GeoTIFF bounds if XML had none
    if meta.get("center_lat") is None or meta.get("center_lon") is None:
        gb = extract_geotiff_bounds(data_path)
        if gb:
            meta.update(gb)

    center_lat = center_lat_override if center_lat_override is not None else meta.get("center_lat")
    center_lon = center_lon_override if center_lon_override is not None else meta.get("center_lon")
    min_lat = meta.get("min_lat")
    max_lat = meta.get("max_lat")
    min_lon = meta.get("min_lon")
    max_lon = meta.get("max_lon")

    if center_lat is not None and (min_lat is None or max_lat is None):
        pad = 0.08 if instrument == "OHRC" else 0.25 if instrument == "TMC-2" else 0.5
        min_lat = max(-90.0, center_lat - pad)
        max_lat = min(90.0, center_lat + pad)
    if center_lon is not None and (min_lon is None or max_lon is None):
        pad = 0.08 if instrument == "OHRC" else 0.25 if instrument == "TMC-2" else 0.5
        min_lon = center_lon - pad
        max_lon = center_lon + pad

    gsd_m = gsd_override if gsd_override is not None else (meta.get("gsd_m") or DEFAULT_GSD_M.get(instrument, 1.0))
    product_id = str(meta.get("product_id") or data_path.stem)
    ch2_id = hashlib.sha1(f"{instrument}:{product_id}:{data_path.name}:{data_path.stat().st_size}".encode()).hexdigest()[:16]

    preview_path = PREVIEWS_DIR / f"ch2_{ch2_id}.png"
    dims = generate_preview_png(data_path, preview_path, meta={**meta, "instrument": instrument})
    width, height, bands = dims["width"], dims["height"], dims["bands"]

    spectral_data: dict[str, Any] | None = None
    if instrument == "IIRS":
        target_spec = spectral_csv_path if (spectral_csv_path and spectral_csv_path.exists()) else data_path
        spectral_data = extract_iirs_spectrum(target_spec, meta={**meta, "width": width, "height": height, "bands": bands})
    elif spectral_csv_path and spectral_csv_path.exists():
        spectral_data = extract_iirs_spectrum(spectral_csv_path, meta=meta)

    now = utc_now_iso()
    h3_cells = compute_h3_cells(center_lat, center_lon)
    corners_json = json.dumps(meta.get("corners") or [])
    spectral_json = json.dumps(spectral_data) if spectral_data else None
    metadata_json = json.dumps(meta)

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO ch2_products (
                id, product_id, instrument, source_type, filename, label_path, data_path, preview_path,
                center_lat, center_lon, min_lat, max_lat, min_lon, max_lon,
                h3_res4, h3_res6, h3_res8, corners_json,
                gsd_m, sun_elevation, sun_azimuth, incidence_angle, phase_angle, emission_angle,
                start_time, orbit_number, width, height, bands, spectral_json, metadata_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                preview_path=excluded.preview_path,
                center_lat=COALESCE(excluded.center_lat, ch2_products.center_lat),
                center_lon=COALESCE(excluded.center_lon, ch2_products.center_lon),
                h3_res4=COALESCE(excluded.h3_res4, ch2_products.h3_res4),
                h3_res6=COALESCE(excluded.h3_res6, ch2_products.h3_res6),
                h3_res8=COALESCE(excluded.h3_res8, ch2_products.h3_res8),
                spectral_json=COALESCE(excluded.spectral_json, ch2_products.spectral_json),
                metadata_json=excluded.metadata_json
            """,
            (
                ch2_id, product_id, instrument, source_type, data_path.name,
                str(label_path) if label_path else None, str(data_path), str(preview_path),
                center_lat, center_lon, min_lat, max_lat, min_lon, max_lon,
                h3_cells["h3_res4"], h3_cells["h3_res6"], h3_cells["h3_res8"], corners_json,
                gsd_m, meta.get("sun_elevation"), meta.get("sun_azimuth"),
                meta.get("incidence_angle"), meta.get("phase_angle"), meta.get("emission_angle"),
                meta.get("start_time"), meta.get("orbit_number"), width, height, bands,
                spectral_json, metadata_json, now,
            ),
        )
        row = conn.execute("SELECT * FROM ch2_products WHERE id = ?", (ch2_id,)).fetchone()
    sync_postgis_geom("ch2_products", ch2_id, center_lat, center_lon)

    out = row_to_dict(row, ("corners_json", "spectral_json", "metadata_json")) or {}
    out["preview_url"] = _preview_url_for_path(preview_path)
    return out


# ─────────────────────────── Health & Capabilities ───────────────────────────


@app.get("/api/health")
def health() -> dict[str, Any]:
    with get_conn() as conn:
        ch2_count = conn.execute("SELECT COUNT(*) FROM ch2_products").fetchone()[0]
        lroc_count = conn.execute("SELECT COUNT(*) FROM lroc_products").fetchone()[0]
        kaguya_count = conn.execute("SELECT COUNT(*) FROM kaguya_products").fetchone()[0]
        run_count = conn.execute("SELECT COUNT(*) FROM match_runs").fetchone()[0]
        dossier_count = conn.execute("SELECT COUNT(*) FROM dossiers").fetchone()[0]
    def _v(x: Any) -> int:
        return int(list(x.values())[0]) if isinstance(x, dict) else int(x)
    return {
        "status": "ok",
        "device": get_device(),
        "db": active_db_info(),
        "ch2_local_dir": str(CH2_DIR),
        "counts": {
            "ch2_products": _v(ch2_count),
            "lroc_products": _v(lroc_count),
            "kaguya_products": _v(kaguya_count),
            "match_runs": _v(run_count),
            "dossiers": _v(dossier_count),
        },
        "algorithms": available_algorithms(),
        "accounts": _accounts_status(),
        "adaptive_model": get_adaptive_model_status(),
        "archives": {
            "ch2_portal": "https://pradan.issdc.gov.in/ch2/",
            "ch2_mapbrowse": "https://chmapbrowse.issdc.gov.in/",
            "lroc_ode": "https://oderest.rsl.wustl.edu/live2/",
            "kaguya_stac": "https://stac.astrogeology.usgs.gov/api/search",
            "jaxa_darts": "https://darts.isas.jaxa.jp/",
            "nasa_pds": "https://pds.nasa.gov/",
            "h3_geo": "https://h3geo.org/",
            "usgs_wms": "https://planetarymaps.usgs.gov/cgi-bin/mapserv?map=/maps/earth/moon_simp_cyl.map",
        },
    }


# ─────────────────────────── Direct Archive Login Accounts ───────────────────────────


@app.get("/api/accounts/status")
def accounts_status() -> dict[str, Any]:
    return _accounts_status()


class PradanLoginRequest(BaseModel):
    username: str
    password: str
    portal_url: str = "https://pradan.issdc.gov.in/ch2/"


@app.post("/api/accounts/pradan/login")
def pradan_login_endpoint(req: PradanLoginRequest) -> dict[str, Any]:
    _require_pradan_auth_enabled()
    return login_pradan(req.username, req.password, portal_url=req.portal_url)


class PradanCookieRequest(BaseModel):
    cookie_header: str
    username_label: str = "browser-session"
    portal_url: str = "https://pradan.issdc.gov.in/ch2/"


@app.post("/api/accounts/pradan/cookie")
def pradan_cookie_endpoint(req: PradanCookieRequest) -> dict[str, Any]:
    _require_pradan_auth_enabled()
    return attach_pradan_cookie(req.cookie_header, req.username_label, req.portal_url)


@app.post("/api/accounts/pradan/logout")
def pradan_logout_endpoint() -> dict[str, Any]:
    _require_pradan_auth_enabled()
    return logout_pradan()


# ─────────────────────────── H3 Spatial Indexing & Multi-Satellite Query ───────────────────────────


@app.get("/api/h3/index")
def h3_index_endpoint(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    resolution: int = Query(default=6, ge=3, le=8),
    k_ring: int = Query(default=2, ge=0, le=4),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    info = get_neighbor_cells(lat, lon, resolution=resolution, k_ring=k_ring)
    info["multi_res"] = compute_h3_cells(lat, lon)
    info["query_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
    return info


@app.get("/api/h3/candidates")
def h3_candidates_endpoint(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    resolution: int = Query(default=6, ge=3, le=8),
    k_ring: int = Query(default=2, ge=0, le=4),
) -> dict[str, Any]:
    """Retrieve indexed CH2, LRO-NAC & Kaguya candidates from neighboring H3 cells."""
    t0 = time.perf_counter()
    grid = get_neighbor_cells(lat, lon, resolution=resolution, k_ring=k_ring)
    col = h3_column_for_resolution(resolution)
    cells = grid["cells"]
    if not cells:
        return {"h3": grid, "query_ms": 0.0, "ch2": [], "lroc": [], "kaguya": []}

    ph = ",".join("?" for _ in cells)
    with get_conn() as conn:
        ch2_rows = conn.execute(f"SELECT * FROM ch2_products WHERE {col} IN ({ph})", tuple(cells)).fetchall()
        lroc_rows = conn.execute(f"SELECT * FROM lroc_products WHERE {col} IN ({ph})", tuple(cells)).fetchall()
        kag_rows = conn.execute(f"SELECT * FROM kaguya_products WHERE {col} IN ({ph})", tuple(cells)).fetchall()
    ch2_items = []
    for r in ch2_rows:
        d = row_to_dict(r, ("corners_json", "spectral_json", "metadata_json"))
        if d:
            d["preview_url"] = _preview_url_for_path(Path(d["preview_path"])) if d.get("preview_path") else None
            ch2_items.append(d)
    return {
        "h3": grid,
        "query_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        "ch2": ch2_items,
        "lroc": [row_to_dict(r, ("metadata_json",)) for r in lroc_rows],
        "kaguya": [row_to_dict(r, ("metadata_json",)) for r in kag_rows],
    }


@app.get("/api/kaguya/search")
def search_kaguya_endpoint(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    radius_deg: float = Query(default=0.75, gt=0.05, le=5.0),
    limit: int = Query(default=8, ge=1, le=20),
) -> dict[str, Any]:
    return query_kaguya_tc_live(
        min_lat=max(-90.0, lat - radius_deg),
        max_lat=min(90.0, lat + radius_deg),
        min_lon=max(-180.0, lon - radius_deg),
        max_lon=min(180.0, lon + radius_deg),
        limit=limit,
    )


@app.get("/api/query/location")
def unified_location_query(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    radius_deg: float = Query(default=0.45, gt=0.05, le=3.0),
    h3_res: int = Query(default=6, ge=4, le=8),
    k_ring: int = Query(default=2, ge=0, le=4),
    limit: int = Query(default=6, ge=1, le=15),
    fetch_live: bool = Query(default=True),
) -> dict[str, Any]:
    """Query ALL lunar satellite databases simultaneously for the EXACT SAME coordinate."""
    t0 = time.perf_counter()
    h3_info = get_neighbor_cells(lat, lon, resolution=h3_res, k_ring=k_ring)
    h3_info["multi_res"] = compute_h3_cells(lat, lon)
    h3_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    min_lat, max_lat = max(-90.0, lat - radius_deg), min(90.0, lat + radius_deg)
    min_lon, max_lon = max(-180.0, lon - radius_deg), min(180.0, lon + radius_deg)

    # 1. Chandrayaan-2: local H3-indexed PDS4 products + optional authenticated PRADAN session lookup
    col = h3_column_for_resolution(h3_res)
    cells = h3_info["cells"]
    ch2_local: list[dict[str, Any]] = []
    if cells:
        ph = ",".join("?" for _ in cells)
        with get_conn() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM ch2_products
                WHERE {col} IN ({ph})
                   OR (center_lat BETWEEN ? AND ? AND center_lon BETWEEN ? AND ?)
                ORDER BY created_at DESC
                """,
                tuple(cells) + (min_lat, max_lat, min_lon, max_lon),
            ).fetchall()
        for r in rows:
            d = row_to_dict(r, ("corners_json", "spectral_json", "metadata_json"))
            if d:
                d["preview_url"] = _preview_url_for_path(Path(d["preview_path"])) if d.get("preview_path") else None
                ch2_local.append(d)

    pradan_live = query_pradan_if_authenticated(lat, lon, radius_deg=radius_deg) if fetch_live else {
        "source": "isro_pradan", "authenticated": False, "count": 0, "products": [], "message": "Live fetch skipped."
    }

    # 2. NASA LRO-NAC (live PDS ODE)
    lroc_res = query_lroc_nac_live(min_lat, max_lat, min_lon, max_lon, limit=limit) if fetch_live else {
        "source": "cache", "count": 0, "products": []
    }

    # 3. JAXA SELENE / Kaguya TC (live USGS STAC)
    kaguya_res = query_kaguya_tc_live(
        max(-90.0, lat - max(radius_deg, 0.75)),
        min(90.0, lat + max(radius_deg, 0.75)),
        max(-180.0, lon - max(radius_deg, 0.75)),
        min(180.0, lon + max(radius_deg, 0.75)),
        limit=limit,
    ) if fetch_live else {"source": "cache", "count": 0, "products": []}

    # 4. Exact same-location aspect-corrected USGS Lunar WMS context tiles
    dem_layer, dem_label = select_dem_layer(lat)
    wms_bbox = compute_aspect_corrected_bbox(lat, lon, half_span_deg=radius_deg)
    polar_warning = (
        f"Latitude {lat:.2f}° is near a lunar pole — equirectangular WMS tiles show mild polar distortion above ±80°. Use LRO-NAC / OHRC strip matching or polar targets (e.g. Tycho -43.31°, Chandrayaan-3 -69.37°) for distortion-free overlays."
        if abs(lat) > 80.0
        else None
    )
    wms_tile = fetch_usgs_wms_tile(lat, lon, half_span_deg=radius_deg) if fetch_live else None
    same_bbox_layers = {
        "lroc_wac_url": build_usgs_wms_url(lat, lon, half_span_deg=radius_deg, layer="LROC_WAC"),
        "kaguya_tc_ortho_url": build_usgs_wms_url(lat, lon, half_span_deg=radius_deg, layer="KaguyaTC_Ortho"),
        "lola_kaguya_shade_url": build_usgs_wms_url(lat, lon, half_span_deg=radius_deg, layer=dem_layer),
        "dem_layer": dem_layer,
        "dem_layer_label": dem_label,
        "polar_warning": polar_warning,
        "cached_wac_preview_url": _preview_url_for_path(wms_tile) if wms_tile else None,
    }

    datasets_status = [
        {
            "name": "ISRO Chandrayaan-2 (OHRC / TMC-2 / IIRS)",
            "status": "loaded" if (ch2_local or pradan_live.get("count", 0) > 0) else "login_or_upload",
            "count": len(ch2_local) + int(pradan_live.get("count", 0)),
            "detail": (
                f"{len(ch2_local)} local H3 + {pradan_live.get('count', 0)} PRADAN live"
                if (ch2_local or pradan_live.get("count", 0) > 0)
                else "Sign in to PRADAN or upload PDS4 .zip/.xml+.img"
            ),
        },
        {
            "name": "NASA LRO-NAC (PDS ODE Live)",
            "status": "live" if lroc_res.get("count", 0) > 0 else "empty",
            "count": int(lroc_res.get("count", 0)),
            "detail": f"pt={lroc_res.get('product_type') or 'CDRNAC4'} (sorted by best lighting)",
        },
        {
            "name": "JAXA SELENE / Kaguya TC (USGS STAC Live)",
            "status": "live" if kaguya_res.get("count", 0) > 0 else "empty",
            "count": int(kaguya_res.get("count", 0)),
            "detail": f"{kaguya_res.get('number_matched', kaguya_res.get('count', 0))} total matched",
        },
        {
            "name": "USGS Lunar WMS (WAC + Kaguya Ortho + DEM)",
            "status": "live" if not polar_warning else "polar_warning",
            "count": 3,
            "detail": f"Aspect-corrected BBOX · DEM={dem_layer}",
        },
    ]

    total_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    return {
        "location": {"latitude": lat, "longitude": lon, "radius_deg": radius_deg},
        "bbox": wms_bbox,
        "h3": h3_info,
        "h3_query_ms": h3_ms,
        "total_query_ms": total_ms,
        "datasets_status": datasets_status,
        "satellites": {
            "chandrayaan2": {
                "local_count": len(ch2_local),
                "local_products": ch2_local,
                "pradan_live": pradan_live,
            },
            "lro_nac": lroc_res,
            "kaguya_tc": kaguya_res,
            "same_location_maps": same_bbox_layers,
        },
    }


@app.get("/api/algorithms")
def list_algorithms() -> dict[str, Any]:
    return {"device": get_device(), "algorithms": available_algorithms()}


# ─────────────────────────── Chandrayaan-2 Archive ───────────────────────────


@app.get("/api/ch2/products")
def list_ch2_products(instrument: str | None = Query(default=None)) -> dict[str, Any]:
    with get_conn() as conn:
        if instrument:
            rows = conn.execute(
                "SELECT * FROM ch2_products WHERE UPPER(instrument) = UPPER(?) ORDER BY created_at DESC",
                (instrument,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM ch2_products ORDER BY created_at DESC").fetchall()
    items = []
    for r in rows:
        d = row_to_dict(r, ("corners_json", "spectral_json", "metadata_json"))
        if d:
            d["preview_url"] = _preview_url_for_path(Path(d["preview_path"])) if d.get("preview_path") else None
            items.append(d)
    return {"count": len(items), "products": items, "local_dir": str(CH2_DIR)}


@app.get("/api/ch2/products/{ch2_id}")
def get_ch2_product(ch2_id: str) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM ch2_products WHERE id = ?", (ch2_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Chandrayaan-2 product not found")
    d = row_to_dict(row, ("corners_json", "spectral_json", "metadata_json")) or {}
    d["preview_url"] = _preview_url_for_path(Path(d["preview_path"])) if d.get("preview_path") else None
    return d


@app.delete("/api/ch2/products/{ch2_id}")
def delete_ch2_product(ch2_id: str) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute("SELECT preview_path FROM ch2_products WHERE id = ?", (ch2_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Chandrayaan-2 product not found")
        conn.execute("DELETE FROM ch2_products WHERE id = ?", (ch2_id,))
    return {"deleted": ch2_id}


@app.post("/api/ch2/upload")
async def upload_ch2_product(
    data_file: UploadFile = File(...),
    label_file: UploadFile | None = File(default=None),
    spectral_csv: UploadFile | None = File(default=None),
    instrument: str = Form(default=""),
    latitude: str = Form(default=""),
    longitude: str = Form(default=""),
    gsd_m: str = Form(default=""),
) -> dict[str, Any]:
    """Upload a real Chandrayaan-2 PDS4 bundle (.xml + .img/.qub/.tif/.zip) or scene image."""
    ensure_dirs()
    safe_name = _safe_filename(data_file.filename or "scene.bin")
    saved_data = UPLOADS_DIR / f"{utc_now_iso().replace(':', '-')}_{safe_name}"
    with saved_data.open("wb") as f:
        shutil.copyfileobj(data_file.file, f)

    saved_label: Path | None = None
    if label_file and label_file.filename:
        saved_label = UPLOADS_DIR / f"{utc_now_iso().replace(':', '-')}_{_safe_filename(label_file.filename)}"
        with saved_label.open("wb") as f:
            shutil.copyfileobj(label_file.file, f)

    saved_csv: Path | None = None
    if spectral_csv and spectral_csv.filename:
        saved_csv = UPLOADS_DIR / f"{utc_now_iso().replace(':', '-')}_{_safe_filename(spectral_csv.filename)}"
        with saved_csv.open("wb") as f:
            shutil.copyfileobj(spectral_csv.file, f)

    # Support uploading a PRADAN ZIP archive containing .xml + .img/.qub/.tif
    if saved_data.suffix.lower() == ".zip":
        extract_dir = CH2_DIR / saved_data.stem
        extract_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(str(saved_data), "r") as zf:
            for member in zf.infolist():
                target = (extract_dir / Path(member.filename).name).resolve()
                if not member.is_dir() and extract_dir.resolve() in target.parents:
                    with zf.open(member) as src, target.open("wb") as dst:
                        shutil.copyfileobj(src, dst)
        candidates_data = [
            p for p in extract_dir.rglob("*")
            if p.suffix.lower() in {".img", ".qub", ".tif", ".tiff", ".png", ".jpg", ".jpeg", ".jp2"}
        ]
        if not candidates_data:
            raise HTTPException(status_code=400, detail="ZIP archive contains no image/cube files (.img, .qub, .tif, .png, .jpg).")
        candidates_data.sort(key=lambda p: p.stat().st_size, reverse=True)
        saved_data = candidates_data[0]
        if saved_label is None:
            xmls = [p for p in extract_dir.rglob("*.xml")]
            if xmls:
                saved_label = xmls[0]

    lat_val = float(latitude) if latitude.strip() else None
    lon_val = float(longitude) if longitude.strip() else None
    gsd_val = float(gsd_m) if gsd_m.strip() else None
    inst_val = instrument.strip() or None

    try:
        record = _ingest_ch2_bundle(
            data_path=saved_data,
            label_path=saved_label,
            instrument_override=inst_val,
            source_type="pds4_upload" if saved_label else "image_upload",
            center_lat_override=lat_val,
            center_lon_override=lon_val,
            gsd_override=gsd_val,
            spectral_csv_path=saved_csv,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to parse Chandrayaan-2 file: {exc}") from exc
    return record


@app.post("/api/ch2/scan-local")
def scan_local_ch2_dir() -> dict[str, Any]:
    """Scan backend/data/ch2/ for real PRADAN/CHMAP downloads and index them into SQLite."""
    ensure_dirs()
    indexed: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    xml_by_stem = {p.stem.lower(): p for p in CH2_DIR.rglob("*.xml")}

    for p in sorted(CH2_DIR.rglob("*")):
        if p.suffix.lower() not in {".img", ".qub", ".tif", ".tiff", ".png", ".jpg", ".jpeg", ".jp2"}:
            continue
        label = xml_by_stem.get(p.stem.lower())
        if label is None:
            # Also try sibling XML in same directory
            siblings = list(p.parent.glob("*.xml"))
            if len(siblings) == 1:
                label = siblings[0]
        try:
            rec = _ingest_ch2_bundle(
                data_path=p,
                label_path=label,
                source_type="pds4_local" if label else "image_local",
            )
            indexed.append(rec)
        except Exception as exc:
            errors.append({"file": str(p.name), "error": str(exc)})
    return {"scanned_dir": str(CH2_DIR), "indexed_count": len(indexed), "products": indexed, "errors": errors}


# ─────────────────────────── Live LRO-NAC & WMS ───────────────────────────


@app.get("/api/lroc/search")
def search_lroc_nac(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    radius_deg: float = Query(default=0.35, gt=0.01, le=5.0),
    limit: int = Query(default=8, ge=1, le=20),
) -> dict[str, Any]:
    """Query NASA PDS ODE live for real LRO-NAC products overlapping (lat, lon)."""
    res = query_lroc_nac_live(
        min_lat=max(-90.0, lat - radius_deg),
        max_lat=min(90.0, lat + radius_deg),
        min_lon=lon - radius_deg,
        max_lon=lon + radius_deg,
        limit=limit,
    )
    res["query"] = {"lat": lat, "lon": lon, "radius_deg": radius_deg}
    res["usgs_wms_preview_url"] = build_usgs_wms_url(lat, lon, half_span_deg=radius_deg)
    return res


@app.get("/api/lroc/iipts")
def get_lroc_iipts() -> dict[str, Any]:
    return {"iipts": fetch_lroc_iipt_codes()}


@app.post("/api/lroc/{lroc_id}/fetch-preview")
def fetch_lroc_preview_endpoint(lroc_id: str) -> dict[str, Any]:
    path = download_lroc_preview(lroc_id)
    if not path:
        raise HTTPException(status_code=404, detail="Could not download LRO-NAC browse image from NASA/LROC servers.")
    return {"lroc_id": lroc_id, "local_preview_path": str(path), "preview_url": _preview_url_for_path(path)}


@app.get("/api/wms/context")
def get_wms_context(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    half_span_deg: float = Query(default=0.5, gt=0.05, le=10.0),
) -> dict[str, Any]:
    tile = fetch_usgs_wms_tile(lat, lon, half_span_deg=half_span_deg)
    if not tile:
        return {
            "available": False,
            "direct_wms_url": build_usgs_wms_url(lat, lon, half_span_deg=half_span_deg),
        }
    return {
        "available": True,
        "source": "usgs_astrogeology_wms",
        "preview_url": _preview_url_for_path(tile),
        "direct_wms_url": build_usgs_wms_url(lat, lon, half_span_deg=half_span_deg),
    }


# ─────────────────────────── Cross-Mission Matching ───────────────────────────


class MatchRequest(BaseModel):
    ch2_product_id: str
    ref_type: str = Field(default="lroc_nac", description="lroc_nac | kaguya_tc | ch2_cross | wms_context")
    ref_product_id: str | None = None
    algorithms: list[str] = Field(default_factory=lambda: ["superpoint_lightglue", "loftr", "sift_magsac", "akaze_magsac"])
    use_clahe: bool = True
    site_name: str | None = None
    max_side: int | None = None


@app.post("/api/match/run")
def run_matching_endpoint(req: MatchRequest) -> dict[str, Any]:
    """Run one or more REAL matching algorithms (DL + classical) with H3 indexing, sub-pixel refinement & warping."""
    t_h3 = time.perf_counter()
    with get_conn() as conn:
        ch2_row = conn.execute("SELECT * FROM ch2_products WHERE id = ?", (req.ch2_product_id,)).fetchone()
    if not ch2_row:
        raise HTTPException(status_code=404, detail="Chandrayaan-2 product not found.")

    src_preview = Path(ch2_row["preview_path"]) if ch2_row["preview_path"] else None
    if not src_preview or not src_preview.exists():
        raise HTTPException(status_code=400, detail="Chandrayaan-2 preview image missing on disk.")

    h3_cells = compute_h3_cells(ch2_row["center_lat"], ch2_row["center_lon"])
    h3_query_ms = round((time.perf_counter() - t_h3) * 1000.0, 2)

    ref_preview: Path | None = None
    ref_label = ""
    ref_gsd_m: float | None = None
    ref_product_id = req.ref_product_id

    if req.ref_type == "lroc_nac":
        if not ref_product_id:
            if ch2_row["center_lat"] is None or ch2_row["center_lon"] is None:
                raise HTTPException(status_code=400, detail="Provide ref_product_id or set lat/lon on the Chandrayaan-2 scene to search LRO-NAC.")
            live = query_lroc_nac_live(
                min_lat=ch2_row["min_lat"] if ch2_row["min_lat"] is not None else ch2_row["center_lat"] - 0.3,
                max_lat=ch2_row["max_lat"] if ch2_row["max_lat"] is not None else ch2_row["center_lat"] + 0.3,
                min_lon=ch2_row["min_lon"] if ch2_row["min_lon"] is not None else ch2_row["center_lon"] - 0.3,
                max_lon=ch2_row["max_lon"] if ch2_row["max_lon"] is not None else ch2_row["center_lon"] + 0.3,
                limit=5,
            )
            if not live["products"]:
                raise HTTPException(status_code=404, detail="No live LRO-NAC frames returned by NASA PDS ODE for this footprint.")
            ref_product_id = live["products"][0]["id"]

        with get_conn() as conn:
            lroc_row = conn.execute("SELECT * FROM lroc_products WHERE id = ?", (ref_product_id,)).fetchone()
        if not lroc_row:
            raise HTTPException(status_code=404, detail="Selected LRO-NAC product not found in local cache.")
        ref_preview = download_lroc_preview(ref_product_id, target_lat=ch2_row["center_lat"])
        if not ref_preview:
            raise HTTPException(status_code=502, detail=f"Could not download browse image for LRO-NAC {lroc_row['pds_id']}. Try another frame or upload a reference image.")
        ref_label = f"LRO NAC · {lroc_row['pds_id']}"
        ref_gsd_m = lroc_row["resolution_m"]

    elif req.ref_type == "kaguya_tc":
        if not ref_product_id:
            if ch2_row["center_lat"] is None or ch2_row["center_lon"] is None:
                raise HTTPException(status_code=400, detail="Provide ref_product_id or set lat/lon to search Kaguya TC.")
            klive = query_kaguya_tc_live(
                min_lat=max(-90.0, ch2_row["center_lat"] - 0.75),
                max_lat=min(90.0, ch2_row["center_lat"] + 0.75),
                min_lon=max(-180.0, ch2_row["center_lon"] - 0.75),
                max_lon=min(180.0, ch2_row["center_lon"] + 0.75),
                limit=5,
            )
            if not klive["products"]:
                raise HTTPException(status_code=404, detail="No live Kaguya TC frames returned by USGS STAC for this footprint.")
            ref_product_id = klive["products"][0]["id"]
        with get_conn() as conn:
            krow = conn.execute("SELECT * FROM kaguya_products WHERE id = ?", (ref_product_id,)).fetchone()
        if not krow:
            raise HTTPException(status_code=404, detail="Selected Kaguya TC product not found in local cache.")
        ref_preview = download_kaguya_preview(ref_product_id)
        if not ref_preview:
            raise HTTPException(status_code=502, detail=f"Could not download thumbnail for Kaguya {krow['stac_id']}.")
        ref_label = f"Kaguya TC · {krow['stac_id']}"
        ref_gsd_m = krow["resolution_m"]

    elif req.ref_type == "ch2_cross":
        if not ref_product_id:
            raise HTTPException(status_code=400, detail="ref_product_id required for Chandrayaan-2 cross-sensor matching.")
        with get_conn() as conn:
            ref_row = conn.execute("SELECT * FROM ch2_products WHERE id = ?", (ref_product_id,)).fetchone()
        if not ref_row or not ref_row["preview_path"]:
            raise HTTPException(status_code=404, detail="Reference Chandrayaan-2 product not found.")
        ref_preview = Path(ref_row["preview_path"])
        ref_label = f"{ref_row['instrument']} · {ref_row['product_id']}"
        ref_gsd_m = ref_row["gsd_m"]

    elif req.ref_type == "wms_context":
        lat = ch2_row["center_lat"]
        lon = ch2_row["center_lon"]
        if lat is None or lon is None:
            raise HTTPException(status_code=400, detail="Center latitude/longitude required to fetch USGS WMS context tile.")
        span = 0.25 if ch2_row["instrument"] == "OHRC" else 0.5
        ref_preview = fetch_usgs_wms_tile(float(lat), float(lon), half_span_deg=span)
        if not ref_preview:
            raise HTTPException(status_code=502, detail="Could not fetch USGS Lunar WMS context tile.")
        ref_label = f"USGS WMS · LROC WAC Context ({lat:.3f}, {lon:.3f})"
        ref_gsd_m = 100.0
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported ref_type: {req.ref_type}")

    group_id = hashlib.sha1(f"{req.ch2_product_id}:{ref_product_id}:{utc_now_iso()}".encode()).hexdigest()[:14]
    site_name = req.site_name or f"{ch2_row['instrument']} · {ch2_row['product_id']}"
    ch2_prev_url = _preview_url_for_path(src_preview)
    ref_prev_url = _preview_url_for_path(ref_preview)

    runs_out: list[dict[str, Any]] = []
    for algo in req.algorithms:
        run_id = hashlib.sha1(f"{group_id}:{algo}:{utc_now_iso()}".encode()).hexdigest()[:16]
        reg_out = REGISTERED_DIR / f"reg_{run_id}.png"
        res = run_match(
            src_path=src_preview,
            ref_path=ref_preview,
            algorithm=algo,
            use_clahe=req.use_clahe,
            ref_gsd_m=ref_gsd_m,
            max_side=req.max_side,
            registered_out_path=reg_out,
        )
        reg_url = _preview_url_for_path(Path(res.registered_path)) if res.registered_path else None
        adaptive_pred = (
            predict_match_reliability(
                res.matches, res.algorithm, res.is_deep_learning, ch2_row["gsd_m"], ref_gsd_m, req.use_clahe
            )
            if res.status == "completed"
            else None
        )
        adaptive_score = adaptive_pred["adaptive_score"] if adaptive_pred else None
        created_at = utc_now_iso()
        with get_conn() as conn:
            conn.execute(
                """
                INSERT INTO match_runs (
                    id, group_id, site_name, ch2_product_id, ref_type, ref_product_id, ref_label,
                    lat, lon, h3_res6, algorithm, model_label, is_deep_learning, preprocessing, status,
                    raw_matches, inlier_matches, inlier_ratio, uniform_matches,
                    rmse_px, rmse_before_refine_px, rmse_m, coverage_score,
                    confidence, adaptive_score, runtime_ms, h3_query_ms, ch2_gsd_m, ref_gsd_m,
                    src_width, src_height, ref_width, ref_height,
                    ch2_preview_url, ref_preview_url, registered_preview_url,
                    matches_json, homography_json, notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id, group_id, site_name, req.ch2_product_id, req.ref_type, ref_product_id, ref_label,
                    ch2_row["center_lat"], ch2_row["center_lon"], h3_cells["h3_res6"],
                    res.algorithm, res.model_label, 1 if res.is_deep_learning else 0, res.preprocessing, res.status,
                    res.raw_matches, res.inlier_matches, res.inlier_ratio, res.uniform_matches,
                    res.rmse_px, res.rmse_before_refine_px, res.rmse_m, res.coverage_score,
                    res.confidence, adaptive_score, res.runtime_ms, h3_query_ms, ch2_row["gsd_m"], ref_gsd_m,
                    res.src_width, res.src_height, res.ref_width, res.ref_height,
                    ch2_prev_url, ref_prev_url, reg_url,
                    json.dumps(res.matches), json.dumps(res.homography) if res.homography else None,
                    res.notes, created_at,
                ),
            )
        sync_postgis_geom("match_runs", run_id, ch2_row["center_lat"], ch2_row["center_lon"])
        if res.status == "completed" and res.matches:
            log_training_samples_from_run(
                run_id, res.matches, res.algorithm, res.is_deep_learning, ch2_row["gsd_m"], ref_gsd_m, req.use_clahe
            )

        runs_out.append({
            "id": run_id,
            "group_id": group_id,
            "site_name": site_name,
            "ch2_product_id": req.ch2_product_id,
            "ref_type": req.ref_type,
            "ref_product_id": ref_product_id,
            "ref_label": ref_label,
            "lat": ch2_row["center_lat"],
            "lon": ch2_row["center_lon"],
            "h3_res6": h3_cells["h3_res6"],
            "h3_query_ms": h3_query_ms,
            "adaptive_score": adaptive_score,
            "user_verdict": None,
            "ch2_gsd_m": ch2_row["gsd_m"],
            "ref_gsd_m": ref_gsd_m,
            "ch2_preview_url": ch2_prev_url,
            "ref_preview_url": ref_prev_url,
            "registered_preview_url": reg_url,
            "created_at": created_at,
            **res.to_dict(),
        })

    best = max(runs_out, key=lambda r: (r["status"] == "completed", r["confidence"], r["inlier_matches"])) if runs_out else None
    return {"group_id": group_id, "site_name": site_name, "best_run_id": best["id"] if best else None, "runs": runs_out}


@app.post("/api/match/upload-pair")
async def match_uploaded_pair(
    ch2_file: UploadFile = File(...),
    ref_file: UploadFile = File(...),
    instrument: str = Form(default="OHRC"),
    ref_name: str = Form(default="LRO-NAC reference upload"),
    algorithms: str = Form(default="superpoint_lightglue,loftr,sift_magsac,akaze_magsac"),
    use_clahe: bool = Form(default=True),
    latitude: str = Form(default=""),
    longitude: str = Form(default=""),
    ref_gsd_m: str = Form(default="0.85"),
) -> dict[str, Any]:
    """Direct real matching on an uploaded Chandrayaan-2 image + uploaded LRO-NAC/ref image."""
    ensure_dirs()
    lat_val = float(latitude) if latitude.strip() else None
    lon_val = float(longitude) if longitude.strip() else None
    gsd_ref = float(ref_gsd_m) if ref_gsd_m.strip() else 0.85

    ts = utc_now_iso().replace(":", "-")
    ch2_path = UPLOADS_DIR / f"{ts}_ch2_{_safe_filename(ch2_file.filename or 'ch2.png')}"
    ref_path = UPLOADS_DIR / f"{ts}_ref_{_safe_filename(ref_file.filename or 'ref.png')}"
    with ch2_path.open("wb") as f:
        shutil.copyfileobj(ch2_file.file, f)
    with ref_path.open("wb") as f:
        shutil.copyfileobj(ref_file.file, f)

    ch2_rec = _ingest_ch2_bundle(
        data_path=ch2_path,
        instrument_override=instrument,
        source_type="image_upload",
        center_lat_override=lat_val,
        center_lon_override=lon_val,
    )
    ref_id = hashlib.sha1(f"ref:{ref_path.name}:{ref_path.stat().st_size}".encode()).hexdigest()[:16]
    ref_prev = PREVIEWS_DIR / f"ref_{ref_id}.png"
    generate_preview_png(ref_path, ref_prev)

    algo_list = [a.strip() for a in algorithms.split(",") if a.strip()]
    group_id = hashlib.sha1(f"pair:{ch2_rec['id']}:{ref_id}:{ts}".encode()).hexdigest()[:14]
    src_prev = Path(ch2_rec["preview_path"])
    runs_out: list[dict[str, Any]] = []
    h3_cells = compute_h3_cells(lat_val, lon_val)
    for algo in algo_list:
        run_id = hashlib.sha1(f"{group_id}:{algo}:{utc_now_iso()}".encode()).hexdigest()[:16]
        reg_out = REGISTERED_DIR / f"reg_{run_id}.png"
        res = run_match(src_prev, ref_prev, algorithm=algo, use_clahe=use_clahe, ref_gsd_m=gsd_ref, registered_out_path=reg_out)
        reg_url = _preview_url_for_path(Path(res.registered_path)) if res.registered_path else None
        adaptive_pred = (
            predict_match_reliability(
                res.matches, res.algorithm, res.is_deep_learning, ch2_rec["gsd_m"], gsd_ref, use_clahe
            )
            if res.status == "completed"
            else None
        )
        adaptive_score = adaptive_pred["adaptive_score"] if adaptive_pred else None
        created_at = utc_now_iso()
        with get_conn() as conn:
            conn.execute(
                """
                INSERT INTO match_runs (
                    id, group_id, site_name, ch2_product_id, ref_type, ref_product_id, ref_label,
                    lat, lon, h3_res6, algorithm, model_label, is_deep_learning, preprocessing, status,
                    raw_matches, inlier_matches, inlier_ratio, uniform_matches,
                    rmse_px, rmse_before_refine_px, rmse_m, coverage_score,
                    confidence, adaptive_score, runtime_ms, h3_query_ms, ch2_gsd_m, ref_gsd_m,
                    src_width, src_height, ref_width, ref_height,
                    ch2_preview_url, ref_preview_url, registered_preview_url,
                    matches_json, homography_json, notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id, group_id, f"{ch2_rec['instrument']} vs {ref_name}", ch2_rec["id"], "upload_ref", ref_id, ref_name,
                    lat_val, lon_val, h3_cells["h3_res6"], res.algorithm, res.model_label,
                    1 if res.is_deep_learning else 0, res.preprocessing, res.status,
                    res.raw_matches, res.inlier_matches, res.inlier_ratio, res.uniform_matches,
                    res.rmse_px, res.rmse_before_refine_px, res.rmse_m, res.coverage_score,
                    res.confidence, adaptive_score, res.runtime_ms, 0.0,
                    ch2_rec["gsd_m"], gsd_ref, res.src_width, res.src_height, res.ref_width, res.ref_height,
                    _preview_url_for_path(src_prev), _preview_url_for_path(ref_prev), reg_url,
                    json.dumps(res.matches), json.dumps(res.homography) if res.homography else None,
                    res.notes, created_at,
                ),
            )
        sync_postgis_geom("match_runs", run_id, lat_val, lon_val)
        if res.status == "completed" and res.matches:
            log_training_samples_from_run(
                run_id, res.matches, res.algorithm, res.is_deep_learning, ch2_rec["gsd_m"], gsd_ref, use_clahe
            )
        runs_out.append({
            "id": run_id,
            "group_id": group_id,
            "site_name": f"{ch2_rec['instrument']} vs {ref_name}",
            "ch2_product_id": ch2_rec["id"],
            "ref_type": "upload_ref",
            "ref_product_id": ref_id,
            "ref_label": ref_name,
            "lat": lat_val,
            "lon": lon_val,
            "h3_res6": h3_cells["h3_res6"],
            "adaptive_score": adaptive_score,
            "user_verdict": None,
            "ch2_gsd_m": ch2_rec["gsd_m"],
            "ref_gsd_m": gsd_ref,
            "ch2_preview_url": _preview_url_for_path(src_prev),
            "ref_preview_url": _preview_url_for_path(ref_prev),
            "registered_preview_url": reg_url,
            "created_at": created_at,
            **res.to_dict(),
        })
    return {"group_id": group_id, "ch2_product": ch2_rec, "runs": runs_out}


# ─────────────────────────── Feedback & Self-Improving Model ───────────────────────────


class FeedbackRequest(BaseModel):
    verdict: str = Field(..., description="confirmed | rejected")


@app.post("/api/match/runs/{run_id}/feedback")
def submit_match_feedback(run_id: str, req: FeedbackRequest) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM match_runs WHERE id = ?", (run_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Match run not found")
        verdict = req.verdict.lower().strip()
        if verdict not in {"confirmed", "rejected"}:
            raise HTTPException(status_code=400, detail="verdict must be 'confirmed' or 'rejected'")
        conn.execute("UPDATE match_runs SET user_verdict = ? WHERE id = ?", (verdict, run_id))
    updated = apply_user_feedback_to_samples(run_id, verdict)
    return {"run_id": run_id, "verdict": verdict, "updated_samples": updated}


@app.get("/api/model/status")
def adaptive_model_status_endpoint() -> dict[str, Any]:
    return get_adaptive_model_status()


class TrainRequest(BaseModel):
    epochs: int = Field(default=35, ge=5, le=200)
    lr: float = Field(default=0.01, gt=1e-5, le=0.2)


@app.post("/api/model/train")
def train_adaptive_model_endpoint(req: TrainRequest = TrainRequest()) -> dict[str, Any]:
    return train_adaptive_model(epochs=req.epochs, lr=req.lr)


@app.get("/api/match/runs")
def list_match_runs(limit: int = Query(default=40, ge=1, le=200)) -> dict[str, Any]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM match_runs ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
    items = [row_to_dict(r, ("matches_json", "homography_json")) for r in rows]
    return {"count": len(items), "runs": items}


@app.get("/api/match/runs/{run_id}")
def get_match_run(run_id: str) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM match_runs WHERE id = ?", (run_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Match run not found")
    return row_to_dict(row, ("matches_json", "homography_json")) or {}


# ─────────────────────────── Real Analytics & Dossiers ───────────────────────────


@app.get("/api/analytics")
def get_analytics() -> dict[str, Any]:
    """Compute 100% live analytics directly from PostgreSQL/PostGIS or SQLite records."""
    with get_conn() as conn:
        ch2_by_inst = {
            r["instrument"]: r["cnt"]
            for r in conn.execute("SELECT instrument, COUNT(*) AS cnt FROM ch2_products GROUP BY instrument").fetchall()
        }
        lroc_row = conn.execute("SELECT COUNT(*) AS cnt FROM lroc_products").fetchone()
        kag_row = conn.execute("SELECT COUNT(*) AS cnt FROM kaguya_products").fetchone()
        lroc_count = int(lroc_row["cnt"]) if lroc_row else 0
        kaguya_count = int(kag_row["cnt"]) if kag_row else 0
        runs = conn.execute("SELECT * FROM match_runs WHERE status = 'completed' ORDER BY created_at DESC").fetchall()

    total_runs = len(runs)
    avg_conf = round(sum(r["confidence"] for r in runs) / total_runs, 2) if total_runs else 0.0
    total_inliers = sum(r["inlier_matches"] for r in runs)
    rmse_vals = [r["rmse_px"] for r in runs if r["rmse_px"] is not None]
    median_rmse_px = None
    if rmse_vals:
        s = sorted(rmse_vals)
        mid = len(s) // 2
        median_rmse_px = round(s[mid] if len(s) % 2 else (s[mid - 1] + s[mid]) / 2.0, 3)

    # Confidence histogram across 10 buckets (0-10 .. 90-100)
    buckets = [0] * 10
    for r in runs:
        idx = min(9, max(0, int(r["confidence"] // 10)))
        buckets[idx] += 1
    histogram = [{"range": f"{i*10}–{i*10+10}%", "count": buckets[i]} for i in range(10)]

    # Per-algorithm real benchmark summary
    algo_stats: dict[str, dict[str, Any]] = {}
    for r in runs:
        a = r["algorithm"]
        slot = algo_stats.setdefault(a, {
            "algorithm": a,
            "model_label": r["model_label"],
            "is_deep_learning": bool(r["is_deep_learning"]),
            "runs": 0,
            "inliers": [],
            "ratios": [],
            "rmses": [],
            "confs": [],
            "runtimes": [],
        })
        slot["runs"] += 1
        slot["inliers"].append(r["inlier_matches"])
        slot["ratios"].append(r["inlier_ratio"])
        if r["rmse_px"] is not None:
            slot["rmses"].append(r["rmse_px"])
        slot["confs"].append(r["confidence"])
        slot["runtimes"].append(r["runtime_ms"])

    benchmarks = []
    for slot in algo_stats.values():
        benchmarks.append({
            "algorithm": slot["algorithm"],
            "model_label": slot["model_label"],
            "is_deep_learning": slot["is_deep_learning"],
            "runs": slot["runs"],
            "avg_inliers": round(sum(slot["inliers"]) / slot["runs"], 1),
            "avg_inlier_ratio": round(sum(slot["ratios"]) / slot["runs"], 1),
            "avg_rmse_px": round(sum(slot["rmses"]) / len(slot["rmses"]), 3) if slot["rmses"] else None,
            "avg_confidence": round(sum(slot["confs"]) / slot["runs"], 1),
            "avg_runtime_ms": round(sum(slot["runtimes"]) / slot["runs"], 1),
        })
    benchmarks.sort(key=lambda b: b["avg_confidence"], reverse=True)

    # Compute real classical-vs-deep error reduction if both exist
    classical_rmses = [r["rmse_px"] for r in runs if not r["is_deep_learning"] and r["rmse_px"] is not None]
    dl_rmses = [r["rmse_px"] for r in runs if r["is_deep_learning"] and r["rmse_px"] is not None]
    refinement = None
    if classical_rmses and dl_rmses:
        c_med = float(sorted(classical_rmses)[len(classical_rmses) // 2])
        d_med = float(sorted(dl_rmses)[len(dl_rmses) // 2])
        pct = round(((c_med - d_med) / c_med) * 100.0, 1) if c_med > 0 else 0.0
        refinement = {
            "classical_median_rmse_px": round(c_med, 3),
            "deep_median_rmse_px": round(d_med, 3),
            "reduction_pct": pct,
        }

    return {
        "db": active_db_info(),
        "ch2_total": sum(ch2_by_inst.values()),
        "ch2_by_instrument": ch2_by_inst,
        "lroc_cached": lroc_count,
        "kaguya_cached": kaguya_count,
        "completed_runs": total_runs,
        "total_inliers": total_inliers,
        "avg_confidence": avg_conf,
        "median_rmse_px": median_rmse_px,
        "confidence_histogram": histogram,
        "algorithm_benchmarks": benchmarks,
        "refinement": refinement,
        "adaptive_model": get_adaptive_model_status(),
    }


class DossierRequest(BaseModel):
    title: str
    site_name: str
    lat: float | None = None
    lon: float | None = None
    match_run_ids: list[str]


@app.post("/api/dossiers")
def create_dossier(req: DossierRequest) -> dict[str, Any]:
    with get_conn() as conn:
        placeholders = ",".join("?" for _ in req.match_run_ids) or "''"
        rows = conn.execute(
            f"SELECT * FROM match_runs WHERE id IN ({placeholders})",
            tuple(req.match_run_ids),
        ).fetchall() if req.match_run_ids else []
    runs = [row_to_dict(r, ("homography_json",)) for r in rows]
    summary = {
        "run_count": len(runs),
        "best_confidence": max((r["confidence"] for r in runs), default=0.0),
        "best_inliers": max((r["inlier_matches"] for r in runs), default=0),
        "runs": runs,
    }
    dossier_id = f"CL-{utc_now_iso()[:10].replace('-', '')}-{hashlib.sha1(utc_now_iso().encode()).hexdigest()[:6].upper()}"
    created_at = utc_now_iso()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO dossiers (id, title, site_name, lat, lon, match_run_ids_json, summary_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (dossier_id, req.title, req.site_name, req.lat, req.lon, json.dumps(req.match_run_ids), json.dumps(summary), created_at),
        )
    return {
        "id": dossier_id,
        "title": req.title,
        "site_name": req.site_name,
        "lat": req.lat,
        "lon": req.lon,
        "summary": summary,
        "created_at": created_at,
    }


@app.get("/api/dossiers")
def list_dossiers() -> dict[str, Any]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM dossiers ORDER BY created_at DESC LIMIT 50").fetchall()
    return {"dossiers": [row_to_dict(r, ("match_run_ids_json", "summary_json")) for r in rows]}
