export interface LunarCoordinate {
  latitude: number;
  longitude: number;
}

export interface Mission {
  id: string;
  shortName: string;
  name: string;
  agency: string;
  instrument: string;
  resolution: string;
  modality: string;
  description: string;
  color: string;
  archiveUrl: string;
  archiveLabel: string;
  accessNote: string;
  liveMode: 'local_pds4' | 'live_api';
}

export interface ReferenceSite {
  id: string;
  name: string;
  subtitle: string;
  terrain: string;
  coordinates: LunarCoordinate;
  description: string;
}

export interface AlgorithmInfo {
  id: string;
  label: string;
  is_deep_learning: boolean;
  available: boolean;
  backend: string | null;
}

export interface DbInfo {
  engine: 'postgresql_postgis' | 'sqlite_fallback' | string;
  postgis_enabled: boolean;
  h3_enabled: boolean;
  psycopg_installed: boolean;
  database_url_configured: boolean;
  postgres_note: string | null;
  schema_sql: string;
}

export interface PortalAccount {
  id: string;
  label: string;
  agency: string;
  auth_required: boolean;
  authenticated: boolean;
  session_active: boolean;
  username: string | null;
  login_mode: string | null;
  last_login_at: string | null;
  portal_url: string;
  endpoints: string[];
  message: string;
  requires_browser_login: boolean;
}

export interface AccountsStatus {
  portals: PortalAccount[];
}

export interface ModelVersion {
  id: string;
  version: string;
  sample_count: number;
  positive_count: number;
  negative_count: number;
  feedback_count: number;
  val_accuracy: number | null;
  val_f1: number | null;
  val_auc: number | null;
  final_val_loss: number | null;
  history?: { epoch: number; train_loss: number; val_loss: number }[];
  trained_at?: string;
  created_at?: string;
}

export interface AdaptiveModelStatus {
  has_trained_model: boolean;
  latest: ModelVersion | null;
  sample_pool: {
    total: number;
    inliers: number;
    outliers_or_rejected: number;
    user_feedback_count: number;
  };
  versions: ModelVersion[];
}

export interface HealthInfo {
  status: string;
  device: string;
  db: DbInfo;
  ch2_local_dir: string;
  counts: {
    ch2_products: number;
    lroc_products: number;
    kaguya_products: number;
    match_runs: number;
    dossiers: number;
  };
  algorithms: AlgorithmInfo[];
  accounts: AccountsStatus;
  adaptive_model: AdaptiveModelStatus;
  archives: Record<string, string>;
}

export interface H3Polygon {
  cell: string;
  is_center: boolean;
  center_lat: number;
  center_lon: number;
  boundary: [number, number][];
}

export interface H3Info {
  available: boolean;
  resolution: number;
  k_ring: number;
  approx_lunar_edge_km?: number;
  center_cell: string | null;
  cells: string[];
  polygons: H3Polygon[];
  multi_res?: {
    h3_res4: string | null;
    h3_res6: string | null;
    h3_res8: string | null;
  };
  query_ms?: number;
}

export interface SpectralPoint {
  wavelength_nm: number;
  reflectance: number;
}

export interface SpectralData {
  available: boolean;
  source?: string;
  band_count?: number;
  wavelength_min_nm?: number;
  wavelength_max_nm?: number;
  band_depths?: {
    mafic_1um: number | null;
    pyroxene_2um: number | null;
    oh_h2o_3um: number | null;
  };
  points?: SpectralPoint[];
  reason?: string;
}

export interface Ch2Product {
  id: string;
  product_id: string;
  instrument: 'OHRC' | 'TMC-2' | 'IIRS' | string;
  source_type: string;
  filename: string;
  label_path: string | null;
  data_path: string;
  preview_path: string | null;
  preview_url: string | null;
  center_lat: number | null;
  center_lon: number | null;
  min_lat: number | null;
  max_lat: number | null;
  min_lon: number | null;
  max_lon: number | null;
  h3_res4?: string | null;
  h3_res6?: string | null;
  h3_res8?: string | null;
  corners?: { label: string; lat: number; lon: number }[];
  gsd_m: number | null;
  sun_elevation: number | null;
  sun_azimuth: number | null;
  incidence_angle: number | null;
  phase_angle: number | null;
  emission_angle: number | null;
  start_time: string | null;
  orbit_number: string | null;
  width: number | null;
  height: number | null;
  bands: number | null;
  spectral?: SpectralData | null;
  metadata?: Record<string, unknown> | null;
  created_at: string;
}

export interface LrocProduct {
  id: string;
  pds_id: string;
  instrument: string;
  product_type: string | null;
  center_lat: number | null;
  center_lon: number | null;
  h3_res6?: string | null;
  resolution_m: number | null;
  sun_elevation: number | null;
  sun_azimuth: number | null;
  incidence_angle: number | null;
  start_time: string | null;
  data_url: string | null;
  label_url: string | null;
  browse_url: string | null;
  fetched_at: string;
}

export interface KaguyaProduct {
  id: string;
  stac_id: string;
  collection_id: string;
  instrument: string;
  center_lat: number | null;
  center_lon: number | null;
  h3_res6?: string | null;
  resolution_m: number | null;
  sun_elevation: number | null;
  start_time: string | null;
  thumbnail_url: string | null;
  cog_url: string | null;
  fetched_at: string;
}

export interface UnifiedLocationResponse {
  location: { latitude: number; longitude: number; radius_deg: number };
  bbox: { min_lat: number; max_lat: number; min_lon: number; max_lon: number };
  h3: H3Info;
  h3_query_ms: number;
  total_query_ms: number;
  datasets_status?: {
    name: string;
    status: 'live' | 'loaded' | 'login_or_upload' | 'empty' | 'polar_warning' | string;
    count: number;
    detail: string;
  }[];
  satellites: {
    chandrayaan2: {
      local_count: number;
      local_products: Ch2Product[];
      pradan_live: {
        source: string;
        authenticated: boolean;
        count: number;
        products: { product_id: string; instrument: string; download_url: string }[];
        portal_url?: string;
        mapbrowse_url?: string;
        message: string;
      };
    };
    lro_nac: {
      source: string;
      product_type?: string | null;
      count: number;
      products: LrocProduct[];
      errors?: string[];
    };
    kaguya_tc: {
      source: string;
      number_matched?: number;
      count: number;
      products: KaguyaProduct[];
      error?: string;
    };
    same_location_maps: {
      lroc_wac_url: string;
      kaguya_tc_ortho_url: string;
      lola_kaguya_shade_url: string;
      dem_layer?: string;
      dem_layer_label?: string;
      polar_warning?: string | null;
      cached_wac_preview_url: string | null;
    };
  };
}

export interface MatchPoint {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  x1_norm: number;
  y1_norm: number;
  x2_norm: number;
  y2_norm: number;
  inlier: boolean;
  uniform?: boolean;
  error_px: number | null;
}

export interface MatchRun {
  id: string;
  group_id: string;
  site_name: string;
  ch2_product_id: string | null;
  ref_type: string;
  ref_product_id: string | null;
  ref_label: string;
  lat: number | null;
  lon: number | null;
  h3_res6?: string | null;
  algorithm: string;
  model_label: string;
  is_deep_learning: boolean | number;
  preprocessing: string;
  status: 'completed' | 'failed';
  raw_matches: number;
  inlier_matches: number;
  inlier_ratio: number;
  uniform_matches?: number;
  rmse_px: number | null;
  rmse_before_refine_px?: number | null;
  rmse_m: number | null;
  coverage_score: number;
  confidence: number;
  adaptive_score?: number | null;
  user_verdict?: 'confirmed' | 'rejected' | null;
  runtime_ms: number;
  h3_query_ms?: number;
  ch2_gsd_m: number | null;
  ref_gsd_m: number | null;
  src_width: number;
  src_height: number;
  ref_width: number;
  ref_height: number;
  ch2_preview_url: string | null;
  ref_preview_url: string | null;
  registered_preview_url?: string | null;
  matches: MatchPoint[];
  homography: number[][] | null;
  notes: string;
  created_at: string;
}

export interface MatchBatchResponse {
  group_id: string;
  site_name?: string;
  best_run_id?: string | null;
  ch2_product?: Ch2Product;
  runs: MatchRun[];
}

export interface AnalyticsData {
  db: DbInfo;
  ch2_total: number;
  ch2_by_instrument: Record<string, number>;
  lroc_cached: number;
  kaguya_cached: number;
  completed_runs: number;
  total_inliers: number;
  avg_confidence: number;
  median_rmse_px: number | null;
  confidence_histogram: { range: string; count: number }[];
  algorithm_benchmarks: {
    algorithm: string;
    model_label: string;
    is_deep_learning: boolean;
    runs: number;
    avg_inliers: number;
    avg_inlier_ratio: number;
    avg_rmse_px: number | null;
    avg_confidence: number;
    avg_runtime_ms: number;
  }[];
  refinement: {
    classical_median_rmse_px: number;
    deep_median_rmse_px: number;
    reduction_pct: number;
  } | null;
  adaptive_model: AdaptiveModelStatus;
}

export interface DossierRecord {
  id: string;
  title: string;
  site_name: string;
  lat: number | null;
  lon: number | null;
  summary: {
    run_count: number;
    best_confidence: number;
    best_inliers: number;
    runs: MatchRun[];
  };
  created_at: string;
}
