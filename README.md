# BrewTIPO

Specialty coffee pour-over analyzer, TIPO physical transformation tracker, and commercial-safe tasting dataset builder for **Hario V60**, **Origami**, and **Hario Switch**.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the TIPO maths, data contracts, and multi-phase roadmap.

## Repository Layout

- [`web/`](web/) — Primary **mobile-first & desktop React 19 + Vite PWA** (v2.2 Neo-Brutalist style kit, Netlify-ready via [`netlify.toml`](netlify.toml)): Dashboard, New Brew (camera capture + desktop drag-and-drop), live analysis progress, pour breakdown & brew notes, 1–5 quick tasting, History, and drag-to-reorder My Gear.
- [`backend/`](backend/) — Django 5.2 LTS + Django Ninja (`/api/docs`) + Django-Q2 worker + `schema/` (Pydantic v2) + `tipo/` (cached-subset NumPy scorer + DAG invariants) + `vision_engine/` (PyAV + Apache-2.0 SAM 2.1 / OWLv2 / SigLIP / RapidOCR + `MockTracker`) + `datasets/` (`BrewDataset/` commercial-safe exporter).
- [`contracts/`](contracts/) — Generated JSON Schemas and golden JSON fixtures shared across Python, JavaScript (`zod`), and Swift (`BrewKit`).
- [`BrewDataset/`](BrewDataset/) — Commercial-safe exported brew sessions (`video.mp4` audio-stripped, `bed_photo.jpg`, `masks.rle.json`, `brew_graph.json`, `sensory_log.json`).

*(The native iOS prototype has been archived separately in `../BrewTIPOS - mobile` while BrewTIPO focuses on the mobile-first & desktop web app.)*

## Running Locally

### 1. Backend API & Vision Stack
```bash
cd backend
uv sync --extra dev
uv run python manage.py migrate
```

**Fast dev mode (MockTracker, no separate worker needed):**
```bash
BREWTIPO_Q_SYNC=true uv run python manage.py runserver 0.0.0.0:8000
```

**Real Apache-2.0 Vision + TIPO stack on Apple Silicon Mac (SAM 2.1 + OWLv2 + SigLIP + RapidOCR):**
```bash
cd backend
SAM2_BUILD_CUDA=0 uv sync --extra vision
uv run python scripts/setup_vision.py
cd ..
./scripts/run_mac_vision.sh
```
This starts Django with Apple Silicon MPS enabled and opens a free Cloudflare HTTPS tunnel (`https://*.trycloudflare.com`). Paste that URL into **Me → Backend server URL** on `https://brewtipo.netlify.app` (phone or desktop) to run real SAM 2.1 segmentation and auto object detection on your Mac for free. *(Copy your Supabase `DATABASE_URL` and Storage env vars into `backend/.env` if you want your Mac server to share the same brews & account as Render.)*
*(For local-only without a tunnel: `./scripts/run_mac_vision.sh --local-only`.)*

### 2. Web App
```bash
cd web
npm install
npm run dev
```
Open `http://localhost:5173`, create an account with your email and a strong password (12+ chars with uppercase, lowercase, number, and symbol). In local dev mode, verification links are printed directly to the Django terminal console (or click **Continue on this Mac (quick start)**).

### 3. Free Production Deployment (Netlify + Render + Supabase + Brevo)
Netlify hosts the static `web/` frontend only. To run BrewTIPO completely free with persistent database, persistent private media storage, and verification emails:

1. **Supabase (Database + Private Storage):**
   - Create a free Supabase project.
   - In **Connect**, copy the **Session Pooler** PostgreSQL URI (port `5432`) for `DATABASE_URL`.
   - In **Storage**, create a **private** bucket named `brewtipo-media`.
   - In **Project Settings → API**, copy the Project URL (`BREWTIPO_SUPABASE_URL`) and `service_role` secret key (`BREWTIPO_SUPABASE_SERVICE_ROLE_KEY`).
2. **Brevo (Verification Emails, 300/day free via HTTPS API):**
   - Create a free Brevo account and verify a sender email in **Senders & IP**.
   - In **SMTP & API → API Keys**, generate an API key (`xkeysib-...`) for `BREWTIPO_BREVO_API_KEY` (Render's free tier blocks outbound SMTP port 587, so BrewTIPO uses Brevo's HTTPS API over port 443).
3. **Render (Django API, Free Web Service):**
   - Connect this repository to Render using [`render.yaml`](render.yaml) (or create a Python Web Service with root `backend/`).
   - Fill in the secret env vars listed in [`backend/.env.example`](backend/.env.example) (`BREWTIPO_ALLOWED_HOSTS` = your Render hostname, `DATABASE_URL`, Supabase keys, and Brevo SMTP credentials).
4. **Netlify (`brewtipo.netlify.app`):**
   - In Netlify **Site configuration → Environment variables**, set:
     - `VITE_API_BASE_URL=https://<your-render-service>.onrender.com`
   - Trigger a new deploy.

### 4. Quality Gate
```bash
chmod +x scripts/check.sh
./scripts/check.sh
```
