-- Chandra Lens — Production PostgreSQL + PostGIS Schema (SIH26166)
-- Aligns directly with the PDF architecture:
--   * PostgreSQL / PostGIS geospatial storage (Point + Polygon footprints + GIST indexes)
--   * H3 multi-resolution spatial indexing columns (h3_res4, h3_res6, h3_res8 + B-tree indexes)
--   * Multi-mission reference tables: Chandrayaan-2 (OHRC, TMC-2, IIRS), LRO-NAC, SELENE/Kaguya
--   * Cross-mission matching runs with uniform/sub-pixel refinement metrics + dossiers

CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE IF NOT EXISTS ch2_products (
    id              TEXT PRIMARY KEY,
    product_id      TEXT NOT NULL,
    instrument      TEXT NOT NULL CHECK (instrument IN ('OHRC', 'TMC-2', 'IIRS')),
    source_type     TEXT NOT NULL,
    filename        TEXT NOT NULL,
    label_path      TEXT,
    data_path       TEXT NOT NULL,
    preview_path    TEXT,
    center_lat      DOUBLE PRECISION,
    center_lon      DOUBLE PRECISION,
    min_lat         DOUBLE PRECISION,
    max_lat         DOUBLE PRECISION,
    min_lon         DOUBLE PRECISION,
    max_lon         DOUBLE PRECISION,
    h3_res4         TEXT,
    h3_res6         TEXT,
    h3_res8         TEXT,
    geom            GEOMETRY(Point, 4326),
    footprint       GEOMETRY(Polygon, 4326),
    corners_json    JSONB DEFAULT '[]'::jsonb,
    gsd_m           DOUBLE PRECISION,
    sun_elevation   DOUBLE PRECISION,
    sun_azimuth     DOUBLE PRECISION,
    incidence_angle DOUBLE PRECISION,
    phase_angle     DOUBLE PRECISION,
    emission_angle  DOUBLE PRECISION,
    start_time      TEXT,
    orbit_number    TEXT,
    width           INTEGER,
    height          INTEGER,
    bands           INTEGER,
    spectral_json   JSONB,
    metadata_json   JSONB,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS lroc_products (
    id                 TEXT PRIMARY KEY,
    pds_id             TEXT NOT NULL,
    instrument         TEXT NOT NULL,
    product_type       TEXT,
    center_lat         DOUBLE PRECISION,
    center_lon         DOUBLE PRECISION,
    min_lat            DOUBLE PRECISION,
    max_lat            DOUBLE PRECISION,
    min_lon            DOUBLE PRECISION,
    max_lon            DOUBLE PRECISION,
    h3_res4            TEXT,
    h3_res6            TEXT,
    h3_res8            TEXT,
    geom               GEOMETRY(Point, 4326),
    footprint          GEOMETRY(Polygon, 4326),
    resolution_m       DOUBLE PRECISION,
    sun_elevation      DOUBLE PRECISION,
    sun_azimuth        DOUBLE PRECISION,
    incidence_angle    DOUBLE PRECISION,
    emission_angle     DOUBLE PRECISION,
    phase_angle        DOUBLE PRECISION,
    start_time         TEXT,
    data_url           TEXT,
    label_url          TEXT,
    browse_url         TEXT,
    local_preview_path TEXT,
    metadata_json      JSONB,
    fetched_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS kaguya_products (
    id                 TEXT PRIMARY KEY,
    stac_id            TEXT NOT NULL,
    collection_id      TEXT NOT NULL,
    instrument         TEXT NOT NULL DEFAULT 'Kaguya TC',
    center_lat         DOUBLE PRECISION,
    center_lon         DOUBLE PRECISION,
    min_lat            DOUBLE PRECISION,
    max_lat            DOUBLE PRECISION,
    min_lon            DOUBLE PRECISION,
    max_lon            DOUBLE PRECISION,
    h3_res4            TEXT,
    h3_res6            TEXT,
    h3_res8            TEXT,
    geom               GEOMETRY(Point, 4326),
    resolution_m       DOUBLE PRECISION,
    sun_elevation      DOUBLE PRECISION,
    start_time         TEXT,
    thumbnail_url      TEXT,
    cog_url            TEXT,
    local_preview_path TEXT,
    metadata_json      JSONB,
    fetched_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS match_runs (
    id                    TEXT PRIMARY KEY,
    group_id              TEXT,
    site_name             TEXT NOT NULL,
    ch2_product_id        TEXT REFERENCES ch2_products(id) ON DELETE SET NULL,
    ref_type              TEXT NOT NULL,
    ref_product_id        TEXT,
    ref_label             TEXT,
    lat                   DOUBLE PRECISION,
    lon                   DOUBLE PRECISION,
    h3_res6               TEXT,
    geom                  GEOMETRY(Point, 4326),
    algorithm             TEXT NOT NULL,
    model_label           TEXT NOT NULL,
    is_deep_learning      BOOLEAN NOT NULL DEFAULT FALSE,
    preprocessing         TEXT,
    status                TEXT NOT NULL,
    raw_matches           INTEGER NOT NULL DEFAULT 0,
    inlier_matches        INTEGER NOT NULL DEFAULT 0,
    inlier_ratio          DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    uniform_matches       INTEGER NOT NULL DEFAULT 0,
    rmse_px               DOUBLE PRECISION,
    rmse_before_refine_px DOUBLE PRECISION,
    rmse_m                DOUBLE PRECISION,
    coverage_score        DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    confidence            DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    runtime_ms            DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    h3_query_ms           DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    ch2_gsd_m             DOUBLE PRECISION,
    ref_gsd_m             DOUBLE PRECISION,
    src_width             INTEGER,
    src_height            INTEGER,
    ref_width             INTEGER,
    ref_height            INTEGER,
    ch2_preview_url       TEXT,
    ref_preview_url       TEXT,
    registered_preview_url TEXT,
    adaptive_score        DOUBLE PRECISION,
    user_verdict          TEXT,
    matches_json          JSONB,
    homography_json       JSONB,
    notes                 TEXT,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS dossiers (
    id                 TEXT PRIMARY KEY,
    title              TEXT NOT NULL,
    site_name          TEXT NOT NULL,
    lat                DOUBLE PRECISION,
    lon                DOUBLE PRECISION,
    h3_res6            TEXT,
    match_run_ids_json JSONB NOT NULL,
    summary_json       JSONB NOT NULL,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Continual-learning tables for the self-improving PyTorch correspondence model
CREATE TABLE IF NOT EXISTS training_samples (
    id            TEXT PRIMARY KEY,
    run_id        TEXT REFERENCES match_runs(id) ON DELETE CASCADE,
    algorithm     TEXT NOT NULL,
    features_json JSONB NOT NULL,
    label         INTEGER NOT NULL,
    label_source  TEXT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS match_feedback (
    id         TEXT PRIMARY KEY,
    run_id     TEXT REFERENCES match_runs(id) ON DELETE CASCADE,
    verdict    TEXT NOT NULL CHECK (verdict IN ('confirmed', 'rejected')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS model_versions (
    id              TEXT PRIMARY KEY,
    version         TEXT NOT NULL,
    sample_count    INTEGER NOT NULL,
    positive_count  INTEGER NOT NULL,
    negative_count  INTEGER NOT NULL,
    feedback_count  INTEGER NOT NULL DEFAULT 0,
    val_accuracy    DOUBLE PRECISION,
    val_f1          DOUBLE PRECISION,
    val_auc         DOUBLE PRECISION,
    final_val_loss  DOUBLE PRECISION,
    metrics_json    JSONB,
    checkpoint_path TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- GIST spatial indexes for PostGIS geometry queries
CREATE INDEX IF NOT EXISTS idx_ch2_geom      ON ch2_products USING GIST (geom);
CREATE INDEX IF NOT EXISTS idx_ch2_footprint ON ch2_products USING GIST (footprint);
CREATE INDEX IF NOT EXISTS idx_lroc_geom     ON lroc_products USING GIST (geom);
CREATE INDEX IF NOT EXISTS idx_kaguya_geom   ON kaguya_products USING GIST (geom);
CREATE INDEX IF NOT EXISTS idx_match_geom    ON match_runs USING GIST (geom);

-- B-tree H3 multi-resolution indexes for O(1) hexagonal cell retrieval
CREATE INDEX IF NOT EXISTS idx_ch2_h3_r4     ON ch2_products (h3_res4);
CREATE INDEX IF NOT EXISTS idx_ch2_h3_r6     ON ch2_products (h3_res6);
CREATE INDEX IF NOT EXISTS idx_ch2_h3_r8     ON ch2_products (h3_res8);
CREATE INDEX IF NOT EXISTS idx_lroc_h3_r4    ON lroc_products (h3_res4);
CREATE INDEX IF NOT EXISTS idx_lroc_h3_r6    ON lroc_products (h3_res6);
CREATE INDEX IF NOT EXISTS idx_lroc_h3_r8    ON lroc_products (h3_res8);
CREATE INDEX IF NOT EXISTS idx_kaguya_h3_r4  ON kaguya_products (h3_res4);
CREATE INDEX IF NOT EXISTS idx_kaguya_h3_r6  ON kaguya_products (h3_res6);
CREATE INDEX IF NOT EXISTS idx_kaguya_h3_r8  ON kaguya_products (h3_res8);
CREATE INDEX IF NOT EXISTS idx_match_created ON match_runs (created_at DESC);
