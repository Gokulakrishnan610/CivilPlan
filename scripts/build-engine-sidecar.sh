#!/usr/bin/env bash
# Freeze the Python engine into a folder (engine/dist/civilplan-engine/) that the release
# app bundles as a resource and starts on launch. A folder starts in a second or two;
# a one-file build would unpack hundreds of MB on every launch.
# Needed only for release builds; `npm run tauri dev` runs the engine from source.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT/engine"
rm -rf dist/civilplan-engine build/civilplan-engine
uv run --with pyinstaller pyinstaller --noconfirm --onedir --name civilplan-engine \
  --collect-submodules civilplan_engine \
  --add-data "civilplan_engine/render/blender_scene.py:civilplan_engine/render" \
  --add-data "civilplan_engine/render/blender_look.py:civilplan_engine/render" \
  --add-data "civilplan_engine/render/client_viewer.js:civilplan_engine/render" \
  --collect-all ezdxf --collect-all pymupdf --collect-all trimesh --collect-all ifcopenshell \
  --collect-all imageio_ffmpeg --collect-all pillow_heif --collect-all openpyxl --collect-all anthropic --collect-submodules httpx \
  --collect-submodules uvicorn --collect-submodules skimage --collect-submodules shapely \
  --collect-submodules Vision --collect-submodules Quartz --collect-submodules objc \
  --distpath "$ROOT/engine/dist" --workpath "$ROOT/engine/build" \
  civilplan_entry.py
echo "Engine ready: $ROOT/engine/dist/civilplan-engine/"
