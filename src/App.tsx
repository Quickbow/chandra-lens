import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, NavLink, Route, Routes, useNavigate } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  BarChart3,
  Brain,
  CheckCircle2,
  Compass,
  Cpu,
  Database,
  Download,
  ExternalLink,
  FileText,
  FolderSearch,
  Globe2,
  Hexagon,
  KeyRound,
  Layers,
  LogOut,
  Menu,
  Moon,
  Orbit,
  RefreshCw,
  Search,
  Settings,
  ShieldCheck,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
  Trash2,
  Upload,
  X,
  Zap,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  attachPradanCookie,
  createDossier,
  deleteCh2Product,
  getAnalytics,
  getHealth,
  listCh2Products,
  listDossiers,
  listMatchRuns,
  loginPradan,
  logoutPradan,
  matchUploadedPair,
  queryLocationAllSatellites,
  runMatch,
  scanLocalCh2,
  submitMatchFeedback,
  trainAdaptiveModel,
  uploadCh2Product,
} from './api/chandraApi';
import { getApiBaseUrl, resolveFileUrl, setApiBaseUrl } from './api/client';
import { formatCoord, missions, referenceSites } from './data';
import { H3HexMap } from './components/H3HexMap';
import { MatchCanvas } from './components/MatchCanvas';
import { SpectralChart } from './components/SpectralChart';
import {
  AnalyticsData,
  Ch2Product,
  DossierRecord,
  HealthInfo,
  MatchRun,
  UnifiedLocationResponse,
} from './types';

function App() {
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [ch2Products, setCh2Products] = useState<Ch2Product[]>([]);
  const [recentRuns, setRecentRuns] = useState<MatchRun[]>([]);
  const [activeBatch, setActiveBatch] = useState<MatchRun[]>([]);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const navigate = useNavigate();

  const refreshGlobal = useCallback(async () => {
    try {
      const [h, c2, mr] = await Promise.all([
        getHealth(),
        listCh2Products(),
        listMatchRuns(40),
      ]);
      setHealth(h);
      setHealthError(null);
      setCh2Products(c2.products);
      setRecentRuns(mr.runs);
      if (mr.runs.length > 0 && !activeRunId) {
        const latestGroup = mr.runs[0].group_id;
        const grouped = mr.runs.filter((r) => r.group_id === latestGroup);
        setActiveBatch(grouped);
        const best = [...grouped].sort((a, b) => b.confidence - a.confidence)[0];
        setActiveRunId(best?.id ?? grouped[0].id);
      }
    } catch (err) {
      setHealth(null);
      setHealthError(err instanceof Error ? err.message : 'Backend offline');
    }
  }, [activeRunId]);

  useEffect(() => {
    refreshGlobal();
  }, [refreshGlobal]);

  const handleBatchComplete = (runs: MatchRun[], bestId?: string | null) => {
    setActiveBatch(runs);
    const chosen = bestId || [...runs].sort((a, b) => b.confidence - a.confidence)[0]?.id || null;
    setActiveRunId(chosen);
    refreshGlobal();
    navigate('/results');
  };

  const activeRun = useMemo(
    () =>
      activeBatch.find((r) => r.id === activeRunId) ??
      activeBatch[0] ??
      recentRuns[0] ??
      null,
    [activeBatch, activeRunId, recentRuns],
  );

  const navItems: [string, string][] = [
    ['/', 'Dashboard'],
    ['/search', 'Query & Match'],
    ['/results', 'Results'],
    ['/compare', 'Compare'],
    ['/sites', 'Archive'],
    ['/missions', 'Missions'],
    ['/analytics', 'AI & Analytics'],
    ['/about', 'About'],
  ];

  const dbLabel = health?.db?.postgis_enabled ? 'POSTGIS' : 'SQLITE';

  return (
    <div className="app-shell">
      <div className="stars" />
      <header className="topbar">
        <Link to="/" className="brand">
          <span className="brand-mark"><Moon size={18} /></span>
          <span>
            <b>CHANDRA</b> LENS
            <small>SIH26166 · H3 · LIGHTGLUE · POSTGIS</small>
          </span>
        </Link>
        <nav className="nav-links">
          {navItems.map(([to, label]) => (
            <NavLink key={to} to={to} end={to === '/'}>
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="top-actions">
          <Link to="/settings" className={`backend-pill ${health ? 'online' : 'offline'}`}>
            <span className={health ? 'live-dot' : 'off-dot'} />
            {health ? `${dbLabel} · H3 · ${health.device.toUpperCase()}` : 'API OFFLINE'}
          </Link>
          <button
            className="icon-button"
            aria-label="Open menu"
            onClick={() => setSidebarOpen(!sidebarOpen)}
          >
            <Menu size={18} />
          </button>
        </div>
      </header>

      {sidebarOpen && (
        <div className="mobile-menu">
          <button onClick={() => setSidebarOpen(false)}><X size={18} /></button>
          {navItems.map(([to, label]) => (
            <Link key={to} to={to} onClick={() => setSidebarOpen(false)}>
              {label}
            </Link>
          ))}
          <Link to="/settings" onClick={() => setSidebarOpen(false)}>Settings</Link>
        </div>
      )}

      {healthError && (
        <div className="alert-banner">
          <AlertTriangle size={15} />
          <span>{healthError}</span>
          <button onClick={refreshGlobal}><RefreshCw size={13} /> Retry</button>
        </div>
      )}

      {import.meta.env.PROD && (
        <div className="alert-banner" role="note">
          <AlertTriangle size={15} />
          <span>
            Public shared service: visitors can view, change, and remove shared uploads and results.
            Do not enter personal data, passwords, or session cookies.
          </span>
        </div>
      )}

      <main>
        <Routes>
          <Route
            path="/"
            element={
              <Dashboard
                health={health}
                ch2Products={ch2Products}
                recentRuns={recentRuns}
                onSelectRun={(r) => {
                  const grp = recentRuns.filter((x) => x.group_id === r.group_id);
                  setActiveBatch(grp.length ? grp : [r]);
                  setActiveRunId(r.id);
                  navigate('/results');
                }}
              />
            }
          />
          <Route
            path="/search"
            element={
              <QueryAndMatchPage
                health={health}
                ch2Products={ch2Products}
                onRefresh={refreshGlobal}
                onBatchComplete={handleBatchComplete}
              />
            }
          />
          <Route
            path="/results"
            element={
              <ResultsPage
                runs={activeBatch.length ? activeBatch : activeRun ? [activeRun] : []}
                activeRun={activeRun}
                onSelectRun={setActiveRunId}
                ch2Products={ch2Products}
                onRefresh={refreshGlobal}
              />
            }
          />
          <Route
            path="/compare"
            element={
              <ComparePage
                runs={activeBatch.length ? activeBatch : activeRun ? [activeRun] : []}
                activeRun={activeRun}
                onSelectRun={setActiveRunId}
              />
            }
          />
          <Route
            path="/sites"
            element={
              <ArchivePage
                ch2Products={ch2Products}
                onRefresh={refreshGlobal}
                onGoMatch={() => navigate('/search')}
              />
            }
          />
          <Route path="/missions" element={<MissionsPage health={health} />} />
          <Route path="/analytics" element={<AnalyticsPage onRefreshGlobal={refreshGlobal} />} />
          <Route
            path="/dossier"
            element={
              <DossierPage
                runs={activeBatch.length ? activeBatch : activeRun ? [activeRun] : []}
                ch2Products={ch2Products}
              />
            }
          />
          <Route path="/about" element={<AboutPage />} />
          <Route
            path="/settings"
            element={<SettingsPage health={health} onRefresh={refreshGlobal} />}
          />
          <Route
            path="*"
            element={
              <Dashboard
                health={health}
                ch2Products={ch2Products}
                recentRuns={recentRuns}
                onSelectRun={(r) => {
                  const grp = recentRuns.filter((x) => x.group_id === r.group_id);
                  setActiveBatch(grp.length ? grp : [r]);
                  setActiveRunId(r.id);
                  navigate('/results');
                }}
              />
            }
          />
        </Routes>
      </main>

      <footer>
        <span>CHANDRA LENS · SIH26166 · TEAM PHOENIX___</span>
        <span>
          Chandrayaan-2 (ISRO PRADAN) · LRO-NAC (NASA PDS ODE) · SELENE/Kaguya (JAXA DARTS / USGS STAC) ·
          H3 · SuperPoint + LightGlue · LoFTR · PostGIS/SQLite.
        </span>
      </footer>
    </div>
  );
}

function PageTitle({
  eyebrow,
  title,
  children,
}: {
  eyebrow: string;
  title: string;
  children?: React.ReactNode;
}) {
  return (
    <div className="page-title">
      <div>
        <span className="eyebrow">{eyebrow}</span>
        <h1>{title}</h1>
      </div>
      {children}
    </div>
  );
}

/* ─────────────────────────── Dashboard ─────────────────────────── */

function Dashboard({
  health,
  ch2Products,
  recentRuns,
  onSelectRun,
}: {
  health: HealthInfo | null;
  ch2Products: Ch2Product[];
  recentRuns: MatchRun[];
  onSelectRun: (run: MatchRun) => void;
}) {
  const counts = health?.counts;
  const completed = recentRuns.filter((r) => r.status === 'completed');
  const avgConf = completed.length
    ? (completed.reduce((s, r) => s + r.confidence, 0) / completed.length).toFixed(1)
    : '—';
  const model = health?.adaptive_model;
  const pradan = health?.accounts?.portals?.find((p) => p.id === 'pradan');

  return (
    <div className="container dashboard">
      <section className="hero">
        <div className="hero-copy">
          <span className="eyebrow">
            <span className="live-dot" /> SAME MOON · MULTIPLE MISSIONS · ONE SEARCH
          </span>
          <h1>
            Unified lunar<br />
            <em>correspondence.</em>
          </h1>
          <p>
            Query any lunar coordinate and pull <strong>Chandrayaan-2</strong> (OHRC, TMC-2, IIRS),{' '}
            <strong>NASA LRO-NAC</strong>, and <strong>JAXA SELENE/Kaguya</strong> together inside
            an <strong>H3 hexagonal index</strong> — matched with native{' '}
            <strong>SuperPoint + LightGlue</strong>, <strong>LoFTR</strong>, sub-pixel refinement,
            and a <strong>self-improving PyTorch model</strong>.
          </p>
          <div className="hero-actions">
            <Link className="primary-button" to="/search">
              Query All Satellites <ArrowRight size={16} />
            </Link>
            <Link className="secondary-button" to="/analytics">
              <Brain size={15} /> Adaptive Model
            </Link>
          </div>
          <div className="hero-note">
            <span>H3</span> · <span>SUPERPOINT + LIGHTGLUE</span> · <span>POSTGIS</span> · <span>RANSAC</span>
          </div>
        </div>

        <div className="panel pipeline-card">
          <div className="panel-head">
            <span><Cpu size={15} /> LIVE TECH STACK STATUS</span>
            <span className="status-pill">{health ? (health.db.postgis_enabled ? 'POSTGIS LIVE' : 'SQLITE FALLBACK') : 'OFFLINE'}</span>
          </div>
          <div className="pipeline-steps">
            <div className={`pipe-row ${health?.db.h3_enabled ? 'ready' : ''}`}>
              <Hexagon size={16} />
              <div>
                <b>H3 Spatial Indexing (res 4 / 6 / 8)</b>
                <small>
                  {health?.db.h3_enabled
                    ? 'Active k-ring neighbor clustering & candidate retrieval'
                    : 'Start backend to initialize H3 index'}
                </small>
              </div>
              <span>{health?.db.h3_enabled ? 'ON' : '—'}</span>
            </div>
            <div className={`pipe-row ${pradan?.session_active || ch2Products.length > 0 ? 'ready' : ''}`}>
              <KeyRound size={16} />
              <div>
                <b>Archive Accounts &amp; Multi-Mission Cache</b>
                <small>
                  CH2: {ch2Products.length} local {pradan?.session_active ? '· PRADAN SIGNED IN' : '· PRADAN guest'} ·
                  LRO-NAC: {counts?.lroc_products ?? 0} · Kaguya: {counts?.kaguya_products ?? 0}
                </small>
              </div>
              <span>{(counts?.ch2_products ?? 0) + (counts?.lroc_products ?? 0) + (counts?.kaguya_products ?? 0)}</span>
            </div>
            <div className={`pipe-row ${model?.has_trained_model ? 'ready' : ''}`}>
              <Brain size={16} />
              <div>
                <b>Self-Improving PyTorch Model</b>
                <small>
                  {model?.has_trained_model && model.latest
                    ? `${model.latest.version} · ${model.latest.sample_count} samples · Val Acc ${((model.latest.val_accuracy ?? 0) * 100).toFixed(1)}%`
                    : `${model?.sample_pool.total ?? 0} keypoint samples pooled — run & train to improve`}
                </small>
              </div>
              <span>{model?.latest?.version ?? 'v0'}</span>
            </div>
          </div>
          <div className="micro-row" style={{ marginTop: 18 }}>
            <span>Verified runs <b>{counts?.match_runs ?? 0}</b></span>
            <span>Mean score <b>{avgConf === '—' ? '—' : `${avgConf}%`}</b></span>
            <span>Dossiers <b>{counts?.dossiers ?? 0}</b></span>
          </div>
        </div>
      </section>

      <section className="section-block">
        <div className="section-heading">
          <div>
            <span className="eyebrow">DATA SOURCES (PPT SLIDE 6)</span>
            <h2>Chandrayaan-2 · LRO-NAC · SELENE/Kaguya</h2>
          </div>
          <span className="muted">Direct archive links &amp; real APIs</span>
        </div>
        <div className="mission-strip">
          {missions.map((m) => (
            <div className="mission-mini" key={m.id}>
              <span className="mission-dot" style={{ background: m.color }} />
              <div>
                <b>{m.shortName}</b>
                <small>{m.resolution}</small>
              </div>
              <span className="mini-agency">
                {m.liveMode === 'live_api' ? 'LIVE API' : 'PRADAN'}
              </span>
            </div>
          ))}
        </div>
      </section>

      <section className="grid-two">
        <div className="panel">
          <div className="panel-head">
            <span><Activity size={15} /> RECENT CROSS-MISSION RUNS</span>
            <Link to="/results" className="text-button">View all →</Link>
          </div>
          {recentRuns.length === 0 ? (
            <div className="empty-inline" style={{ marginTop: 16 }}>
              <b>No real matching runs yet</b>
              <span>
                Go to <b>Query &amp; Match</b> to pull all satellites at one coordinate, sign in to
                PRADAN, or run SuperPoint + LightGlue on a real Chandrayaan-2 image pair.
              </span>
            </div>
          ) : (
            <div className="mini-run-list">
              {recentRuns.slice(0, 5).map((r) => (
                <button className="mini-run-row" key={r.id} onClick={() => onSelectRun(r)}>
                  <div>
                    <b>{r.site_name}</b>
                    <small>{r.model_label} · {r.ref_label}</small>
                  </div>
                  <div className="mini-run-metrics">
                    <span className={r.is_deep_learning ? 'tag-dl' : 'tag-cl'}>
                      {r.is_deep_learning ? 'DEEP' : 'CV'}
                    </span>
                    <b>{r.inlier_matches} inliers</b>
                    <strong className="teal">{r.confidence}%</strong>
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>

        <Link to="/search" className="panel insight-panel">
          <span className="eyebrow">ONE LOCATION · ALL SATELLITES <ArrowRight size={14} /></span>
          <h3>
            Query one lunar coordinate and view <strong>CH2, LRO-NAC &amp; Kaguya</strong> side by side.
          </h3>
          <p>
            Every coordinate computes H3 cells (res 4/6/8), pulls live NASA PDS ODE &amp; USGS
            STAC/WMS layers for the exact same bounding box, and checks your authenticated ISRO
            PRADAN session in real time.
          </p>
          <span className="text-link">Open Unified Query &amp; Match <ArrowRight size={14} /></span>
        </Link>
      </section>
    </div>
  );
}

/* ─────────────────────────── Query & Match ─────────────────────────── */

function QueryAndMatchPage({
  health,
  ch2Products,
  onRefresh,
  onBatchComplete,
}: {
  health: HealthInfo | null;
  ch2Products: Ch2Product[];
  onRefresh: () => Promise<void>;
  onBatchComplete: (runs: MatchRun[], bestId?: string | null) => void;
}) {
  const [tab, setTab] = useState<'unified' | 'accounts' | 'ingest' | 'pair'>('unified');
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Unified location state
  const [queryLat, setQueryLat] = useState('-69.373');
  const [queryLon, setQueryLon] = useState('32.319');
  const [queryRadius, setQueryRadius] = useState('0.45');
  const [h3Res, setH3Res] = useState('6');
  const [kRing, setKRing] = useState('2');
  const [unified, setUnified] = useState<UnifiedLocationResponse | null>(null);
  const [selectedCh2Id, setSelectedCh2Id] = useState<string>(ch2Products[0]?.id ?? '');

  // Accounts / PRADAN login state
  const [pradanUser, setPradanUser] = useState('');
  const [pradanPass, setPradanPass] = useState('');
  const [pradanCookie, setPradanCookie] = useState('');
  const [cookieLabel, setCookieLabel] = useState('my-pradan-session');

  // Ingest state
  const [dataFile, setDataFile] = useState<File | null>(null);
  const [labelFile, setLabelFile] = useState<File | null>(null);
  const [csvFile, setCsvFile] = useState<File | null>(null);
  const [instrument, setInstrument] = useState('OHRC');
  const [latOverride, setLatOverride] = useState('');
  const [lonOverride, setLonOverride] = useState('');
  const [gsdOverride, setGsdOverride] = useState('');

  // Pair state
  const [pairCh2File, setPairCh2File] = useState<File | null>(null);
  const [pairRefFile, setPairRefFile] = useState<File | null>(null);
  const [pairRefName, setPairRefName] = useState('LRO-NAC reference');
  const [pairRefGsd, setPairRefGsd] = useState('0.85');
  const [pairInst, setPairInst] = useState('OHRC');

  // Matching options
  const [selectedAlgos, setSelectedAlgos] = useState<string[]>([
    'superpoint_lightglue',
    'loftr',
    'sift_magsac',
    'akaze_magsac',
  ]);
  const [useClahe, setUseClahe] = useState(true);

  useEffect(() => {
    if (!selectedCh2Id && ch2Products.length > 0) setSelectedCh2Id(ch2Products[0].id);
  }, [ch2Products, selectedCh2Id]);

  const toggleAlgo = (id: string) => {
    setSelectedAlgos((prev) =>
      prev.includes(id) ? (prev.length > 1 ? prev.filter((x) => x !== id) : prev) : [...prev, id],
    );
  };

  const handleUnifiedQuery = async (latOverrideVal?: number, lonOverrideVal?: number) => {
    const lat = latOverrideVal ?? Number(queryLat);
    const lon = lonOverrideVal ?? Number(queryLon);
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) return;
    setBusy(true);
    setErrorMsg(null);
    setStatusMsg(`Querying ALL satellites & H3 ring at ${formatCoord(lat, true)}, ${formatCoord(lon)}…`);
    try {
      const res = await queryLocationAllSatellites(lat, lon, Number(queryRadius) || 0.45, Number(h3Res) || 6, Number(kRing) || 2);
      setUnified(res);
      setStatusMsg(
        `Synced same location across H3 (${res.h3.cells.length} cells, ${res.h3_query_ms} ms): ` +
          `${res.satellites.chandrayaan2.local_count} CH2 local · ${res.satellites.lro_nac.count} LRO-NAC · ${res.satellites.kaguya_tc.count} Kaguya TC (${res.total_query_ms} ms total)`,
      );
      await onRefresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Unified location query failed');
      setStatusMsg(null);
    } finally {
      setBusy(false);
    }
  };

  const handlePradanLogin = async () => {
    if (!pradanUser || !pradanPass) return;
    setBusy(true);
    setErrorMsg(null);
    setStatusMsg('Signing into ISRO PRADAN via local backend session…');
    try {
      const res = await loginPradan(pradanUser, pradanPass);
      setPradanPass('');
      if (res.ok) {
        setStatusMsg(res.message);
      } else {
        setErrorMsg(res.message);
        setStatusMsg(null);
      }
      await onRefresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'PRADAN login error');
      setStatusMsg(null);
    } finally {
      setBusy(false);
    }
  };

  const handleAttachCookie = async () => {
    if (!pradanCookie.trim()) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      const res = await attachPradanCookie(pradanCookie, cookieLabel);
      setPradanCookie('');
      setStatusMsg(res.message);
      await onRefresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Cookie attach failed');
    } finally {
      setBusy(false);
    }
  };

  const handlePradanLogout = async () => {
    const res = await logoutPradan();
    setStatusMsg(res.message);
    await onRefresh();
  };

  const handleUploadCh2 = async () => {
    if (!dataFile) return;
    setBusy(true);
    setErrorMsg(null);
    setStatusMsg('Parsing Chandrayaan-2 PDS4 product, computing H3 cells & preview…');
    try {
      const fd = new FormData();
      fd.append('data_file', dataFile);
      if (labelFile) fd.append('label_file', labelFile);
      if (csvFile) fd.append('spectral_csv', csvFile);
      fd.append('instrument', instrument);
      if (latOverride) fd.append('latitude', latOverride);
      if (lonOverride) fd.append('longitude', lonOverride);
      if (gsdOverride) fd.append('gsd_m', gsdOverride);
      const rec = await uploadCh2Product(fd);
      setStatusMsg(`Indexed ${rec.instrument} scene: ${rec.product_id} (H3 res-6: ${rec.h3_res6 ?? 'n/a'})`);
      setSelectedCh2Id(rec.id);
      if (rec.center_lat != null) setQueryLat(String(rec.center_lat));
      if (rec.center_lon != null) setQueryLon(String(rec.center_lon));
      setDataFile(null);
      setLabelFile(null);
      setCsvFile(null);
      await onRefresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Upload failed');
      setStatusMsg(null);
    } finally {
      setBusy(false);
    }
  };

  const handleScanLocal = async () => {
    setBusy(true);
    setErrorMsg(null);
    setStatusMsg('Scanning backend/data/ch2/ for PRADAN bundles…');
    try {
      const res = await scanLocalCh2();
      setStatusMsg(`Indexed ${res.indexed_count} local file(s) from ${res.scanned_dir}`);
      if (res.errors.length) {
        setErrorMsg(`Skipped: ${res.errors.map((e) => `${e.file}: ${e.error}`).join('; ')}`);
      }
      await onRefresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Scan failed');
      setStatusMsg(null);
    } finally {
      setBusy(false);
    }
  };

  const handleMatchAgainstRef = async (
    refType: 'lroc_nac' | 'kaguya_tc' | 'wms_context' | 'ch2_cross',
    refProductId?: string,
  ) => {
    if (!selectedCh2Id) {
      setErrorMsg('Select or ingest a Chandrayaan-2 product first (tab 3) to match against this satellite frame.');
      return;
    }
    setBusy(true);
    setErrorMsg(null);
    setStatusMsg(`Running ${selectedAlgos.join(', ')} with uniform selection, sub-pixel refinement & warping…`);
    try {
      const res = await runMatch({
        ch2_product_id: selectedCh2Id,
        ref_type: refType,
        ref_product_id: refProductId ?? null,
        algorithms: selectedAlgos,
        use_clahe: useClahe,
      });
      onBatchComplete(res.runs, res.best_run_id);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Match failed');
      setStatusMsg(null);
    } finally {
      setBusy(false);
    }
  };

  const handlePairMatch = async () => {
    if (!pairCh2File || !pairRefFile) return;
    setBusy(true);
    setErrorMsg(null);
    setStatusMsg(`Running ${selectedAlgos.join(', ')} + sub-pixel refinement on uploaded pair…`);
    try {
      const fd = new FormData();
      fd.append('ch2_file', pairCh2File);
      fd.append('ref_file', pairRefFile);
      fd.append('instrument', pairInst);
      fd.append('ref_name', pairRefName);
      fd.append('ref_gsd_m', pairRefGsd);
      fd.append('algorithms', selectedAlgos.join(','));
      fd.append('use_clahe', String(useClahe));
      const res = await matchUploadedPair(fd);
      onBatchComplete(res.runs, res.best_run_id);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Matching failed');
      setStatusMsg(null);
    } finally {
      setBusy(false);
    }
  };

  const pradanAccount = health?.accounts?.portals?.find((p) => p.id === 'pradan');

  return (
    <div className="container">
      <PageTitle eyebrow="H3 MULTI-MISSION WORKBENCH" title="Query All Satellites & Match">
        <span className="title-status">
          <span className={health ? 'live-dot' : 'off-dot'} />
          {health ? `${health.db.postgis_enabled ? 'PostGIS' : 'SQLite'} · H3 · ${ch2Products.length} CH2` : 'Offline'}
        </span>
      </PageTitle>

      <div className="tab-strip">
        <button className={tab === 'unified' ? 'active' : ''} onClick={() => setTab('unified')}>
          <Globe2 size={14} /> 1. Same-Location Query (All Satellites)
        </button>
        {!import.meta.env.PROD && (
          <button className={tab === 'accounts' ? 'active' : ''} onClick={() => setTab('accounts')}>
            <KeyRound size={14} /> 2. Archive Login Accounts
          </button>
        )}
        <button className={tab === 'ingest' ? 'active' : ''} onClick={() => setTab('ingest')}>
          <Upload size={14} /> 3. Ingest CH2 PDS4 Data
        </button>
        <button className={tab === 'pair' ? 'active' : ''} onClick={() => setTab('pair')}>
          <Sparkles size={14} /> 4. Direct Image-Pair Benchmark
        </button>
      </div>

      <div className="panel algo-bar">
        <div className="algo-bar-title">
          <span className="eyebrow">ACTIVE MATCHERS</span>
          <label className="clahe-toggle">
            <input type="checkbox" checked={useClahe} onChange={(e) => setUseClahe(e.target.checked)} />
            CLAHE illumination normalization + Sub-pixel refinement
          </label>
        </div>
        <div className="algo-chips">
          {(health?.algorithms ?? [
            { id: 'superpoint_lightglue', label: 'SuperPoint + LightGlue (Deep)', is_deep_learning: true, available: true, backend: 'lightglue' },
            { id: 'loftr', label: 'LoFTR Transformer (Deep)', is_deep_learning: true, available: true, backend: 'kornia_loftr' },
            { id: 'sift_magsac', label: 'SIFT + USAC_MAGSAC', is_deep_learning: false, available: true, backend: 'opencv' },
            { id: 'akaze_magsac', label: 'AKAZE / ORB + USAC_MAGSAC', is_deep_learning: false, available: true, backend: 'opencv' },
          ]).map((a) => (
            <button
              key={a.id}
              className={`algo-chip ${selectedAlgos.includes(a.id) ? 'selected' : ''} ${a.is_deep_learning ? 'dl' : 'cl'}`}
              disabled={!a.available}
              onClick={() => toggleAlgo(a.id)}
            >
              <span className="chip-badge">{a.is_deep_learning ? 'DL' : 'CV'}</span>
              {a.label}
            </button>
          ))}
        </div>
      </div>

      {statusMsg && (
        <div className="status-toast info">
          {busy ? <Orbit size={15} className="spin" /> : <CheckCircle2 size={15} />}
          <span>{statusMsg}</span>
        </div>
      )}
      {errorMsg && (
        <div className="status-toast error">
          <AlertTriangle size={15} />
          <span>{errorMsg}</span>
        </div>
      )}

      {/* ── TAB 1: SAME-LOCATION ALL SATELLITES ── */}
      {tab === 'unified' && (
        <div>
          <div className="search-layout">
            <div className="panel search-card">
              <span className="eyebrow">UNIFIED COORDINATE QUERY (SAME BBOX ACROSS ALL MISSIONS)</span>
              <h2>Enter a lunar coordinate</h2>
              <div className="form-grid">
                <label>Latitude (−90° to +90°)
                  <input value={queryLat} onChange={(e) => setQueryLat(e.target.value)} />
                </label>
                <label>Longitude (−180° to +180°)
                  <input value={queryLon} onChange={(e) => setQueryLon(e.target.value)} />
                </label>
                <label>Search radius (deg)
                  <input value={queryRadius} onChange={(e) => setQueryRadius(e.target.value)} />
                </label>
                <label>H3 resolution / k-ring
                  <div style={{ display: 'flex', gap: 8 }}>
                    <select value={h3Res} onChange={(e) => setH3Res(e.target.value)} style={{ flex: 1 }}>
                      <option value="4">Res 4</option>
                      <option value="5">Res 5</option>
                      <option value="6">Res 6</option>
                      <option value="7">Res 7</option>
                      <option value="8">Res 8</option>
                    </select>
                    <select value={kRing} onChange={(e) => setKRing(e.target.value)} style={{ width: 82 }}>
                      <option value="0">k=0</option>
                      <option value="1">k=1</option>
                      <option value="2">k=2</option>
                      <option value="3">k=3</option>
                    </select>
                  </div>
                </label>
              </div>
              {ch2Products.length > 0 && (
                <label style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 12, fontSize: 10, fontFamily: 'DM Mono', color: '#8c9bad' }}>
                  Active Chandrayaan-2 source (for 1-click matching)
                  <select value={selectedCh2Id} onChange={(e) => setSelectedCh2Id(e.target.value)}>
                    {ch2Products.map((p) => (
                      <option key={p.id} value={p.id}>{p.instrument} · {p.product_id}</option>
                    ))}
                  </select>
                </label>
              )}
              <div className="btn-row">
                <button className="primary-button" disabled={busy} onClick={() => handleUnifiedQuery()}>
                  <Search size={15} /> Query All Databases at Once
                </button>
                {selectedCh2Id && (
                  <button className="secondary-button" disabled={busy} onClick={() => handleMatchAgainstRef('wms_context')}>
                    <Sparkles size={14} /> Match CH2 vs WAC Tile
                  </button>
                )}
              </div>
              <div style={{ marginTop: 18 }}>
                <span className="eyebrow">PUBLISHED LUNAR TARGETS</span>
                <div className="ref-coord-list">
                  {referenceSites.map((s) => (
                    <button
                      key={s.id}
                      className="ref-coord-chip"
                      onClick={() => {
                        setQueryLat(String(s.coordinates.latitude));
                        setQueryLon(String(s.coordinates.longitude));
                        handleUnifiedQuery(s.coordinates.latitude, s.coordinates.longitude);
                      }}
                    >
                      <b>{s.name}</b>
                      <span>{formatCoord(s.coordinates.latitude, true)} · {formatCoord(s.coordinates.longitude)}</span>
                    </button>
                  ))}
                </div>
              </div>
            </div>

            <div className="panel">
              <div className="panel-head" style={{ marginBottom: 12 }}>
                <span><Hexagon size={15} /> H3 HEXAGONAL SPATIAL INDEX</span>
                <span className="status-pill">{unified ? `${unified.h3_query_ms} ms` : 'READY'}</span>
              </div>
              {unified ? (
                <>
                  <H3HexMap h3={unified.h3} bgImageUrl={resolveFileUrl(unified.satellites.same_location_maps.cached_wac_preview_url)} />
                  <div className="h3-multires">
                    <span>res 4: <b>{unified.h3.multi_res?.h3_res4 ?? '—'}</b></span>
                    <span>res 6: <b>{unified.h3.multi_res?.h3_res6 ?? '—'}</b></span>
                    <span>res 8: <b>{unified.h3.multi_res?.h3_res8 ?? '—'}</b></span>
                  </div>
                </>
              ) : (
                <div className="empty-inline">
                  <b>Click &ldquo;Query All Databases at Once&rdquo;</b>
                  <span>
                    Displays the exact H3 center hexagon + k-ring neighbor cells overlaid on the live
                    USGS LROC WAC lunar mosaic for that coordinate, and retrieves all matching
                    Chandrayaan-2, LRO-NAC, and Kaguya scenes together.
                  </span>
                </div>
              )}
            </div>
          </div>

          {unified && (
            <>
              {/* Dataset coverage audit bar */}
              {unified.datasets_status && (
                <div className="panel" style={{ marginTop: 16 }}>
                  <div className="panel-head" style={{ marginBottom: 10 }}>
                    <span><Database size={14} /> DATASETS CALLED STATUS</span>
                    <span className="muted">{unified.total_query_ms} ms total</span>
                  </div>
                  <div className="dataset-audit-grid">
                    {unified.datasets_status.map((d) => (
                      <div key={d.name} className="lroc-card">
                        <div className="lroc-head">
                          <div>
                            <b style={{ fontSize: 11 }}>{d.name}</b>
                            <small>{d.detail}</small>
                          </div>
                          <span className={d.status === 'live' || d.status === 'loaded' ? 'tag-dl' : 'tag-cl'}>
                            {d.status === 'live' ? `LIVE (${d.count})` : d.status === 'loaded' ? `READY (${d.count})` : d.status === 'polar_warning' ? 'POLAR WARN' : 'NEEDS DATA'}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Synchronized exact same-bbox maps from multiple missions */}
              <div className="panel" style={{ marginTop: 16 }}>
                <div className="panel-head" style={{ marginBottom: 12 }}>
                  <span><Layers size={15} /> EXACT SAME LOCATION ACROSS SATELLITES ({formatCoord(unified.location.latitude, true)}, {formatCoord(unified.location.longitude)})</span>
                  <span className="muted">Aspect-corrected BBOX: {unified.bbox.min_lat.toFixed(3)}..{unified.bbox.max_lat.toFixed(3)}, {unified.bbox.min_lon.toFixed(3)}..{unified.bbox.max_lon.toFixed(3)}</span>
                </div>
                {unified.satellites.same_location_maps.polar_warning && (
                  <div className="status-toast error" style={{ marginBottom: 12 }}>
                    <AlertTriangle size={14} />
                    <span>{unified.satellites.same_location_maps.polar_warning}</span>
                  </div>
                )}
                <div className="same-loc-grid">
                  <div className="same-loc-card">
                    <img src={unified.satellites.same_location_maps.lroc_wac_url} alt="NASA LROC WAC" loading="lazy" />
                    <div><b>NASA LROC WAC</b><small>Global Optical Mosaic (~100 m/px)</small></div>
                  </div>
                  <div className="same-loc-card">
                    <img src={unified.satellites.same_location_maps.kaguya_tc_ortho_url} alt="JAXA Kaguya TC Ortho" loading="lazy" />
                    <div><b>JAXA SELENE / Kaguya TC</b><small>Terrain Camera Ortho Mosaic (10 m/px)</small></div>
                  </div>
                  <div className="same-loc-card">
                    <img src={unified.satellites.same_location_maps.lola_kaguya_shade_url} alt={unified.satellites.same_location_maps.dem_layer_label ?? 'LOLA DEM'} loading="lazy" />
                    <div><b>{unified.satellites.same_location_maps.dem_layer_label ?? 'LOLA Shaded Relief'}</b><small>Topography ({unified.satellites.same_location_maps.dem_layer ?? 'LOLA_bw'})</small></div>
                  </div>
                </div>
              </div>

              {/* Three satellite product lists side-by-side */}
              <div className="sat-three-grid">
                <div className="panel">
                  <div className="panel-head" style={{ marginBottom: 10 }}>
                    <span><Orbit size={14} /> CHANDRAYAAN-2 (ISRO)</span>
                    <span className="tag-live">{unified.satellites.chandrayaan2.local_count} local</span>
                  </div>
                  <p className="muted" style={{ fontSize: 10, lineHeight: 1.5, marginBottom: 10 }}>
                    {unified.satellites.chandrayaan2.pradan_live.message}
                  </p>
                  {unified.satellites.chandrayaan2.local_products.map((p) => (
                    <div className="lroc-card" key={p.id} style={{ marginBottom: 8 }}>
                      <b>{p.instrument} · {p.product_id}</b>
                      <small style={{ display: 'block', color: '#8091a4', fontSize: 10 }}>GSD {p.gsd_m ?? '?'} m/px · H3 {p.h3_res6 ?? '—'}</small>
                    </div>
                  ))}
                  {unified.satellites.chandrayaan2.pradan_live.products.map((p, idx) => (
                    <div className="lroc-card" key={idx} style={{ marginBottom: 8 }}>
                      <b>{p.instrument} · {p.product_id}</b>
                      <a className="text-button" href={p.download_url} target="_blank" rel="noreferrer">
                        Open in PRADAN <ExternalLink size={11} />
                      </a>
                    </div>
                  ))}
                  <div className="btn-row" style={{ marginTop: 10 }}>
                    {!import.meta.env.PROD && (
                      <button className="secondary-button small" onClick={() => setTab('accounts')}>
                        <KeyRound size={12} /> {pradanAccount?.session_active ? 'PRADAN Connected' : 'Login PRADAN'}
                      </button>
                    )}
                    <a className="text-button" href="https://chmapbrowse.issdc.gov.in/" target="_blank" rel="noreferrer">
                      CHMAP Browse <ExternalLink size={11} />
                    </a>
                  </div>
                </div>

                <div className="panel">
                  <div className="panel-head" style={{ marginBottom: 10 }}>
                    <span><Orbit size={14} /> LRO-NAC (NASA PDS ODE)</span>
                    <span className="tag-live">{unified.satellites.lro_nac.count} live</span>
                  </div>
                  <div className="lroc-list">
                    {unified.satellites.lro_nac.products.map((p) => (
                      <div className="lroc-card" key={p.id}>
                        <div className="lroc-head">
                          <div>
                            <b>{p.pds_id}</b>
                            <small>{p.resolution_m ?? '?'} m/px · Sun {p.sun_elevation ?? '—'}°</small>
                          </div>
                        </div>
                        <div className="lroc-actions" style={{ marginTop: 8 }}>
                          <button
                            className="primary-button small"
                            disabled={busy || !selectedCh2Id}
                            onClick={() => handleMatchAgainstRef('lroc_nac', p.id)}
                          >
                            <Sparkles size={12} /> Match CH2
                          </button>
                          {p.browse_url && (
                            <a className="text-button" href={p.browse_url} target="_blank" rel="noreferrer">
                              Browse <ExternalLink size={11} />
                            </a>
                          )}
                        </div>
                      </div>
                    ))}
                    {unified.satellites.lro_nac.count === 0 && (
                      <div className="empty-inline"><span>No LRO-NAC frames in this bbox. Try widening radius.</span></div>
                    )}
                  </div>
                </div>

                <div className="panel">
                  <div className="panel-head" style={{ marginBottom: 10 }}>
                    <span><Orbit size={14} /> SELENE / KAGUYA (JAXA)</span>
                    <span className="tag-live">{unified.satellites.kaguya_tc.count} live</span>
                  </div>
                  <div className="lroc-list">
                    {unified.satellites.kaguya_tc.products.map((k) => (
                      <div className="lroc-card" key={k.id}>
                        <div className="lroc-head">
                          <div>
                            <b>{k.stac_id.slice(0, 34)}</b>
                            <small>{k.collection_id} · {k.resolution_m ?? 10} m/px</small>
                          </div>
                        </div>
                        <div className="lroc-actions" style={{ marginTop: 8 }}>
                          <button
                            className="primary-button small"
                            disabled={busy || !selectedCh2Id}
                            onClick={() => handleMatchAgainstRef('kaguya_tc', k.id)}
                          >
                            <Sparkles size={12} /> Match CH2
                          </button>
                          {k.thumbnail_url && (
                            <a className="text-button" href={k.thumbnail_url} target="_blank" rel="noreferrer">
                              Preview <ExternalLink size={11} />
                            </a>
                          )}
                        </div>
                      </div>
                    ))}
                    {unified.satellites.kaguya_tc.count === 0 && (
                      <div className="empty-inline"><span>No Kaguya STAC items in this bbox.</span></div>
                    )}
                  </div>
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {/* ── TAB 2: DIRECT ARCHIVE LOGIN ACCOUNTS (PPT SLIDE 6) ── */}
      {!import.meta.env.PROD && tab === 'accounts' && (
        <div className="search-layout">
          <div className="panel search-card">
            <span className="eyebrow">ISRO PRADAN DIRECT SESSION LOGIN</span>
            <h2>Sign in with your own Chandrayaan-2 account</h2>
            <p className="muted">
              Credentials are sent only to your local FastAPI server to establish an{' '}
              <b>in-memory</b> session with <code>pradan.issdc.gov.in</code>. Passwords are{' '}
              <b>never saved</b> to disk, database, or browser storage. If PRADAN displays a
              CAPTCHA or OTP, complete login in your browser and attach the session cookie below.
            </p>
            {pradanAccount?.session_active ? (
              <div className="status-toast info" style={{ marginTop: 14 }}>
                <ShieldCheck size={16} />
                <span>{pradanAccount.message}</span>
                <button className="secondary-button small" style={{ marginLeft: 'auto' }} onClick={handlePradanLogout}>
                  <LogOut size={13} /> Sign out
                </button>
              </div>
            ) : (
              <>
                <div className="form-grid">
                  <label>PRADAN Username / Email
                    <input value={pradanUser} onChange={(e) => setPradanUser(e.target.value)} autoComplete="username" />
                  </label>
                  <label>Password
                    <input type="password" value={pradanPass} onChange={(e) => setPradanPass(e.target.value)} autoComplete="current-password" />
                  </label>
                </div>
                <div className="btn-row">
                  <button className="primary-button" disabled={busy || !pradanUser || !pradanPass} onClick={handlePradanLogin}>
                    <KeyRound size={15} /> Connect to PRADAN
                  </button>
                  <a className="secondary-button" href="https://pradan.issdc.gov.in/ch2/" target="_blank" rel="noreferrer">
                    Open Official PRADAN <ExternalLink size={14} />
                  </a>
                </div>
              </>
            )}

            <div className="or-divider"><span>or attach browser session cookie (for SSO / CAPTCHA)</span></div>
            <div className="form-grid">
              <label>Session label
                <input value={cookieLabel} onChange={(e) => setCookieLabel(e.target.value)} />
              </label>
              <label>Cookie header (kept in backend RAM only)
                <input type="password" value={pradanCookie} onChange={(e) => setPradanCookie(e.target.value)} placeholder="JSESSIONID=..." />
              </label>
            </div>
            <button className="secondary-button" style={{ marginTop: 12 }} disabled={busy || !pradanCookie.trim()} onClick={handleAttachCookie}>
              <ShieldCheck size={14} /> Attach Browser Session
            </button>
          </div>

          <div className="panel">
            <div className="panel-head" style={{ marginBottom: 14 }}>
              <span><Database size={15} /> PPT REFERENCE PORTALS STATUS</span>
            </div>
            {(health?.accounts?.portals ?? []).map((p) => (
              <div className="lroc-card" key={p.id} style={{ marginBottom: 10 }}>
                <div className="lroc-head">
                  <div>
                    <b>{p.label}</b>
                    <small>{p.agency} · {p.message}</small>
                  </div>
                  <span className={p.authenticated ? 'tag-dl' : 'tag-cl'}>
                    {p.auth_required ? (p.session_active ? 'LOGGED IN' : 'LOGIN REQ') : 'PUBLIC LIVE'}
                  </span>
                </div>
                <div className="lroc-actions" style={{ marginTop: 8, flexWrap: 'wrap' }}>
                  {p.endpoints.map((ep) => (
                    <a key={ep} className="text-button" href={ep} target="_blank" rel="noreferrer">
                      {ep.replace('https://', '').replace(/\/$/, '')} <ExternalLink size={11} />
                    </a>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ── TAB 3: INGEST CH2 PDS4 DATA ── */}
      {tab === 'ingest' && (
        <div className="search-layout">
          <div className="panel search-card">
            <span className="eyebrow">UPLOAD FROM ISRO PRADAN / CHMAP</span>
            <h2>Add a real Chandrayaan-2 product</h2>
            <p className="muted">
              Supports PDS4 <code>.zip</code> bundles, detached <code>.xml</code> +{' '}
              <code>.img/.qub/.tif</code> pairs, or exported GeoTIFF / PNG / JPG scenes. Every
              product is automatically indexed into H3 (res 4/6/8) and PostGIS/SQLite.
            </p>
            <div className="form-grid">
              <label>Instrument
                <select value={instrument} onChange={(e) => setInstrument(e.target.value)}>
                  <option value="OHRC">OHRC (~0.28 m/px)</option>
                  <option value="TMC-2">TMC-2 (~5 m/px)</option>
                  <option value="IIRS">IIRS (~80 m/px hyperspectral)</option>
                </select>
              </label>
              <label>GSD override (m/px, optional)
                <input value={gsdOverride} onChange={(e) => setGsdOverride(e.target.value)} placeholder="auto from PDS4 XML" />
              </label>
              <label>Center Latitude (optional)
                <input value={latOverride} onChange={(e) => setLatOverride(e.target.value)} placeholder="auto from XML/GeoTIFF" />
              </label>
              <label>Center Longitude (optional)
                <input value={lonOverride} onChange={(e) => setLonOverride(e.target.value)} placeholder="auto from XML/GeoTIFF" />
              </label>
            </div>
            <div className="upload-row">
              <label className="upload-box compact">
                <Upload size={18} />
                <b>{dataFile ? dataFile.name : 'Data file (.zip / .img / .qub / .tif / .png / .jpg)'}</b>
                <span>Required</span>
                <input type="file" accept=".zip,.img,.qub,.raw,.tif,.tiff,.jp2,.png,.jpg,.jpeg" onChange={(e) => setDataFile(e.target.files?.[0] ?? null)} />
              </label>
              <label className="upload-box compact">
                <FileText size={18} />
                <b>{labelFile ? labelFile.name : 'PDS4 XML label (.xml)'}</b>
                <span>Optional if ZIP or GeoTIFF</span>
                <input type="file" accept=".xml" onChange={(e) => setLabelFile(e.target.files?.[0] ?? null)} />
              </label>
            </div>
            {instrument === 'IIRS' && (
              <label className="upload-box compact" style={{ marginTop: 12, minHeight: 72 }}>
                <Activity size={16} />
                <b>{csvFile ? csvFile.name : 'Optional IIRS reflectance CSV (wavelength, reflectance)'}</b>
                <input type="file" accept=".csv" onChange={(e) => setCsvFile(e.target.files?.[0] ?? null)} />
              </label>
            )}
            <div className="btn-row">
              <button className="primary-button" disabled={!dataFile || busy} onClick={handleUploadCh2}>
                <Upload size={15} /> Parse &amp; H3-Index Product
              </button>
              <button className="secondary-button" disabled={busy} onClick={handleScanLocal}>
                <FolderSearch size={15} /> Scan backend/data/ch2/
              </button>
            </div>
          </div>

          <div className="panel guide-panel">
            <span className="eyebrow">POSTGRESQL / POSTGIS + H3</span>
            <h3>How the database works</h3>
            <ol className="guide-list">
              <li>Each ingested CH2, LRO-NAC, and Kaguya product stores its exact lat/lon, solar angles, GSD, and <b>H3 cells (res 4, 6, 8)</b>.</li>
              <li>Running locally works out of the box on SQLite fallback; for full PostGIS geometry indexes, start <code>docker compose up -d</code> and set <code>DATABASE_URL=postgresql://chandra:chandra_dev_password@localhost:5432/chandra_lens</code>.</li>
              <li>Every completed match automatically logs its real keypoint features into <code>training_samples</code> so the adaptive PyTorch model gets smarter with every scene you ingest.</li>
            </ol>
          </div>
        </div>
      )}

      {/* ── TAB 4: DIRECT IMAGE-PAIR BENCHMARK ── */}
      {tab === 'pair' && (
        <div className="panel search-card" style={{ maxWidth: 880 }}>
          <span className="eyebrow">DIRECT CROSS-MISSION BENCHMARK</span>
          <h2>Compare Chandrayaan-2 vs LRO-NAC / Kaguya</h2>
          <p className="muted">
            Executes <b>SuperPoint + LightGlue</b>, <b>LoFTR</b>, <b>SIFT</b>, and{' '}
            <b>AKAZE/ORB</b> with RANSAC/USAC_MAGSAC, spatially uniform selection, sub-pixel
            refinement, warped image registration, and logs real keypoints into the training pool.
          </p>
          <div className="form-grid" style={{ gridTemplateColumns: 'repeat(3, 1fr)' }}>
            <label>CH2 Instrument
              <select value={pairInst} onChange={(e) => setPairInst(e.target.value)}>
                <option value="OHRC">OHRC</option>
                <option value="TMC-2">TMC-2</option>
                <option value="IIRS">IIRS</option>
              </select>
            </label>
            <label>Reference Label
              <input value={pairRefName} onChange={(e) => setPairRefName(e.target.value)} />
            </label>
            <label>Reference GSD (m/px)
              <input value={pairRefGsd} onChange={(e) => setPairRefGsd(e.target.value)} />
            </label>
          </div>
          <div className="upload-row">
            <label className="upload-box compact">
              <Upload size={20} />
              <b>{pairCh2File ? pairCh2File.name : 'Chandrayaan-2 image (OHRC / TMC-2 / IIRS)'}</b>
              <span>PNG, JPG, TIFF, GeoTIFF, IMG</span>
              <input type="file" accept=".png,.jpg,.jpeg,.tif,.tiff,.img,.jp2" onChange={(e) => setPairCh2File(e.target.files?.[0] ?? null)} />
            </label>
            <label className="upload-box compact">
              <Upload size={20} />
              <b>{pairRefFile ? pairRefFile.name : 'Reference image (LRO-NAC / Kaguya TC)'}</b>
              <span>PNG, JPG, TIFF, GeoTIFF, IMG</span>
              <input type="file" accept=".png,.jpg,.jpeg,.tif,.tiff,.img,.jp2" onChange={(e) => setPairRefFile(e.target.files?.[0] ?? null)} />
            </label>
          </div>
          <div className="btn-row">
            <button className="primary-button" disabled={!pairCh2File || !pairRefFile || busy} onClick={handlePairMatch}>
              <Sparkles size={15} /> Run Full Pipeline ({selectedAlgos.length} models)
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

/* ─────────────────────────── Results ─────────────────────────── */

function ResultsPage({
  runs,
  activeRun,
  onSelectRun,
  ch2Products,
  onRefresh,
}: {
  runs: MatchRun[];
  activeRun: MatchRun | null;
  onSelectRun: (id: string) => void;
  ch2Products: Ch2Product[];
  onRefresh: () => Promise<void>;
}) {
  const [showInliers, setShowInliers] = useState(true);
  const [showOutliers, setShowOutliers] = useState(false);
  const [fbMsg, setFbMsg] = useState<string | null>(null);

  if (!activeRun) {
    return (
      <div className="container">
        <PageTitle eyebrow="MATCH RESULTS" title="No real match runs yet" />
        <div className="panel empty-state">
          <Sparkles size={32} />
          <h2>Run your first Chandrayaan-2 × LRO-NAC / Kaguya benchmark</h2>
          <Link to="/search" className="primary-button">Open Query &amp; Match <ArrowRight size={15} /></Link>
        </div>
      </div>
    );
  }

  const handleFeedback = async (verdict: 'confirmed' | 'rejected') => {
    const res = await submitMatchFeedback(activeRun.id, verdict);
    setFbMsg(`Marked ${verdict.toUpperCase()} — ${res.updated_samples} keypoint samples weighted for next model training.`);
    await onRefresh();
  };

  const iirsProduct = ch2Products.find((p) => p.instrument === 'IIRS' && p.spectral?.available) ??
    ch2Products.find((p) => p.instrument === 'IIRS') ?? null;

  return (
    <div className="container">
      <PageTitle eyebrow="VERIFIED MATCH RESULTS" title={activeRun.site_name}>
        <div className="location-chip">
          <Globe2 size={14} /> {formatCoord(activeRun.lat, true)} · {formatCoord(activeRun.lon)}
          {activeRun.h3_res6 && <> · H3 {activeRun.h3_res6}</>}
        </div>
      </PageTitle>

      <div className="result-summary">
        <div>
          <span className="eyebrow">
            {activeRun.is_deep_learning ? 'DEEP LEARNING MATCHER' : 'CLASSICAL BASELINE'} · {activeRun.preprocessing}
          </span>
          <h2>
            {activeRun.model_label}{' '}
            <span className={activeRun.status === 'completed' ? 'verified' : 'failed-tag'}>
              {activeRun.status === 'completed' ? '✓ computed' : '✕ failed'}
            </span>
          </h2>
          <p className="muted">
            {activeRun.inlier_matches} / {activeRun.raw_matches} inliers ({activeRun.inlier_ratio}%)
            {activeRun.uniform_matches != null ? ` · ${activeRun.uniform_matches} uniform` : ''}
            {activeRun.rmse_before_refine_px != null && activeRun.rmse_px != null
              ? ` · RMSE ${activeRun.rmse_before_refine_px} → ${activeRun.rmse_px} px (sub-pixel)`
              : activeRun.rmse_px != null ? ` · RMSE ${activeRun.rmse_px} px` : ''}
            {activeRun.rmse_m != null ? ` (${activeRun.rmse_m} m)` : ''}
          </p>
          <div className="btn-row" style={{ marginTop: 12 }}>
            <button className="secondary-button small" onClick={() => handleFeedback('confirmed')}>
              <ThumbsUp size={13} /> Confirm Match (Train +)
            </button>
            <button className="secondary-button small" onClick={() => handleFeedback('rejected')}>
              <ThumbsDown size={13} /> Reject Match (Hard Neg)
            </button>
            {activeRun.adaptive_score != null && (
              <span className="tag-dl" style={{ alignSelf: 'center' }}>
                Adaptive ML: {activeRun.adaptive_score}%
              </span>
            )}
          </div>
          {fbMsg && <small className="teal" style={{ display: 'block', marginTop: 8 }}>{fbMsg}</small>}
        </div>
        <div className="confidence-score">
          <div className="score-ring" style={{ '--score': `${activeRun.confidence * 3.6}deg` } as React.CSSProperties}>
            <b>{activeRun.confidence}%</b>
          </div>
          <div>
            <span className="eyebrow">CALIBRATED SCORE</span>
            <strong>{activeRun.inlier_matches >= 25 ? 'Strong geometry' : activeRun.inlier_matches >= 8 ? 'Moderate' : 'Weak / sparse'}</strong>
            <small>{activeRun.coverage_score}% spatial spread</small>
          </div>
        </div>
      </div>

      <div className="panel" style={{ marginBottom: 16 }}>
        <div className="panel-head" style={{ marginBottom: 12 }}>
          <span><BarChart3 size={15} /> MODEL BENCHMARK LEADERBOARD ({runs.length})</span>
          <div style={{ display: 'flex', gap: 10 }}>
            <Link to="/compare" className="secondary-button small">Registered Overlay</Link>
            <Link to="/dossier" className="primary-button small">Generate Dossier</Link>
          </div>
        </div>
        <div className="table-scroll">
          <table className="bench-table">
            <thead>
              <tr>
                <th>Model</th>
                <th>Type</th>
                <th>Inliers / Raw</th>
                <th>Uniform</th>
                <th>Pre → Refined px</th>
                <th>RMSE (m)</th>
                <th>Spread</th>
                <th>ML Score</th>
                <th>Score</th>
              </tr>
            </thead>
            <tbody>
              {[...runs].sort((a, b) => b.confidence - a.confidence).map((r) => (
                <tr key={r.id} className={r.id === activeRun.id ? 'active-row' : ''} onClick={() => onSelectRun(r.id)}>
                  <td><b>{r.model_label}</b></td>
                  <td><span className={r.is_deep_learning ? 'tag-dl' : 'tag-cl'}>{r.is_deep_learning ? 'DL' : 'CV'}</span></td>
                  <td><b>{r.inlier_matches}</b> / {r.raw_matches}</td>
                  <td>{r.uniform_matches ?? '—'}</td>
                  <td>{r.rmse_before_refine_px != null && r.rmse_px != null ? `${r.rmse_before_refine_px} → ${r.rmse_px}` : r.rmse_px ?? '—'}</td>
                  <td>{r.rmse_m ?? '—'}</td>
                  <td>{r.coverage_score}%</td>
                  <td>{r.adaptive_score != null ? `${r.adaptive_score}%` : '—'}</td>
                  <td className="teal"><b>{r.confidence}%</b></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="panel" style={{ marginBottom: 16 }}>
        <div className="panel-head" style={{ marginBottom: 12 }}>
          <span><Sparkles size={15} /> REAL FEATURE CORRESPONDENCE MAP</span>
          <div className="toggle-group">
            <label><input type="checkbox" checked={showInliers} onChange={(e) => setShowInliers(e.target.checked)} /> Inliers</label>
            <label><input type="checkbox" checked={showOutliers} onChange={(e) => setShowOutliers(e.target.checked)} /> Outliers</label>
          </div>
        </div>
        <MatchCanvas run={activeRun} showInliers={showInliers} showOutliers={showOutliers} />
      </div>

      <div className="results-lower">
        <div className="panel">
          <div className="panel-head" style={{ marginBottom: 12 }}>
            <span><Layers size={15} /> REGISTERED IMAGE OVERLAY</span>
            <span className="status-pill">CYAN = CH2 · RED = REF</span>
          </div>
          {activeRun.registered_preview_url ? (
            <img
              src={resolveFileUrl(activeRun.registered_preview_url)}
              alt="Registered overlay"
              style={{ width: '100%', borderRadius: 6, border: '1px solid #263442' }}
            />
          ) : (
            <div className="empty-inline"><span>Not enough verified inliers to warp source onto reference.</span></div>
          )}
        </div>

        <div className="panel">
          <div className="panel-head" style={{ marginBottom: 10 }}>
            <span><Activity size={15} /> IIRS SPECTRAL SIGNATURE (0.8–5.0 µm)</span>
            <span className="status-pill">{iirsProduct?.spectral?.available ? 'REAL CUBE' : 'AWAITING IIRS'}</span>
          </div>
          <SpectralChart product={iirsProduct} />
        </div>
      </div>
    </div>
  );
}

/* ─────────────────────────── Compare ─────────────────────────── */

function ComparePage({
  runs,
  activeRun,
  onSelectRun,
}: {
  runs: MatchRun[];
  activeRun: MatchRun | null;
  onSelectRun: (id: string) => void;
}) {
  const [split, setSplit] = useState(50);
  const [mode, setMode] = useState<'sidebyside' | 'overlay' | 'registered'>('registered');
  const [showInliers, setShowInliers] = useState(true);
  const [showOutliers, setShowOutliers] = useState(false);

  if (!activeRun) {
    return (
      <div className="container">
        <PageTitle eyebrow="VISUAL ANALYSIS" title="Compare observations" />
        <div className="panel empty-state">
          <p className="muted">No active match run yet. Run a benchmark in Query &amp; Match first.</p>
          <Link to="/search" className="primary-button">Query &amp; Match</Link>
        </div>
      </div>
    );
  }

  return (
    <div className="container">
      <PageTitle eyebrow="VISUAL ANALYSIS" title="Registered Image & Alignment Compare">
        <span className="title-status"><Activity size={14} /> Step 08 output</span>
      </PageTitle>

      <div className="compare-controls">
        <label>Active matcher run
          <select value={activeRun.id} onChange={(e) => onSelectRun(e.target.value)}>
            {runs.map((r) => (
              <option key={r.id} value={r.id}>{r.model_label} · {r.inlier_matches} inliers ({r.confidence}%)</option>
            ))}
          </select>
        </label>
        <div className="tab-strip compact">
          <button className={mode === 'registered' ? 'active' : ''} onClick={() => setMode('registered')}>Warped overlay</button>
          <button className={mode === 'sidebyside' ? 'active' : ''} onClick={() => setMode('sidebyside')}>Tie-point lines</button>
          <button className={mode === 'overlay' ? 'active' : ''} onClick={() => setMode('overlay')}>Swipe split</button>
        </div>
        {mode === 'sidebyside' && (
          <div className="toggle-group" style={{ marginLeft: 'auto' }}>
            <label><input type="checkbox" checked={showInliers} onChange={(e) => setShowInliers(e.target.checked)} /> Inliers</label>
            <label><input type="checkbox" checked={showOutliers} onChange={(e) => setShowOutliers(e.target.checked)} /> Outliers</label>
          </div>
        )}
        {mode === 'overlay' && (
          <label className="opacity">Swipe split
            <input type="range" min={0} max={100} value={split} onChange={(e) => setSplit(Number(e.target.value))} />
            <b>{split}%</b>
          </label>
        )}
      </div>

      {mode === 'registered' ? (
        <div className="panel" style={{ textAlign: 'center' }}>
          {activeRun.registered_preview_url ? (
            <>
              <img
                src={resolveFileUrl(activeRun.registered_preview_url)}
                alt="Warped registration"
                style={{ maxWidth: '100%', maxHeight: 460, borderRadius: 6 }}
              />
              <p className="muted" style={{ marginTop: 10 }}>
                Cyan = warped Chandrayaan-2 source · Red/Amber = reference frame · Neutral gray = pixel-aligned terrain.
              </p>
            </>
          ) : (
            <div className="empty-inline"><span>No homography overlay generated (fewer than 4 inliers).</span></div>
          )}
        </div>
      ) : mode === 'sidebyside' ? (
        <div className="panel">
          <MatchCanvas run={activeRun} showInliers={showInliers} showOutliers={showOutliers} maxLines={160} />
        </div>
      ) : (
        <div className="compare-stage">
          <div className="compare-image right" style={{ backgroundImage: `url(${resolveFileUrl(activeRun.ref_preview_url)})`, opacity: 1 }}>
            <span>REF · {activeRun.ref_label}</span>
          </div>
          <div className="compare-image left" style={{ backgroundImage: `url(${resolveFileUrl(activeRun.ch2_preview_url)})`, width: `${split}%` }}>
            <span>CH2 · {activeRun.site_name}</span>
          </div>
          <div className="compare-divider" style={{ left: `${split}%` }}><i>↔</i></div>
        </div>
      )}

      <div className="compare-footer">
        <div><span className="eyebrow">INLIERS / UNIFORM</span><b>{activeRun.inlier_matches} <small>/ {activeRun.uniform_matches ?? 0} uniform</small></b></div>
        <div><span className="eyebrow">RMSE (SUB-PIXEL)</span><b>{activeRun.rmse_px ?? '—'} px <small>{activeRun.rmse_m != null ? `(${activeRun.rmse_m} m)` : ''}</small></b></div>
        <div><span className="eyebrow">CALIBRATED SCORE</span><b className="teal">{activeRun.confidence}%</b></div>
        <Link to="/dossier" className="primary-button">Generate site dossier <FileText size={15} /></Link>
      </div>
    </div>
  );
}

/* ─────────────────────────── Archive ─────────────────────────── */

function ArchivePage({
  ch2Products,
  onRefresh,
  onGoMatch,
}: {
  ch2Products: Ch2Product[];
  onRefresh: () => Promise<void>;
  onGoMatch: () => void;
}) {
  const [filter, setFilter] = useState<'ALL' | 'OHRC' | 'TMC-2' | 'IIRS'>('ALL');
  const filtered = filter === 'ALL' ? ch2Products : ch2Products.filter((p) => p.instrument.toUpperCase() === filter);

  const handleDelete = async (id: string) => {
    await deleteCh2Product(id);
    await onRefresh();
  };

  return (
    <div className="container">
      <PageTitle eyebrow="LOCAL CHANDRAYAAN-2 ARCHIVE" title="H3-Indexed Products">
        <div className="tab-strip compact">
          {(['ALL', 'OHRC', 'TMC-2', 'IIRS'] as const).map((f) => (
            <button key={f} className={filter === f ? 'active' : ''} onClick={() => setFilter(f)}>{f}</button>
          ))}
        </div>
      </PageTitle>

      {filtered.length === 0 ? (
        <div className="panel empty-state">
          <Database size={32} />
          <h2>No Chandrayaan-2 {filter === 'ALL' ? '' : filter} products indexed yet</h2>
          <p className="muted">Sign in to PRADAN or upload your OHRC, TMC-2, or IIRS PDS4 bundles to populate the H3 geospatial index.</p>
          <button className="primary-button" onClick={onGoMatch}>Open Query &amp; Match <ArrowRight size={15} /></button>
        </div>
      ) : (
        <div className="sites-grid">
          {filtered.map((p) => (
            <div className="site-card" key={p.id}>
              <div className="site-card-image" style={{ backgroundImage: `url(${resolveFileUrl(p.preview_url)})` }}>
                <span className="site-confidence">{p.instrument} · {p.gsd_m ?? '?'} m/px</span>
              </div>
              <div className="site-card-body">
                <span className="eyebrow">H3 {p.h3_res6 ?? 'UNINDEXED'}</span>
                <h3>{p.product_id}</h3>
                <p>{p.width && p.height ? `${p.width}×${p.height} px · ${p.bands ?? 1} band(s)` : p.filename}</p>
                <div className="site-card-meta">
                  <span>{formatCoord(p.center_lat, true)} · {formatCoord(p.center_lon)}</span>
                  <button className="icon-danger" title="Remove" onClick={() => handleDelete(p.id)}><Trash2 size={14} /></button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/* ─────────────────────────── Missions ─────────────────────────── */

function MissionsPage({ health }: { health: HealthInfo | null }) {
  return (
    <div className="container">
      <PageTitle eyebrow="ARCHIVE SOURCES (PPT SLIDE 6)" title="Sensors & Reference Portals">
        <span className="muted">Direct links — zero mock layers</span>
      </PageTitle>
      <div className="mission-list">
        {missions.map((m) => (
          <div className="mission-row panel" key={m.id}>
            <div className="mission-icon" style={{ color: m.color }}><Orbit size={21} /></div>
            <div className="mission-main">
              <div>
                <span className="eyebrow">{m.agency} · {m.liveMode === 'live_api' ? 'PUBLIC LIVE API' : 'PRADAN ACCOUNT'}</span>
                <h2>{m.name}</h2>
              </div>
              <span className="mission-instrument" style={{ color: m.color }}>{m.instrument}</span>
              <p>{m.description}</p>
              <div className="mission-facts">
                <span>Resolution <b>{m.resolution}</b></span>
                <span>Type <b>{m.modality}</b></span>
                <span>Status <b className="teal">{health ? 'Connected' : 'Backend offline'}</b></span>
              </div>
              <div className="mission-source">
                <a href={m.archiveUrl} target="_blank" rel="noreferrer">{m.archiveLabel} <ExternalLink size={13} /></a>
                <small>{m.accessNote}</small>
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

/* ─────────────────────────── AI Model & Analytics ─────────────────────────── */

function AnalyticsPage({ onRefreshGlobal }: { onRefreshGlobal: () => Promise<void> }) {
  const [data, setData] = useState<AnalyticsData | null>(null);
  const [training, setTraining] = useState(false);
  const [trainMsg, setTrainMsg] = useState<string | null>(null);
  const [trainErr, setTrainErr] = useState<string | null>(null);

  const load = useCallback(() => {
    getAnalytics()
      .then(setData)
      .catch((e) => setTrainErr(e instanceof Error ? e.message : 'Failed to load analytics'));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const handleTrain = async () => {
    setTraining(true);
    setTrainErr(null);
    setTrainMsg('Training PyTorch KeypointInlierNet on accumulated DB correspondences…');
    try {
      const res = await trainAdaptiveModel(35, 0.01);
      if (res.ok) {
        setTrainMsg(`Trained ${res.version} on ${res.sample_count} real samples · Val Acc ${((res.val_accuracy ?? 0) * 100).toFixed(1)}% · F1 ${((res.val_f1 ?? 0) * 100).toFixed(1)}%`);
      } else {
        setTrainErr(res.message ?? 'Not enough data yet to train.');
        setTrainMsg(null);
      }
      load();
      await onRefreshGlobal();
    } catch (err) {
      setTrainErr(err instanceof Error ? err.message : 'Training failed');
      setTrainMsg(null);
    } finally {
      setTraining(false);
    }
  };

  const model = data?.adaptive_model;

  return (
    <div className="container">
      <PageTitle eyebrow="CONTINUAL LEARNING & BENCHMARKS" title="Self-Improving AI & Analytics">
        <span className="title-status">
          <Database size={13} /> {data?.db?.postgis_enabled ? 'PostgreSQL / PostGIS' : 'SQLite fallback'}
        </span>
      </PageTitle>

      {/* Self-Improving PyTorch Model Panel */}
      <div className="panel" style={{ marginBottom: 18 }}>
        <div className="panel-head">
          <span><Brain size={15} /> ADAPTIVE PYTORCH MODEL (KEYPOINT INLIER RERANKER)</span>
          <button className="primary-button small" disabled={training} onClick={handleTrain}>
            <Sparkles size={13} /> {training ? 'Training…' : 'Train / Retrain on DB Data'}
          </button>
        </div>
        {trainMsg && <div className="status-toast info" style={{ marginTop: 12 }}><CheckCircle2 size={14} /><span>{trainMsg}</span></div>}
        {trainErr && <div className="status-toast error" style={{ marginTop: 12 }}><AlertTriangle size={14} /><span>{trainErr}</span></div>}

        <div className="analytics-metrics" style={{ marginTop: 14, marginBottom: 14 }}>
          <div><b>{model?.latest?.version ?? 'v0'}</b><span>Latest checkpoint</span></div>
          <div><b>{model?.sample_pool.total ?? 0}</b><span>Keypoint training samples</span></div>
          <div><b>{model?.sample_pool.user_feedback_count ?? 0}</b><span>Human Confirm/Reject labels</span></div>
          <div><b>{model?.latest?.val_accuracy != null ? `${(model.latest.val_accuracy * 100).toFixed(1)}%` : '—'}</b><span>Held-out Val Accuracy</span></div>
        </div>

        {model?.latest?.history && model.latest.history.length > 0 && (
          <div style={{ width: '100%', height: 210 }}>
            <ResponsiveContainer>
              <LineChart data={model.latest.history}>
                <CartesianGrid stroke="#202a36" strokeDasharray="3 3" />
                <XAxis dataKey="epoch" tick={{ fontSize: 10, fill: '#718093' }} />
                <YAxis tick={{ fontSize: 10, fill: '#718093' }} />
                <Tooltip contentStyle={{ background: '#0e131c', border: '1px solid #2c3948', fontSize: 11 }} />
                <Legend />
                <Line type="monotone" dataKey="train_loss" stroke="#62d8f6" strokeWidth={2} name="Train Loss" />
                <Line type="monotone" dataKey="val_loss" stroke="#f5b851" strokeWidth={2} name="Val Loss" />
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>

      <div className="analytics-metrics">
        <div><b>{data?.ch2_total ?? 0}</b><span>CH2 products indexed</span></div>
        <div><b>{data?.lroc_cached ?? 0}</b><span>LRO-NAC frames cached</span></div>
        <div><b>{data?.kaguya_cached ?? 0}</b><span>Kaguya TC frames cached</span></div>
        <div><b>{data ? `${data.avg_confidence}%` : '—'}</b><span>Avg. calibrated score</span></div>
      </div>

      {data && data.completed_runs > 0 && (
        <div className="analytics-grid">
          <div className="panel">
            <div className="panel-head" style={{ marginBottom: 14 }}>
              <span><BarChart3 size={15} /> CALIBRATED SCORE DISTRIBUTION</span>
            </div>
            <div style={{ width: '100%', height: 220 }}>
              <ResponsiveContainer>
                <BarChart data={data.confidence_histogram}>
                  <CartesianGrid stroke="#202a36" strokeDasharray="3 3" />
                  <XAxis dataKey="range" tick={{ fontSize: 10, fill: '#718093' }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 10, fill: '#718093' }} />
                  <Tooltip contentStyle={{ background: '#0e131c', border: '1px solid #2c3948', fontSize: 11 }} />
                  <Bar dataKey="count" fill="#62d8f6" radius={[3, 3, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="panel">
            <div className="panel-head" style={{ marginBottom: 14 }}>
              <span><Sparkles size={15} /> MEAN SCORE BY ALGORITHM</span>
            </div>
            <div style={{ width: '100%', height: 220 }}>
              <ResponsiveContainer>
                <BarChart data={data.algorithm_benchmarks} layout="vertical" margin={{ left: 16 }}>
                  <CartesianGrid stroke="#202a36" strokeDasharray="3 3" />
                  <XAxis type="number" domain={[0, 100]} tick={{ fontSize: 10, fill: '#718093' }} />
                  <YAxis type="category" dataKey="algorithm" width={128} tick={{ fontSize: 10, fill: '#aebbc9' }} />
                  <Tooltip contentStyle={{ background: '#0e131c', border: '1px solid #2c3948', fontSize: 11 }} />
                  <Bar dataKey="avg_confidence" radius={[0, 3, 3, 0]}>
                    {data.algorithm_benchmarks.map((b) => (
                      <Cell key={b.algorithm} fill={b.is_deep_learning ? '#62e0bd' : '#a78bfa'} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="panel refinement" style={{ gridColumn: '1 / -1' }}>
            <div className="panel-head">
              <span><Zap size={15} /> CLASSICAL VS DEEP LEARNING MEDIAN RMSE</span>
              <span className="status-pill">REAL MEASURED DELTA</span>
            </div>
            {data.refinement ? (
              <>
                <div className="refine-number">
                  <div><b>{data.refinement.classical_median_rmse_px} px</b><small>Classical (SIFT/AKAZE/ORB)</small></div>
                  <ArrowRight />
                  <div className="accent"><b>{data.refinement.deep_median_rmse_px} px</b><small>Deep (SuperPoint+LightGlue / LoFTR)</small></div>
                </div>
                <div className="refine-line"><span style={{ width: `${Math.max(0, Math.min(100, data.refinement.reduction_pct))}%` }} /></div>
                <p>
                  {data.refinement.reduction_pct >= 0
                    ? `${data.refinement.reduction_pct}% reduction in median reprojection RMSE across real runs.`
                    : `Classical outperformed deep by ${Math.abs(data.refinement.reduction_pct)}% on current runs — add more varied lunar pairs and retrain.`}
                </p>
              </>
            ) : (
              <p className="muted" style={{ marginTop: 18 }}>Run both classical and deep matchers to compute the real error reduction delta.</p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

/* ─────────────────────────── Dossier, About, Settings ─────────────────────────── */

function DossierPage({ runs, ch2Products }: { runs: MatchRun[]; ch2Products: Ch2Product[] }) {
  const [saved, setSaved] = useState<DossierRecord | null>(null);
  const [history, setHistory] = useState<DossierRecord[]>([]);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    listDossiers().then((r) => setHistory(r.dossiers)).catch(() => {});
  }, []);

  const primary = runs[0] ?? null;
  const ch2Meta = primary ? ch2Products.find((p) => p.id === primary.ch2_product_id) : null;

  const handleSave = async () => {
    if (!runs.length) return;
    setSaving(true);
    try {
      const rec = await createDossier({
        title: `${primary!.site_name} — SIH26166 Report`,
        site_name: primary!.site_name,
        lat: primary!.lat,
        lon: primary!.lon,
        match_run_ids: runs.map((r) => r.id),
      });
      setSaved(rec);
      setHistory((prev) => [rec, ...prev]);
    } finally {
      setSaving(false);
    }
  };

  const handleExportJson = () => {
    const blob = new Blob([JSON.stringify({ dossier: saved, runs, ch2Meta }, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${saved?.id ?? 'chandra-lens-report'}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  if (!primary) {
    return (
      <div className="container">
        <PageTitle eyebrow="SITE DOSSIER" title="No active benchmark to report" />
        <Link to="/search" className="primary-button">Run a match first</Link>
      </div>
    );
  }

  return (
    <div className="container dossier-page">
      <div className="dossier-actions">
        <Link to="/results" className="back-link">← Back to results</Link>
        <div>
          <button className="secondary-button" onClick={handleSave} disabled={saving}><Database size={15} /> {saved ? 'Saved to DB' : 'Save to DB'}</button>
          <button className="secondary-button" onClick={handleExportJson}><Download size={15} /> Export JSON</button>
          <button className="primary-button" onClick={() => window.print()}><FileText size={15} /> Print / PDF</button>
        </div>
      </div>
      <article className="dossier">
        <div className="dossier-header">
          <div className="brand"><span className="brand-mark"><Moon size={18} /></span><span><b>CHANDRA</b> LENS<small>SIH26166 · TEAM PHOENIX___</small></span></div>
          <span className="dossier-id">{saved?.id ?? 'DRAFT'} · {primary.created_at.slice(0, 19)}Z</span>
        </div>
        <span className="eyebrow">REAL BENCHMARK REPORT</span>
        <h1>{primary.site_name}</h1>
        <p className="dossier-subtitle">{formatCoord(primary.lat, true)} · {formatCoord(primary.lon)} · H3 {primary.h3_res6 ?? '—'} · Ref: {primary.ref_label}</p>
        <div className="dossier-score">
          <div><span className="eyebrow">BEST CALIBRATED SCORE</span><b>{Math.max(...runs.map((r) => r.confidence))}%</b><small>{runs.length} algorithm(s)</small></div>
          <div className="dossier-stat"><span>Max inliers</span><b>{Math.max(...runs.map((r) => r.inlier_matches))}</b></div>
          <div className="dossier-stat"><span>Best RMSE</span><b>{(() => { const e = runs.map((r) => r.rmse_px).filter((v): v is number => v !== null); return e.length ? `${Math.min(...e)} px` : '—'; })()}</b></div>
        </div>
        <h3>Algorithm comparison</h3>
        <div className="dossier-observations">
          {[...runs].sort((a, b) => b.confidence - a.confidence).map((r) => (
            <div key={r.id} style={{ gridTemplateColumns: '210px 70px 100px 1fr' }}>
              <b>{r.model_label}</b>
              <span>{r.confidence}%</span>
              <small>{r.inlier_matches} inliers</small>
              <i><span style={{ width: `${r.confidence}%` }} /></i>
            </div>
          ))}
        </div>
        <div className="dossier-footer">Generated directly from real database records. No values are simulated.</div>
      </article>
      {history.length > 0 && (
        <div className="panel" style={{ maxWidth: 900, margin: '24px auto 0' }}>
          <div className="panel-head"><span><FileText size={15} /> SAVED DOSSIERS ({history.length})</span></div>
          {history.map((d) => (
            <div className="mission-table-row" key={d.id}>
              <span><b>{d.id}</b></span><span>{d.site_name}</span><span>{d.summary.run_count} run(s)</span><span className="teal">{d.summary.best_confidence}%</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function AboutPage() {
  return (
    <div className="container about">
      <PageTitle eyebrow="ABOUT CHANDRA LENS · SIH26166" title="Same Moon. Multiple Missions. One Search." />
      <div className="about-grid">
        <div>
          <h2>Full SIH26166 Tech Stack Implemented</h2>
          <p>
            Built for Problem Statement <b>SIH26166</b> (Multi-modal, Sun angle and scale invariant
            image correspondence using Chandrayaan-2 OHRC, TMC-2, and IIRS) using{' '}
            <b>Python, FastAPI, PyTorch, OpenCV, H3, PostgreSQL/PostGIS, SuperPoint + LightGlue, LoFTR,
            and React + TypeScript</b>.
          </p>
          <p>
            Every coordinate queries Chandrayaan-2 (via your authenticated PRADAN session or local
            PDS4 bundles), live NASA LRO-NAC (PDS ODE), and live JAXA SELENE/Kaguya (USGS STAC)
            at the exact same H3-indexed lunar location.
          </p>
          <div className="about-quote">“The Moon is the same. The evidence must be real.”</div>
        </div>
        <div className="about-principles">
          <div><Hexagon /><b>H3 Spatial Indexing</b><span>Multi-res hexagonal clustering (res 4/6/8) with k-ring candidate retrieval.</span></div>
          <div><Compass /><b>SuperPoint + LightGlue + LoFTR</b><span>Deep cross-mission matching with RANSAC/USAC_MAGSAC, uniform selection &amp; sub-pixel refinement.</span></div>
          <div><Brain /><b>Continual Learning</b><span>PyTorch KeypointInlierNet improves directly as more lunar pairs and human feedback are saved.</span></div>
        </div>
      </div>
    </div>
  );
}

function SettingsPage({ health, onRefresh }: { health: HealthInfo | null; onRefresh: () => Promise<void> }) {
  const [url, setUrl] = useState(getApiBaseUrl());
  const [saved, setSaved] = useState(false);

  const handleSave = async () => {
    setApiBaseUrl(url);
    setSaved(true);
    await onRefresh();
    setTimeout(() => setSaved(false), 1800);
  };

  return (
    <div className="container">
      <PageTitle eyebrow="WORKSPACE SETTINGS" title="Database, H3 & Backend Configuration" />
      <div className="panel settings-panel">
        <div className="setting-row">
          <div style={{ flex: 1 }}>
            <b>FastAPI Backend URL</b>
            <span>Local or cloud FastAPI server URL.</span>
            <div style={{ display: 'flex', gap: 10, marginTop: 10 }}>
              <input value={url} onChange={(e) => setUrl(e.target.value)} style={{ flex: 1, background: '#090e15', border: '1px solid #344252', borderRadius: 5, padding: '8px 12px', color: '#e8f0f8' }} />
              <button className="primary-button small" onClick={handleSave}><Settings size={13} /> {saved ? 'Saved!' : 'Save & Test'}</button>
            </div>
          </div>
        </div>
        <div className="setting-row">
          <div>
            <b>Active Database Engine</b>
            <span>{health?.db?.postgis_enabled ? 'PostgreSQL + PostGIS active with GIST spatial indexes.' : 'SQLite fallback active. Run `docker compose up -d` and set DATABASE_URL to switch to PostgreSQL + PostGIS.'}</span>
          </div>
          <span className="status-pill">{health?.db?.postgis_enabled ? 'POSTGIS' : 'SQLITE'}</span>
        </div>
        <div className="setting-row">
          <div>
            <b>H3 Geospatial Index</b>
            <span>{health?.db?.h3_enabled ? 'h3-py active (resolutions 4, 6, 8)' : 'Not available'}</span>
          </div>
          <span className="status-pill">{health?.db?.h3_enabled ? 'ACTIVE' : 'OFF'}</span>
        </div>
        <div className="setting-row">
          <div>
            <b>Installed Deep Learning &amp; CV Matchers</b>
            <span>{(health?.algorithms ?? []).map((a) => `${a.label}`).join(' · ') || 'Connect backend to inspect'}</span>
          </div>
        </div>
      </div>
    </div>
  );
}

export default App;
