# Chandra Lens (SIH26166 — Team Phoenix___)

Real-data **multi-modal, Sun-angle & scale-invariant lunar image correspondence** workbench aligned with the full SIH26166 technical stack:

| Layer | Technology | Status |
|---|---|---|
| Spatial Indexing | **Uber H3** (`res 4 / 6 / 8` + k-ring neighbor clustering) | Active (`h3 4.5.1`) |
| Feature Extraction & Matching | **SuperPoint + LightGlue** (native), **LoFTR** (Kornia), **SIFT / ORB + USAC_MAGSAC** | Active (PyTorch + Kornia) |
| Refinement & Registration | **Spatially uniform grid selection**, **`cv2.cornerSubPix` sub-pixel refinement**, **perspective warping overlay** | Active |
| Continual Learning | **PyTorch `KeypointInlierNet`** trained incrementally on real DB keypoints + human Confirm/Reject feedback | Active |
| Geospatial Storage | **PostgreSQL + PostGIS** (`backend/schema_postgis.sql`, `docker-compose.yml`) with automatic **SQLite fallback** | Schema ready / SQLite active locally |
| Backend | **Python + FastAPI + OpenCV + rasterio** (36 endpoints) | Active |
| Frontend | **React + TypeScript + Vite + Recharts** | Built cleanly |

## Reference Data Sources (PPT Slide 6)

- **ISRO PRADAN / Chandrayaan-2 (OHRC, TMC-2, IIRS):** `https://pradan.issdc.gov.in/ch2/` & `https://chmapbrowse.issdc.gov.in/` — sign in with your own account inside **Query & Match → 2. Archive Login Accounts** (credentials stay strictly in backend RAM; never saved to disk or browser storage; CAPTCHA/OTP gates are handled honestly via browser-cookie attach or direct upload).
- **NASA LROC / LRO-NAC:** `https://lroc.im-ldi.com/` & `https://pds.nasa.gov/` — **live public API** via NASA PDS ODE REST (`CDRNAC4` / `EDRNAC4`).
- **JAXA DARTS / SELENE Kaguya TC:** `https://darts.isas.jaxa.jp/` — **live public API** via USGS Astrogeology STAC.
- **H3 Geospatial Indexing:** `https://h3geo.org/`.

## Run locally

### 1. (Optional) Start PostgreSQL + PostGIS

```bash
docker compose up -d
# PowerShell:
$env:DATABASE_URL="postgresql://chandra:chandra_dev_password@localhost:5432/chandra_lens"
```

If `DATABASE_URL` is unset or PostgreSQL is not running, the backend automatically uses the SQLite fallback (`backend/data/chandra_lens.db`) with identical H3 columns and continual-learning tables.

### 2. Install & start the FastAPI backend

```bash
pip install -r backend/requirements.txt
uvicorn backend.main:app --reload --port 8000
```

### 3. Start the React frontend

```bash
npm install
npm run dev
```

## Deploy online

GitHub Pages hosts the frontend only. The Python API must run on a separate container host; the site still has one user-facing GitHub Pages URL.

**Privacy blocker:** the current backend has no user authentication or per-user data isolation. Its database, uploaded files, and in-memory PRADAN session are shared by all API callers. CORS is not access control. Do not expose this backend to the public internet or enter real archive credentials/private data until authentication and per-user authorization are implemented. With no identity provider, a private public multi-user deployment cannot be guaranteed.

### GitHub Pages frontend

1. Push the repository to GitHub and select **Settings → Pages → Build and deployment → GitHub Actions**.
2. Under **Settings → Secrets and variables → Actions → Variables**, add `VITE_API_BASE_URL` with the public HTTPS origin of the deployed API (for example, `https://your-api.example.com`, with no trailing slash or `/api`).
3. Push to `main` or run the **Deploy to GitHub Pages** workflow. It builds and publishes the frontend. The browser-visible API URL is configuration, not a secret.

### Backend

1. Create a container service on a host that supports Docker, persistent storage, and outbound HTTPS. Use the repository root as the build context and its `Dockerfile`; expose the service's assigned port.
2. Attach a persistent volume at `/app/backend/data`. The database stores records, while this directory also stores uploaded products, previews, model files, and downloaded imagery.
3. Configure `DATABASE_URL` to a managed PostgreSQL database with PostGIS enabled. Do not use the development password from `docker-compose.yml` in production.
4. Configure `CORS_ORIGINS` to the GitHub Pages **origin** only, such as `https://quickbow.github.io` (no repository path or trailing slash). The default allows local Vite development only.
5. After deploy, confirm `https://your-api.example.com/api/health` responds with `"status":"ok"`. Update the GitHub Actions variable `VITE_API_BASE_URL` to that API origin and rerun the Pages workflow.

Do not commit passwords, database URLs, archive credentials, uploaded data, or personal files. Keep backend secrets in the hosting provider's private environment settings. `VITE_*` values are included in the public frontend bundle and must never contain secrets. Before making a repository public, inspect its tracked files and Git commit history for personal information; `.gitignore` does not remove previously committed data or metadata. A public Pages site and everything sent to its visitors are public.

## Key workflows

1. **Same-Location Query (All Satellites):** Enter any `(lat, lon)` in **Query & Match → 1. Same-Location Query** to compute its H3 hexagon ring (`res 4/6/8`), load synchronized same-BBOX layers (**NASA LROC WAC**, **JAXA Kaguya TC Ortho**, **LOLA + Kaguya DEM**), and list real overlapping **Chandrayaan-2**, **LRO-NAC**, and **Kaguya TC** scenes side by side.
2. **Archive Login Accounts:** Sign into **ISRO PRADAN** directly through your local FastAPI backend (in-memory session) or attach a browser session cookie if PRADAN shows a CAPTCHA/SSO challenge.
3. **Self-Improving Model:** Every completed match logs real keypoint features into `training_samples`. Click **Confirm Match** or **Reject Match** on **Results**, then open **AI & Analytics → Train / Retrain on DB Data** to train a new versioned PyTorch `KeypointInlierNet` checkpoint (`v1`, `v2`, …) with real held-out accuracy, F1, AUC, and loss curves.
