"""Real Chandrayaan-2 IIRS hyperspectral cube analysis.

Extracts real mean/median reflectance spectra across the IIRS 0.8–5.0 µm
spectral range (typically 256 bands) from ingested PDS4 .qub/.img/.tif cubes
or CSV exports, and computes continuum-removed band depths for key lunar
mineralogy & hydration signatures:
  - ~1.0 µm mafic absorption (olivine / pyroxene)
  - ~2.0 µm pyroxene absorption
  - ~2.8–3.0 µm hydroxyl / water (OH / H2O) absorption
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

import numpy as np

from .pds4_parser import PDS4_DTYPES

try:
    import rasterio
except ImportError:  # pragma: no cover
    rasterio = None  # type: ignore[assignment]


def _band_depth(
    wavelengths_nm: np.ndarray,
    reflectance: np.ndarray,
    left_nm: float,
    center_nm: float,
    right_nm: float,
) -> float | None:
    """Compute continuum-removed absorption band depth at center_nm."""
    mask_l = (wavelengths_nm >= left_nm - 80) & (wavelengths_nm <= left_nm + 80)
    mask_r = (wavelengths_nm >= right_nm - 80) & (wavelengths_nm <= right_nm + 80)
    mask_c = (wavelengths_nm >= center_nm - 120) & (wavelengths_nm <= center_nm + 120)
    if not (mask_l.any() and mask_r.any() and mask_c.any()):
        return None
    rl = float(np.nanmedian(reflectance[mask_l]))
    rr = float(np.nanmedian(reflectance[mask_r]))
    wl_l = float(np.nanmedian(wavelengths_nm[mask_l]))
    wl_r = float(np.nanmedian(wavelengths_nm[mask_r]))
    if wl_r <= wl_l:
        return None
    c_idx = np.where(mask_c)[0]
    rc_vals = reflectance[c_idx]
    wl_vals = wavelengths_nm[c_idx]
    continuum = rl + (rr - rl) * ((wl_vals - wl_l) / (wl_r - wl_l))
    valid = (continuum > 1e-6) & np.isfinite(rc_vals)
    if not valid.any():
        return None
    depths = 1.0 - (rc_vals[valid] / continuum[valid])
    return round(float(np.clip(np.nanmax(depths), 0.0, 1.0)), 4)


def _summarize_spectrum(wavelengths_nm: np.ndarray, reflectance: np.ndarray, source: str) -> dict[str, Any]:
    finite = np.isfinite(wavelengths_nm) & np.isfinite(reflectance)
    wl = wavelengths_nm[finite]
    ref = reflectance[finite]
    if wl.size < 4:
        return {"available": False, "reason": "Insufficient valid spectral bands"}

    order = np.argsort(wl)
    wl = wl[order]
    ref = ref[order]

    # Downsample to <= 128 points for fast JSON transfer while preserving features
    step = max(1, wl.size // 128)
    points = [
        {"wavelength_nm": round(float(w), 1), "reflectance": round(float(r), 5)}
        for w, r in zip(wl[::step], ref[::step])
    ]

    return {
        "available": True,
        "source": source,
        "band_count": int(wl.size),
        "wavelength_min_nm": round(float(wl.min()), 1),
        "wavelength_max_nm": round(float(wl.max()), 1),
        "band_depths": {
            "mafic_1um": _band_depth(wl, ref, 750.0, 980.0, 1500.0),
            "pyroxene_2um": _band_depth(wl, ref, 1550.0, 2000.0, 2500.0),
            "oh_h2o_3um": _band_depth(wl, ref, 2600.0, 2850.0, 3400.0),
        },
        "points": points,
    }


def extract_iirs_spectrum(data_path: Path, meta: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Extract a real spectrum from an IIRS CSV or multi-band cube."""
    meta = meta or {}
    ext = data_path.suffix.lower()

    # 1. CSV spectrum (wavelength, reflectance)
    if ext == ".csv":
        wls: list[float] = []
        refs: list[float] = []
        with open(str(data_path), "r", encoding="utf-8", errors="ignore") as f:
            reader = csv.reader(f)
            for row in reader:
                if len(row) < 2:
                    continue
                try:
                    w = float(row[0].strip())
                    r = float(row[1].strip())
                except ValueError:
                    continue
                if w < 10.0:  # micrometers -> nanometers
                    w *= 1000.0
                wls.append(w)
                refs.append(r)
        if wls:
            return _summarize_spectrum(np.array(wls), np.array(refs), "iirs_csv")
        return None

    # 2. Multi-band GeoTIFF / rasterio cube
    bands = int(meta.get("bands") or 1)
    wl_range = meta.get("wavelength_range_nm")
    if wl_range and len(wl_range) == 2:
        wl_start, wl_stop = float(wl_range[0]), float(wl_range[1])
        if wl_stop < 20.0:
            wl_start *= 1000.0
            wl_stop *= 1000.0
    else:
        wl_start, wl_stop = 800.0, 5000.0

    if rasterio is not None and ext in {".tif", ".tiff", ".cub", ".qub"}:
        try:
            with rasterio.open(str(data_path)) as ds:
                if ds.count >= 10:
                    # Sample central spatial window to avoid nodata edges
                    h, w = ds.height, ds.width
                    r0, r1 = int(h * 0.25), max(int(h * 0.75), int(h * 0.25) + 1)
                    c0, c1 = int(w * 0.25), max(int(w * 0.75), int(w * 0.25) + 1)
                    window = rasterio.windows.Window(c0, r0, min(64, c1 - c0), min(64, r1 - r0))
                    cube = ds.read(window=window).astype(np.float32)
                    cube[cube == 0] = np.nan
                    med = np.nanmedian(cube, axis=(1, 2))
                    wls = np.linspace(wl_start, wl_stop, ds.count)
                    return _summarize_spectrum(wls, med, "iirs_cube")
        except Exception:
            pass

    # 3. Raw PDS4 detached cube (.qub / .img)
    if ext in {".qub", ".img", ".raw"} and bands >= 10 and meta.get("width") and meta.get("height"):
        w = int(meta["width"])
        h = int(meta["height"])
        offset = int(meta.get("header_offset") or 0)
        dtype = np.dtype(PDS4_DTYPES.get(str(meta.get("data_type") or ""), "<f4"))
        needed = offset + w * h * bands * dtype.itemsize
        if data_path.stat().st_size >= needed:
            mm = np.memmap(str(data_path), dtype=dtype, mode="r", offset=offset, shape=(bands, h, w))
            r0, r1 = h // 4, max(h // 4 + 1, min(h, h // 4 + 64))
            c0, c1 = w // 4, max(w // 4 + 1, min(w, w // 4 + 64))
            sub = np.array(mm[:, r0:r1, c0:c1], dtype=np.float32)
            sub[sub == 0] = np.nan
            med = np.nanmedian(sub, axis=(1, 2))
            wls = np.linspace(wl_start, wl_stop, bands)
            return _summarize_spectrum(wls, med, "iirs_pds4_cube")

    return None
