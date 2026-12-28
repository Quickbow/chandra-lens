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

- **ISRO PRADAN / Chandrayaan-2 (OHRC, TMC-2, IIRS):** `https://pradan.issdc.gov.in/ch2/` & `https://chmapbrowse.issdc.gov.in/` — PRADAN credentials and cookies are accepted only in local development; production sign-in is disabled.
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

Existing GitHub Pages preview: https://quickbow.github.io/chandra-lens/ (frontend-only; the current full deployment uses Vercel and Render).

The frontend is a static Vite site for Vercel. The FastAPI backend runs as a Docker web service on Render, with a persistent data disk and a separate Render PostgreSQL database.

**Public shared mode:** this deployment has no sign-in. The API is publicly callable; all visitors share the same database, uploads, results, and can modify or remove shared records. CORS is not access control. Do not enter personal data, passwords, or session cookies. PRADAN sign-in is disabled in the production frontend and backend.

### Render backend

1. In Render, create a PostgreSQL database and enable PostGIS with `CREATE EXTENSION postgis;`.
2. Create a Blueprint from this repository's `main` branch; Render reads [`render.yaml`](./render.yaml) and builds the root [`Dockerfile`](./Dockerfile).
3. When prompted, set `DATABASE_URL` to the database's internal connection string and `CORS_ORIGINS` to the Vercel site's origin (for example, `https://chandra-lens.vercel.app`, without a path or trailing slash). The Blueprint turns off PRADAN sign-in and mounts a persistent disk at `/app/backend/data`.
4. Wait for the service to become healthy, then verify `https://<render-service>.onrender.com/api/health` returns `"status":"ok"`.

The Render service and persistent disk require a paid plan. Check the current plan and storage charges before confirming creation.

### Vercel frontend

1. Import `Quickbow/chandra-lens` into Vercel and select `main` as the production branch.
2. Add the environment variable `VITE_API_BASE_URL` with the Render service's HTTPS origin (no trailing slash or `/api`). Set it before the first successful build; the Vite config fails rather than silently building with `localhost`.
3. Deploy. Vercel uses [`vercel.json`](./vercel.json) for the SPA route fallback. Copy the final Vercel origin into Render's `CORS_ORIGINS` if it differs from the value set earlier, then redeploy the Render service.
4. Open the Vercel site and test health, search, upload, and matching. The Vercel URL is the user-facing site link; the backend URL is only used by the app.

Do not commit passwords, database URLs, archive credentials, uploaded data, or personal files. `VITE_*` values are public in the built site and must never contain secrets. GitHub Pages is not used for this Vercel deployment.

## Key workflows

1. **Same-Location Query (All Satellites):** Enter any `(lat, lon)` in **Query & Match → 1. Same-Location Query** to compute its H3 hexagon ring (`res 4/6/8`), load synchronized same-BBOX layers (**NASA LROC WAC**, **JAXA Kaguya TC Ortho**, **LOLA + Kaguya DEM**), and list real overlapping **Chandrayaan-2**, **LRO-NAC**, and **Kaguya TC** scenes side by side.
2. **Archive Login Accounts:** PRADAN sign-in is available only in local development. It is intentionally disabled in the public shared deployment.
3. **Self-Improving Model:** Every completed match logs real keypoint features into `training_samples`. Click **Confirm Match** or **Reject Match** on **Results**, then open **AI & Analytics → Train / Retrain on DB Data** to train a new versioned PyTorch `KeypointInlierNet` checkpoint (`v1`, `v2`, …) with real held-out accuracy, F1, AUC, and loss curves.
