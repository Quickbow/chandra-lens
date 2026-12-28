"""Live NASA PDS ODE REST API client for LRO-NAC + USGS Lunar WMS context client.

Queries real, publicly accessible planetary science archives with zero hardcoded
mock products:
  - NASA PDS Geosciences Node Orbital Data Explorer (ODE) REST API v2:
    https://oderest.rsl.wustl.edu/live2/
  - USGS Astrogeology Planetary Maps WMS (LRO WAC global mosaic reference):
    https://planetarymaps.usgs.gov/cgi-bin/mapserv?map=/maps/earth/moon_simp_cyl.map
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import numpy as np
import requests
from PIL import Image

Image.MAX_IMAGE_PIXELS = None  # LRO-NAC strips legitimately exceed PIL's default limit

from .database import LROC_DIR, ensure_dirs, get_conn, init_db, sync_postgis_geom, utc_now_iso
from .h3_index import compute_h3_cells

ODE_REST_URL = "https://oderest.rsl.wustl.edu/live2/"
USGS_WMS_URL = "https://planetarymaps.usgs.gov/cgi-bin/mapserv"
USGS_MOON_MAP = "/maps/earth/moon_simp_cyl.map"

USER_AGENT = "ChandraLens-Research/1.0 (Cross-mission lunar correspondence)"


def _to_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        m = re.search(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", str(val))
        return float(m.group(0)) if m else None


def _norm_lon_180(lon: float | None) -> float | None:
    if lon is None:
        return None
    while lon > 180.0:
        lon -= 360.0
    while lon < -180.0:
        lon += 360.0
    return round(lon, 6)


def _lon_to_360(lon: float) -> float:
    return lon % 360.0


def fetch_lroc_iipt_codes(timeout: int = 20) -> list[dict[str, str]]:
    """Ask NASA PDS ODE live for valid LRO/LROC product type codes."""
    try:
        resp = requests.get(
            ODE_REST_URL,
            params={"query": "iipt", "output": "JSON"},
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        raw = data.get("ODEResults", {}).get("IIPTSets", {}).get("IIPTSet", [])
        if isinstance(raw, dict):
            raw = [raw]
        out = []
        for item in raw:
            if str(item.get("ODEMetaDB", "")).lower() != "moon":
                continue
            ih = str(item.get("IHID", ""))
            ii = str(item.get("IID", ""))
            pt = str(item.get("PT", ""))
            if ih.upper() == "LRO" and "LROC" in ii.upper():
                out.append({"ihid": ih, "iid": ii, "pt": pt, "name": str(item.get("PTName", ""))})
        return out
    except Exception:
        return []


def _extract_product_urls(prod: dict[str, Any]) -> tuple[str | None, str | None, str | None]:
    """Extract data URL, label URL, and browse/thumbnail URL from an ODE product record."""
    data_url = prod.get("Product_url") or prod.get("FileURL") or None
    label_url = prod.get("Label_url") or prod.get("LabelURL") or None
    browse_url = None
    pfiles = prod.get("Product_files", {})
    if isinstance(pfiles, dict):
        pfiles = pfiles.get("Product_file", [])
    if isinstance(pfiles, dict):
        pfiles = [pfiles]
    for pf in pfiles:
        if not isinstance(pf, dict):
            continue
        url = pf.get("URL") or ""
        ftype = str(pf.get("Type") or "").lower()
        desc = str(pf.get("Description") or "").lower()
        fname = str(pf.get("FileName") or "").lower()
        if not browse_url and (
            "browse" in ftype
            or "browse" in desc
            or "browse" in fname
            or "thumb" in desc
            or url.lower().endswith((".png", ".jpg", ".jpeg"))
        ):
            browse_url = url
        if not data_url and url.lower().endswith((".img", ".tif", ".tiff", ".jp2")):
            data_url = url
        if not label_url and url.lower().endswith((".lbl", ".xml")):
            label_url = url

    # Fall back to the official LROC browse/EXTRAS image URL derived from LabelURL
    if not browse_url and label_url and "pds.lroc.im-ldi.com/data/" in label_url:
        browse_url = label_url.replace("/DATA/", "/EXTRAS/BROWSE/").replace(".xml", ".png").replace(".LBL", ".png")
    if not browse_url:
        pds_id = str(prod.get("pdsid") or prod.get("Product_id") or prod.get("PID") or "").strip()
        if pds_id and pds_id.upper().startswith("M"):
            browse_url = prod.get("External_url") or None
    return data_url, label_url, browse_url


def query_lroc_nac_live(
    min_lat: float,
    max_lat: float,
    min_lon: float,
    max_lon: float,
    limit: int = 8,
    timeout: int = 25,
) -> dict[str, Any]:
    """Query NASA PDS ODE live for real LRO-NAC products covering a lunar footprint."""
    ensure_dirs()
    # ODE expects 0..360 eastern longitude
    w_lon = _lon_to_360(min_lon)
    e_lon = _lon_to_360(max_lon)
    if abs(e_lon - w_lon) < 0.05:
        w_lon = (w_lon - 0.15) % 360.0
        e_lon = (e_lon + 0.15) % 360.0
    if max_lat - min_lat < 0.05:
        min_lat = max(-90.0, min_lat - 0.15)
        max_lat = min(90.0, max_lat + 0.15)

    # Verified live NASA PDS4 LRO/LROC NAC product types (from ODE IIPTSet)
    candidate_pts = ["CDRNAC4", "EDRNAC4", "SDPPHO", "SDNDTM"]

    errors: list[str] = []
    products_out: list[dict[str, Any]] = []
    used_pt: str | None = None

    for pt in candidate_pts:
        params = {
            "query": "product",
            "results": "cmfp",
            "output": "JSON",
            "limit": str(max(1, min(limit, 25))),
            "target": "moon",
            "ihid": "LRO",
            "iid": "LROC",
            "pt": pt,
            "minlat": f"{min_lat:.4f}",
            "maxlat": f"{max_lat:.4f}",
            "westernlon": f"{w_lon:.4f}",
            "easternlon": f"{e_lon:.4f}",
        }
        try:
            resp = requests.get(
                ODE_REST_URL,
                params=params,
                headers={"User-Agent": USER_AGENT},
                timeout=timeout,
            )
            resp.raise_for_status()
            payload = resp.json()
        except Exception as exc:
            errors.append(f"pt={pt}: {exc}")
            continue

        ode = payload.get("ODEResults", {})
        if ode.get("Error"):
            errors.append(f"pt={pt}: {ode['Error']}")
            continue

        raw_products = ode.get("Products", {})
        if isinstance(raw_products, dict):
            plist = raw_products.get("Product", [])
        else:
            plist = []
        if isinstance(plist, dict):
            plist = [plist]
        if not plist:
            continue

        used_pt = pt
        # Prefer NAC frames (M*), well-lit sun elevation (15°–65°) so craters are crisp, then best resolution
        def _nac_rank(p: dict[str, Any]) -> tuple[int, float, float]:
            is_nac = 0 if str(p.get("pdsid") or p.get("Product_id") or "").upper().startswith(("M", "NAC.M")) else 1
            inc = _to_float(p.get("Incidence_angle") or p.get("Solar_incidence"))
            sun_el = max(0.0, 90.0 - inc) if inc is not None else -1.0
            # Penalty = 0 inside 18°–65°, grows steeply for dark terminator (<10°) or flat noon (>80°)
            if sun_el < 0:
                illum_pen = 35.0
            elif 18.0 <= sun_el <= 65.0:
                illum_pen = 0.0
            elif sun_el < 18.0:
                illum_pen = (18.0 - sun_el) * 3.0
            else:
                illum_pen = (sun_el - 65.0) * 1.5
            res = _to_float(p.get("Map_resolution") or p.get("Map_scale") or p.get("Resolution")) or 999.0
            return (is_nac, illum_pen, res)

        plist_sorted = sorted(plist, key=_nac_rank)
        for p in plist_sorted[:limit]:
            pds_id = str(p.get("pdsid") or p.get("Product_id") or p.get("LabelFileName") or p.get("ode_id") or "").strip()
            if pds_id.lower().endswith(".xml"):
                pds_id = pds_id[:-4]
            if not pds_id:
                continue
            data_url, label_url, browse_url = _extract_product_urls(p)
            c_lat = _to_float(p.get("Center_latitude"))
            c_lon = _norm_lon_180(_to_float(p.get("Center_longitude")))
            p_min_lat = _to_float(p.get("Minimum_latitude"))
            p_max_lat = _to_float(p.get("Maximum_latitude"))
            p_min_lon = _norm_lon_180(_to_float(p.get("Westernmost_longitude")))
            p_max_lon = _norm_lon_180(_to_float(p.get("Easternmost_longitude")))
            inc = _to_float(p.get("Incidence_angle") or p.get("Solar_incidence"))
            sun_el = round(max(0.0, 90.0 - inc), 3) if inc is not None else None
            res_m = _to_float(p.get("Map_resolution") or p.get("Map_scale") or p.get("Resolution") or p.get("Footprint_resolution"))
            if res_m is None and pds_id.upper().startswith("M"):
                res_m = 0.85  # nominal LRO NAC mean GSD when omitted by ODE summary

            cells = compute_h3_cells(c_lat, c_lon)
            rec = {
                "id": hashlib.sha1(f"lroc:{pds_id}".encode()).hexdigest()[:16],
                "pds_id": pds_id,
                "instrument": "LROC NAC" if pds_id.upper().startswith("M") else "LROC",
                "product_type": pt,
                "center_lat": c_lat,
                "center_lon": c_lon,
                "min_lat": p_min_lat,
                "max_lat": p_max_lat,
                "min_lon": p_min_lon,
                "max_lon": p_max_lon,
                **cells,
                "resolution_m": res_m,
                "sun_elevation": sun_el,
                "sun_azimuth": _to_float(p.get("Sub_solar_azimuth") or p.get("Solar_azimuth")),
                "incidence_angle": inc,
                "emission_angle": _to_float(p.get("Emission_angle")),
                "phase_angle": _to_float(p.get("Phase_angle")),
                "start_time": p.get("UTC_start_time") or p.get("Start_time"),
                "data_url": data_url,
                "label_url": label_url,
                "browse_url": browse_url,
                "metadata_json": json.dumps(p),
                "fetched_at": utc_now_iso(),
            }
            products_out.append(rec)

        if products_out:
            break

    # Persist real fetched LRO-NAC metadata + H3 cells into PostgreSQL/PostGIS or SQLite
    if products_out:
        init_db()
        with get_conn() as conn:
            for rec in products_out:
                conn.execute(
                    """
                    INSERT INTO lroc_products (
                        id, pds_id, instrument, product_type,
                        center_lat, center_lon, min_lat, max_lat, min_lon, max_lon,
                        h3_res4, h3_res6, h3_res8,
                        resolution_m, sun_elevation, sun_azimuth, incidence_angle,
                        emission_angle, phase_angle, start_time,
                        data_url, label_url, browse_url, local_preview_path, metadata_json, fetched_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        h3_res4=excluded.h3_res4,
                        h3_res6=excluded.h3_res6,
                        h3_res8=excluded.h3_res8,
                        data_url=excluded.data_url,
                        label_url=excluded.label_url,
                        browse_url=excluded.browse_url,
                        fetched_at=excluded.fetched_at
                    """,
                    (
                        rec["id"], rec["pds_id"], rec["instrument"], rec["product_type"],
                        rec["center_lat"], rec["center_lon"], rec["min_lat"], rec["max_lat"],
                        rec["min_lon"], rec["max_lon"], rec["h3_res4"], rec["h3_res6"], rec["h3_res8"],
                        rec["resolution_m"], rec["sun_elevation"],
                        rec["sun_azimuth"], rec["incidence_angle"], rec["emission_angle"],
                        rec["phase_angle"], rec["start_time"], rec["data_url"], rec["label_url"],
                        rec["browse_url"], rec["metadata_json"], rec["fetched_at"],
                    ),
                )
        for rec in products_out:
            sync_postgis_geom("lroc_products", rec["id"], rec["center_lat"], rec["center_lon"])

    return {
        "source": "nasa_pds_ode_live",
        "product_type": used_pt,
        "count": len(products_out),
        "products": [
            {k: v for k, v in r.items() if k != "metadata_json"} for r in products_out
        ],
        "errors": errors,
    }


def _save_cropped_lroc_tile(
    raw_bytes: bytes,
    out_path: Path,
    target_lat: float | None = None,
    min_lat: float | None = None,
    max_lat: float | None = None,
    tile_size: int = 1024,
) -> bool:
    """Turn a huge LRO-NAC strip (e.g. 2532×52224) into a crisp contrast-stretched 1:1 PNG tile."""
    import io
    try:
        with Image.open(io.BytesIO(raw_bytes)) as im:
            gray = im.convert("L")
            w, h = gray.size
            # If the image is a tall pushbroom strip (aspect > 1.8), crop a square window around target_lat
            if h > w * 1.8:
                frac = 0.5
                if target_lat is not None and min_lat is not None and max_lat is not None and max_lat > min_lat:
                    # North-up convention: top = max_lat, bottom = min_lat
                    frac = float(np.clip((max_lat - target_lat) / (max_lat - min_lat), 0.12, 0.88))
                cy = int(h * frac)
                half = w // 2
                top = max(0, min(h - w, cy - half))
                gray = gray.crop((0, top, w, min(h, top + w)))
            elif w > h * 1.8:
                cx = w // 2
                half = h // 2
                left = max(0, min(w - h, cx - half))
                gray = gray.crop((left, 0, min(w, left + h), h))

            gray = gray.resize((tile_size, tile_size), Image.Resampling.LANCZOS)
            arr = np.asarray(gray, dtype=np.float32)
            valid = arr[arr > 2]
            if valid.size > 100:
                lo, hi = np.percentile(valid, [2.0, 98.0])
                if hi > lo:
                    arr = np.clip((arr - lo) / (hi - lo), 0.0, 1.0) * 255.0
            Image.fromarray(arr.astype(np.uint8), mode="L").save(str(out_path))
            return True
    except Exception:
        return False


def download_lroc_preview(lroc_id: str, timeout: int = 25, target_lat: float | None = None) -> Path | None:
    """Download, smart-crop, and contrast-stretch a real LRO-NAC browse strip into a 1:1 PNG tile."""
    ensure_dirs()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM lroc_products WHERE id = ?", (lroc_id,)).fetchone()
    if not row:
        return None
    tile_path = LROC_DIR / f"{lroc_id}_tile.png"
    if tile_path.exists() and tile_path.stat().st_size > 2048:
        return tile_path

    # If a raw downloaded strip already exists locally, convert it instead of re-downloading
    existing = row["local_preview_path"]
    if existing and Path(existing).exists():
        if _save_cropped_lroc_tile(
            Path(existing).read_bytes(),
            tile_path,
            target_lat=target_lat if target_lat is not None else row["center_lat"],
            min_lat=row["min_lat"],
            max_lat=row["max_lat"],
        ):
            with get_conn() as conn:
                conn.execute("UPDATE lroc_products SET local_preview_path = ? WHERE id = ?", (str(tile_path), lroc_id))
            return tile_path
        return Path(existing)

    urls_to_try: list[str] = []
    if row["browse_url"]:
        urls_to_try.append(row["browse_url"])
    label_url = str(row["label_url"] or "")
    if label_url and "pds.lroc.im-ldi.com/data/" in label_url:
        base_browse = label_url.replace("/DATA/", "/EXTRAS/BROWSE/")
        for ext_swap in (".png", ".jpg", ".PNG", ".JPG"):
            cand = re.sub(r"\.(xml|lbl)$", ext_swap, base_browse, flags=re.IGNORECASE)
            if cand not in urls_to_try:
                urls_to_try.append(cand)
        base_data = label_url.replace("/DATA/", "/EXTRAS/THUMB/")
        for ext_swap in (".png", ".jpg"):
            cand = re.sub(r"\.(xml|lbl)$", ext_swap, base_data, flags=re.IGNORECASE)
            if cand not in urls_to_try:
                urls_to_try.append(cand)
    try:
        meta = json.loads(row["metadata_json"] or "{}")
        pf_wrap = meta.get("Product_files", {})
        pfs = pf_wrap.get("Product_file", []) if isinstance(pf_wrap, dict) else []
        if isinstance(pfs, dict):
            pfs = [pfs]
        for pf in pfs:
            u = str(pf.get("URL") or "")
            if u.lower().endswith((".png", ".jpg", ".jpeg")) and u not in urls_to_try:
                urls_to_try.append(u)
    except Exception:
        pass

    for url in urls_to_try:
        try:
            r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
            ctype = (r.headers.get("content-type") or "").lower()
            head = r.content[:4]
            is_img = (
                "image" in ctype
                or head in (b"\x89PNG", b"\xff\xd8\xff\xe0", b"\xff\xd8\xff\xe1", b"\xff\xd8\xff\xe2", b"II*\x00", b"MM\x00*")
            )
            if r.status_code == 200 and len(r.content) > 2048 and is_img:
                if _save_cropped_lroc_tile(
                    r.content,
                    tile_path,
                    target_lat=target_lat if target_lat is not None else row["center_lat"],
                    min_lat=row["min_lat"],
                    max_lat=row["max_lat"],
                ):
                    with get_conn() as conn:
                        conn.execute(
                            "UPDATE lroc_products SET local_preview_path = ? WHERE id = ?",
                            (str(tile_path), lroc_id),
                        )
                    return tile_path
        except Exception:
            continue
    return None


def compute_aspect_corrected_bbox(lat: float, lon: float, half_span_deg: float = 0.5) -> dict[str, float]:
    """Compute a lunar ground-square BBOX correcting for cos(latitude) in EPSG:4326.

    Prevents craters from stretching horizontally at high latitudes (e.g. 2.84× at -69°).
    """
    lat_c = max(-89.0, min(89.0, float(lat)))
    cos_lat = max(0.15, abs(math.cos(math.radians(lat_c))))
    half_lat = min(float(half_span_deg), 89.5 - abs(lat_c)) if abs(lat_c) > 75.0 else float(half_span_deg)
    half_lat = max(0.08, half_lat)
    half_lon = min(15.0, half_lat / cos_lat)
    return {
        "min_lat": round(max(-89.9, lat_c - half_lat), 5),
        "max_lat": round(min(89.9, lat_c + half_lat), 5),
        "min_lon": round(max(-180.0, float(lon) - half_lon), 5),
        "max_lon": round(min(180.0, float(lon) + half_lon), 5),
    }


def select_dem_layer(lat: float) -> tuple[str, str]:
    """USGS LOLA_Kaguya_Shade only covers ±60°; use global LOLA_bw beyond ±58.5°."""
    if abs(lat) <= 58.5:
        return "LOLA_Kaguya_Shade", "LOLA + Kaguya Merged SLDEM"
    return "LOLA_bw", "LOLA Global Shaded Relief (±90°)"


def build_usgs_wms_url(
    lat: float,
    lon: float,
    half_span_deg: float = 0.5,
    width: int = 640,
    height: int = 640,
    layer: str = "LROC_WAC",
) -> str:
    """Build an aspect-corrected live USGS Astrogeology WMS GetMap URL."""
    bb = compute_aspect_corrected_bbox(lat, lon, half_span_deg=half_span_deg)
    params = {
        "map": USGS_MOON_MAP,
        "SERVICE": "WMS",
        "VERSION": "1.1.1",
        "REQUEST": "GetMap",
        "LAYERS": layer,
        "STYLES": "",
        "SRS": "EPSG:4326",
        "BBOX": f"{bb['min_lon']:.5f},{bb['min_lat']:.5f},{bb['max_lon']:.5f},{bb['max_lat']:.5f}",
        "WIDTH": str(width),
        "HEIGHT": str(height),
        "FORMAT": "image/png",
    }
    return f"{USGS_WMS_URL}?{urlencode(params)}"


def fetch_usgs_wms_tile(
    lat: float,
    lon: float,
    half_span_deg: float = 0.5,
    width: int = 640,
    height: int = 640,
    timeout: int = 20,
) -> Path | None:
    """Download an aspect-corrected real USGS Lunar WMS context tile centered on (lat, lon)."""
    ensure_dirs()
    key = hashlib.sha1(f"wms2:{lat:.4f}:{lon:.4f}:{half_span_deg:.3f}:{width}".encode()).hexdigest()[:16]
    out_path = LROC_DIR / f"usgs_wms2_{key}.png"
    if out_path.exists() and out_path.stat().st_size > 2048:
        return out_path
    dem_layer, _ = select_dem_layer(lat)
    for layer in ("LROC_WAC", "KaguyaTC_Ortho", dem_layer):
        url = build_usgs_wms_url(lat, lon, half_span_deg=half_span_deg, width=width, height=height, layer=layer)
        try:
            r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
            ctype = (r.headers.get("content-type") or "").lower()
            if r.status_code == 200 and "image/png" in ctype and len(r.content) > 2048:
                out_path.write_bytes(r.content)
                return out_path
        except Exception:
            continue
    return None
