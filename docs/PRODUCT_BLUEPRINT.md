# CivilPlan — Product Blueprint (complete product, not an MVP)

> One sentence: **Upload any drawing — or describe a house — and get a dimensionally accurate, editable building that you can walk through, render, cost, check and export, from the browser, the desktop, or your CAD tool.**

This document is the full product definition. It folds in the ChatGPT research (formats, competitors, CBR, MCP, marketplace) and makes the final decisions on stack, form factor and differentiation. Where this blueprint disagrees with that research, it says so and why.

---

## 0. Decisions at a glance

| Question | Decision |
|---|---|
| Web app or computer software? | **Desktop app first, web second, one codebase.** The UI is React either way: Tauri wraps the React UI in a native macOS/Windows window with a local Python engine. The same React code later runs as the web app. Plugins for Revit / AutoCAD / SketchUp / Blender / Rhino come after. |
| Where does processing run? | **Local-first, cloud optional.** Everything runs on the user's machine at a quality matched to its hardware (auto-detected, §9). Heavy jobs can optionally be sent to a cloud GPU the user chooses, with the price shown before it runs (§10). |
| Reference dev machine | **MacBook Pro M2, 8 GB unified memory, 10-core GPU.** Every R1–R2 feature must run on it at the "Standard" profile. |
| Core language | **Python** for the engine (ezdxf, IfcOpenShell, OpenCV, PyTorch, Blender `bpy` are all Python). **TypeScript** for every UI. **C#** for Revit/AutoCAD add-ins. |
| Source of truth | **CBR — Canonical Building Representation**, a versioned parametric building model. Every importer writes it; every view, render, export reads it. |
| How is it edited? | **One command bus.** UI clicks, AI chat, MCP tools, plugins and CAD connectors all send the same typed operations (`move_wall`, `add_window`…). Undo, history, audit, collaboration and permissions all come from that single log. |
| Backend shape | **Modular monolith + job workers**, not 10 microservices on day one. Modules split out later only when scale demands it. |
| Primary market | **Indian civil engineers, architects, builders** first (AutoCAD 2D-heavy, client presentations, approvals, BOQ), then global. |
| Moat | Accuracy + India-specific workflow (Vastu, bylaw checks, BOQ in local rates, WhatsApp share) + walkthrough quality + open ecosystem (MCP, plugins). |

---

## 1. Form factor: why "web + desktop + plugins"

| Surface | Who uses it | Why it must exist |
|---|---|---|
| **Desktop app** (Tauri 2, macOS / Windows / Linux) — **built first** | Engineers and firms; you during development | React UI in a native window, plus a bundled local engine (Python sidecar) and local models. Works offline, is private by default and costs nothing to run. Tauri uses the system WebView, so it needs far less RAM than Electron, which matters on 8 GB. |
| **Web app** (app.civilplan…) — second | Everyone; clients opening links | Same React code. Adds zero install, collaboration, share links, marketplace and billing. Heavy jobs run on the user's desktop app or on cloud GPUs. |
| **CAD plugins** | Professionals who live in AutoCAD / Revit | "Send to CivilPlan" button inside their tool; live-sync back. This is how you win professionals instead of asking them to switch. |
| **Client viewer** | The engineer's customer | A link (and a WhatsApp-friendly preview) that opens a walkable 3D house on any phone. No login. |
| **MCP server + public API** | AI assistants, developers, automation | Claude / ChatGPT / custom agents can drive the platform with scoped permissions. |

---

## 2. File formats

### 2.1 Import

| Category | Formats | How | Notes |
|---|---|---|---|
| CAD 2D | **DXF** | `ezdxf` | Highest fidelity path. Layers, blocks, dims, units. |
| | **DWG** | ODA File Converter → DXF (desktop); ODA SDK or Autodesk APS (cloud) | ODA needs a commercial membership for a paid product. LibreDWG is GPL — avoid linking it into proprietary code. |
| | DGN | ODA / APS | Later. |
| BIM | **IFC 2x3 / IFC4 / IFC4.3** | IfcOpenShell | Semantic walls/doors/slabs come for free. |
| | RVT | Revit add-in (preferred) or APS Model Derivative | Cannot be parsed directly — never promise it. |
| | PLN (Archicad), SKP (SketchUp) | Via their plugins or IFC export; SKP via SketchUp SDK | |
| Documents | **PDF (vector)** | PyMuPDF path extraction | Detect vector vs scanned per page. |
| | **PDF (scanned)**, TIFF | Rasterise → vision pipeline | |
| | SVG | svgpathtools | |
| Images | **PNG / JPG / JPEG / WEBP / HEIC** | Vision pipeline | Includes phone photos of paper plans (perspective correction). |
| 3D | GLB/glTF, OBJ, FBX, STL, USDZ, 3DM | trimesh / Assimp / rhino3dm | For context models, furniture, site. |
| Exchange | STEP, IGES | OpenCascade (pythonocc) | Only place OCC is required. |
| Hand sketch | Photo of a sketch | Vision pipeline + stronger review UI | Marketing magnet. |
| Measurement | magicplan / RoomPlan (iPhone LiDAR) USDZ/JSON | Importer | Renovation / as-built market. |
| Text | A prompt ("3BHK, 30×40 plot, east-facing") | AI design planner | Generate instead of import. |

### 2.2 Export

GLB/glTF (web, AR), **IFC4** (BIM handoff), **DXF/DWG** (back to AutoCAD, with proper layers), PDF drawing sheets (plans, sections, elevations, schedules, title block), **MP4 walkthrough video**, PNG/JPG renders, 360° panoramas, USDZ (iPhone AR Quick Look), FBX/OBJ, Revit via add-in, SketchUp via plugin, BOQ in **XLSX/CSV/PDF**, BCF (issues), JSON (CBR, public API).

---

## 3. The engine (how a drawing becomes a building)

```
Upload ─▶ Detect & validate ─▶ Adapter (CAD | BIM | PDF-vector | Vision | 3D | Prompt)
      ─▶ Normalise (mm, origin, rotation, levels)
      ─▶ Understand (layers → semantics, OCR dims, symbol detection, room polygons)
      ─▶ Validate + confidence  ─▶  Review UI (only uncertain items highlighted)
      ─▶ CBR (versioned)
      ─▶ Geometry kernel ─▶ glTF / IFC / DXF / drawings / quantities
      ─▶ Scene builder (furniture, materials, lights) ─▶ Web walkthrough · Renders · Video
```

### 3.1 Understanding, by input type
- **DXF/DWG:** layer-name classifier (rules + small ML model trained on FloorPlanCAD), parallel-line pairing → wall centrelines + thickness, block names/geometry → doors/windows, `DIMENSION` entities → scale check, `TEXT/MTEXT` → room names.
- **Vector PDF:** same as DXF after path extraction; scale from dimension text or a user-drawn reference line.
- **Raster/scans:** OpenCV clean-up (deskew, binarise, perspective fix) → wall segmentation (YOLO-seg fine-tuned on CubiCasa5k + FloorPlanCAD rasters) → door/window/stair/fixture detection → PaddleOCR for dimensions and labels → SAM 2 for click-to-fix → vectorisation (Hough + topology repair) → scale solve from OCR'd dimensions.
- **VLM (Qwen2.5-VL local, or a cloud model):** only for hypotheses — legend reading, odd symbols, room-type guesses. It never writes geometry.
- **Missing parameters** (wall height, thickness, sill height): pulled from drawing → project defaults → regional convention → **asked to the user**. Every value is tagged `measured | inferred | confirmed`.

### 3.2 CBR (Canonical Building Representation)
Entities: Project, Site, Building, Storey, Wall, Opening (door/window/void), Slab, Roof, Column, Beam, Stair, Ramp, Railing, Room/Space, Zone, Ceiling, Furniture, Fixture (sanitary, electrical points), MEP run (basic), Annotation, Dimension, Material, Camera, Light, Issue.
Every element carries: stable ID, source provenance (file, layer, page, bbox), confidence, value status, relationships (wall ↔ openings ↔ rooms), revision.
Stored as JSONB rows in Postgres + spatial columns (PostGIS); snapshots in object storage. Maps 1:1 to IFC classes so IFC export is lossless for supported entities.

### 3.3 Geometry kernel
- 2D: `shapely` (room polygons, wall joins, offsets).
- 3D: own parametric builders (wall = profile extrusion with mitred joins; openings = boolean cuts via **`manifold3d`**, which is fast and robust), slabs from room unions, stairs/roofs from parametric generators.
- IFC authoring: IfcOpenShell. STEP/IGES only: OpenCascade.
- The browser has a **TypeScript mirror** of the simple builders (three.js + three-bvh-csg) for instant feedback while dragging; the server result replaces it within ~100 ms.
- *Disagreement with the research:* making OpenCascade the main kernel is overkill for walls/slabs and slows everything. Use it only where B-rep is truly needed.

### 3.4 Validation engine
Open wall loops, self-intersections, openings outside walls, door swing collisions, rooms without access, scale disagreement between dimensions, non-manifold solids, overlapping storeys, minimum room sizes, stair rise/run, headroom. Results become **Issues** (BCF-compatible) shown in the UI, never silent fixes.

---

## 4. Feature catalogue (A–Z, grouped by module)

### Module 1 — Import Studio
- Drag-and-drop any format above; batch upload; Google Drive / OneDrive / Dropbox / email-in.
- Auto page/sheet detection in multi-page PDFs; pick the floor plan sheets; assign storeys.
- **Confidence heat-map review**: green = sure, amber = check, red = needs you. One-click accept-all-green.
- Click-to-fix with SAM 2; draw a missing wall; retype a misread dimension.
- Scale calibration (two-point reference); unit detection.
- Multi-storey stacking by aligning grid/columns.
- Re-import a revised drawing → **diff** (what walls moved) and merge into the existing model.

### Module 2 — Design Generator (AI)
- Prompt or form: plot size, facing, setbacks, BHK, budget, style, Vastu on/off, parking, floors.
- Constraint-based layout generation (room graph → layout solver with OR-Tools) → **4 alternatives** side by side with area tables.
- "Make kitchen bigger", "Swap bedroom 2 and study", "Add a pooja room" on any alternative.
- Facade styles (modern, contemporary Indian, Kerala, Chettinad, minimal), elevation generation.
- Interior auto-furnish per room type with clearance rules.
- Landscape: compound wall, gate, parking, garden, trees.

### Module 3 — 2D/3D Editor
- 2D drafting: walls, openings, rooms, stairs, columns, dims, text, hatches; snapping (endpoint, mid, perpendicular, grid), ortho, numeric input, layers.
- 3D editing: select/move/resize, wall height, storey elevation, roof types, section box, X-ray, measure tool.
- Linked views: plan, 3D, sections, elevations update together.
- Material painter; furniture library browser; lighting presets (morning, noon, golden hour, night).
- Undo/redo, version history with visual diff, named versions ("Client v2"), branches (try an option without touching main).
- Real-time multi-user editing with presence cursors and element locks.
- **AI chat panel**: natural language → previewed command list → approve → applied (always undoable).

### Module 4 — Walkthrough & Render Studio
- **Web walkthrough** (three.js / WebGPU when available): WASD + touch joystick, teleport between rooms, room labels, measurements on tap, day/night toggle, mobile-first, VR (WebXR) and AR (USDZ/Scene Viewer).
- **Baked lighting**: Blender bakes lightmaps into the GLB so the browser walkthrough looks near-photoreal at 60 fps on phones. (Big quality differentiator vs competitors' flat web viewers.)
- **Auto walkthrough video**: room graph → path through doors (A* on navmesh) → smooth spline camera → Eevee render → MP4 with captions, music and logo; 30 s / 60 s / full tour; vertical 9:16 for Instagram/WhatsApp status.
- Stills: Eevee previews, Cycles finals, 360° panoramas, aerial/drone shots, day/night pair.
- AI style variations on renders (diffusion with ControlNet depth/edges from the *real* model so geometry cannot drift); always labelled "artistic".
- Branded client share page: project name, engineer's logo, walkthrough, renders, video, PDF, "Approve design" button with comments.

### Module 5 — Engineering & Business tools
- **BOQ / quantity takeoff**: brickwork, concrete, plaster, flooring, paint, doors/windows, steel estimate (thumb-rule, clearly marked), with **CPWD DSR / state SoR rate packs** and custom rates → cost estimate PDF/XLSX.
- **Bylaw checker** (rule packs per authority — e.g. Tamil Nadu CDBR 2019, other state rules): setbacks, FSI/FAR, ground coverage, height, parking count. Output = checklist, never "approved".
- **Vastu checker** (optional, on by default for India): room-direction scoring with suggestions.
- Sun-path & shadow study, ventilation/daylight indicators per room.
- Structural grid assistant: column/beam suggestion for preliminary layouts, exported to ETABS/STAAD (via IFC/structural formats); clear "for engineer review" labelling.
- Electrical & plumbing point layouts (basic MEP) with symbol legend and schedules.
- Drawing sheet set: plans, sections, elevations, door/window schedules, title block with engineer's stamp area, PDF/DXF.
- Issues & clash list (BCF), RFIs.

### Module 6 — Projects, Team & Client CRM
- Organisations, teams, roles (owner, engineer, drafter, viewer, client), per-project permissions.
- Project dashboard, stages (concept → design → approval → construction), tasks, comments on elements, @mentions.
- Client portal: approvals, comments, versions, payments of milestones (optional).
- Notifications: email, WhatsApp Business API, Slack/Teams.
- Template library: firm's standard wall types, title blocks, material palettes.

### Module 7 — Automation Hub (AI agents, API, MCP)
- **Command bus** exposed as: REST/GraphQL public API, webhooks, **MCP server**, JS plugin API, CAD connectors. Same operations, same permissions, same audit.
- Built-in agent (Claude by default; local LLM via Ollama in desktop mode) with tools: analyse plan, generate options, edit, furnish, render, BOQ, export, report.
- MCP tools (from the research, kept): `list_projects`, `upload_drawing`, `analyze_floor_plan`, `generate_floor_plan`, `generate_3d_model`, `get_building_elements`, `modify_wall`, `add_door`, `add_window`, `generate_design_variations`, `search_furniture`, `apply_material`, `generate_render`, `generate_walkthrough_video`, `check_geometry`, `check_bylaws`, `estimate_boq`, `export_ifc`, `export_glb`, `export_dxf`, `create_report`.
- Safety: read vs write scopes, write ops return a **preview** and need approval unless the token is explicitly allowed to auto-apply; everything reversible; no arbitrary code execution.
- Workflow builder: "When a DXF lands in this Drive folder → convert → furnish → render video → WhatsApp the client link."

### Module 8 — Marketplace & Developer Platform
- Listing types: native UI plugins (sandboxed iframe + scoped API, Figma-style), server plugins (WASM sandbox via Extism), external connectors (OAuth), MCP servers, **asset packs** (furniture, materials), **rule packs** (bylaws for a city, Vastu variants, rate packs).
- Developer portal: SDKs (TS, Python), sandbox org, docs, review & signing, versioning, revenue share.
- First-party connectors: AutoCAD, Revit, SketchUp, Blender, Rhino/Grasshopper, D5 Render, Twinmotion/Unreal (Datasmith), Poly Haven, Sketchfab, BIMobject, Polyfork, Google Drive, OneDrive, Dropbox, Autodesk APS/ACC, Procore, Slack, Teams, WhatsApp, Google Maps/Mapbox/OSM (site context).

### Module 9 — Platform essentials
Auth (email, Google, Microsoft, SAML SSO for firms), billing (Razorpay for India + Stripe global; plans + render/AI credits), usage metering, admin console, audit logs, data residency (India region), encryption at rest, per-tenant isolation, i18n (English, Tamil, Hindi first), accessibility, offline mode (desktop), telemetry with opt-out.

---

## 5. Technology stack (final)

| Layer | Choice | Why |
|---|---|---|
| UI | React + TypeScript, Vite, Tailwind, Radix UI | One UI for web + desktop. |
| 3D | three.js via React Three Fiber, drei, three-bvh-csg, WebGPU renderer when available | You already ship three.js on your portfolio; huge ecosystem. |
| 2D editor | Custom canvas editor on **PixiJS** (GPU, handles 100k entities) with own snapping engine | Konva struggles with big CAD files. |
| Desktop | **Tauri 2** + Python engine as sidecar (PyInstaller/uv bundle) | Small, native, offline. |
| Marketing/share pages | Next.js (SSR for SEO and link previews) | |
| API | **FastAPI** (Python 3.12), Pydantic models shared as JSON Schema → TS types | |
| Realtime | WebSockets (FastAPI) broadcasting ordered command log; Redis pub/sub | Server-authoritative ops — simpler and safer than CRDTs for geometry. |
| Jobs | **Celery + Redis** (CPU queue, GPU queue, Blender queue) | Long renders, retries, priorities. |
| DB | **PostgreSQL 16 + PostGIS**; pgvector for asset/furniture semantic search | |
| Storage | S3-compatible (AWS S3 / Cloudflare R2; MinIO for self-host/on-prem) | |
| CAD/BIM | ezdxf, ODA SDK/File Converter, IfcOpenShell, pythonocc (STEP/IGES), rhino3dm, trimesh | |
| Vision/AI | PyTorch (MPS on Mac, CUDA on NVIDIA), Ultralytics YOLO-seg (nano/small), SAM 2.1 tiny/small, OpenCV; exported to **ONNX / CoreML** for desktop inference | Small models run fine on M2. |
| OCR | **RapidOCR** (PaddleOCR models on ONNX Runtime, runs on any machine); **Apple Vision** text recognition on macOS as the fast path | PaddlePaddle itself has no Apple-GPU support. |
| VLM | Optional. Off on 8 GB machines (or cloud). Qwen2.5-VL-3B 4-bit via MLX/Ollama on 16 GB+; 7B on 32 GB+ / NVIDIA | A 7B VLM does not fit beside the app in 8 GB. |
| LLM agent | Provider-agnostic tool-calling layer. Cloud model (user's key) by default; local small model via Ollama/LM Studio (both already installed) on Standard+ | |
| Layout solver | Google OR-Tools (CP-SAT) | |
| Rendering | three.js real-time (all tiers); Blender 5.x headless (`bpy`): Eevee (stills, video), Cycles (finals, light baking) | Free and scriptable. Blender 5.2.2 LTS is already installed on the dev Mac. |
| Video | Blender → FFmpeg (H.264/H.265, 16:9 and 9:16) | |
| Plugins | Revit/AutoCAD: C# .NET add-ins; SketchUp: Ruby; Blender: Python add-on; Rhino: RhinoCommon/MCP | |
| Infra | Docker, Kubernetes (k3s/EKS), GPU node pool (autoscale to zero), Cloudflare CDN | |
| Observability | OpenTelemetry, Prometheus, Grafana, Sentry | |
| Auth | Keycloak (OIDC + SAML) or WorkOS for SSO | |
| Payments | Razorpay + Stripe | |

### Repository layout (monorepo)
```
civilplan/
├── apps/
│   ├── web/            React app (editor, viewer, marketplace)
│   ├── desktop/        Tauri shell + sidecar bootstrap
│   ├── site/           Next.js marketing + share pages
│   └── viewer-lite/    tiny client walkthrough bundle
├── engine/             Python: the product's brain
│   ├── cbr/            schema, commands, validation
│   ├── ingest/         dxf, dwg, ifc, pdf, raster, mesh, prompt
│   ├── understand/     layer rules, vision models, ocr, scale
│   ├── geometry/       walls, openings, slabs, roofs, stairs, export
│   ├── analysis/       boq, bylaws, vastu, sun, clashes
│   ├── generate/       layout solver, furnishing, facades
│   ├── render/         blender scripts, bake, camera paths, video
│   └── agent/          llm tools, mcp server
├── api/                FastAPI app, auth, websockets, jobs
├── workers/            celery entrypoints (cpu, gpu, blender)
├── connectors/         revit/, autocad/, sketchup/, blender/, rhino/, drive/...
├── sdk/                ts/, python/ (plugins + public API)
├── packages/           shared TS: ui kit, cbr types, three builders
├── models/             training code, datasets manifests, eval
├── rulepacks/          bylaws, vastu, rates (versioned data)
├── assets/             furniture & material library manifests (with licences)
└── infra/              docker, k8s, terraform, monitoring
```

---

## 6. Competitive position

Closest rivals: **4Lines, Empoli, Reviz** (all-in-one), Planner 5D / RoomSketcher (consumer), and tool chains (AutoCAD + SketchUp + Lumion/D5).

| Where we win | How |
|---|---|
| Accuracy you can trust | CAD-first parsing, provenance + confidence on every element, validation issues, never silent assumptions. |
| Built for Indian practice | Vastu, state bylaw rule packs, CPWD/SoR BOQ, Tamil/Hindi UI, WhatsApp sharing, Razorpay, India data region. |
| Walkthrough quality on a phone | Baked lighting GLB + auto-generated vertical video. Clients actually open it. |
| Works where engineers already are | AutoCAD/Revit plugins with round-trip, not "move to our app". |
| Private by default | Desktop app with local models for confidential drawings. |
| Open | MCP server, public API, plugin + rule-pack marketplace. |

Before locking pricing, run the benchmark from the research: same 3 drawings (simple DXF, two-storey, old scan) through 4Lines, Empoli, Reviz and CivilPlan; measure wall error, dimension error, room IoU, time, editability. Also interview 5–10 practising engineers.

---

## 7. Build order (complete product, delivered in release trains)

Scope is the full product above; this is the order work lands so each train is shippable and the next builds on it.

Desktop-first: R1–R5 run entirely on the reference M2 / 8 GB Mac with no servers. The web app and cloud services come in R6, built on the same React UI and engine.

| Train | Lands |
|---|---|
| **R1 Desktop core** | Monorepo, Tauri + React shell, Python engine sidecar, **hardware profiler + quality profiles (§9)**, CBR + command bus, DXF + vector-PDF import, review UI, geometry kernel, 2D plan view, 3D walkthrough, GLB export, bundled CC0/CC-BY asset pack (low + mid LODs), local project storage (SQLite + files). |
| **R2 Visual** | Auto-furnish, materials and lighting presets, Blender job runner, Eevee stills, **walkthrough video (browser capture + Eevee)**, Cycles finals, light baking (Pro+), offline client package (a self-contained HTML viewer + MP4 + PDF). |
| **R3 Cloud boost** | Compute-provider plugins (§10): your own remote GPU PC, rented GPUs (RunPod / Vast.ai / Modal), Blender render farms, hosted AI APIs. Cost estimator, budget cap and price shown before each job. |
| **R4 Vision AI** | Raster/scan/photo pipeline, OCR (RapidOCR / Apple Vision), SAM 2 fix tool, scale solving, confidence heat-map, model training + evaluation (training itself runs on cloud GPU). |
| **R5 Professional** | DWG, IFC import/export, DXF export with layers, drawing sheets, BOQ + rate packs, bylaw + Vastu checks, multi-storey, versions/branches. |
| **R6 Web + sync** | Web app from the same React code, accounts/orgs, cloud sync, share links, real-time collaboration, client portal, Postgres/S3 backend. |
| **R7 AI Design** | Prompt-to-plan generator (OR-Tools), alternatives, AI chat editing, facades, landscape, style variations, Indian home asset pack. |
| **R8 CAD plugins** | AutoCAD, Revit, SketchUp, Blender, Rhino connectors with round-trip sync. |
| **R9 Ecosystem** | Public API, MCP server, webhooks, workflow builder, plugin SDK, marketplace, rule-pack/asset-pack publishing. |
| **R10 Scale & Enterprise** | SSO, audit, data residency, on-prem, billing/credits, observability, GPU autoscaling, security review. |

Honest sizing: 4Lines/Empoli-level products are built by funded teams over years. Solo, R1–R2 is months of focused work; the full catalogue needs a small team. The architecture above lets you start anywhere without rewrites, because everything hangs off the CBR + command bus.

---

## 8. Risks to manage early

| Risk | Mitigation |
|---|---|
| DWG/RVT licensing | ODA membership / APS budget; plugin route for Revit. |
| Scan accuracy | Review UI first-class; publish accuracy per input type; continuous eval set. |
| GPU cost (renders, video) | Local-first; cloud only on demand with a price shown first; never keep a GPU server running idle (§10). |
| 8 GB RAM on the dev Mac | Memory guard in the job scheduler: never run Blender and a local LLM at the same time; small models only; one heavy job at a time. |
| Low disk (25 GB free on the dev Mac) | Download models on demand, keep Blender caches in the project folder with cleanup, prune Docker images. Aim for 40 GB+ free. |
| Asset licences | Store licence + attribution per asset; only CC0/CC-BY/commercial-cleared in paid outputs (Polyfork is CC BY → credit it). |
| Liability | Every check labelled advisory; no "structurally safe" or "approved" claims. |
| AI edits breaking models | Preview → approve → undo; validation after each command batch. |
| Scope creep | The train order above; each train must ship and be used before the next. |

---

## 9. Hardware auto-detect and quality profiles

The app measures the machine on first launch (and when hardware or power changes), picks a profile, and every feature adapts to it. Users can always override the profile.

**What it detects:** OS, chip, CPU cores, RAM (unified memory on Apple Silicon), GPU vendor/model, VRAM, Metal / CUDA / ROCm availability, free disk, battery vs mains power. It then runs a ~15-second micro-benchmark: a small Blender scene plus one ONNX YOLO inference. The web app uses `detect-gpu` (GPU tier 0–3) and checks for WebGPU support.

| Profile | Typical machines | Assets | Lighting & render | Walkthrough video | AI models |
|---|---|---|---|---|---|
| **Lite** | Old laptops, Intel iGPU, 8 GB Windows, phones (web) | Low-poly only (≤5k triangles), 512 px–1K textures (KTX2) | Real-time lights + SSAO, no baking | Browser capture 720p | YOLO-nano, RapidOCR, manual fix tools (no SAM) |
| **Standard** | **Apple M1/M2/M3 8–16 GB (your Mac)**, 4–6 GB NVIDIA laptops | Low + mid LOD, 1K–2K textures | Eevee stills; light baking optional, in background, only on mains power | Browser capture 1080p (default); Eevee 720p "HQ" with a time estimate | YOLO-small, SAM 2.1-tiny, RapidOCR / Apple Vision; LLM in the cloud, or a 1.5–3B local model only while Blender is idle |
| **Pro** | Apple 16–32 GB, NVIDIA 8–12 GB VRAM | Mid + high LOD, 2K–4K textures | Baked lighting by default, Cycles finals | Eevee 1080p | SAM 2.1-small, VLM 3B (4-bit) |
| **Ultra** | NVIDIA 16–24 GB+, Apple Max/Ultra 64 GB+ | Full quality | Cycles everywhere | Cycles 1080p/4K | VLM 7B, parallel jobs; can act as a render node for a team |

**Rules:**
- The scheduler checks free RAM before starting a job and queues it if memory is short. On 8 GB, Blender and a local LLM never run together.
- On battery, the app drops one profile and pauses bakes.
- Every asset has LOD variants (low, mid, high) and texture sizes, so the profile picks the variant and the scene never needs rebuilding.
- Web GLBs use Draco or meshopt compression with KTX2 textures.

### 9.1 Measured on the reference Mac (M2, 8 GB, 10-core GPU, Blender 5.2.2, 30 Nov 2026)
Test scene: 12×8 m two-room shell with 40 untextured furniture blocks, a sun and an area light, rendered at 1920×1080.

| Test | Result | What it means |
|---|---|---|
| Eevee, 1080p | **2.45 s/frame** | A 60 s, 30 fps video (1,800 frames) takes **~73 min** for this simple scene. A furnished, textured house will likely be 2–4× slower (2.5–5 h). That's too slow as the default, so Standard defaults to browser capture. |
| Cycles (Metal GPU), 1080p, 128 samples + denoise | **197 s (~3.3 min) per still** | Fine for a few final images. Expect 5–10 min each for a real furnished scene. Cycles video is impractical locally. |
| Peak memory (Blender process) | **~1.9 GB** | Fits in 8 GB next to the app, but not next to a 7B local model. |
| Browser capture (three.js, real time) | ≈ video length (60 s video in ~1–2 min) | Instant, free, works on every profile. Quality is near-Eevee with good materials and baked lighting. |

The furnished-scene multipliers above are estimates. R2 adds a real furnished benchmark to the profiler.

---

## 10. Compute options and cost

**Why "GPU cost" appears at all:** rendering and AI need a GPU. On the user's own machine that's free. If *we* run GPUs on servers for users, someone pays for every hour those servers are on. The danger isn't the cost of each job, which is cents. It's a GPU server left running 24×7, which costs about $250–500/month (≈₹21k–42k) even when nobody uses it. So the rule is **local by default, rented GPU only on demand, nothing left running.**

| Option | Who pays | Setup | Speed | Privacy | Best for |
|---|---|---|---|---|---|
| **Local (this machine)** | Free | None | Per profile (§9) | Full | Default for everything |
| **My other computer** (a gaming PC with an NVIDIA GPU at home or office, reached over LAN or Tailscale) | Free | Install the "CivilPlan render node" | Fast | Full | Users who own a desktop GPU |
| **Rented GPU, pay-per-second** (RunPod Serverless, Modal, Vast.ai; user's own API key) | User | Paste an API key | Very fast | Data leaves the device, but only for that job | Videos, Cycles finals, light baking, big AI models |
| **Blender render farms** (e.g. GarageFarm, RebusFarm, Blendergrid, Ranch Computing) | User | Account with the farm | Very fast, many machines | Commercial NDA terms | Long 4K Cycles videos |
| **Free community farm** (SheepIt) | Free | Account | Queued | **Public, so not for client work** | Hobby / demo only |
| **Hosted AI APIs** (cloud LLM/VLM, Replicate, fal) | User (per call) | API key | Fast | Data leaves the device | Agent chat, VLM, text-to-3D furniture |
| **CivilPlan Cloud credits** (from R6) | User buys credits; we run serverless GPUs that scale to zero | None | Fast | Our DPA, India region | Non-technical users |

**Rough cost per job on a rented RTX 4090-class GPU.** Assumptions: about $0.35–0.80/hr rental (check current provider pricing), and per-frame times extrapolated, not measured.

| Job | Local M2 | Rented GPU time | Approx. cost |
|---|---|---|---|
| 60 s walkthrough, Eevee 1080p, furnished | 2.5–5 h | ~10–20 min | **$0.06–0.25 (≈₹5–20)** |
| Cycles final still, 1080p | 5–10 min | ~20–60 s | < $0.02 (≈₹1–2) |
| Light bake, small house | ~15–45 min (estimate) | ~2–5 min | < $0.05 |
| 60 s Cycles video, 1080p | impractical | ~1–2 h | $0.50–1.60 |
| Fine-tuning the YOLO wall model (one-off, development) | not possible | ~3–8 h | $2–6 |

**In the app:**
- Before any heavy job, a dialog shows the choice, for example: *"Local: ~70 min, free · My GPU PC: ~8 min, free · RunPod: ~12 min, ≈₹12"*.
- Settings has a monthly budget cap and per-provider keys stored in the OS keychain.
- Every compute option is a **compute-provider plugin** with the same interface (`estimate`, `submit`, `status`, `fetch`). That makes new providers a marketplace item, not a rewrite.
- Jobs send only the packed scene (`.blend` + assets), never the original drawings unless the user opts in.

---

## 11. Asset libraries

Licence decides where an asset can go. Our app ships assets inside the 3D files sent to clients, so we may bundle and redistribute only assets whose licence allows it.

### 11.1 Bundled in the app (redistributable)
| Library | Licence | What we take | Notes |
|---|---|---|---|
| **Polyfork** | CC BY | Low-poly furniture, rooms, kits (already used in the portfolio) | Credit required, shown in the viewer's credits line. Use for the Lite/Standard LOD. |
| **Poly Haven** | CC0 | High-quality furniture models, PBR textures, HDRIs | Public API. Mid/high LOD and all HDRI skies. |
| **ambientCG** | CC0 | 2,000+ PBR materials (tiles, wood, concrete, plaster, fabric), HDRIs | Main material library, auto-sized to 1K/2K/4K. |
| **Kenney** (Furniture Kit etc.) | CC0 | Very light stylised furniture | Lite profile fallback. |
| **Quaternius** | CC0 | Low-poly furniture and building packs | Lite profile. |
| **ShareTextures** | CC0 | Archviz textures and some models | Extra floors and walls. |
| **CGBookcase**, **3DTextures.me** | CC0 | PBR textures | Extra materials. |

### 11.2 Connected through the user's own account (user licence, not bundled)
| Library | Good for | Integration |
|---|---|---|
| **BlenderKit** | Huge archviz-quality furniture and material library (free + paid) | Search/download through the user's BlenderKit account inside the app; assets stay in the user's projects. |
| **Sketchfab** | Millions of models; many downloadable under CC licences | Download API with the user's OAuth login; licence and attribution are stored per asset. |
| **Fab (Epic, incl. Quixel Megascans)** | Photoscanned materials and props | User imports files they own; respect Fab licence terms. |
| **Poliigon** | Premium textures/models (some free) | User account import. |
| **3D Warehouse** | Very large SketchUp furniture catalogue, incl. manufacturers | User import (SKP → GLB), not redistributed by us. |

### 11.3 Manufacturer BIM objects (Professional mode: real products, real sizes)
**BIMobject**, **NBS National BIM Library**, **bimstore**, **Polantis**. IFC/RVT objects carry product data (dimensions, codes) for the BOQ. Users download them through their accounts, and later partner APIs.

### 11.4 Premium archviz stores (user brings their own files only)
**3dsky / 3ddd, Evermotion Archmodels, Design Connected, CGTrader, TurboSquid.** These are top quality, but their licences forbid redistributing them through our library. We support importing files the user bought (FBX/OBJ/MAX→GLB), and they stay private to that user's projects.

### 11.5 Gap we fill ourselves: the "Indian home pack" (R7)
None of the libraries above cover Indian homes well. We'll build or commission a CC-BY/owned pack with:
- **Fixtures:** pooja unit, diwan, Indian modular kitchen with granite platform, chimney, sliding windows with grills, ceiling fans, overhead water tank, shoe rack, wash area.
- **Materials:** vitrified tiles, granite, Kota stone, Athangudi tiles, red-oxide floor, cement plaster, laterite.

Later, partner with tile and paint brands (catalogue + colour data through partnerships, not scraping).

### 11.6 AI-generated assets (cloud tier)
Text/image-to-3D models (e.g. Hunyuan3D, TRELLIS) for one-off custom furniture. These need cloud GPU, not 8 GB. Check each model's licence (some exclude certain regions or commercial use) and label results "AI-generated".

### 11.7 Asset manifest (one record per asset)
`id, source, licence, attribution, url, category, room_types[], real_size_mm, lods{low,mid,high}: {tris, file}, textures{512,1k,2k,4k}, materials[], tags, embedding (pgvector/sqlite-vec)`. The profile picks the LOD, the licence decides whether the asset can be bundled or exported to a client package, and attribution is auto-collected into the credits.

---

## 12. Status: R1 (desktop core) — built 2 Dec 2026

**Done and tested on the reference Mac (M2, 8 GB):**
- Engine (`engine/`): DXF import (layers, blocks, nested inserts, unit detection incl. unitless files) and vector-PDF import (scale note detection, sheet-frame removal, window triple-line detection, dominant-thickness filter); wall pairing → corner/T-junction snapping → openings from gaps + symbols → rooms named from labels with carpet area; CBR model with value status (measured / inferred / confirmed / user), confidence and provenance on every element; validation issues with one-click fixes; command bus (`add_wall`, `move_wall`, `move_wall_endpoint`, `update_wall`, `add_opening`, `update_opening`, `delete_element`, `rename_room`, `rename_project`, `update_settings`, `confirm_values`, `calibrate_scale`); SQLite revision history with undo/redo; geometry kernel → GLB with named parts; hardware profiler (Lite/Standard/Pro/Ultra, battery drop, 8 GB memory guard, benchmark score); local API on 127.0.0.1:8765.
- UI (`apps/desktop/`): home with drag-and-drop import, sample house and the "This computer" profile card with override; plan editor (select, drag walls, drag ends, drag openings, draw walls with snapping, add doors/windows, calibrate, delete, undo/redo, confidence heat-map); review panel; inspector with value-status badges; rooms list; 3D orbit view with click-to-inspect; walk mode with collision and room jumps; GLB + CBR JSON export.
- Tests: 14 engine tests (DXF and PDF give the same model; unit inference; commands; API flow incl. undo/redo; GLB structure). UI checked in the browser: import, confirm, 3D, walk, wall drag, undo, door tool, heat-map.

**Update:** Rust is now installed; the Tauri shell compiles and runs (`npm run tauri dev`). The release sidecar script still hasn't been run.

**Deviations from the plan above (deliberate, for R1):**
- Openings are built by splitting walls into boxes, not boolean cuts, so `manifold3d` isn't needed yet. It comes back for curved walls and roofs.
- The plan view uses SVG, not PixiJS. That's fine for house-sized drawings; switch when big CAD files arrive (R5).
- The bundled asset pack and furniture move to R2, together with auto-furnish (they're only useful together).
- Door swing side isn't stored yet (doors always open to the wall's left side). It gets a `swing` field in R2.
- In the desktop window, the GLB/JSON download links need Tauri's save dialog (R2). They work in the browser build.

---

## 13. Status: R2 (visual) — built 2 Dec 2026

**Done and tested on the reference Mac (M2, 8 GB):**
- **Door swings:** every door stores its `hinge` (start/end jamb) and `swing` (left/right side). Inferred doors open into the smaller room (inward from outside), hinged on the jamb nearer a room corner. The user can flip either side, and their choice is kept.
- **Asset pack (`engine/civilplan_engine/assets/library.py`):** 24 parametric items made for CivilPlan (CC0), with a §11.7 manifest. They span beds, wardrobes, sofas, TV unit, dining sets, kitchen counters (sink, hob + chimney), fridge, WC, basin, shower, washing machine, pooja unit, bookshelf, plants and shoe rack. Mesh detail follows the profile. Any item can be replaced by dropping `<asset id>.glb` into the user asset folder (Poly Haven, Kenney, the user's own models).
- **Auto-furnish (`design/furnish.py`):**
  - It places items by room type, keeping clear of door swings, walk-through space at doors, windows (for tall items) and the TV sight line. It leaves usable space in front of beds, counters and wardrobes.
  - It keeps anything the user moved or added, and reports what it couldn't place.
  - Commands: `auto_furnish`, `add_furniture`, `update_furniture`, `clear_furniture`, plus `delete_element`.
- **Styles and lighting (`assets/materials.py`):**
  - Four style presets: Warm modern, Classic Indian, Minimal white, Dark contemporary.
  - Procedural floor textures: vitrified, marble, granite, Kota stone, red oxide, Athangudi, wood, anti-skid, cement.
  - Each wall face takes the paint of the room it faces; walls are split at T- and X-junctions.
  - Per-room floor and paint overrides, and three lighting presets: day, golden hour, night with lamps.
  - Commands: `set_style`, `set_lighting`, `set_room_finish`.
- **Walkthrough planner (`design/tour.py`):**
  - Builds a room graph through doors.
  - Opens with a drone shot down to the entrance, then visits every room depth-first, walking through doorway centres and pausing to look around.
  - Rounded corners and smoothed look direction. The same route drives the Walk view's "Play tour", the quick video, the Blender video and the client package.
- **Render jobs (`render/jobs.py`, `render/blender_scene.py`):**
  - One background worker, so only one heavy job runs at a time (8 GB rule). Live progress, ETA and cancel.
  - Job kinds: Blender Eevee or Cycles stills (aerial cut-away plus an interior view per room, shot from the doorway), and Blender Eevee walkthrough video (PNG frames → H.264 MP4 via ffmpeg, bundled with `imageio-ffmpeg`).
  - Quick video is rendered by the app's own 3D view frame by frame (deterministic, any machine) and encoded by the engine.
- **Measured on this Mac:**
  - Eevee stills at 1080p take 9–13 s each.
  - A 39 s quick walkthrough at 720p was ready in 27 s.
  - Eevee video at 480p and 8 samples runs at about 0.35 s per frame.
- **Saving:** files go to `~/Downloads/CivilPlan Exports/<project>/`, with a "Show" button that reveals them in Finder or Explorer. This replaces browser downloads and works the same in the desktop window.
- **Offline client package (`render/package.py` + `apps/desktop/src/client/viewer.ts`):** a zip containing:
  - `index.html`, which opens by double-click with no internet: a 3D overview, walk, tour playback, the video, renders, and a room schedule with floor finishes.
  - `model.glb`, the stills, `walkthrough.mp4` and a README.
  - Rebuild the embedded viewer with `npm run build:client-viewer`.
- **UI:**
  - Design tab: furnish, styles, lighting, asset library.
  - Room inspector: floor and paint swatches, furnish this room, add an item.
  - Furniture inspector: rotate, resize resizable items, remove.
  - Door inspector: flip swing or hinge.
  - Furniture in the plan: drag to move, `R` to rotate.
  - Render studio: quick video, HQ video, stills, results with inline video and image, save, client package.
  - Offline studio reflections in the 3D view.
- **Tests:** 25 engine tests. The 11 new ones cover the asset pack, door swings, furnish rules (inside room, no overlaps, clear of swings), user items kept, finishes, the furnished GLB, the tour, camera presets, estimates, and the API end to end (browser capture → MP4 → save → client package).

**Not in this build (moved, with reasons):**
- **Light baking (Pro+):** not useful on the 8 GB reference Mac, and needs UV unwrapping per mesh. Moved to R3 together with cloud rendering, where Pro-class GPUs are available.
- **Cycles video:** deliberately refused locally (§9.1: about 3 min per frame). It belongs to R3 cloud rendering.
- **Furnished benchmark in the profiler:** render estimates use the measured §9.1 numbers × 1.6 for furnished scenes. The real numbers above match within about 30%.
- **The PDF in the client package:** the package has an HTML room schedule. A printable PDF (plan sheet + schedule) comes with BOQ in R5.

---

## 14. Status: R4 (vision) — built 3 Dec 2026

**What it reads:** PNG/JPG/WEBP/TIFF/BMP/HEIC images, scanned PDFs (an image-only PDF goes to vision automatically), and phone photos of paper plans.

**Pipeline (`engine/civilplan_engine/vision/`), all local:**
1. **Clean-up (`image.py`):**
   - Finds the sheet in a photo and fits each paper edge with a line for exact corners. The background must be darker than the paper, so scans with printed borders are left alone.
   - Undoes perspective, flattens uneven lighting and deskews to the plan's own axes.
   - The ink mask combines adaptive thresholding with "clearly dark is always ink", so solid fills stay solid, and keeps 1-pixel CAD lines.
2. **OCR (`ocr.py`):**
   - Apple Vision on macOS: built into the OS, on-device, about 0.5 s per sheet, no download. RapidOCR elsewhere if installed; without OCR, imports still work.
   - Reads room names, room sizes (metres, mm, feet-inches, including OCR's Cyrillic "Х") and "SCALE 1:N". Small images are upscaled first.
3. **Vectorise (`vectorise.py`):**
   - Long horizontal and vertical morphological openings, sized to the thickest wall on the sheet. Bands split into constant-thickness rectangles.
   - Thin band → centre line; solid band → two faces; hollow band (a window drawn inside a solid wall) → its own thin lines.
   - Sheet borders are removed in image space (long lines within 6% of the edge).
   - The result has the same form as a vector PDF, so the proven wall-pairing logic does the rest.
4. **Windows:** a short line centred between two wall faces becomes a window, and the faces are cut there.
5. **Scale solving:**
   - A scale note on a sheet of known DPI is exact; room sizes then only cross-check it.
   - Otherwise every room-size note votes mm-per-pixel, read both as clear and as centreline sizes, and the reading whose votes agree best wins.
   - Photos: room sizes measure x and y separately, so the aspect-ratio error of an angled photo is corrected and the sheet is read again.
   - No text at all → 230 mm wall assumption, flagged for Calibrate.
6. **Doors:** every gap is tested for a swing arc (hinge at either jamb × either side × three leaf insets). A found arc gives a door with measured hinge and swing.
7. **Review:** image geometry never counts as "sure" (confidence ≤ 0.8). The Review panel shows how the sheet was read (OCR engine, scale source, number of door arcs).

**In the app:**
- The scanned drawing shows behind the plan (Scan toggle with opacity).
- **Trace wall** (T): click a wall in the scan, on it or between its two lines, and its thickness and length are measured from the image. It replaces the planned SAM 2 click-to-fix: instant, no model, exact for drawn walls.
- Room names now come from the drawing's labels whenever walls change, so deleting and re-tracing a wall keeps every name in its room. This applies to DXF and PDF imports too.

**Also improved for DXF/PDF:** door swings are read from the drawn arc (`_swing_from_symbol`), not guessed.

**Accuracy** (`uv run python -m civilplan_engine.vision.evaluate`, sheets made from the sample house):

| Sheet | Walls (recall / precision) | Openings | Door swings | Rooms named | Scale error |
|---|---|---|---|---|---|
| CAD print scanned at 150 dpi | 1.00 / 1.00 | 12/12 | 5/5 | 5/5 | 0.01% |
| Same at 100 dpi | 1.00 / 1.00 | 12/12 | 5/5 | 5/5 | 0.01% |
| Hand-drafted, solid walls, feet-inch sizes, no scale note | 1.00 / 1.00 | 12/12 | 5/5 | 5/5 | 0.15% |
| Same, scanned 3.5° crooked | 1.00 / 1.00 | 12/12 | 5/5 | 5/5 | 0.0% |
| Phone photo (angle, uneven light, noise, JPEG) | 1.00 / 1.00 | 12/12 | 5/5 | 5/5 | 0.07% |
| Scanned PDF | 1.00 / 1.00 | 12/12 | 5/5 | 5/5 | 0.0% |

Each sheet takes 0.3–2.5 s on the M2. These sheets are synthetic and drawn cleanly; real client drawings will be messier, so the next step is a set of real Indian plans with hand-checked answers.

**Not in this build:**
- **Model training (YOLO on CubiCasa5k / FloorPlanCAD):** the classical pipeline reaches these scores without a model, and training needs cloud GPUs (R3). It comes back when real plans show what the classical pipeline misses; the evaluation harness is where that will be measured.

### 14.1 Added 5 Dec 2026: angled and curved walls, stairs, fixtures, sketches, several plans per sheet

- **Angled and curved walls from images** (`vectorise.angled_walls`):
  - After the straight-wall pass, the remaining ink is closed, so double lines become one band.
  - Wall-thick material is thinned to a centreline. Junctions are found by crossing number, so slanted lines aren't chopped.
  - Each piece is simplified into straight chords with a measured thickness.
  - Straight-wall rectangles now break when their edges drift, so a diagonal band is left for this pass.
  - Free ends are trimmed (pencil overshoot), snapped onto the wall they nearly touch, or extended up to 900 mm to the wall ahead.
- **Stairs** (`build._extract_stairs`, any source):
  - Five or more equal, aligned, evenly spaced lines (going 180–350 mm) are a flight.
  - New CBR `Stair` element (position, rotation = the way up, width, run, treads), with `add_stair` / `update_stair` (flip, width, treads) and delete.
  - Drawn in plan (treads and arrow) and 3D (steps you can't walk through). Auto-furnish keeps them and their landing clear.
  - A room holding a stair is named "Staircase". The direction is flagged for review.
- **Fixtures:**
  - Images: symbols inside rooms are measured. Crossed square → shower, bowl framed on all sides → basin, bowl with cistern → WC, inner rectangle → bathtub or kitchen sink.
  - DXF: blocks named WC, basin, sink, shower, bath, bed, sofa, dining, wardrobe, fridge, washing machine.
  - They become furniture with status "measured", turned so their back is against the nearest wall. Auto-furnish keeps them. A `bathtub` asset was added.
- **Freehand pencil sketches** (`vision/sketch.py`):
  - Used when ruled lines find fewer than two rooms or cover under half the ink; the reading with more named rooms wins.
  - Strokes are thinned, simplified, snapped to the axes within 12° and merged along each wall line; door gaps stay. Short bent strokes are left to the door finder.
  - Pairs of tick marks across a wall become windows.
  - Thicknesses are assumed (outer 230 mm, inner 115 mm) before the room sizes solve the scale.
  - OCR fixes for handwriting: mixed-up foot and inch marks (`12"7"`), "BEDROOMI" → "Bedroom 1", and labels read upside down are re-read rotated.
- **Several plans on one sheet** (`read.read_images`, `ingest.import_files`):
  - Groups of walls that don't touch are separate plans, each with its own rooms. Each becomes its own project, named from the title under or over it ("… – Ground Floor Plan").
  - The API returns the first project with `siblings`, and the app tells you how many projects were made.
- **DXF export with layers** (`export/dxf.py`, an R5 item, built now to test the importer):
  - Layers A-WALL, A-DOOR (leaf + arc), A-GLAZ, A-STRS, A-FURN (one block per asset), A-ANNO, with the original drawing's coordinates restored.
  - The extras house survives a round trip exactly: 11/11 openings, 6/6 rooms, the stair and all 4 fixtures.

**Evaluation now** (`uv run python -m civilplan_engine.vision.evaluate`). The first six rows are unchanged. The extras house has a 45° wall, a curved sit-out, a stair and 4 fixtures.

| Sheet | Walls (recall / precision) | Openings | Rooms named | Scale error | Stairs | Fixtures |
|---|---|---|---|---|---|---|
| Extras house, CAD outline | 1.00 / 0.97 | 10/11 | 6/6 | 0.3% | 1/1 | 3/4 |
| Extras house, hand-drafted solid | 0.99 / 0.99 | 10/11 | 6/6 | 1.3% | 1/1 | 3/4 |
| Extras house, phone photo | 1.00 / 1.00 | 9/11 | 6/6 | 0.16% | 1/1 | 3/4 |
| Sample house, freehand pencil sketch | 1.00 / 0.92 | 7/12 | 5/5 | 0.14% | — | — |
| Two plans on one sheet | 2 projects, named "Ground Floor Plan" and "First Floor Plan" | | | | | |
| Extras house, freehand sketch (curves, chamfer, handwriting) | 0.23 / 0.41 | 0/11 | 1/6 | 30% | 0/1 | 0/4 |

**Known weak spots:**
- **Sketches with curves and angled walls fail.** The pencil curve breaks into many short strokes, and handwriting OCR garbles most room sizes ("93\"×781"), so the scale can't be solved. Next steps: join stroke ends across small gaps before simplifying, and accept partial size readings.
- **Kitchen sinks drawn against the wall** are found in 1 of 3 sheets. The counter's back edge merges with the wall face, so only the bowl is left to recognise.
- **Several plans on one sheet:** images and scanned PDFs only. A DXF with several plans side by side is still read as one building.
- All sheets are synthetic; real client drawings are the next test.

---

## 15. Status: R5 (professional) — built 6 Dec 2026

R3 (cloud) is postponed; R5 was built straight after R4. 53 engine tests pass (10 new in `tests/test_professional.py`).

**Floors (multi-storey)** — `cbr/levels.py`, commands `add_level`, `update_level`, `delete_level`, `add_level_from`:
- Every wall, room, stair and furniture item belongs to a floor. Rooms, door swings, furnishing and validation run per floor (`level_view` / `merge_level`), so walls on different floors never join.
- A new floor goes on top at the next level (floor + wall height + slab). It can copy the outer walls and windows, every wall and opening (room names come along), or start empty.
- A plan from another project (e.g. the "First Floor Plan" read from the same sheet) can be stacked as a floor, lined up by the outline's corner. After a multi-plan import, the toast offers **Stack as floors**.
- 3D stacks floors at their elevation. Stairs rise to the floor above and the slab above is open over them. The top floor gets a roof slab. The viewer cuts away floors above the one you pick. Walk mode walks the chosen floor. Render cameras and lights cover every floor, and the walkthrough tour walks each floor in turn with a chapter per floor (it cuts between floors rather than climbing the stair).
- In the plan: a floor switcher (GF / FF / +), the floor below drawn dashed, and a Stair tool (S).

**Estimate (BOQ)** — `boq/takeoff.py`, `boq/rates.py`:
- Measured from the model's geometry, per floor:
  - masonry split into 230 mm (m³) and half-brick (m²), with corners counted once, less openings and lintels;
  - plaster inside, outside and on ceilings; paint;
  - toilet dado tiles to 2.1 m; skirting;
  - flooring per material;
  - concrete for slabs (less stair holes), lintels and stairs; PCC under the ground floor;
  - waterproofing of the roof and wet rooms;
  - doors and windows (m²); stair railing;
  - steel by thumb rule (slab 80, lintel 60, stair 90 kg/m³).
- Checked against hand calculation on a 10 × 8 m box (within 1%).
- **Rate packs:**
  - "Sample rates (illustrative)": rough 2026 figures, clearly labelled as not CPWD DSR or any SoR.
  - "My rates": starts at 0.
  - Per-item overrides are highlighted. A CSV of `code,rate` can be loaded. Contingency % is editable.
- Exports to XLSX (live `ROUND`/`SUM` formulas, so rates can be changed in Excel) and CSV.
- Foundations, columns, beams and MEP are listed as excluded.

**Checks** — `checks/bylaws.py`, `checks/vastu.py`:
- **Plot** (command `set_site`): width × depth, position of the building, road side(s), road width, north direction. Drawn in the plan with the road label.
- **Building rules:**
  - Plot rules: setbacks per edge (front = road side), ground coverage, FSI, height.
  - Room rules from NBC 2016 Part 3 minimums: habitable 9.5 m² / 2.4 m wide; kitchen 5.0 m² / 1.8 m; bath, WC, bath+WC; heights 2.75 / 2.1 m.
  - Windows ≥ 1/10 of floor area. Stair width, riser ≤ 190 mm, tread ≥ 250 mm.
  - Room widths use the largest circle that fits.
  - Every value can be overridden per project. The plot values in the sample pack are placeholders until an authority's table (e.g. TNCDBR 2019) is entered.
  - Output is a checklist ("not an approval"). Clicking a line selects the element in the plan.
- **Vastu** (optional, on by default): each room's direction from the floor's centre in 8 zones (plus centre), using the plot's north. Scored against the usual placements (kitchen SE, master SW, pooja NE, toilets NW/W, stairs S/W, entrance N/E/NE), with a compass view and tips.

**IFC** — `export/ifc.py`, `ingest/ifc.py` (IfcOpenShell 0.9):
- **Export:** IFC4 with storeys, IfcWall (extrusion, axis and material layer), IfcOpeningElement voids filled by IfcDoor / IfcWindow, IfcSpace with carpet area, IfcSlab, IfcStair, and IfcFurniture / IfcSanitaryTerminal. Each element carries a `CivilPlan` property set.
- **Import:** our own files come back exactly (counts, elevations, room names and areas). Files from other programs are read from geometry:
  - walls: the footprint's long axis; thickness from the material layer or the short side;
  - openings: projected onto their wall;
  - spaces name the rooms;
  - stairs: footprint and NumberOfTreads;
  - fixtures matched by name.
  
  With our property sets stripped, the two-floor extras house reads back with walls at 100% / 100%, all openings, every room named, the stair, and the fixtures. Curved walls come in as straight chords.

**DWG** — `ingest/dwg.py`:
- Through a converter the user installs, run as a separate program, never linked: the ODA File Converter (preferred), or LibreDWG's `dwg2dxf`.
- Without one, the message says where to get it, or to save as DXF. DWG export needs ODA.
- **Not tested against a real converter**: neither is installed on the reference Mac.

**Drawing sheets** — `export/sheets.py` (PyMuPDF, A3 landscape):
- One plan per floor:
  - solid walls cut at openings, door leaves and swings, windows, stairs with UP arrow, furniture;
  - room names with clear sizes and areas, wall-centre dimension chains and overall dimensions;
  - north arrow; plot, road and setback distances on the ground floor.
- Elevations from the four sides (front = road side): far-to-near hidden lines, windows, doors, slab bands, roof and level marks.
- Schedules: area statement with FSI, room schedule, door/window schedule with marks (D1, W1…), and the cost summary.
- Title block: firm, engineer, registration no. (saved once on this computer), client, site, job no., scale, date, sheet no., and a stamp box.

**Versions and options** — `store/projects.py`, `cbr/diff.py`:
- **Named versions:** full snapshots kept apart from the 500-step undo history. Restore is a new, undoable edit.
- **Options (branches):** a copy linked to its parent, made from now or from a version. **Use this option** makes the main design match it, also undoable there.
- **Compare** (with a version, the main design or an option): walls, openings, furniture and floors added, removed or changed; room area changes; carpet area and cost before → after.
- In the plan, the compare view shows old positions dashed and new or moved walls in green.

**Exports menu:** PDF drawing set, DXF, DWG, IFC4, Excel, CSV, GLB and JSON, all saved to Downloads › CivilPlan Exports.

**Added after R5:**
- **Section A-A:** a sheet cut through the ground-floor stair (or the middle), with cut walls and slabs solid, openings left open, the stair profile, walls beyond in outline, room names, storey heights and level marks. The cut line is marked on every plan.
- **Several plans in one DXF, DWG or vector PDF:** split by groups of walls that don't touch, and named from the nearest title (`ingest._vector_plans`).

**Desktop app packaging:** `scripts/build-engine-sidecar.sh` freezes the engine into a folder with PyInstaller (one-folder, so launches don't unpack hundreds of MB). `tauri.release.conf.json` bundles that folder as the app's `engine/` resource, and the app starts it on launch and stops it on quit.

**Known limits:**
- Elevations draw curved walls as strips of chords. Only one section is drawn.
- The app isn't code-signed or notarised. It opens on the Mac that built it; other Macs will need a signed build.
- Bylaw plot values are samples, not any authority's tables. The rates are illustrative.
- The plan view is still SVG (fine for houses; PixiJS for big CAD files is deferred).

## 16. Status: R7 (AI design) — built 6 Dec 2026

R6 (web app, accounts, cloud sync) needs servers, like R3, so it is postponed with R3. R7 was built next because it runs entirely on this Mac. 64 engine tests pass (10 new in `tests/test_design.py`; the R2 furnishing tests now live in `tests/test_furnish.py`).

**Plan generator (prompt to plan)**: `design/generate.py`, Home › **Design from a brief**.
- Reads the usual way a brief is written: "30x40 east facing 2BHK G+1 with pooja, study and car parking", in feet or metres. Every field can also be set in the form.
- The buildable area comes from the plot less the setbacks in the bylaw pack. On a plot too shallow to park in front, the car goes in a porch at the front of the house.
- A constraint search, not a neural net, and no OR-Tools dependency:
  - rooms are packed into bands across the plot (front public, middle services, back private), with columns inside each band;
  - attached toilets become 2.4 × 1.5 m corner toilets with a dress area beside them;
  - small rooms share a column with a neighbour, and each band is at least as deep as its rooms need.
- Each of about 2,500 arrangements is scored on minimum widths (NBC-based), proportions, area against target, access, kitchen beside dining, daylight on habitable rooms and Vastu placement (optional).
- **Access:** every room must open onto the hall, and toilets and dress areas open from their bedroom.
- If nothing fits, optional rooms are dropped one at a time (utility, study, common toilet, pooja) and each option says what was left out.
- The 4 best options that differ (kitchen, master and living in different corners) are shown with mini plans, area tables and the Vastu score.
- The first option picked becomes the project; the others become its options (branches), so Compare and Adopt work on them.
- G+1: the stair column lines up on both floors, and the first floor gets a family lounge, a balcony and the remaining bedrooms with attached toilets.
- **Output:** a normal building, made through the command bus. Doors, open hall connections, windows on outside walls, sit-out and porch openings, the stair, room names, the plot, north, facade, landscaping and furniture are all included.

**Design assistant (AI chat editing)**: `ai/assistant.py`, the **AI** tab.
- Plain-language requests become high-level actions:
  - resize, swap, rename, add or carve a room;
  - add a window or door;
  - set style, lighting, facade or finish;
  - furnish, add a floor;
  - render a board.
- The engine turns each action into ordinary commands on a working copy, so the planner never edits the building or runs code.
- The change shows on the plan as a compare overlay with area and cost changes. **Apply** commits it as one undo step. A suggestion made against an older revision is refused.
- A resize tries each wall of the room and skips any move that would merge or lose a room.
- **Planners:**
  - **Claude** (`claude-opus-5-5`, effort low, server-side refusal fallback) when an API key is saved. The key is kept in `settings.json`, readable by this user only. Claude sees only room names and sizes plus the request.
  - **Local model** via Ollama (prefers qwen3; tested with qwen3:4b-instruct).
  - **Built-in phrase reader** (offline, always available).
  - Auto picks the first one that's ready and falls back if a call fails. The panel says when a model wasn't reachable.

**Facades and landscape**: `geometry/exterior.py`, Design tab › Outside.
- Five presets:
  - Modern box;
  - Contemporary Indian (sunshades over windows);
  - Kerala (hipped clay-tile roof with deep eaves, timber pillars);
  - Chettinad (lime walls, red-oxide plinth, pillars, heavy parapet);
  - Minimal.
- What they change: outside wall colour, window frames, roof (flat slab with parapet and coping, or hipped), chajjas (sunshades), and pillars across wide openings.
- **Landscape** (needs the plot): compound wall, gate posts and open gate leaves at the porch or entrance, drive, paved apron, lawn, trees and shrubs, the road outside, and a 450 mm plinth.
- The 3D view has a **Cut-away / Outside view** toggle so the roof can be seen.

**Headless Blender design board**: `render/jobs.py` and `blender_scene.py`, Render › Design board; the assistant can start it too.
- One background Blender run renders the same front three-quarter view for every outside style (5), lighting mood (3) or interior style (4).
- The renders are put side by side on one labelled board PNG; the single images are kept as well.
- About 20 s for 5 views at 960×600 on the reference M2.
- A **Front view (outside)** camera is added to the still presets.

**Polish (7 Dec 2026):** measured on 10 typical briefs (25×50 ft to 50×80 ft, 1–4 BHK, G and G+1). Bylaw room failures went from 97 to 48; on medium and large plots each brief now has 0–3.
- **Dog-leg stairs:** two flights and a half landing, about 2.1 × 3.0 m instead of a 1.0 × 4.75 m straight flight.
  - `Stair.kind` ("straight" / "dogleg") with shared geometry in `cbr/stairs.py`, used by the 3D model, the plan, DXF, PDF sheets, the estimate and the bylaw check (flight width and going).
  - Inspect has a Straight / Dog-leg switch. Generated houses use the dog-leg.
- **L-shaped bedrooms:** an attached toilet becomes a 2.4 × 1.5 m corner toilet and the bedroom wraps round it, so it keeps the outside wall and a window. Separate "dress" strips are gone.
- **Windows:** a habitable room with no outside wall is no longer an acceptable layout.
- **NBC sizes:** room areas below the NBC minimum count against a layout, and a bedroom, living room or kitchen under 80% of it rules the layout out.
- **Tight plots shrink before dropping rooms**, and the notes list only what was finally changed. The order is:
  1. drop the utility, then the study;
  2. a compact pooja room;
  3. a smaller car porch;
  4. one living/dining hall;
  5. on G+1, all bedrooms upstairs;
  6. only then leave out the common toilet, then the pooja.
- **Fine-tuning:** after the random search, the best 24 layouts are adjusted room by room (about 50 tries each) and a change is kept only if it scores better.
- Options made together are named "· option B" (not "option A – option B").

**First floor (7 Dec 2026):** measured on 8 G+1 briefs × 4 options. Options with a windowless room upstairs went from 17 of 32 to 1 of 32, and bylaw room failures from 209 to 103. Each brief takes 5–13 s.
- **The stair arrives in a landing hall** (kind `landing`), so upstairs rooms can open off it as well as the family lounge.
- **Upstairs bedrooms go in the front or back band** only, where the outside walls are.
- **Ground layouts are chosen for their first floor:** up to 12 ground layouts are tried, and those whose first floor gives every room a window and a door come first.
- **A tight first floor gets leaner step by step**, worked out once per brief and listed in the notes:
  1. no study upstairs;
  2. no family lounge (rooms open off the landing);
  3. only the master keeps an attached toilet.
- "All bedrooms upstairs" is now used only for 2BHK.

**Known limits:**
- The generator makes band-based layouts: L-shaped bedrooms only, no L-shaped or courtyard houses, no angled plots.
- Very narrow plots (25–30 ft wide after setbacks) still produce rooms below NBC sizes; the options say so.
- Small plots are honestly tight.
- Facade presets are colour and massing, not ornament.
- AI style variations with diffusion (ControlNet) and the Indian home asset pack are not built yet.


## 17. Status: app audit and polish (7 Dec 2026)

- **Setbacks step with plot width** (sample tiers: up to 9.2 m wide 1.5 / 1.0 / 0.6 m front / rear / side; 9.2–12.2 m 3.0 / 1.5 / 1.0 m; wider 3.0 / 2.0 / 1.5 m). They're editable per design in the Design Studio and travel to the project's Checks. Bylaw room failures on the 10-brief benchmark: 97 → 20.
- **Photo reading under memory pressure:** when macOS can't load Vision's accurate text model (an "e5rt" error with little free memory), OCR retries and falls back to Vision's fast mode instead of silently reading nothing.
- **AI, used where it earns its place:**
  - Clear commands go through the exact phrase reader first: instant, free, never wrong about which room. Only loosely worded requests go to a model.
  - A model's plan is checked: it must act on the rooms the request names, and resizes default to 0.6 m.
  - The local model is warmed when the AI tab opens.
  - Claude model choice: Opus 5.5 (default), Sonnet 5.5 or Haiku 5.5.
  - Free-text briefs are read by AI too. The exact reader keeps what it caught; AI fills in what was said loosely ("work from home" → study).
- **Fixes:**
  - generated bedroom numbering (no gaps);
  - "bedroom 2" never falls back to another bedroom;
  - the section's roof level label;
  - the top bar on narrow windows.
- **Two-storey drawings and model:**
  - the first-floor plan shows the stair from below (dashed treads and DN), in the app and in the PDF;
  - the section cuts every tread of a dog-leg;
  - elevations show the facade: wall colour, plinth, parapet with coping or the hipped roof, sunshades, open bays with pillars, balcony railings;
  - 3D adds glass balcony railings.
- **Open BIM:**
  - IFC now carries Pset_WallCommon (IsExternal, LoadBearing), Qto_WallBaseQuantities, Pset_DoorCommon / Pset_WindowCommon, Pset_SpaceCommon, Pset_StairCommon (risers, treads, going), IfcRoof (flat or hip), IfcRailing and HALF_TURN_STAIR. These are the properties FreeCAD BIM, Blender + Bonsai and Revit read.
  - Export › Open in: FreeCAD or BIMcraft (IFC) when installed, Blender (3D model), or the default IFC app.
