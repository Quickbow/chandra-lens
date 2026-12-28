import { apiRequest } from './client';
import {
  AccountsStatus,
  AdaptiveModelStatus,
  AlgorithmInfo,
  AnalyticsData,
  Ch2Product,
  DossierRecord,
  HealthInfo,
  KaguyaProduct,
  LrocProduct,
  MatchBatchResponse,
  MatchRun,
  UnifiedLocationResponse,
} from '../types';

export function getHealth() {
  return apiRequest<HealthInfo>('/api/health');
}

export function getAlgorithms() {
  return apiRequest<{ device: string; algorithms: AlgorithmInfo[] }>('/api/algorithms');
}

/* ─── Direct Archive Login Accounts (PPT Slide 6) ─── */

export function getAccountsStatus() {
  return apiRequest<AccountsStatus>('/api/accounts/status');
}

export function loginPradan(username: string, password: string, portalUrl?: string) {
  return apiRequest<{
    ok: boolean;
    authenticated: boolean;
    requires_browser_login?: boolean;
    username?: string;
    portal_url?: string;
    message: string;
  }>('/api/accounts/pradan/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      username,
      password,
      portal_url:
        portalUrl ||
        'https://idp.issdc.gov.in/auth/realms/issdc/protocol/openid-connect/auth?response_type=code&client_id=ch2browse&redirect_uri=https%3A%2F%2Fchmapbrowse.issdc.gov.in%2Fserver%2F&login=true&scope=openid',
    }),
  });
}

export function attachPradanCookie(cookieHeader: string, usernameLabel = 'browser-session') {
  return apiRequest<{ ok: boolean; authenticated: boolean; reachable?: boolean; message: string }>(
    '/api/accounts/pradan/cookie',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ cookie_header: cookieHeader, username_label: usernameLabel }),
    },
  );
}

export function logoutPradan() {
  return apiRequest<{ ok: boolean; authenticated: boolean; message: string }>('/api/accounts/pradan/logout', {
    method: 'POST',
  });
}

/* ─── Unified Same-Location Query (ALL Satellites + H3) ─── */

export function queryLocationAllSatellites(lat: number, lon: number, radiusDeg = 0.45, h3Res = 6, kRing = 2) {
  const params = new URLSearchParams({
    lat: String(lat),
    lon: String(lon),
    radius_deg: String(radiusDeg),
    h3_res: String(h3Res),
    k_ring: String(kRing),
    fetch_live: 'true',
  });
  return apiRequest<UnifiedLocationResponse>(`/api/query/location?${params.toString()}`);
}

export function searchKaguya(lat: number, lon: number, radiusDeg = 0.75, limit = 8) {
  const params = new URLSearchParams({
    lat: String(lat),
    lon: String(lon),
    radius_deg: String(radiusDeg),
    limit: String(limit),
  });
  return apiRequest<{ source: string; count: number; products: KaguyaProduct[]; error?: string }>(
    `/api/kaguya/search?${params.toString()}`,
  );
}

/* ─── Chandrayaan-2 PDS4 Archive ─── */

export function listCh2Products(instrument?: string) {
  const q = instrument ? `?instrument=${encodeURIComponent(instrument)}` : '';
  return apiRequest<{ count: number; products: Ch2Product[]; local_dir: string }>(`/api/ch2/products${q}`);
}

export function uploadCh2Product(formData: FormData) {
  return apiRequest<Ch2Product>('/api/ch2/upload', { method: 'POST', body: formData });
}

export function scanLocalCh2() {
  return apiRequest<{
    scanned_dir: string;
    indexed_count: number;
    products: Ch2Product[];
    errors: { file: string; error: string }[];
  }>('/api/ch2/scan-local', { method: 'POST' });
}

export function deleteCh2Product(id: string) {
  return apiRequest<{ deleted: string }>(`/api/ch2/products/${encodeURIComponent(id)}`, { method: 'DELETE' });
}

export function searchLrocNac(lat: number, lon: number, radiusDeg = 0.35, limit = 10) {
  const params = new URLSearchParams({
    lat: String(lat),
    lon: String(lon),
    radius_deg: String(radiusDeg),
    limit: String(limit),
  });
  return apiRequest<{
    source: string;
    product_type: string | null;
    count: number;
    products: LrocProduct[];
    errors: string[];
    usgs_wms_preview_url: string;
  }>(`/api/lroc/search?${params.toString()}`);
}

/* ─── Cross-Mission Matching ─── */

export function runMatch(payload: {
  ch2_product_id: string;
  ref_type: 'lroc_nac' | 'kaguya_tc' | 'ch2_cross' | 'wms_context';
  ref_product_id?: string | null;
  algorithms: string[];
  use_clahe: boolean;
  site_name?: string;
  max_side?: number;
}) {
  return apiRequest<MatchBatchResponse>('/api/match/run', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export function matchUploadedPair(formData: FormData) {
  return apiRequest<MatchBatchResponse>('/api/match/upload-pair', {
    method: 'POST',
    body: formData,
  });
}

export function listMatchRuns(limit = 40) {
  return apiRequest<{ count: number; runs: MatchRun[] }>(`/api/match/runs?limit=${limit}`);
}

export function submitMatchFeedback(runId: string, verdict: 'confirmed' | 'rejected') {
  return apiRequest<{ run_id: string; verdict: string; updated_samples: number }>(
    `/api/match/runs/${encodeURIComponent(runId)}/feedback`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ verdict }),
    },
  );
}

/* ─── Self-Improving Adaptive PyTorch Model ─── */

export function getAdaptiveModelStatus() {
  return apiRequest<AdaptiveModelStatus>('/api/model/status');
}

export function trainAdaptiveModel(epochs = 35, lr = 0.01) {
  return apiRequest<{ ok: boolean; message?: string; version?: string; sample_count?: number; val_accuracy?: number; val_f1?: number; val_auc?: number | null }>(
    '/api/model/train',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ epochs, lr }),
    },
  );
}

/* ─── Analytics & Dossiers ─── */

export function getAnalytics() {
  return apiRequest<AnalyticsData>('/api/analytics');
}

export function createDossier(payload: {
  title: string;
  site_name: string;
  lat: number | null;
  lon: number | null;
  match_run_ids: string[];
}) {
  return apiRequest<DossierRecord>('/api/dossiers', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export function listDossiers() {
  return apiRequest<{ dossiers: DossierRecord[] }>('/api/dossiers');
}
