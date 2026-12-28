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

## Key workflows

1. **Same-Location Query (All Satellites):** Enter any `(lat, lon)` in **Query & Match → 1. Same-Location Query** to compute its H3 hexagon ring (`res 4/6/8`), load synchronized same-BBOX layers (**NASA LROC WAC**, **JAXA Kaguya TC Ortho**, **LOLA + Kaguya DEM**), and list real overlapping **Chandrayaan-2**, **LRO-NAC**, and **Kaguya TC** scenes side by side.
2. **Archive Login Accounts:** Sign into **ISRO PRADAN** directly through your local FastAPI backend (in-memory session) or attach a browser session cookie if PRADAN shows a CAPTCHA/SSO challenge.
3. **Self-Improving Model:** Every completed match logs real keypoint features into `training_samples`. Click **Confirm Match** or **Reject Match** on **Results**, then open **AI & Analytics → Train / Retrain on DB Data** to train a new versioned PyTorch `KeypointInlierNet` checkpoint (`v1`, `v2`, …) with real held-out accuracy, F1, AUC, and loss curves.


## MODEL WEBSITE

<a href="https://quickbow.github.io/chandra-lens" target="_blank">Visit Website</a>
