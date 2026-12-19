# BrewTIPO — Architecture v2.2

> **Status:** Active web-first architecture (v2.2).
> **Stack:** React 19 + Vite PWA (Mobile-First + Desktop, Netlify) · Django 5.2 LTS + Django Ninja · Python 3.12 + PyTorch (MPS/CUDA) + RapidOCR (Apache-2.0) · Swift 6 / SwiftUI *(parked for Tier 3)*
> **Dev hardware:** Apple Silicon / Linux GPU

---

## 0. What changed from v1

- **Laravel dropped.** One backend language (Python) for web, jobs and vision.
- **Web is React + Vite in plain JavaScript.** Contracts are checked at runtime with zod and shared golden fixtures instead of `tsc`.
- **Phase 1 is an offline vertical slice:** record → upload → analyze on the Mac → review → taste → export. No live inference, no scale, no MLLM, no C++.
- **TIPO stays**, in NumPy, as the offline structural engine and the future auto-labeler. In Phase 1, brew phases come from a timeline the user corrects. From Phase 2, they come from the scale.
- **Mobile-first & desktop web app (v2.2):** In-browser audio-free camera capture (`CapturePage`) and desktop drag-and-drop video upload are live in `web/` (replacing the earlier iOS-only Phase 1 capture assumption; the native iOS app is parked for Tier 3).
- **Schemas v2.2 (backward-compatible with v2.0/v2.1):**
  - ULID ids, per-user ownership (`Brew.owner`, `GearProfile`)
  - full setup: hardware, bean with roast date, water, planned recipe
  - optional beverage weight and 1–5 quick mobile tasting scale alongside 1–9 SCA liking
  - telemetry in its own file (cross-platform Apache-2.0 RapidOCR + 7-segment fallback)
  - rich `MyGearProfile.items` and actionable `BrewNoteSuggestion` patches
  - consent and model licences in provenance
- **Everything else from v1 is kept and scheduled** in §10.

---

## 1. Product

Each brew runs a two-stage loop:

1. **Analyzer.** Input: video, plus scale data from Phase 2. Output: a state graph of physical transformations, brew phases, pour metrics and a critique.
2. **Tasting.** Right after drawdown, the user enters measurements, ratings and notes.

Saved together, the two stages become one dataset record linking brewing mechanics to the cup.

Drippers: **Hario V60**, **Origami**, **Hario Switch**.

---

## 2. Principles

1. **A correct brew record before a fast one.** Phase 1 optimizes for complete, validated records. FPS is a Phase 3 problem.
2. **One backend language.** Django, the job worker and the vision engine share Python and import the same Pydantic schemas.
3. **Contracts tested at every edge.** Pydantic is the source of truth. It generates JSON Schema and golden fixtures, which Swift tests and zod tests decode.
4. **The user corrects, the system learns.** Every manual correction (prompts, phase boundaries) is stored and becomes training data later.
5. **Licence-clean data and models.**
   - No non-commercial media in exports.
   - No AGPL models in shipped code.
   - User consent per brew.

---

## 3. Phase 1 system

```text
 iPhone (SwiftUI)                          Mac M2 — same local network
┌─────────────────────┐   brew bundle   ┌──────────────────────────────────────┐
│ Setup               │ ──────────────▶ │ Django 5.2 + Ninja  (/api)           │
│ Capture (1080p30)   │   upload queue  │  ├─ SQLite (WAL) + media/brews/      │
│ Bed photo           │                 │  ├─ Django-Q2 worker (ORM broker)    │
│ Tasting             │                 │  │   └─ vision_engine                │
│ Local history       │                 │  │       SAM 2.1 (MPS) + TIPO (NumPy)│
└─────────────────────┘                 │  └─ datasets/ exporter + provenance  │
                                        │                                      │
 Browser: React 19 + Vite ────────────▶ │  → BrewDataset/<brew_id>/            │
 prompts · review · phases · tasting    └──────────────────────────────────────┘
```

Single user, no cloud. The iPhone and the Mac talk over the LAN.

### 3.1 iOS app (Swift 6, SwiftUI)

**Screens**

1. **Setup.** The previous brew's setup is prefilled. Fields:
   - hardware: dripper, filter and filter shape, grinder and setting, kettle
   - bean: roaster, origin, process, roast level, roast date
   - water: name, TDS ppm
   - recipe: dose, water, temperature, planned pour steps, Switch valve steps
2. **Capture.**
   - Framing guide for a fixed stand at 30–45° above the counter, with the dripper and kettle spout in frame.
   - Focus, exposure and white balance lock after framing.
   - H.264 1080p30, so it plays everywhere and decodes easily.
   - **No audio input**: no mic permission, no voices in the dataset.
   - Big start/stop button and a timer.
3. **Bed photo.** After stop, the app prompts for a top-down photo of the spent bed (`AVCapturePhotoOutput`, full resolution).
4. **Tasting.** Beverage weight, optional TDS, ratings, defects, flavour notes, comments, and a dataset-consent toggle.
5. **History / upload queue.**
   - Each brew is a local folder: `setup.json`, `video.mov`, `bed_photo.jpg`, `sensory.json`.
   - Brews upload when the Mac is reachable and retry otherwise.

**Structure**

- **`BrewKit`** (local Swift package): Codable/Sendable schemas plus fixture decode tests. It is pure Foundation, so `swift test` runs on macOS.
- **App target** (Xcode project):
  - Camera: `AVCaptureSession` on its own actor/queue.
  - Storage: files in Documents.
  - Upload: `URLSession` background uploads.
- **Info.plist:** `NSCameraUsageDescription`, `NSLocalNetworkUsageDescription`, ATS `NSAllowsLocalNetworking`.
- Camera and upload are tested on a device. The simulator has no camera.

### 3.2 Backend (Django 5.2 LTS + Django Ninja)

| Concern | Phase 1 choice |
|---|---|
| Database | SQLite (WAL); PostgreSQL when hosted |
| Jobs | Django-Q2 with the ORM broker (no Redis), one analysis worker |
| Files | `media/brews/<brew_id>/` for uploads and pipeline outputs; `BrewDataset/` for exports |
| Auth | Single user: bearer token for iOS, Django session for web (Vite proxies `/api` in dev, same origin) |
| Validation | Every JSON field is validated by the v2 Pydantic schemas on write |

**Django models:**
- `Brew`, which holds:
  - JSON fields: `setup`, `graph` (latest analysis), `phases` (user-corrected), `sensory`
  - status fields
- `MediaAsset`
- `ObjectPrompt`
- `AnalysisJob`
- `ExportRecord`

**API** (Ninja, docs at `/api/docs`):

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/brews` | Create from `setup` → `brew_id` |
| POST | `/api/brews/{id}/media` | Upload video / bed photo (multipart) |
| GET | `/api/brews` | List |
| GET | `/api/brews/{id}` | Detail: setup, graph, phases, sensory, media URLs, job status |
| GET | `/api/brews/{id}/frames/{t}` | JPEG frame at time `t` (for prompting) |
| PUT | `/api/brews/{id}/prompts` | Object point prompts (label, frame, points) |
| POST | `/api/brews/{id}/analyze` | Queue analysis → job id |
| GET | `/api/jobs/{id}` | Status, progress, error |
| PUT | `/api/brews/{id}/phases` | User-corrected phase timeline |
| PUT | `/api/brews/{id}/sensory` | Tasting log |
| POST | `/api/brews/{id}/export` | Write `BrewDataset/<brew_id>/` |

### 3.3 Analysis pipeline (offline: `vision_engine/` + `tipo/`)

The pipeline runs in the worker on the M2 (PyTorch MPS):

1. **Decode** with PyAV, sampling at `analysis_fps = 10`.
2. **Prompts → tracks.**
   - User point prompts initialise SAM 2.1, which then propagates masks.
   - Prompts can go on any frame, because objects enter later (e.g. the grounds cup).
   - Default model is `hiera_small`; `hiera_base_plus` for accuracy.
3. **Topology gate.** Only some frames go to TIPO: those where an object's mask splits into several components, or two objects overlap with IoA > 0.05. Other frames pass through.
4. **TIPO, judge-free, τ = 0.8.** Settings:
   - 8-connected components; drop any under 0.02 % of the image
   - K = 1 point sampling, N = 8; keep masks with predicted IoU ≥ 0.8
   - Score assembly/disassembly proposals (§4) and apply the best one above τ
   - Update the DAG with new IDs
5. **Phase seed.** Graph events seed the phase timeline, and the user corrects it in the web app. Examples:
   - filter inserted → setup/rinse boundary
   - dripper removed → finished
6. **Outputs:**
   - `graph` JSON
   - `masks.rle.json` (COCO RLE per analysed frame)
   - `overlay.mp4` (H.264, masks drawn, for review)
   - job progress

`TrackerBackend` interface:
- `Sam21Tracker` (MPS/CUDA)
- `MockTracker` (synthetic masks, CPU, for tests)
- Phase 3 adds a CoreML implementation on the device.

### 3.4 Web app (React 19 + Vite, JavaScript)

**Pages**

- **Brews:** list with dripper, bean, date, overall rating, job status.
- **Prompt:** frame scrubber. Click points per object label (`kettle`, `dripper`, `paper_filter`, `server`, `grounds_container`, …), then Analyze. If the stand hasn't moved, the previous brew's prompts can be reused.
- **Brew:**
  - raw/overlay video toggle
  - transformations list (click to seek)
  - phase timeline editor (set boundaries from the current video time)
  - setup summary and bed photo
  - tasting form
  - Export button

**Tooling**

- React Router.
- `src/api/client.js`: a fetch wrapper that validates every response with zod and throws on mismatch.
- `src/schemas/`: zod schemas mirroring the v2 contracts.
- ESLint (`react-hooks`, `no-undef`, `no-unused-vars`) and Vitest.
- No PropTypes; React 19 ignores them.
- JSDoc annotations are optional, for editor hints.

**Visual design system (v2.2 Neo-Brutalist Crayon Warmth)**

- **Palette:** Warm paper (`#F6EEDC`), cream cards (`#FFFBF1`), deep ink (`#16140F`), cobalt primary (`#2B45D6`), yellow (`#FFD23F`), red (`#F0483A`), sky (`#8FB0FF`), mint (`#6FD19A`).
- **Structure:** `3px` ink borders, `4px 4px 0` hard offset shadows, `16–18px` radii, `44px+` touch targets, `16px+` inputs, mobile bottom navigation (`< 900px`), and persistent yellow desktop sidebar (`>= 900px`).
- **Typography:** `Archivo Black` display headings, `Space Grotesk` body/UI, `Caveat` handwritten kickers, and `ui-monospace` with `tabular-nums` for ratios, timers, and clicks.

---

## 4. TIPO engine (Python / NumPy)

The maths is unchanged from the paper. The implementation is tuned for |X| ≤ 7.

$$R(a, b) = \frac{|a \cap b|}{|a|}$$

$$\Phi_{\text{in}}(C_n) = \frac{1}{|C_n|} \sum_{s_i \in S_{C_n}} R\Big(\bigcup_{c_j \in C_n} c_j,\ s_i\Big), \qquad \Phi_{\text{ex}}(C_n) = R\Big(\bigcup_{c_k \in \mathcal{C}^i \setminus C_n} c_k,\ \bigcup_{s_i \in S_{C_n}} s_i\Big)$$

$$\Psi_{\text{in}}(O_n) = \frac{1}{|O_n|} \sum_{s_i \in S_{O_n}} \prod_{s_j \in S_{O_n}} R(s_i, s_j), \qquad \Psi_{\text{ex}}(O_n) = R\Big(\bigcup_{s_e \in S_{\overline{O}_n}} s_e,\ \bigcup_{s_i \in S_{O_n}} s_i\Big)$$

$$D(h) = \prod_{C_n \in h} \Phi_{\text{in}}(C_n)\,(1 - \Phi_{\text{ex}}(C_n)), \qquad A(g) = \prod_{O_n \in g} \Psi_{\text{in}}(O_n)\,(1 - \Psi_{\text{ex}}(O_n))$$

**Fast scoring without C++**

- **Resolution.** Masks are scored at analysis resolution (≤ 960 px long side).
- **Disjoint components.** For any subset $C$: $|\bigcup C \cap s| = \sum |c \cap s|$ and $|\bigcup C| = \sum |c|$. So $\Phi_{\text{in}}$ only needs an $n \times N$ intersection-count matrix.
- **Subset unions.** Sampled-mask unions for all $2^n$ subsets are built incrementally: $U[S] = U[S \setminus \{\min S\}] \lor s_{\min S}$. That is 128 ORs at $n = 7$, each counted once.
- **Block cache.** A partition score is a product of block scores. Compute each of the $2^n - 1$ block scores once, then score all $B_n$ partitions ($B_7 = 877$) as products of cached values. No mask work happens per partition.
- **Pre-filter.** Only touching or overlapping objects enter $\mathcal{A}$; cap at $|X| \le 7$.
- **Guards.** An empty denominator gives recall 0. Ties resolve to "no transformation".

**Tests** (existing plus new)

- A genuine disassembly beats an occluded intact object.
- External recall penalises masks that bleed into each other.
- The cached scorer equals brute-force scoring on random masks (property test; brute force is kept as the oracle).
- Partition count is 877 for $n = 7$.
- DAG invariants hold (VISTA Appendix A):
  - temporal adjacency
  - identity kept on NONE
  - new IDs on transformation
  - unique IDs per frame

**C++ is not planned.** Revisit only if profiling shows TIPO maths takes more than 20 % of analysis time.

---

## 5. Data contracts v2

**Source of truth:** `backend/schema/` (Pydantic v2).

`scripts/export_contracts.py` writes:
- `contracts/schemas/*.json`: JSON Schema
- `contracts/fixtures/*.json`: golden examples

Swift (`BrewKit` tests) and JS (Vitest + zod) decode every fixture. CI regenerates the contracts and fails on any diff.

### 5.1 Dataset layout

```text
BrewDataset/<brew_id>/
├── video.mp4            # H.264, audio track removed
├── bed_photo.jpg        # top-down spent bed
├── keyframes/           # Phase 2: bloom_peak.jpg, mid_pour.jpg
├── masks.rle.json       # COCO RLE per analysed frame
├── telemetry.csv        # Phase 2: t_s, weight_g, flow_gs, spout_height_cm
├── brew_graph.json
└── sensory_log.json
```

### 5.2 `brew_graph.json`

```json
{
  "schema_version": "2.0",
  "brew_id": "01JDX6K8M3Q4R5S6T7V8W9XYZA",
  "label": "2026-11-25 Switch #1",
  "created_at": "2026-11-25T09:12:00+01:00",
  "video": { "file": "video.mp4", "fps": 30, "width": 1920, "height": 1080, "analysis_fps": 10, "has_audio": false },
  "setup": {
    "hardware": {
      "dripper": "hario_switch",
      "filter": "cafec_abaca",
      "filter_shape": "cone",
      "grinder": "comandante_c40",
      "grind_setting": "22 clicks",
      "kettle": "fellow_stagg_ekg"
    },
    "bean": {
      "roaster": "Example Roasters",
      "origin": "Ethiopia Guji",
      "variety": null,
      "process": "washed",
      "roast_level": "light",
      "roast_date": "2026-11-10"
    },
    "water": { "name": "Volvic", "tds_ppm": 130, "hardness_ppm": null, "alkalinity_ppm": null },
    "recipe": {
      "name": "Switch hybrid",
      "dose_g": 15.0,
      "water_g": 250.0,
      "water_temp_c": 93.0,
      "steps": [
        { "at_s": 0, "target_g": 50, "valve": "closed", "note": "bloom" },
        { "at_s": 45, "target_g": 250, "valve": "closed", "note": null },
        { "at_s": 120, "target_g": null, "valve": "open", "note": "release" }
      ]
    }
  },
  "state_graph": {
    "nodes": [
      { "id": 0, "frame": 0, "name": "hario_switch_dripper", "attributes": { "valve": "closed" } },
      { "id": 1, "frame": 0, "name": "paper_filter", "attributes": {} },
      { "id": 2, "frame": 120, "name": "switch_with_filter", "attributes": { "valve": "closed" } }
    ],
    "transformations": [
      { "frame": 120, "t_s": 4.0, "type": "assembly", "pre_ids": [0, 1], "post_ids": [2],
        "action": "insert filter", "score": 0.91, "judge_verified": false }
    ],
    "relations": []
  },
  "process_steps": [
    { "phase": "bloom", "start_s": 12.0, "end_s": 52.0, "source": "user",
      "water_added_g": null, "avg_flow_gs": null, "avg_pour_height_cm": null,
      "pour_pattern": null, "valve_state": "closed", "swirl_detected": null }
  ],
  "telemetry": { "file": null, "columns": ["t_s", "weight_g", "flow_gs", "spout_height_cm"] },
  "keyframes": { "bed_photo": "bed_photo.jpg", "bloom_peak": null, "mid_pour": null },
  "analysis": {
    "pipeline_version": "0.1.0",
    "tracker": "sam2.1_hiera_small",
    "mode": "judge_free",
    "tau": 0.8,
    "n_samples": 8,
    "k_points": 1
  },
  "critique": null,
  "provenance": {
    "source": "user_capture",
    "contains_non_commercial_media": false,
    "audio_stripped": true,
    "consent": { "dataset_use": true, "consented_at": "2026-11-25T09:20:00+01:00" },
    "models": [{ "name": "sam2.1_hiera_small", "licence": "Apache-2.0" }]
  }
}
```

### 5.3 `sensory_log.json`

```json
{
  "schema_version": "2.0",
  "brew_id": "01JDX6K8M3Q4R5S6T7V8W9XYZA",
  "taster_id": "igor",
  "tasted_at": "2026-11-25T09:20:00+01:00",
  "blind": false,
  "result": {
    "beverage_g": 212.0,
    "tds_percent": 1.38,
    "brew_ratio": 16.67,
    "extraction_yield_percent": 19.5
  },
  "ratings": {
    "scale": "1-9 liking",
    "acidity": 7,
    "sweetness": 7,
    "mouthfeel": 5,
    "clarity": 8,
    "aftertaste": 6,
    "overall": 7
  },
  "defects": { "scale": "0-3 intensity", "bitterness": 0, "astringency": 1 },
  "flavor_notes": ["bergamot", "jasmine"],
  "comments": "Slight dry finish, open the Switch 10 s earlier next time."
}
```

### 5.4 Rules

- **IDs.** `brew_id` is a ULID; `label` is for humans.
- **Computed fields.** `brew_ratio` (water_g / dose_g) and `extraction_yield_percent` (TDS % × beverage_g / dose_g) are computed server-side and never entered.
- **Phase 2 fields** already exist in v2.0 and stay `null` until filled.
- **Phase sources.** `process_steps[].source` is `auto` or `user`. User edits are kept as labels.
- **Ratings** follow the SCA CVA 9-point liking scale, plus `clarity` for pour-over. Defects are intensities.
- **Phase enum:** `setup`, `rinse`, `dose`, `bloom`, `pour_pulse`, `immersion_steep`, `swirl`, `drawdown`, `finished`.
- **Filter shape:** `cone` or `wave`. Origami takes both; V60 and Switch take cone.

---

## 6. Licensing, privacy, provenance

| Item | Licence | Use |
|---|---|---|
| SAM 2.1 | Apache 2.0 | Phase 1 tracker |
| MobileSAM | Apache 2.0 | Phase 3 candidate |
| Apple Vision (hand pose, instance masks) | Apple SDK | Phase 3 on device |
| YOLO11 / FastSAM (Ultralytics) | AGPL-3.0 | Not shipped unless licensed; offline experiments only |
| SAM 3, Gemma, Qwen | Custom / varies | Check terms before adopting |
| VISTA | CC BY 4.0 | Benchmark and schema inspiration |
| BARISTA | CC BY-NC 4.0 | Offline experiments only, never exported |

**Export enforcement** (`datasets/provenance.py`)

- Exported files must come from `media/brews/` (user capture).
- Anything under the BARISTA root is rejected, and BARISTA file hashes are checked against a denylist.
- Export is refused if `consent.dataset_use` is false.
- Video is re-muxed without an audio track, even if one exists.
- `provenance.models` records every model and licence used to produce the record.

---

## 7. Repository layout

```text
BrewTipo/
├── ARCHITECTURE.md
├── README.md
├── contracts/
│   ├── schemas/                 # JSON Schema generated from Pydantic
│   └── fixtures/                # golden JSON for Python, Swift and JS tests
├── backend/
│   ├── manage.py
│   ├── pyproject.toml           # uv, ruff, pyright, pytest
│   ├── config/                  # settings, urls, Ninja API root
│   ├── brews/                   # Django app: models, api.py, services/, tasks.py
│   ├── schema/                  # Pydantic v2: brew_graph.py, sensory_log.py (no Django imports)
│   ├── tipo/                    # components.py, partitions.py, scoring.py, state_graph.py (pure Python)
│   ├── vision_engine/           # tracker.py, sampler.py, gate.py, pipeline.py, render.py
│   ├── datasets/                # exporter.py, provenance.py, adapters/vista.py, adapters/barista.py
│   ├── scripts/                 # export_contracts.py
│   └── tests/
├── web/
│   ├── package.json
│   ├── vite.config.js           # /api proxy to Django
│   ├── eslint.config.js
│   ├── jsconfig.json
│   └── src/
│       ├── api/client.js        # fetch + zod validation
│       ├── schemas/             # zod mirrors of contracts
│       ├── pages/               # Brews, Prompt, Brew
│       └── components/          # VideoPlayer, PhaseEditor, TastingForm, PromptCanvas
├── ios/
│   ├── BrewTIPO.xcodeproj
│   ├── BrewTIPO/                # App, Views, Camera, Storage, Upload
│   └── BrewKit/                 # Package.swift, Sources/BrewKit, Tests/BrewKitTests
├── BrewDataset/                 # exports (gitignored)
└── scripts/check.sh
```

**Existing prototype files**

| v1 file | v2 |
|---|---|
| `backend/models/schemas.py` | Moves to `backend/schema/`, split into `brew_graph.py` and `sensory_log.py`, bumped to v2 |
| `backend/tipo/scoring.py` | Kept; gains the cached-subset scorer; brute force stays as the test oracle |
| `backend/tipo/state_graph.py` | Kept |
| `backend/models/datasets.py` | Moves to `backend/datasets/adapters/` (VISTA; BARISTA read-only) |
| `ios/BrewTIPO/Models/BrewSchemas.swift` | Moves to `ios/BrewKit/Sources/BrewKit/`, updated to v2 |

---

## 8. Quality gates (`scripts/check.sh`)

| Area | Checks |
|---|---|
| Python | `ruff check`, `ruff format --check`, `pyright` (strict on `tipo/` and `schema/`), `pytest`, `manage.py check`, `makemigrations --check` |
| Contracts | Regenerate schemas + fixtures, then `git diff --exit-code contracts/` |
| Web | `eslint .`, `vitest run` (includes fixture decode), `vite build` |
| Swift | `swift test` in `BrewKit`, `xcodebuild build` for the app (simulator destination) |

Camera and upload are covered by a manual checklist on a device for each release.

---

## 9. Phase 1 plan

**Build order**

1. **Contracts v2:** Pydantic schemas, contract export, fixtures, Swift and zod decoders.
2. **TIPO:** cached scorer, plus property tests against brute force.
3. **Django:** project, models, Ninja API, uploads, token auth, Django-Q2.
4. **Vision pipeline:** PyAV decode, SAM 2.1 tracker, topology gate, TIPO, overlay render, MockTracker tests.
5. **Web:** brew list, prompt page, brew page (overlay, transformations, phase editor, tasting), export.
6. **iOS:** setup, capture, bed photo, tasting, local store, upload queue.
7. **Export:** exporter and provenance checks.

**Exit gate**

- 5 real brews, at least one per dripper, reach `BrewDataset/` from the iPhone with no manual file handling.
- Every exported record validates against v2 and passes provenance checks.
- `scripts/check.sh` passes with zero warnings.
- A 4-minute brew analyzes in under 15 minutes on the M2. Measure first, then tune the stride and model size.

**Not in Phase 1**

- BLE scale
- live overlays and CoreML
- keypoints, valve and swirl detection
- MLLM judge and critique
- VISTA benchmark harness
- C++ kernel and LiDAR
- multi-user and hosting

**Risks**

| Risk | Mitigation |
|---|---|
| SAM 2.1 on MPS is too slow | `hiera_small`, 10 fps stride, topology gate |
| Hands and kettle occlude the dripper | Fixed stand angle; K = 1 sampling; TIPO re-evaluates each frame, so errors don't propagate |
| Prompting every brew is tedious | Reuse prompts when the stand hasn't moved; auto prompts in Phase 2 |
| Ceramic drippers hide the slurry | Use spout/rim geometry and the bed photo; Switch / glass V60 give richer data |

---

## 10. Future phases (kept from v1)

### Phase 2 — Scale, coffee vision, critique

- **BLE scale.**
  - Start with the scale you own, plus a simulator. Timestamps are aligned to the video.
  - Other brands come later. Their protocols are mostly reverse-engineered, so check the licences of any reference code.
- **Scale-driven phases.**
  - A pour is a stretch where weight rises; bloom is the first pour plus the wait.
  - Drawdown end needs vision: total weight stops changing once dripper and server are both on the scale. Detect when the stream into the server stops or the bed is exposed.
  - These fill `telemetry.csv` and the metrics in `process_steps`.
- **Coffee CV.**
  - Track spout-tip and rim-ellipse keypoints.
  - Measure pour height to the rim plane, using each dripper's known rim diameter as metric scale.
  - Compute radial position and wall-bypass ratio.
  - Switch valve state from the stream into the server, with the lever as a fallback.
  - Swirl from dripper-mask centroid oscillation; dense optical flow only if that fails.
- **Auto prompts.** An open-vocabulary detector (licence-checked) proposes object prompts and the user confirms them.
- **Auto-labelling loop.** SAM + TIPO act as the teacher on every brew. User corrections in the web app become the training set for Phase 3 models.
- **VISTA harness.**
  - Metrics: J, J_tr, T_F1 (Jonker-Volgenant matching with the ancestor check) and H_F1.
  - Start with `37_moka`.
- **Critique.**
  - Deterministic diagnostics first: flow per pour, pour height, time to drawdown, plan vs actual, bed photo.
  - The MLLM only phrases those diagnostics and assesses the bed photo: strict JSON, temperature 0.
  - Model: a small local VLM (4–8B, 4-bit, via MLX or Ollama) or an API. 31–35B models don't fit in 16 GB next to SAM.
- **Optional MLLM Judge (τ = 0.5) and Labeler**, using the v1 prompts (5 frames for the Judge, 2 for the Labeler).
- **Graph and keyframes.**
  - BARISTA-style relations on nodes.
  - DAG view in the web app (React Flow).
  - Auto-extracted `bloom_peak.jpg` and `mid_pour.jpg`.

### Phase 3 — On device

- **Distilled models.** Train licence-clean models from the Phase 2 training set and export them to CoreML (FP16/INT8):
  - segmentation
  - spout/rim keypoints
  - stream/valve classifier
- **Live overlay at 15–30 FPS:**
  - Shows masks, pour-height bar, valve badge, phase, timer, weight and flow.
  - Uses a zero-copy `CVPixelBuffer` path.
- **TIPO in Swift.** Port it to Swift + Accelerate if live graph updates are needed. Python stays the reference; both share the fixtures.
- **Keyframes** at full resolution, taken with the photo output during video.
- **LiDAR** as an experiment only, compared against the rim-reference method.

### Later, only if justified

- C++ TIPO kernel, only after profiling.
- N = 32 offline accuracy passes.
- Hosting: PostgreSQL, object storage, multi-user auth.
- Dataset licensing and commercial release.

### Dropped

- Laravel backend option.
- TypeScript and `openapi-typescript`.
- macOS-only Apple Vision OCR as primary scale reader (replaced by cross-platform Apache-2.0 RapidOCR).
