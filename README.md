<div align="center">

<img src="apps/desktop/src-tauri/icons/128x128@2x.png" width="110" alt="CivilPlan logo" />

# CivilPlan

### From drawing to walkable house.

A plan-to-3D desktop app for Indian civil engineers. Import a drawing or type a brief, get a checked
building model, then edit it, check it, estimate it, render it and walk through it. Everything runs offline on your own computer.

<p>
  <img src="https://img.shields.io/badge/macOS-tested-000000?style=for-the-badge&logo=macos&logoColor=white" alt="macOS" />
  <img src="https://img.shields.io/badge/Windows-supported-0078D6?style=for-the-badge" alt="Windows" />
  <img src="https://img.shields.io/badge/Runs-offline-2E7D32?style=for-the-badge" alt="Runs offline" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Proprietary-B71C1C?style=for-the-badge" alt="License: Proprietary" /></a>
</p>

<p>
  <img src="https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python" />
  <img src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/React-20232A?style=flat-square&logo=react&logoColor=61DAFB" alt="React" />
  <img src="https://img.shields.io/badge/TypeScript-3178C6?style=flat-square&logo=typescript&logoColor=white" alt="TypeScript" />
  <img src="https://img.shields.io/badge/three.js-000000?style=flat-square&logo=threedotjs&logoColor=white" alt="three.js" />
  <img src="https://img.shields.io/badge/Tauri-24C8D8?style=flat-square&logo=tauri&logoColor=white" alt="Tauri" />
  <img src="https://img.shields.io/badge/Rust-000000?style=flat-square&logo=rust&logoColor=white" alt="Rust" />
  <img src="https://img.shields.io/badge/Vite-646CFF?style=flat-square&logo=vite&logoColor=white" alt="Vite" />
  <img src="https://img.shields.io/badge/Blender-E87D0D?style=flat-square&logo=blender&logoColor=white" alt="Blender" />
  <img src="https://img.shields.io/badge/OpenCV-5C3EE8?style=flat-square&logo=opencv&logoColor=white" alt="OpenCV" />
  <img src="https://img.shields.io/badge/PyTorch-EE4C2C?style=flat-square&logo=pytorch&logoColor=white" alt="PyTorch" />
  <img src="https://img.shields.io/badge/ONNX-005CED?style=flat-square&logo=onnx&logoColor=white" alt="ONNX" />
  <img src="https://img.shields.io/badge/Ollama-000000?style=flat-square&logo=ollama&logoColor=white" alt="Ollama" />
  <img src="https://img.shields.io/badge/Claude-D97757?style=flat-square&logo=claude&logoColor=white" alt="Claude" />
  <img src="https://img.shields.io/badge/FreeCAD-418FDE?style=flat-square&logo=freecad&logoColor=white" alt="FreeCAD" />
</p>

<a href="video/out/civilplan-instagram-reel.mp4"><img src="docs/media/reel-preview.gif" width="260" alt="CivilPlan reel preview" /></a>
&nbsp;&nbsp;
<img src="video/public/renders/front-golden.png" width="520" alt="Golden-hour front render" />

</div>

---

## Contents

- [Videos](#-videos)
- [What it does](#-what-it-does)
- [Screenshots](#-screenshots)
- [Renders](#-renders)
- [Outputs](#-outputs)
- [How it works](#-how-it-works)
- [Repository layout](#-repository-layout)
- [Run it](#-run-it)
- [Tests](#-tests)
- [Status and roadmap](#-status-and-roadmap)
- [License](#-license)

---

## 🎬 Videos

Click a poster to open the video. GitHub plays them in the browser. The source for every video is in [`video/`](video/README.md) (Remotion).

| | Video | Format | Length |
|---|---|---|---|
| <a href="video/out/civilplan-product-video.mp4"><img src="docs/media/poster-product.jpg" width="260" alt="Product video" /></a> | **Product video, with voice**<br/>Full tour: import, AI design, 3D, checks, estimate, renders, export. | 16:9 · 1080p | 3:37 |
| <a href="video/out/civilplan-product-video-music.mp4"><img src="docs/media/poster-music.jpg" width="260" alt="Product video, music only" /></a> | **Product video, music only**<br/>The same story with captions, no voice. | 16:9 · 1080p | 2:44 |
| <a href="video/out/civilplan-linkedin-60s.mp4"><img src="docs/media/poster-linkedin.jpg" width="200" alt="LinkedIn cut" /></a> | **LinkedIn cut**<br/>Highlights for the feed. | 4:5 | 0:59 |
| <a href="video/out/civilplan-instagram-reel.mp4"><img src="docs/media/poster-reel.jpg" width="140" alt="Instagram reel" /></a> | **Instagram reel**<br/>Real screen recordings and Cycles renders, cut to a 112 BPM track. | 9:16 · 1080×1920 | 0:33 |

The walkthrough rendered by the app itself: [`video/public/renders/walkthrough.mp4`](video/public/renders/walkthrough.mp4).

---

## ✨ What it does

| | Feature | Details |
|---|---|---|
| 📥 | **Import any drawing** | DXF, DWG, vector PDF, IFC, scanned sheets, phone photos and hand sketches. Walls, doors, windows and room names are read on the device; it asks only about what it had to assume. |
| 🧠 | **AI design from a brief** | Type "40×60 east-facing, 3 BHK, G+1" and get four plans in about 5 seconds, within setbacks, NBC room sizes and Vastu. |
| 💬 | **Change it in plain words** | "Make the kitchen bigger", "add a balcony". The assistant previews the change before applying it. It works offline (exact phrases, Ollama) or with Claude. |
| 🏠 | **3D and walk-through** | Every edit shows in 3D at once: cut-away, outside and first-person walk mode. |
| 🏢 | **Multi-storey** | Floors, stairs, roof slab, floor switcher, stack plans as floors. |
| ✅ | **Checks** | Plot rules (setbacks, coverage, FSI, height), NBC 2016 room minimums, ventilation, stairs, and an optional Vastu score. Click a line to find it in the plan. |
| 🧮 | **Estimate (BOQ)** | Masonry, plaster, paint, tiles, flooring, concrete, waterproofing, doors and windows, steel. Export to XLSX with live formulas, or CSV. |
| 🎨 | **Facades and landscape** | Elevation styles, compound wall, gate, garden. |
| 📸 | **Photo-real renders** | Blender Cycles stills and design boards with HDRI sky, textured materials, trees and furniture. Eevee walkthrough videos. |
| 📦 | **Export** | GLB, IFC, DXF (plans and sections), XLSX, PDF sheets, and an offline client package with a 3D viewer. "Open in" FreeCAD or Blender. |
| 🔒 | **Private by design** | Nothing is uploaded. Projects stay on your computer. |

---

## 🖥️ Screenshots

<table>
<tr>
<td width="50%"><img src="video/public/shots/01-home.png" alt="Home" /><br/><sub><b>Home</b>: drop a drawing or start from a brief</sub></td>
<td width="50%"><img src="video/public/shots/04-options.png" alt="Four options" /><br/><sub><b>AI design</b>: four plans from one brief</sub></td>
</tr>
<tr>
<td><img src="video/public/shots/10-plan-gf.png" alt="Ground floor plan" /><br/><sub><b>Plan editor</b>: ground floor</sub></td>
<td><img src="video/public/shots/11-plan-ff.png" alt="First floor plan" /><br/><sub><b>Plan editor</b>: first floor</sub></td>
</tr>
<tr>
<td><img src="video/public/shots/12-3d-cutaway.png" alt="3D cut-away" /><br/><sub><b>3D</b>: cut-away</sub></td>
<td><img src="video/public/shots/13-3d-outside.png" alt="3D outside" /><br/><sub><b>3D</b>: outside with landscape</sub></td>
</tr>
<tr>
<td><img src="video/public/shots/14-walk.png" alt="Walk mode" /><br/><sub><b>Walk mode</b>: first person</sub></td>
<td><img src="video/public/shots/15-ai-preview.png" alt="AI assistant" /><br/><sub><b>AI assistant</b>: preview before apply</sub></td>
</tr>
<tr>
<td><img src="video/public/shots/17-estimate.png" alt="Estimate" /><br/><sub><b>Estimate</b>: BOQ from the model</sub></td>
<td><img src="video/public/shots/18-checks.png" alt="Checks" /><br/><sub><b>Checks</b>: setbacks, NBC, ventilation</sub></td>
</tr>
<tr>
<td><img src="video/public/shots/19-vastu.png" alt="Vastu" /><br/><sub><b>Vastu</b>: room directions scored</sub></td>
<td><img src="video/public/shots/21-facades.png" alt="Facades" /><br/><sub><b>Facades</b>: elevation styles</sub></td>
</tr>
<tr>
<td><img src="video/public/shots/20-render.png" alt="Render" /><br/><sub><b>Render</b>: stills and walkthroughs</sub></td>
<td><img src="video/public/shots/23-export.png" alt="Export" /><br/><sub><b>Export</b>: GLB, IFC, DXF, XLSX, PDF</sub></td>
</tr>
</table>

More in [`video/public/shots/`](video/public/shots).

---

## 📸 Renders

Rendered by the app with Blender Cycles (64 samples, denoised, about 1–2 minutes per still at 1080p on an M2 MacBook Pro).

<table>
<tr>
<td width="50%"><img src="video/public/renders/front-night.png" alt="Front at night" /><br/><sub>Front, night</sub></td>
<td width="50%"><img src="video/public/renders/aerial-cut-away.png" alt="Aerial cut-away" /><br/><sub>Aerial cut-away</sub></td>
</tr>
<tr>
<td><img src="video/public/renders/living.png" alt="Living room" /><br/><sub>Living room</sub></td>
<td><img src="video/public/renders/kitchen.png" alt="Kitchen" /><br/><sub>Kitchen</sub></td>
</tr>
<tr>
<td><img src="video/public/renders/master-bedroom.png" alt="Master bedroom" /><br/><sub>Master bedroom</sub></td>
<td><img src="video/public/renders/living-night.png" alt="Living room at night" /><br/><sub>Living room, night</sub></td>
</tr>
</table>

**Before and after the realistic-render work (Phase 2):**

<img src="docs/renders/phase2-before-after.jpg" alt="Before and after Phase 2" />

**Design boards:** [facades](video/public/renders/board-facades.png) · [lighting](video/public/renders/board-lighting.png)

---

## 📤 Outputs

| Output | Format | Made by |
|---|---|---|
| 3D model | `.glb` | `geometry/` |
| BIM model | `.ifc` (IFC4) | `export/ifc.py` |
| Plans and sections | `.dxf` | `export/` |
| Drawing sheets | `.pdf` | `export/` |
| Estimate (BOQ) | `.xlsx` with live formulas, `.csv` | `boq/` |
| Renders and boards | `.png` | `render/` (Blender) |
| Walkthrough video | `.mp4` | `render/` (Blender Eevee) |
| Client package | `.zip` with an offline 3D viewer | `apps/desktop/src/client/` |

Saved files go to `~/Downloads/CivilPlan Exports`.

---

## ⚙️ How it works

```mermaid
flowchart LR
    A[Drawing / photo / brief] --> B[Ingest and vision]
    B --> C[Plan understanding]
    C --> D[(CBR building model)]
    E[UI clicks / AI chat] --> F[Command bus<br/>undo · redo · history]
    F --> D
    D --> G[Geometry kernel → GLB]
    D --> H[Checks: bylaws · NBC · Vastu]
    D --> I[Estimate BOQ]
    D --> J[Blender renders]
    D --> K[Exports: IFC · DXF · PDF · XLSX]
```

- **CBR (Canonical Building Representation)** is the single, versioned building model. Every importer writes it; every view, render and export reads it.
- **One command bus** (`engine/civilplan_engine/cbr/commands.py`): UI clicks and the AI assistant send the same typed operations, so undo, history and audit come for free.
- **Local engine**: Python, served by FastAPI on `127.0.0.1:8765`. The Tauri app starts it for you.

---

## 🗂️ Repository layout

```
CivilPlan/
├── engine/                  Python engine (FastAPI on 127.0.0.1:8765)
│   └── civilplan_engine/
│       ├── ingest/          DXF, DWG, PDF, IFC import
│       ├── vision/          scanned sheets and phone photos
│       ├── understand/      walls, rooms, openings
│       ├── cbr/             building model and command bus
│       ├── design/          AI plan generator
│       ├── ai/              plain-words assistant
│       ├── geometry/        3D kernel, facades, landscape, render decor
│       ├── checks/          bylaws, NBC, Vastu
│       ├── boq/             estimate and rates
│       ├── render/          Blender jobs and realistic looks
│       ├── export/          IFC, DXF, PDF, XLSX
│       └── api/             HTTP API
├── apps/desktop/            React + three.js UI and the Tauri shell (src-tauri/)
├── training/                Phase 1: plan-reading U-Net training kit
├── video/                   Remotion source for the product videos
│   ├── src/                 compositions (Video.tsx, Reel.tsx, scenes)
│   ├── public/shots/        app screenshots
│   ├── public/renders/      Cycles renders and walkthrough
│   ├── public/rec/          screen recordings
│   └── out/                 finished videos (.mp4)
├── docs/
│   ├── PRODUCT_BLUEPRINT.md full design and release status
│   ├── media/               README posters and previews
│   └── renders/             render comparisons
└── scripts/                 release build helpers
```

---

## 🚀 Run it

**Needs:** Python with [uv](https://docs.astral.sh/uv/), Node.js 20+, Rust (for the desktop app only), and Blender 4.2+ (for renders only).

Engine (terminal 1):

```bash
cd engine && uv run civilplan-engine
```

UI in a browser (terminal 2), then open http://127.0.0.1:5173:

```bash
cd apps/desktop && npm install && npm run dev
```

As a desktop app instead (it starts the engine for you):

```bash
cd apps/desktop && npm run tauri dev
```

Release build for macOS (`CivilPlan.app` in `apps/desktop/src-tauri/target/release/bundle/`):

```bash
./scripts/build-engine-sidecar.sh && cd apps/desktop && npm run tauri build -- --config src-tauri/tauri.release.conf.json --bundles app
```

The Windows build is made the same way on a Windows PC.

**Data:** projects are stored in `~/Library/Application Support/CivilPlan` (set `CIVILPLAN_HOME` to change it).

**Your own furniture:** put `<asset id>.glb` (for example `sofa_3.glb`) in the `assets` folder inside the data folder. The Design tab shows the exact path.

**Offline viewer:** after changing `apps/desktop/src/client/viewer.ts`, rebuild it:

```bash
cd apps/desktop && npm run build:client-viewer
```

**Videos:** see [`video/README.md`](video/README.md). For example:

```bash
cd video && npx remotion render CivilPlanReel out/civilplan-instagram-reel.mp4
```

---

## 🧪 Tests

```bash
cd engine && uv run pytest
```

```bash
cd apps/desktop && npm run typecheck
```

Vision accuracy on generated scans, hand-drafted sheets and phone photos:

```bash
cd engine && uv run python -m civilplan_engine.vision.evaluate
```

---

## 🛣️ Status and roadmap

| Release | Scope | Status |
|---|---|---|
| R1 | Desktop core: import, model, edit, 3D, GLB | ✅ Built |
| R2 | Visual: furnish, styles, lighting, renders, walkthroughs, client package | ✅ Built |
| R4 | Vision: scans, images, phone photos | ✅ Built |
| R5 | Professional: floors, estimate, checks, Vastu, sections, DXF | ✅ Built |
| R7 | AI design: plan generator, assistant, facades, landscape, IFC | ✅ Built |
| Phase 2 | Photo-real renders | ✅ Built |
| Phase 1 | Plan-reading U-Net ([`training/`](training/README.md)) | ⏳ Training kit ready, waiting for GPU |
| R3 | Cloud rendering | 🕓 Postponed |
| R6 | Web app and sync | 🕓 Postponed |

The full design and per-release notes are in [`docs/PRODUCT_BLUEPRINT.md`](docs/PRODUCT_BLUEPRINT.md).

---

## 🔒 License

**Proprietary. Copyright (c) 2026 Gokulakrishnan. All rights reserved.**

This repository is visible for viewing only. It is **not** open source. Without written permission from the owner you may not copy, clone, fork, modify, reverse engineer, re-implement, redistribute or use any part of it, and you may not use it to train or prompt any AI model or agent. See [LICENSE](LICENSE) and [AI_POLICY.md](AI_POLICY.md).

---

<div align="center">
<sub>Built by Gokulakrishnan · Made for Indian civil engineers</sub>
</div>
