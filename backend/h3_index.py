"""H3 Hexagonal Hierarchical Spatial Indexing for lunar imagery.

Implements Steps 01 & 02 of the SIH26166 Chandra Lens pipeline:
  01. Convert lunar (lat, lon) coordinates to multi-resolution H3 cells:
        - res 4 (~regional basin / broad mission clustering)
        - res 6 (~crater & landing-site candidate clustering)
        - res 8 (~fine OHRC / LRO-NAC strip footprint)
  02. Retrieve candidate images from neighboring H3 cells via k-ring grid_disk().

Note on planetary radius:
  Standard H3 indexes coordinates on the unit sphere (lat/lon). Because the Moon's
  mean radius (1,737.4 km) is ~0.273x Earth's radius (6,371.0 km), lunar ground
  distances are scaled accordingly when reporting physical cell/search distances.
"""

from __future__ import annotations

import math
from typing import Any

try:
    import h3
    HAS_H3 = True
except ImportError:
    h3 = None  # type: ignore[assignment]
    HAS_H3 = False

LUNAR_RADIUS_KM = 1737.4
EARTH_RADIUS_KM = 6371.0
MOON_EARTH_SCALE = LUNAR_RADIUS_KM / EARTH_RADIUS_KM

# Approximate lunar edge lengths per H3 resolution (km)
LUNAR_CELL_EDGE_KM = {
    3: round(59.81 * MOON_EARTH_SCALE, 2),
    4: round(22.61 * MOON_EARTH_SCALE, 2),
    5: round(8.54 * MOON_EARTH_SCALE, 2),
    6: round(3.23 * MOON_EARTH_SCALE, 2),
    7: round(1.22 * MOON_EARTH_SCALE, 2),
    8: round(0.46 * MOON_EARTH_SCALE, 2),
}


def compute_h3_cells(lat: float | None, lon: float | None) -> dict[str, str | None]:
    """Compute multi-resolution H3 cell IDs for a lunar (lat, lon) coordinate."""
    if not HAS_H3 or lat is None or lon is None:
        return {"h3_res4": None, "h3_res6": None, "h3_res8": None}
    lat_c = max(-90.0, min(90.0, float(lat)))
    lon_c = ((float(lon) + 180.0) % 360.0) - 180.0
    return {
        "h3_res4": str(h3.latlng_to_cell(lat_c, lon_c, 4)),
        "h3_res6": str(h3.latlng_to_cell(lat_c, lon_c, 6)),
        "h3_res8": str(h3.latlng_to_cell(lat_c, lon_c, 8)),
    }


def get_neighbor_cells(
    lat: float,
    lon: float,
    resolution: int = 6,
    k_ring: int = 2,
) -> dict[str, Any]:
    """Return center H3 cell, k-ring neighbor IDs, and GeoJSON-like polygon boundaries."""
    if not HAS_H3:
        return {
            "available": False,
            "resolution": resolution,
            "k_ring": k_ring,
            "center_cell": None,
            "cells": [],
            "polygons": [],
        }
    lat_c = max(-90.0, min(90.0, float(lat)))
    lon_c = ((float(lon) + 180.0) % 360.0) - 180.0
    center = str(h3.latlng_to_cell(lat_c, lon_c, resolution))
    ring_cells = sorted(str(c) for c in h3.grid_disk(center, max(0, min(k_ring, 5))))

    polygons: list[dict[str, Any]] = []
    for cid in ring_cells:
        boundary = h3.cell_to_boundary(cid)  # list of (lat, lon)
        c_lat, c_lon = h3.cell_to_latlng(cid)
        polygons.append(
            {
                "cell": cid,
                "is_center": cid == center,
                "center_lat": round(float(c_lat), 5),
                "center_lon": round(float(c_lon), 5),
                "boundary": [[round(float(p[0]), 5), round(float(p[1]), 5)] for p in boundary],
            }
        )

    return {
        "available": True,
        "resolution": resolution,
        "k_ring": k_ring,
        "approx_lunar_edge_km": LUNAR_CELL_EDGE_KM.get(resolution),
        "center_cell": center,
        "cells": ring_cells,
        "polygons": polygons,
    }


def lunar_distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle surface distance on the Moon (R = 1737.4 km)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return round(LUNAR_RADIUS_KM * c, 3)


def h3_column_for_resolution(resolution: int) -> str:
    if resolution <= 4:
        return "h3_res4"
    if resolution <= 6:
        return "h3_res6"
    return "h3_res8"
