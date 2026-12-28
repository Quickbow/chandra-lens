"""Authentic Chandrayaan-2 PDS4 (.xml + .img/.qub/.tif) & image parser.

Supports ISRO/ISSDC Chandrayaan-2 payloads:
  - OHRC  (Orbiter High Resolution Camera, ~0.25–0.32 m/px panchromatic)
  - TMC-2 (Terrain Mapping Camera 2, ~5 m/px stereo pushbroom)
  - IIRS  (Imaging Infrared Spectrometer, ~80 m/px hyperspectral 0.8–5.0 µm)

Also gracefully parses standard GeoTIFFs (via rasterio) and exported PNG/JPG/TIFF
scenes when a detached PDS4 XML label is not yet attached.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

try:
    import rasterio
except ImportError:  # pragma: no cover
    rasterio = None  # type: ignore[assignment]


DEFAULT_GSD_M = {
    "OHRC": 0.28,
    "TMC-2": 5.0,
    "IIRS": 80.0,
}

# Map PDS4 Data_Type strings to NumPy dtypes
PDS4_DTYPES: dict[str, str] = {
    "UnsignedByte": "u1",
    "SignedByte": "i1",
    "UnsignedMSB2": ">u2",
    "UnsignedLSB2": "<u2",
    "SignedMSB2": ">i2",
    "SignedLSB2": "<i2",
    "UnsignedMSB4": ">u4",
    "UnsignedLSB4": "<u4",
    "SignedMSB4": ">i4",
    "SignedLSB4": "<i4",
    "IEEE754MSBSingle": ">f4",
    "IEEE754LSBSingle": "<f4",
    "IEEE754MSBDouble": ">f8",
    "IEEE754LSBDouble": "<f8",
}


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _find_all_text(root: ET.Element, *local_names: str) -> list[str]:
    targets = {n.lower() for n in local_names}
    vals: list[str] = []
    for elem in root.iter():
        if _strip_ns(elem.tag).lower() in targets and elem.text:
            text = elem.text.strip()
            if text:
                vals.append(text)
    return vals


def _find_first_float(root: ET.Element, *local_names: str) -> float | None:
    for raw in _find_all_text(root, *local_names):
        m = re.search(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", raw)
        if m:
            try:
                return float(m.group(0))
            except ValueError:
                continue
    return None


def _find_first_int(root: ET.Element, *local_names: str) -> int | None:
    val = _find_first_float(root, *local_names)
    return int(round(val)) if val is not None else None


def _normalize_lon_180(lon: float | None) -> float | None:
    if lon is None:
        return None
    while lon > 180.0:
        lon -= 360.0
    while lon < -180.0:
        lon += 360.0
    return lon


def infer_instrument(text: str) -> str:
    u = text.upper()
    if "OHRC" in u or "OHT" in u or "HIGH RESOLUTION" in u or "CH2_OHR" in u:
        return "OHRC"
    if "TMC" in u or "CH2_TMC" in u or "TERRAIN MAPPING" in u:
        return "TMC-2"
    if "IIRS" in u or "IIR" in u or "CH2_IIR" in u or "INFRARED SPECTROMETER" in u:
        return "IIRS"
    return "OHRC"


def parse_pds4_xml(xml_path: Path) -> dict[str, Any]:
    """Parse an ISRO Chandrayaan-2 PDS4 XML label into normalized metadata."""
    tree = ET.parse(str(xml_path))
    root = tree.getroot()

    raw_lid = (_find_all_text(root, "logical_identifier") or [xml_path.stem])[0]
    title = (_find_all_text(root, "title") or [""])[0]
    instrument_raw = " ".join(
        _find_all_text(root, "instrument_id", "instrument_name", "name")[:6]
    )
    instrument = infer_instrument(f"{xml_path.name} {raw_lid} {title} {instrument_raw}")

    # Product ID: prefer last segment of logical_identifier or filename stem
    product_id = raw_lid.split(":")[-1].strip() if ":" in raw_lid else xml_path.stem
    if not product_id:
        product_id = xml_path.stem

    # Corners (ISRO Chandrayaan-2 labels use upper_left_latitude / isda:upper_left_latitude, etc.)
    corner_specs = [
        ("upper_left", "upper_left_latitude", "upper_left_longitude"),
        ("upper_right", "upper_right_latitude", "upper_right_longitude"),
        ("lower_right", "lower_right_latitude", "lower_right_longitude"),
        ("lower_left", "lower_left_latitude", "lower_left_longitude"),
    ]
    corners: list[dict[str, float | str]] = []
    lats: list[float] = []
    lons: list[float] = []
    for label, lat_tag, lon_tag in corner_specs:
        lat = _find_first_float(root, lat_tag)
        lon = _normalize_lon_180(_find_first_float(root, lon_tag))
        if lat is not None and lon is not None:
            corners.append({"label": label, "lat": round(lat, 6), "lon": round(lon, 6)})
            lats.append(lat)
            lons.append(lon)

    # Bounding coordinates fallback (standard PDS4 cart / isda)
    min_lat = _find_first_float(root, "south_bounding_coordinate", "minimum_latitude", "south_latitude")
    max_lat = _find_first_float(root, "north_bounding_coordinate", "maximum_latitude", "north_latitude")
    min_lon = _normalize_lon_180(
        _find_first_float(root, "west_bounding_coordinate", "westernmost_longitude", "west_longitude")
    )
    max_lon = _normalize_lon_180(
        _find_first_float(root, "east_bounding_coordinate", "easternmost_longitude", "east_longitude")
    )
    center_lat = _find_first_float(root, "center_latitude", "centre_latitude", "sub_spacecraft_latitude")
    center_lon = _normalize_lon_180(
        _find_first_float(root, "center_longitude", "centre_longitude", "sub_spacecraft_longitude")
    )

    if lats and (min_lat is None or max_lat is None):
        min_lat, max_lat = min(lats), max(lats)
    if lons and (min_lon is None or max_lon is None):
        min_lon, max_lon = min(lons), max(lons)
    if center_lat is None and min_lat is not None and max_lat is not None:
        center_lat = (min_lat + max_lat) / 2.0
    if center_lon is None and min_lon is not None and max_lon is not None:
        center_lon = (min_lon + max_lon) / 2.0

    # Solar geometry & viewing angles
    incidence_angle = _find_first_float(root, "solar_incidence", "incidence_angle", "incidence")
    emission_angle = _find_first_float(root, "emission_angle", "emission")
    phase_angle = _find_first_float(root, "phase_angle", "phase")
    sun_azimuth = _find_first_float(root, "solar_azimuth", "sun_azimuth", "sub_solar_azimuth")
    sun_elevation = _find_first_float(root, "sun_elevation", "solar_elevation")
    if sun_elevation is None and incidence_angle is not None:
        sun_elevation = round(max(0.0, 90.0 - incidence_angle), 3)
    if incidence_angle is None and sun_elevation is not None:
        incidence_angle = round(max(0.0, 90.0 - sun_elevation), 3)

    # Spatial resolution (GSD in meters/pixel)
    gsd_m = _find_first_float(
        root,
        "pixel_resolution",
        "spatial_resolution",
        "pixel_scale",
        "horizontal_pixel_scale",
        "vertical_pixel_scale",
    )
    if gsd_m is None:
        gsd_m = DEFAULT_GSD_M.get(instrument, 1.0)

    # Timing & orbit
    start_time = (_find_all_text(root, "start_date_time", "start_time") or [None])[0]
    stop_time = (_find_all_text(root, "stop_date_time", "stop_time") or [None])[0]
    orbit_number = (_find_all_text(root, "orbit_number", "orbit_count") or [None])[0]

    # Detached array descriptor
    data_file = (_find_all_text(root, "file_name") or [None])[0]
    data_type = (_find_all_text(root, "data_type") or ["UnsignedByte"])[0]
    header_offset = _find_first_int(root, "offset") or 0

    lines = None
    samples = None
    bands = 1
    for axis_elem in root.iter():
        if _strip_ns(axis_elem.tag).lower() == "axis_array":
            axis_name = ""
            axis_len = None
            for child in axis_elem:
                tag = _strip_ns(child.tag).lower()
                if tag == "axis_name" and child.text:
                    axis_name = child.text.strip().lower()
                elif tag == "elements" and child.text:
                    try:
                        axis_len = int(child.text.strip())
                    except ValueError:
                        pass
            if axis_len is not None:
                if "line" in axis_name or "row" in axis_name or "y" == axis_name:
                    lines = axis_len
                elif "sample" in axis_name or "col" in axis_name or "x" == axis_name:
                    samples = axis_len
                elif "band" in axis_name or "spectr" in axis_name:
                    bands = axis_len

    # Wavelength hints for IIRS
    wl_start = _find_first_float(root, "minimum_wavelength", "start_wavelength")
    wl_stop = _find_first_float(root, "maximum_wavelength", "stop_wavelength")

    return {
        "product_id": product_id,
        "logical_identifier": raw_lid,
        "title": title,
        "instrument": instrument,
        "center_lat": round(center_lat, 6) if center_lat is not None else None,
        "center_lon": round(center_lon, 6) if center_lon is not None else None,
        "min_lat": round(min_lat, 6) if min_lat is not None else None,
        "max_lat": round(max_lat, 6) if max_lat is not None else None,
        "min_lon": round(min_lon, 6) if min_lon is not None else None,
        "max_lon": round(max_lon, 6) if max_lon is not None else None,
        "corners": corners,
        "gsd_m": round(gsd_m, 4) if gsd_m is not None else None,
        "sun_elevation": round(sun_elevation, 3) if sun_elevation is not None else None,
        "sun_azimuth": round(sun_azimuth, 3) if sun_azimuth is not None else None,
        "incidence_angle": round(incidence_angle, 3) if incidence_angle is not None else None,
        "emission_angle": round(emission_angle, 3) if emission_angle is not None else None,
        "phase_angle": round(phase_angle, 3) if phase_angle is not None else None,
        "start_time": start_time,
        "stop_time": stop_time,
        "orbit_number": orbit_number,
        "data_file": data_file,
        "data_type": data_type,
        "header_offset": header_offset,
        "width": samples,
        "height": lines,
        "bands": bands,
        "wavelength_range_nm": [wl_start, wl_stop] if wl_start and wl_stop else None,
    }


def _percentile_stretch_u8(arr: np.ndarray, low: float = 2.0, high: float = 98.0) -> np.ndarray:
    arr = np.asarray(arr, dtype=np.float32)
    finite = arr[np.isfinite(arr) & (arr != 0)]
    if finite.size == 0:
        finite = arr[np.isfinite(arr)]
    if finite.size == 0:
        return np.zeros(arr.shape[:2], dtype=np.uint8)
    lo, hi = np.percentile(finite, [low, high])
    if hi <= lo:
        lo, hi = float(finite.min()), float(finite.max())
    if hi <= lo:
        return np.zeros(arr.shape[:2], dtype=np.uint8)
    scaled = np.clip((arr - lo) / (hi - lo), 0.0, 1.0)
    return (scaled * 255.0).astype(np.uint8)


def load_raster_as_array(
    data_path: Path,
    meta: dict[str, Any] | None = None,
    max_side: int = 1600,
) -> tuple[np.ndarray, int, int, int]:
    """Load an image, GeoTIFF, or raw PDS4 .img/.qub as a 2D grayscale float32 array.

    Returns (preview_u8, orig_width, orig_height, bands).
    """
    ext = data_path.suffix.lower()
    meta = meta or {}

    # 1. Try rasterio for GeoTIFF / JP2 / PDS4-linked rasters
    if rasterio is not None and ext in {".tif", ".tiff", ".jp2", ".cub"}:
        try:
            with rasterio.open(str(data_path)) as ds:
                orig_w, orig_h, bands = ds.width, ds.height, ds.count
                scale = min(1.0, max_side / max(orig_w, orig_h))
                out_h = max(1, int(round(orig_h * scale)))
                out_w = max(1, int(round(orig_w * scale)))
                if bands >= 3 and meta.get("instrument") == "IIRS":
                    # Pick representative mid-NIR band for preview
                    band_idx = min(bands, max(1, bands // 3))
                    arr = ds.read(band_idx, out_shape=(out_h, out_w))
                else:
                    arr = ds.read(1, out_shape=(out_h, out_w))
                return _percentile_stretch_u8(arr), orig_w, orig_h, bands
        except Exception:
            pass

    # 2. Raw PDS4 detached binary (.img / .qub / .raw) using XML descriptor
    if ext in {".img", ".qub", ".raw", ".dat"}:
        h = meta.get("height")
        w = meta.get("width")
        bands = int(meta.get("bands") or 1)
        offset = int(meta.get("header_offset") or 0)
        dtype = np.dtype(PDS4_DTYPES.get(str(meta.get("data_type") or ""), "u1"))
        if w and h:
            file_bytes = data_path.stat().st_size - offset
            expected_single = w * h * dtype.itemsize
            if file_bytes >= expected_single:
                # Read via memmap so huge OHRC strips never exhaust RAM
                total_pixels = w * h * max(1, bands)
                if file_bytes >= total_pixels * dtype.itemsize:
                    if bands > 1:
                        mm = np.memmap(
                            str(data_path),
                            dtype=dtype,
                            mode="r",
                            offset=offset,
                            shape=(bands, h, w),
                        )
                        band_idx = min(bands - 1, max(0, bands // 4))
                        plane = mm[band_idx]
                    else:
                        mm = np.memmap(
                            str(data_path),
                            dtype=dtype,
                            mode="r",
                            offset=offset,
                            shape=(h, w),
                        )
                        plane = mm
                    stride = max(1, int(np.ceil(max(w, h) / max_side)))
                    sub = np.array(plane[::stride, ::stride], copy=True)
                    return _percentile_stretch_u8(sub), int(w), int(h), int(bands)

        # Fallback: try GDAL/rasterio even on .img
        if rasterio is not None:
            with rasterio.open(str(data_path)) as ds:
                orig_w, orig_h, bands = ds.width, ds.height, ds.count
                scale = min(1.0, max_side / max(orig_w, orig_h))
                out_h = max(1, int(round(orig_h * scale)))
                out_w = max(1, int(round(orig_w * scale)))
                arr = ds.read(1, out_shape=(out_h, out_w))
                return _percentile_stretch_u8(arr), orig_w, orig_h, bands

    # 3. Standard image files (PNG, JPG, TIFF, BMP, WEBP)
    with Image.open(str(data_path)) as img:
        orig_w, orig_h = img.size
        gray = img.convert("L")
        if max(orig_w, orig_h) > max_side:
            gray.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        arr = np.asarray(gray, dtype=np.uint8)
        return arr, orig_w, orig_h, 1


def generate_preview_png(
    data_path: Path,
    preview_path: Path,
    meta: dict[str, Any] | None = None,
    max_side: int = 1280,
) -> dict[str, int]:
    """Generate a contrast-stretched PNG preview and return true dimensions."""
    arr, orig_w, orig_h, bands = load_raster_as_array(data_path, meta=meta, max_side=max_side)
    preview_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(preview_path), arr)
    return {"width": orig_w, "height": orig_h, "bands": bands}


def extract_geotiff_bounds(data_path: Path) -> dict[str, float] | None:
    if rasterio is None or data_path.suffix.lower() not in {".tif", ".tiff"}:
        return None
    try:
        with rasterio.open(str(data_path)) as ds:
            if ds.crs is None:
                return None
            b = ds.bounds
            if abs(b.top) <= 90 and abs(b.bottom) <= 90 and abs(b.right) <= 360 and abs(b.left) <= 360:
                min_lon = _normalize_lon_180(float(b.left))
                max_lon = _normalize_lon_180(float(b.right))
                min_lat = float(b.bottom)
                max_lat = float(b.top)
                return {
                    "min_lat": round(min_lat, 6),
                    "max_lat": round(max_lat, 6),
                    "min_lon": round(min_lon or 0.0, 6),
                    "max_lon": round(max_lon or 0.0, 6),
                    "center_lat": round((min_lat + max_lat) / 2.0, 6),
                    "center_lon": round(((min_lon or 0.0) + (max_lon or 0.0)) / 2.0, 6),
                }
    except Exception:
        return None
    return None
