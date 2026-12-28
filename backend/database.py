"""Dual-engine geospatial persistence layer for Chandra Lens (SIH26166).

Matches the PDF architecture:
  - Primary production engine: PostgreSQL + PostGIS (when DATABASE_URL is set
    and reachable — see backend/schema_postgis.sql & docker-compose.yml).
  - Local development fallback: SQLite with identical H3 columns so the app
    runs immediately even before Docker / PostgreSQL is started.

The active database engine is always truthfully reported by active_db_info().
"""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .h3_index import HAS_H3

try:
    import psycopg
    from psycopg.rows import dict_row
    HAS_PSYCOPG = True
except ImportError:
    psycopg = None  # type: ignore[assignment]
    dict_row = None  # type: ignore[assignment]
    HAS_PSYCOPG = False

BACKEND_DIR = Path(__file__).resolve().parent
DATA_DIR = BACKEND_DIR / "data"
CH2_DIR = DATA_DIR / "ch2"
LROC_DIR = DATA_DIR / "lroc"
PREVIEWS_DIR = DATA_DIR / "previews"
REGISTERED_DIR = DATA_DIR / "registered"
UPLOADS_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "chandra_lens.db"
SCHEMA_POSTGIS_PATH = BACKEND_DIR / "schema_postgis.sql"

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
_ACTIVE_ENGINE: str | None = None
_ACTIVE_PG_ERROR: str | None = None


def ensure_dirs() -> None:
    for d in (DATA_DIR, CH2_DIR, LROC_DIR, PREVIEWS_DIR, REGISTERED_DIR, UPLOADS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _detect_engine() -> str:
    global _ACTIVE_ENGINE, _ACTIVE_PG_ERROR
    if _ACTIVE_ENGINE is not None:
        return _ACTIVE_ENGINE
    if DATABASE_URL and DATABASE_URL.startswith(("postgresql://", "postgres://")) and HAS_PSYCOPG:
        try:
            with psycopg.connect(DATABASE_URL, connect_timeout=3) as pg:
                with pg.cursor() as cur:
                    cur.execute("SELECT 1;")
            _ACTIVE_ENGINE = "postgresql_postgis"
            _ACTIVE_PG_ERROR = None
            return _ACTIVE_ENGINE
        except Exception as exc:
            _ACTIVE_PG_ERROR = str(exc)
    elif DATABASE_URL and not HAS_PSYCOPG:
        _ACTIVE_PG_ERROR = "psycopg is not installed; run: pip install 'psycopg[binary]'"
    _ACTIVE_ENGINE = "sqlite_fallback"
    return _ACTIVE_ENGINE


def active_db_info() -> dict[str, Any]:
    engine = _detect_engine()
    return {
        "engine": engine,
        "postgis_enabled": engine == "postgresql_postgis",
        "h3_enabled": HAS_H3,
        "psycopg_installed": HAS_PSYCOPG,
        "database_url_configured": bool(DATABASE_URL),
        "postgres_note": _ACTIVE_PG_ERROR,
        "schema_sql": str(SCHEMA_POSTGIS_PATH),
    }


def _adapt_sql_for_pg(sql: str) -> str:
    """Convert sqlite '?' placeholders to psycopg '%s' placeholders cleanly."""
    return sql.replace("?", "%s")


class _PGCompatConnection:
    """Thin adapter letting existing parameterized queries run identically on PostgreSQL."""

    def __init__(self, raw_conn: Any) -> None:
        self._conn = raw_conn

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> Any:
        pg_sql = _adapt_sql_for_pg(sql)
        cur = self._conn.cursor(row_factory=dict_row)
        cur.execute(pg_sql, params)
        return cur

    def executescript(self, script: str) -> None:
        with self._conn.cursor() as cur:
            cur.execute(script)

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        self._conn.close()


@contextmanager
def get_conn() -> Iterator[Any]:
    ensure_dirs()
    engine = _detect_engine()
    if engine == "postgresql_postgis":
        raw = psycopg.connect(DATABASE_URL)
        conn = _PGCompatConnection(raw)
    else:
        conn = sqlite3.connect(str(DB_PATH), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _sqlite_add_column_if_missing(conn: sqlite3.Connection, table: str, col: str, col_def: str) -> None:
    existing = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if col not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")


def init_db() -> None:
    ensure_dirs()
    engine = _detect_engine()
    if engine == "postgresql_postgis":
        if SCHEMA_POSTGIS_PATH.exists():
            ddl = SCHEMA_POSTGIS_PATH.read_text(encoding="utf-8")
            with get_conn() as conn:
                conn.executescript(ddl)
        return

    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS ch2_products (
                id TEXT PRIMARY KEY,
                product_id TEXT NOT NULL,
                instrument TEXT NOT NULL,
                source_type TEXT NOT NULL,
                filename TEXT NOT NULL,
                label_path TEXT,
                data_path TEXT NOT NULL,
                preview_path TEXT,
                center_lat REAL,
                center_lon REAL,
                min_lat REAL,
                max_lat REAL,
                min_lon REAL,
                max_lon REAL,
                h3_res4 TEXT,
                h3_res6 TEXT,
                h3_res8 TEXT,
                corners_json TEXT,
                gsd_m REAL,
                sun_elevation REAL,
                sun_azimuth REAL,
                incidence_angle REAL,
                phase_angle REAL,
                emission_angle REAL,
                start_time TEXT,
                orbit_number TEXT,
                width INTEGER,
                height INTEGER,
                bands INTEGER,
                spectral_json TEXT,
                metadata_json TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS lroc_products (
                id TEXT PRIMARY KEY,
                pds_id TEXT NOT NULL,
                instrument TEXT NOT NULL,
                product_type TEXT,
                center_lat REAL,
                center_lon REAL,
                min_lat REAL,
                max_lat REAL,
                min_lon REAL,
                max_lon REAL,
                h3_res4 TEXT,
                h3_res6 TEXT,
                h3_res8 TEXT,
                resolution_m REAL,
                sun_elevation REAL,
                sun_azimuth REAL,
                incidence_angle REAL,
                emission_angle REAL,
                phase_angle REAL,
                start_time TEXT,
                data_url TEXT,
                label_url TEXT,
                browse_url TEXT,
                local_preview_path TEXT,
                metadata_json TEXT,
                fetched_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS kaguya_products (
                id TEXT PRIMARY KEY,
                stac_id TEXT NOT NULL,
                collection_id TEXT NOT NULL,
                instrument TEXT NOT NULL,
                center_lat REAL,
                center_lon REAL,
                min_lat REAL,
                max_lat REAL,
                min_lon REAL,
                max_lon REAL,
                h3_res4 TEXT,
                h3_res6 TEXT,
                h3_res8 TEXT,
                resolution_m REAL,
                sun_elevation REAL,
                start_time TEXT,
                thumbnail_url TEXT,
                cog_url TEXT,
                local_preview_path TEXT,
                metadata_json TEXT,
                fetched_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS match_runs (
                id TEXT PRIMARY KEY,
                group_id TEXT,
                site_name TEXT NOT NULL,
                ch2_product_id TEXT,
                ref_type TEXT NOT NULL,
                ref_product_id TEXT,
                ref_label TEXT,
                lat REAL,
                lon REAL,
                h3_res6 TEXT,
                algorithm TEXT NOT NULL,
                model_label TEXT NOT NULL,
                is_deep_learning INTEGER NOT NULL DEFAULT 0,
                preprocessing TEXT,
                status TEXT NOT NULL,
                raw_matches INTEGER NOT NULL DEFAULT 0,
                inlier_matches INTEGER NOT NULL DEFAULT 0,
                inlier_ratio REAL NOT NULL DEFAULT 0.0,
                uniform_matches INTEGER NOT NULL DEFAULT 0,
                rmse_px REAL,
                rmse_before_refine_px REAL,
                rmse_m REAL,
                coverage_score REAL NOT NULL DEFAULT 0.0,
                confidence REAL NOT NULL DEFAULT 0.0,
                runtime_ms REAL NOT NULL DEFAULT 0.0,
                h3_query_ms REAL NOT NULL DEFAULT 0.0,
                ch2_gsd_m REAL,
                ref_gsd_m REAL,
                src_width INTEGER,
                src_height INTEGER,
                ref_width INTEGER,
                ref_height INTEGER,
                ch2_preview_url TEXT,
                ref_preview_url TEXT,
                registered_preview_url TEXT,
                matches_json TEXT,
                homography_json TEXT,
                notes TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS dossiers (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                site_name TEXT NOT NULL,
                lat REAL,
                lon REAL,
                h3_res6 TEXT,
                match_run_ids_json TEXT NOT NULL,
                summary_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS training_samples (
                id TEXT PRIMARY KEY,
                run_id TEXT,
                algorithm TEXT NOT NULL,
                features_json TEXT NOT NULL,
                label INTEGER NOT NULL,
                label_source TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS match_feedback (
                id TEXT PRIMARY KEY,
                run_id TEXT,
                verdict TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS model_versions (
                id TEXT PRIMARY KEY,
                version TEXT NOT NULL,
                sample_count INTEGER NOT NULL,
                positive_count INTEGER NOT NULL,
                negative_count INTEGER NOT NULL,
                feedback_count INTEGER NOT NULL DEFAULT 0,
                val_accuracy REAL,
                val_f1 REAL,
                val_auc REAL,
                final_val_loss REAL,
                metrics_json TEXT,
                checkpoint_path TEXT,
                created_at TEXT NOT NULL
            );
            """
        )
        # Safe additive migrations for pre-existing local SQLite databases
        for tbl in ("ch2_products", "lroc_products"):
            _sqlite_add_column_if_missing(conn, tbl, "h3_res4", "TEXT")
            _sqlite_add_column_if_missing(conn, tbl, "h3_res6", "TEXT")
            _sqlite_add_column_if_missing(conn, tbl, "h3_res8", "TEXT")
        _sqlite_add_column_if_missing(conn, "match_runs", "h3_res6", "TEXT")
        _sqlite_add_column_if_missing(conn, "match_runs", "uniform_matches", "INTEGER NOT NULL DEFAULT 0")
        _sqlite_add_column_if_missing(conn, "match_runs", "rmse_before_refine_px", "REAL")
        _sqlite_add_column_if_missing(conn, "match_runs", "h3_query_ms", "REAL NOT NULL DEFAULT 0.0")
        _sqlite_add_column_if_missing(conn, "match_runs", "registered_preview_url", "TEXT")
        _sqlite_add_column_if_missing(conn, "match_runs", "adaptive_score", "REAL")
        _sqlite_add_column_if_missing(conn, "match_runs", "user_verdict", "TEXT")
        _sqlite_add_column_if_missing(conn, "dossiers", "h3_res6", "TEXT")

        conn.executescript(
            """
            CREATE INDEX IF NOT EXISTS idx_ch2_inst ON ch2_products(instrument);
            CREATE INDEX IF NOT EXISTS idx_ch2_h3_r4 ON ch2_products(h3_res4);
            CREATE INDEX IF NOT EXISTS idx_ch2_h3_r6 ON ch2_products(h3_res6);
            CREATE INDEX IF NOT EXISTS idx_ch2_h3_r8 ON ch2_products(h3_res8);
            CREATE INDEX IF NOT EXISTS idx_lroc_h3_r4 ON lroc_products(h3_res4);
            CREATE INDEX IF NOT EXISTS idx_lroc_h3_r6 ON lroc_products(h3_res6);
            CREATE INDEX IF NOT EXISTS idx_lroc_h3_r8 ON lroc_products(h3_res8);
            CREATE INDEX IF NOT EXISTS idx_kaguya_h3_r6 ON kaguya_products(h3_res6);
            CREATE INDEX IF NOT EXISTS idx_match_created ON match_runs(created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_match_group ON match_runs(group_id);
            """
        )


def sync_postgis_geom(table: str, row_id: str, lat: float | None, lon: float | None) -> None:
    """Populate real PostGIS GEOMETRY(Point, 4326) column when running on PostgreSQL."""
    if _detect_engine() != "postgresql_postgis" or lat is None or lon is None:
        return
    with get_conn() as conn:
        conn.execute(
            f"UPDATE {table} SET geom = ST_SetSRID(ST_MakePoint(?, ?), 4326) WHERE id = ?",
            (float(lon), float(lat), row_id),
        )


def row_to_dict(row: Any, json_fields: tuple[str, ...] = ()) -> dict[str, Any] | None:
    if row is None:
        return None
    out = dict(row)
    for field in json_fields:
        if field in out:
            val = out[field]
            if isinstance(val, (dict, list)):
                out[field.removesuffix("_json")] = val
            elif isinstance(val, str):
                try:
                    out[field.removesuffix("_json")] = json.loads(val)
                except json.JSONDecodeError:
                    out[field.removesuffix("_json")] = None
    return out
