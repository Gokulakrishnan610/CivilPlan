# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Local engine HTTP API (FastAPI), bound to 127.0.0.1 only.

The desktop app (Tauri) and the dev UI (Vite) both talk to this. Every edit
goes through POST /projects/{id}/commands, the same bus the AI agent, MCP
server and plugins will use later.
"""

from __future__ import annotations

import argparse
import json
import re
import platform
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

import ezdxf
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel

from .. import __version__
from ..cbr.commands import REGISTRY, CommandError
from ..assets import library as asset_library
from ..assets import materials as asset_materials
from ..design.tour import plan_tour
from ..geometry.build3d import Quality, export_glb
from ..render.jobs import JobManager, camera_presets
from ..hardware.profile import TIERS, build_profile
from ..ingest import NeedsVision, UnsupportedFile, import_file
from ..ingest.dwg import ConverterMissing
from ..samples import write_sample_dxf
from ..store.projects import ProjectNotFound, ProjectStore, data_dir

MAX_UPLOAD = 100 * 2**20  # 100 MB

app = FastAPI(title="CivilPlan Engine", version=__version__)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "tauri://localhost", "http://tauri.localhost"],
    allow_methods=["*"],
    allow_headers=["*"],
)

store = ProjectStore()
jobs = JobManager()
_profile_lock = threading.Lock()
_profile_cache: dict | None = None


def _settings_file() -> Path:
    return data_dir() / "settings.json"


def _read_settings() -> dict:
    f = _settings_file()
    try:
        return json.loads(f.read_text()) if f.exists() else {}
    except Exception:
        return {}


def _write_settings(s: dict) -> None:
    _settings_file().write_text(json.dumps(s, indent=1))


@app.exception_handler(ProjectNotFound)
def _nf(_req, exc):
    return JSONResponse(status_code=404, content={"detail": f"project {exc} not found"})


@app.exception_handler(CommandError)
def _ce(_req, exc):
    return JSONResponse(status_code=422, content={"detail": str(exc)})


# ---- system -------------------------------------------------------------------


@app.get("/health")
def health():
    return {"ok": True, "version": __version__, "data_dir": str(data_dir())}


@app.get("/system/profile")
def get_profile(refresh: bool = False):
    global _profile_cache
    with _profile_lock:
        if _profile_cache is None or refresh:
            _profile_cache = build_profile(data_dir(), _read_settings().get("profile_override"))
        return _profile_cache


class ProfileOverride(BaseModel):
    tier: str | None  # None = automatic


@app.put("/system/profile")
def set_profile(body: ProfileOverride):
    if body.tier is not None and body.tier not in TIERS:
        raise HTTPException(422, f"tier must be one of {TIERS} or null")
    s = _read_settings()
    s["profile_override"] = body.tier
    _write_settings(s)
    return get_profile(refresh=True)


@app.get("/commands")
def list_commands():
    return {"commands": sorted(REGISTRY)}


# ---- projects -----------------------------------------------------------------


@app.get("/projects")
def list_projects():
    return {"projects": store.list()}


def _import_or_422(path: Path, name: str | None):
    try:
        return import_file(path, name)
    except (UnsupportedFile, NeedsVision) as e:
        raise HTTPException(422, str(e))
    except (ezdxf.DXFError, ValueError) as e:
        raise HTTPException(422, f"Couldn't read this drawing: {e}")


@app.post("/projects/import")
async def import_project(file: UploadFile = File(...), name: str | None = Form(None)):
    filename = Path(file.filename or "upload").name
    data = await file.read()
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "File is larger than 100 MB.")
    if not data:
        raise HTTPException(422, "The file is empty.")
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / filename
        p.write_bytes(data)
        try:
            from ..ingest import import_files

            plans = import_files(p, name or None)
        except (UnsupportedFile, NeedsVision, ConverterMissing) as e:
            raise HTTPException(422, str(e))
        except (ezdxf.DXFError, ValueError) as e:
            raise HTTPException(422, f"Couldn't read this drawing: {e}")
        for b in plans:  # a sheet with several plans becomes several projects
            store.create(b, p)
    out = plans[0].model_dump()
    out["siblings"] = [{"id": b.id, "name": b.name} for b in plans[1:]]
    return out


@app.post("/projects/sample")
def sample_project():
    with tempfile.TemporaryDirectory() as td:
        p = write_sample_dxf(Path(td) / "sample-2bhk.dxf")
        b = _import_or_422(p, "Sample 2BHK house")
        store.create(b, p)
    return b.model_dump()


class NewProject(BaseModel):
    name: str = "Untitled project"


@app.post("/projects/empty")
def empty_project(body: NewProject):
    import uuid

    from ..cbr.commands import refresh
    from ..cbr.models import Building, SourceInfo

    b = Building(id=uuid.uuid4().hex[:12], name=body.name.strip()[:80] or "Untitled project",
                 source=SourceInfo(kind="empty"))
    refresh(b)
    store.create(b, op="create")
    return b.model_dump()


@app.get("/projects/{pid}")
def get_project(pid: str):
    return store.get(pid).model_dump()


@app.delete("/projects/{pid}")
def delete_project(pid: str):
    store.delete(pid)
    return {"ok": True}


class CommandIn(BaseModel):
    op: str
    params: dict = {}


@app.post("/projects/{pid}/commands")
def run_command(pid: str, cmd: CommandIn):
    return store.apply(pid, cmd.op, cmd.params).model_dump()


@app.post("/projects/{pid}/undo")
def undo(pid: str):
    try:
        return store.undo(pid).model_dump()
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.post("/projects/{pid}/redo")
def redo(pid: str):
    try:
        return store.redo(pid).model_dump()
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.get("/projects/{pid}/history")
def history(pid: str):
    return store.history(pid)


def _quality() -> tuple[str, Quality]:
    prof = get_profile()
    a = prof["settings"]["assets"]
    return prof["tier"], Quality(texture_px=a.get("floor_texture_px", 1024), segments=a.get("segments", 12),
                                 asset_dir=data_dir() / "assets")


def _score() -> float:
    prof = get_profile()
    return float((prof.get("benchmark") or {}).get("score") or 100)


@app.get("/projects/{pid}/model.glb")
def model_glb(pid: str, download: bool = False):
    b = store.get(pid)
    tier, q = _quality()
    cache = store.cache_path(pid, f"model2-{tier}-{b.revision}.glb")
    if not cache.exists():
        cache.write_bytes(export_glb(b, q))
    headers = {"Cache-Control": "no-cache"}
    if download:
        safe = "".join(c if c.isalnum() or c in "-_ " else "_" for c in b.name).strip() or "model"
        headers["Content-Disposition"] = f'attachment; filename="{safe}.glb"'
    return Response(cache.read_bytes(), media_type="model/gltf-binary", headers=headers)


@app.get("/projects/{pid}/building.json")
def building_json(pid: str):
    b = store.get(pid)
    safe = "".join(c if c.isalnum() or c in "-_ " else "_" for c in b.name).strip() or "building"
    return Response(b.model_dump_json(indent=1), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{safe}.cbr.json"'})


# ---- scanned drawings: underlay + click-to-trace ------------------------------------


def _source_file(pid: str, b) -> Path:
    f = store.projects / pid / "source" / (b.source.filename or "")
    if not b.source.filename or not f.is_file():
        raise HTTPException(404, "the original drawing isn't stored with this project")
    return f


@app.get("/projects/{pid}/underlay.png")
def underlay(pid: str):
    """The scanned/photographed drawing, cleaned and straightened, to show behind the plan."""
    b = store.get(pid)
    u = b.source.underlay
    if not u:
        raise HTTPException(404, "this project wasn't read from an image")
    cache = store.cache_path(pid, f"underlay-{u['w']}x{u['h']}.png")
    if not cache.exists():
        from ..vision.read import underlay_png

        cache.write_bytes(underlay_png(_source_file(pid, b), u["w"], u["h"]))
    return FileResponse(cache, media_type="image/png", headers={"Cache-Control": "max-age=3600"})


class TraceRequest(BaseModel):
    point: tuple[float, float]  # plan mm


@app.post("/projects/{pid}/trace")
def trace_wall(pid: str, req: TraceRequest):
    """Measure the wall under a click in the scanned drawing → a wall the UI can add."""
    import cv2

    from ..vision.image import binarise
    from ..vision.trace import trace

    b = store.get(pid)
    u = b.source.underlay
    if not u:
        raise HTTPException(422, "tracing needs a project read from an image or scan")
    underlay(pid)  # make sure the cached image exists
    gray = cv2.imread(str(store.cache_path(pid, f"underlay-{u['w']}x{u['h']}.png")), cv2.IMREAD_GRAYSCALE)
    ink = binarise(gray)
    k = u["mm_per_px"]
    px = (req.point[0] + u["ox"]) / k
    py = u["h"] - (req.point[1] + u["oy"]) / k
    t = trace(ink, px, py, max_t_px=int(600 / k), min_len_px=int(300 / k))
    if t is None:
        raise HTTPException(422, "No wall found there. Click on a wall in the drawing (or between its two lines).")
    P = lambda q: (round(q[0] * k - u["ox"], 1), round((u["h"] - q[1]) * k - u["oy"], 1))  # noqa: E731
    thick = round(t["t"] * k / 5) * 5
    return {"start": P(t["a"]), "end": P(t["b"]), "thickness": max(50.0, min(1000.0, thick))}


# ---- design catalogue --------------------------------------------------------------


@app.get("/catalogue")
def catalogue():
    """Asset pack manifest (§11.7), styles, lighting presets, floor and wall finishes."""
    (data_dir() / "assets").mkdir(exist_ok=True)
    overrides = sorted(p.stem for p in (data_dir() / "assets").glob("*.glb"))
    return {"assets": asset_library.catalogue(), "asset_overrides": overrides,
            "asset_folder": str(data_dir() / "assets"), **asset_materials.catalogue()}


@app.get("/projects/{pid}/tour")
def tour(pid: str, fps: int = 30, pace: str = "standard"):
    if not 10 <= fps <= 60:
        raise HTTPException(422, "fps must be 10–60")
    return plan_tour(store.get(pid), fps=fps, pace=pace)


@app.get("/projects/{pid}/cameras")
def cameras(pid: str):
    return {"cameras": camera_presets(store.get(pid))}


# ---- renders and videos -----------------------------------------------------------------


def _renders_dir(pid: str) -> Path:
    store.get(pid)  # 404 if missing
    d = store.projects / pid / "renders"
    d.mkdir(exist_ok=True)
    return d


def _job_dir(pid: str, jid: str) -> Path:
    if not all(c.isalnum() or c == "-" for c in jid):
        raise HTTPException(404, "render not found")
    d = _renders_dir(pid) / jid
    if not (d / "job.json").exists():
        raise HTTPException(404, "render not found")
    return d


_recovered: set[str] = set()


@app.get("/projects/{pid}/renders")
def list_renders(pid: str):
    d = _renders_dir(pid)
    if pid not in _recovered:
        jobs.recover(d)
        _recovered.add(pid)
    return {"renders": jobs.list(d)}


class RenderRequest(BaseModel):
    kind: str  # still | video | capture | board
    engine: str = "eevee"  # eevee | cycles
    vary: str = "facades"  # board: facades | lighting | styles
    camera_id: str | None = None
    width: int = 1280
    height: int = 720
    samples: int | None = None
    fps: int | None = None
    pace: str = "standard"
    title: str | None = None


@app.post("/projects/{pid}/renders")
def create_render(pid: str, req: RenderRequest):
    b = store.get(pid)
    if req.kind not in ("still", "video", "capture", "board"):
        raise HTTPException(422, "kind must be still, video, capture or board")
    if req.engine not in ("eevee", "cycles"):
        raise HTTPException(422, "engine must be eevee or cycles")
    if req.kind == "video" and req.engine == "cycles":
        raise HTTPException(422, "Cycles video is too slow for this computer; use Eevee or a cloud render (R3)")
    if not (320 <= req.width <= 3840 and 240 <= req.height <= 2160):
        raise HTTPException(422, "resolution must be between 320×240 and 3840×2160")
    if not b.walls:
        raise HTTPException(422, "there's nothing to render yet")
    body = req.model_dump(exclude_none=True)
    if req.kind == "still":
        cams = {c["id"]: c for c in camera_presets(b)}
        cam = cams.get(req.camera_id or "aerial")
        if cam is None:
            raise HTTPException(422, "unknown camera")
        body.update(camera=cam["camera"], hide=cam["hide"], fov=cam["fov"],
                    title=req.title or cam["title"])
    elif req.kind == "video":
        body.update(hide=[])
    elif req.kind == "board":
        body.update(hide=[], samples=req.samples or 32)
    try:
        return jobs.create(_renders_dir(pid), b, body, _score(), _quality()[1])
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.post("/projects/{pid}/renders/{jid}/frames")
async def capture_frames(pid: str, jid: str, request: Request, start: int = 0):
    """Frames from the in-app 3D viewer (JPEG), several per request."""
    d = _job_dir(pid, jid)
    job = jobs.read(d)
    if job["kind"] != "capture" or job["status"] != "receiving":
        raise HTTPException(409, "this render isn't receiving frames")
    form = await request.form()
    blobs = [await f.read() for _, f in form.multi_items() if hasattr(f, "read")]
    if not blobs or start < 0 or start + len(blobs) > job["frames_total"]:
        raise HTTPException(422, "bad frame batch")
    return jobs.add_frames(d, start, blobs)


@app.post("/projects/{pid}/renders/{jid}/finish")
def capture_finish(pid: str, jid: str):
    d = _job_dir(pid, jid)
    if jobs.read(d)["status"] != "receiving":
        raise HTTPException(409, "this render isn't receiving frames")
    return jobs.finish_capture(d)


@app.post("/projects/{pid}/renders/{jid}/cancel")
def cancel_render(pid: str, jid: str):
    return jobs.cancel(_job_dir(pid, jid))


@app.delete("/projects/{pid}/renders/{jid}")
def delete_render(pid: str, jid: str):
    d = _job_dir(pid, jid)
    jobs.cancel(d)
    shutil.rmtree(d, ignore_errors=True)
    return {"ok": True}


@app.get("/projects/{pid}/renders/{jid}/files/{name}")
def render_file(pid: str, jid: str, name: str):
    d = _job_dir(pid, jid)
    if name not in ("still.png", "walkthrough.mp4", "thumb.png", "thumb.jpg"):
        raise HTTPException(404, "file not found")
    f = d / name
    if not f.exists():
        raise HTTPException(404, "file not found")
    return FileResponse(f, headers={"Cache-Control": "no-cache"})


# ---- saving to the user's computer ----------------------------------------------------------


def exports_dir() -> Path:
    d = Path.home() / "Downloads" / "CivilPlan Exports"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe(name: str, fallback: str) -> str:
    return "".join(c if c.isalnum() or c in "-_ " else "_" for c in name).strip() or fallback


class SaveRequest(BaseModel):
    what: str  # glb | json | render | package | dxf | dwg | ifc | pdf | xlsx | csv
    render_id: str | None = None


def _engineer() -> dict:
    return _read_settings().get("engineer") or {}


def _export_bytes(b, what: str) -> tuple[bytes, str]:
    """(file bytes, extension) for the professional exports."""
    if what == "dxf":
        from ..export.dxf import to_dxf

        return to_dxf(b), "dxf"
    if what == "dwg":
        from ..export.dxf import to_dxf
        from ..ingest.dwg import ConverterMissing, dxf_to_dwg

        try:
            return dxf_to_dwg(to_dxf(b), _safe(b.name, "model")), "dwg"
        except ConverterMissing as e:
            raise HTTPException(422, str(e))
    if what == "ifc":
        from ..export.ifc import to_ifc

        return to_ifc(b), "ifc"
    if what == "pdf":
        from ..boq.takeoff import takeoff
        from ..export.sheets import to_pdf

        return to_pdf(b, _engineer(), takeoff(b)), "pdf"
    if what in ("xlsx", "csv"):
        from ..boq.takeoff import to_csv, to_xlsx

        return (to_xlsx(b) if what == "xlsx" else to_csv(b)), what
    raise HTTPException(422, "unknown export")


EXPORT_NAMES = {"dxf": "", "dwg": "", "ifc": "", "pdf": " - drawings", "xlsx": " - estimate", "csv": " - estimate"}
EXPORT_TYPES = {"dxf": "application/dxf", "dwg": "application/acad", "ifc": "application/x-step", "pdf": "application/pdf",
                "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "csv": "text/csv"}


@app.get("/projects/{pid}/export/{what}")
def export_file(pid: str, what: str):
    if what not in EXPORT_NAMES:
        raise HTTPException(404, "unknown export")
    b = store.get(pid)
    data, ext = _export_bytes(b, what)
    fn = f"{_safe(b.name, 'model')}{EXPORT_NAMES[what]}.{ext}"
    return Response(data, media_type=EXPORT_TYPES[what], headers={"Content-Disposition": f'attachment; filename="{fn}"'})


@app.post("/projects/{pid}/save")
def save(pid: str, req: SaveRequest):
    """Write a file into ~/Downloads/CivilPlan Exports/<project>/ and return its path.
    Works the same in the browser and in the desktop window (no save dialog needed)."""
    b = store.get(pid)
    folder = exports_dir() / _safe(b.name, "project")
    folder.mkdir(exist_ok=True)
    stem = _safe(b.name, "model")
    if req.what == "glb":
        tier, q = _quality()
        out = folder / f"{stem}.glb"
        out.write_bytes(export_glb(b, q))
    elif req.what == "json":
        out = folder / f"{stem}.cbr.json"
        out.write_text(b.model_dump_json(indent=1))
    elif req.what == "render":
        d = _job_dir(pid, req.render_id or "")
        job = jobs.read(d)
        if job["status"] != "done" or not job["outputs"]:
            raise HTTPException(409, "this render isn't finished")
        src = d / job["outputs"][0]["name"]
        out = folder / f"{stem} - {_safe(job['title'], 'render')} - {job['id']}{src.suffix}"
        shutil.copy(src, out)
    elif req.what in EXPORT_NAMES:
        data, ext = _export_bytes(b, req.what)
        out = folder / f"{stem}{EXPORT_NAMES[req.what]}.{ext}"
        out.write_bytes(data)
    elif req.what == "package":
        from ..render.package import build_package

        tier, q = _quality()
        out = build_package(b, q, _renders_dir(pid), jobs, folder / f"{stem} - client package.zip")
    else:
        raise HTTPException(422, "what must be glb, json, render, package, dxf, dwg, ifc, pdf, xlsx or csv")
    return {"path": str(out), "folder": str(folder), "size_mb": round(out.stat().st_size / 2**20, 2)}


class RevealRequest(BaseModel):
    path: str


@app.post("/system/reveal")
def reveal(req: RevealRequest):
    """Show a saved file in Finder / Explorer. Only for files this app saved."""
    p = Path(req.path).resolve()
    root = exports_dir().resolve()
    if root not in p.parents and p != root:
        raise HTTPException(403, "can only show files in the CivilPlan Exports folder")
    if not p.exists():
        raise HTTPException(404, "file not found")
    sysname = platform.system()
    if sysname == "Darwin":
        subprocess.Popen(["open", "-R", str(p)])
    elif sysname == "Windows":
        subprocess.Popen(["explorer", "/select,", str(p)])
    else:
        subprocess.Popen(["xdg-open", str(p.parent)])
    return {"ok": True}


# ---- open in another app (BIM / 3D) ----------------------------------------------------------

def _bim_apps() -> list[dict]:
    """Apps on this Mac that can take the model: FreeCAD and BIMcraft read IFC; Blender opens the 3D
    model (and IFC too when its Bonsai add-on is installed)."""
    out = []
    if platform.system() != "Darwin":
        return out
    for app, name, kind in (("FreeCAD", "FreeCAD (BIM)", "ifc"), ("BIMcraft", "BIMcraft", "ifc"),
                            ("Blender", "Blender (3D model)", "glb")):
        hit = next((p for p in Path("/Applications").glob(f"{app}*.app")), None)
        if hit:
            out.append({"id": app.lower(), "name": name, "kind": kind, "path": str(hit)})
    out.append({"id": "default", "name": "Default app for IFC", "kind": "ifc", "path": None})
    return out


@app.get("/system/bim-apps")
def bim_apps():
    return {"apps": [{k: v for k, v in a.items() if k != "path"} for a in _bim_apps()]}


class OpenIn(BaseModel):
    app: str


@app.post("/projects/{pid}/open-in")
def open_in(pid: str, body: OpenIn):
    a = next((x for x in _bim_apps() if x["id"] == body.app), None)
    if a is None:
        raise HTTPException(404, "that app isn't installed")
    saved = save(pid, SaveRequest(what=a["kind"]))
    path = saved["path"]
    if a["id"] == "blender":
        exe = str(Path(a["path"]) / "Contents/MacOS/Blender")
        expr = ("import bpy; bpy.ops.wm.read_homefile(use_empty=True); "
                f"bpy.ops.import_scene.gltf(filepath={path!r})")
        subprocess.Popen([exe, "--python-expr", expr])
    elif a["path"]:
        subprocess.Popen(["open", "-a", a["path"], path])
    else:
        subprocess.Popen(["open", path])
    return {"ok": True, "path": path, "app": a["name"]}


# ---- R5: estimate, checks, floors, versions, options ------------------------------------------


@app.get("/rate-packs")
def rate_packs():
    from ..boq.rates import EXTRA, ITEMS, PACKS

    return {"packs": [{"id": k, "name": v["name"], "note": v["note"]} for k, v in PACKS.items()],
            "items": [{"code": k, "description": d, "unit": u} for k, (d, u) in ITEMS.items()], "extra": EXTRA}


@app.get("/projects/{pid}/estimate")
def estimate(pid: str):
    from ..boq.takeoff import takeoff

    return takeoff(store.get(pid))


@app.post("/projects/{pid}/estimate/rates")
async def upload_rates(pid: str, file: UploadFile = File(...)):
    """A CSV of code,rate (e.g. exported from your own rate sheet) → your rates for this project."""
    from ..boq.rates import parse_csv

    data = await file.read()
    if len(data) > 2 * 2**20:
        raise HTTPException(413, "The rate file is larger than 2 MB.")
    rates = parse_csv(data.decode("utf-8-sig", errors="replace"))
    if not rates:
        raise HTTPException(422, "No rates found. Use lines of item code,rate (download the estimate CSV for the codes).")
    b = store.apply(pid, "set_estimate", {"rates": rates})
    return {"updated": len(rates), "building": b.model_dump()}


@app.get("/bylaw-packs")
def bylaw_packs():
    from ..checks.bylaws import LABELS, PACKS

    return {"packs": [{"id": k, "name": v["name"], "note": v["note"]} for k, v in PACKS.items()], "labels": LABELS}


@app.get("/projects/{pid}/checks")
def checks(pid: str):
    from ..checks import bylaws, vastu

    b = store.get(pid)
    return {"bylaws": bylaws.check(b), "vastu": vastu.check(b) if b.checks.vastu else {"enabled": False}}


@app.get("/system/dwg")
def dwg_support():
    from ..ingest.dwg import converter

    return converter()


class EngineerProfile(BaseModel):
    firm: str = ""
    engineer: str = ""
    licence: str = ""
    contact: str = ""


@app.get("/system/engineer")
def get_engineer():
    return EngineerProfile(**_engineer()).model_dump()


@app.put("/system/engineer")
def put_engineer(body: EngineerProfile):
    vals = {k: v.strip()[:80] for k, v in body.model_dump().items()}
    s = _read_settings()
    s["engineer"] = vals
    _write_settings(s)
    return vals


@app.post("/projects/{pid}/levels/from/{other}")
def level_from_project(pid: str, other: str, name: str | None = None):
    """Put another project's plan (e.g. the first-floor plan read from the same sheet) on top as a floor."""
    if other == pid:
        raise HTTPException(422, "pick a different project")
    ob = store.get(other)
    return store.apply(pid, "add_level_from", {"building": ob.model_dump(), "name": name}).model_dump()


class VersionIn(BaseModel):
    name: str


@app.get("/projects/{pid}/versions")
def list_versions(pid: str):
    return {"versions": store.versions(pid)}


@app.post("/projects/{pid}/versions")
def save_version(pid: str, body: VersionIn):
    try:
        return store.save_version(pid, body.name)
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.post("/projects/{pid}/versions/{vid}/restore")
def restore_version(pid: str, vid: int):
    try:
        return store.restore_version(pid, vid).model_dump()
    except KeyError as e:
        raise HTTPException(404, str(e))


@app.delete("/projects/{pid}/versions/{vid}")
def delete_version(pid: str, vid: int):
    store.delete_version(pid, vid)
    return {"ok": True}


class BranchIn(BaseModel):
    name: str
    version_id: int | None = None


@app.post("/projects/{pid}/options")
def make_option(pid: str, body: BranchIn):
    try:
        return store.branch(pid, body.name, body.version_id).model_dump()
    except KeyError as e:
        raise HTTPException(404, str(e))


@app.post("/projects/{pid}/adopt")
def adopt_option(pid: str):
    try:
        return store.adopt(pid).model_dump()
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.get("/projects/{pid}/compare")
def compare(pid: str, version: int | None = None, other: str | None = None):
    """What changed from a saved version (or another project, e.g. the main design) to now."""
    from ..cbr.diff import diff

    cur = store.get(pid)
    if version is not None:
        try:
            old = store.version(pid, version)
        except KeyError as e:
            raise HTTPException(404, str(e))
    elif other:
        old = store.get(other)
    else:
        raise HTTPException(422, "give version or other")
    return diff(old, cur)


# ---- R7: AI design ------------------------------------------------------------------------------

_design_cache: dict[str, dict] = {}  # token -> {"brief", "options": {key: Building}}
_assist_cache: dict[str, dict] = {}  # token -> preview


class BriefText(BaseModel):
    text: str = ""
    brief: dict | None = None
    use_ai: bool = True


@app.post("/design/parse")
def design_parse(body: BriefText):
    from dataclasses import asdict

    from ..design.generate import Brief, parse_brief

    base = Brief(**{k: v for k, v in (body.brief or {}).items() if k in Brief.__dataclass_fields__}) if body.brief else None
    b, got = parse_brief(body.text, base)
    ai_note = None
    if body.use_ai and len(body.text.split()) >= 6:
        from ..ai.assistant import ai_brief

        res = ai_brief(body.text, _assistant_cfg())
        if res:
            fields, who = res
            said = " ".join(got).lower()
            for k, v in fields.items():
                if k == "why":
                    continue
                # the exact reader wins on what it caught; the model fills in what was said loosely
                caught = {"bhk": "bhk", "floors": "floor", "facing": "facing", "vastu": "vastu", "parking": "parking",
                          "pooja": "pooja", "study": "study", "facade": "look", "style": "look"}[k]
                if caught in said:
                    continue
                if v is False and not re.search(r"\b(no|without|don'?t|skip|not)\b", body.text.lower()):
                    continue  # the text never said no
                if k in ("facade", "style") and not re.search(
                        r"look|style|facade|elevation|exterior|kerala|chettinad|modern|minimal|traditional|"
                        r"contemporary|heritage|classic|sloped|tiled", body.text.lower()):
                    continue  # the text never asked for a look
                if getattr(b, k) != v:
                    setattr(b, k, v)
                    got.append(f"{k} {v}".replace("True", "yes").replace("False", "no"))
            ai_note = f"Read with {who}" + (f": {fields['why']}" if fields.get("why") else "")
    return {"brief": asdict(b), "understood": got, "ai": ai_note}


class BriefIn(BaseModel):
    brief: dict
    count: int = 4


@app.post("/design/generate")
def design_generate(body: BriefIn):
    import uuid
    from dataclasses import asdict

    from ..design.generate import Brief, generate

    try:
        br = Brief(**{k: v for k, v in body.brief.items() if k in Brief.__dataclass_fields__ and k != "porch"})
        br.bhk = max(1, min(4, int(br.bhk)))
        br.floors = max(1, min(2, int(br.floors)))
        if not (4000 <= br.plot_w <= 60000 and 6000 <= br.plot_d <= 80000):
            raise HTTPException(422, "plot must be between 4 × 6 m and 60 × 80 m")
        opts = generate(br, max(1, min(6, body.count)))
    except CommandError as e:
        raise HTTPException(422, str(e))
    if not opts:
        raise HTTPException(422, "no layout fits this brief; try fewer rooms or a ground + first floor house")
    token = uuid.uuid4().hex[:12]
    _design_cache[token] = {"brief": asdict(br), "options": {o["key"]: o["building"] for o in opts}}
    while len(_design_cache) > 8:
        _design_cache.pop(next(iter(_design_cache)))
    return {"token": token, "brief": asdict(br),
            "options": [{"key": o["key"], "title": o["title"], "summary": o["summary"],
                         "building": o["building"].model_dump()} for o in opts]}


class DesignCreate(BaseModel):
    token: str
    keys: list[str]
    name: str | None = None


@app.post("/design/create")
def design_create(body: DesignCreate):
    """The first chosen option becomes the project; the others become its options (branches)."""
    import uuid

    c = _design_cache.get(body.token)
    if not c:
        raise HTTPException(410, "these options have expired; generate them again")
    keys = [k for k in body.keys if k in c["options"]]
    if not keys:
        raise HTTPException(422, "pick at least one option")
    main = c["options"][keys[0]].model_copy(deep=True)
    main.id = uuid.uuid4().hex[:12]
    if body.name:
        main.name = body.name.strip()[:80]
    store.create(main, op="generate")
    made = [main.id]
    for k in keys[1:]:
        o = c["options"][k].model_copy(deep=True)
        o.id = uuid.uuid4().hex[:12]
        o.name = re.sub(r"\s*·\s*option [A-Z]$", "", main.name) + f" · option {k}"
        o.branch_of = {"parent_id": main.id, "parent_name": main.name, "option": f"option {k}", "from": "generated"}
        store.create(o, op="generate")
        made.append(o.id)
    return {"project": store.get(main.id).model_dump(), "created": made}


@app.get("/design/setbacks")
def design_setbacks(plot_w: float, pack: str = "sample_residential"):
    """Default setbacks (m) for a plot of this road-side width (mm), from the bylaw pack."""
    from ..checks.bylaws import PACKS, pack_values, tier

    v = pack_values(pack, plot_w / 1000)
    t = tier(pack, plot_w / 1000)
    return {"front": v.get("front_setback_m"), "rear": v.get("rear_setback_m"), "side": v.get("side_setback_m"),
            "tier": t["label"] if t else None, "pack_name": PACKS.get(pack, PACKS["sample_residential"])["name"]}


@app.get("/facades")
def facades():
    from ..assets.materials import FACADES

    return {"facades": [{"id": k, "name": f["name"], "blurb": f["blurb"], "roof": f["roof"]} for k, f in FACADES.items()]}


def _assistant_cfg() -> dict:
    return _read_settings().get("assistant", {})


@app.get("/system/assistant")
def get_assistant():
    from ..ai.assistant import providers

    cfg = _assistant_cfg()
    from ..ai.assistant import CLAUDE_MODELS

    return {"provider": cfg.get("provider", "auto"), "ollama_model": cfg.get("ollama_model"),
            "claude_model": cfg.get("claude_model") or "claude-opus-5-5", "claude_models": CLAUDE_MODELS,
            "key_saved": bool(cfg.get("anthropic_api_key")), "providers": providers(cfg)}


class AssistantSettings(BaseModel):
    provider: str | None = None  # auto | claude | ollama | rules
    ollama_model: str | None = None
    claude_model: str | None = None
    anthropic_api_key: str | None = None  # "" removes the saved key


@app.put("/system/assistant")
def put_assistant(body: AssistantSettings):
    s = _read_settings()
    cfg = dict(s.get("assistant", {}))
    if body.provider is not None:
        if body.provider not in ("auto", "claude", "ollama", "rules"):
            raise HTTPException(422, "provider must be auto, claude, ollama or rules")
        cfg["provider"] = body.provider
    if body.ollama_model is not None:
        cfg["ollama_model"] = body.ollama_model or None
    if body.claude_model is not None:
        from ..ai.assistant import CLAUDE_MODELS

        if body.claude_model not in CLAUDE_MODELS:
            raise HTTPException(422, f"claude_model must be one of {', '.join(CLAUDE_MODELS)}")
        cfg["claude_model"] = body.claude_model
    if body.anthropic_api_key is not None:
        k = body.anthropic_api_key.strip()
        if k:
            cfg["anthropic_api_key"] = k
        else:
            cfg.pop("anthropic_api_key", None)
    s["assistant"] = cfg
    _write_settings(s)
    try:
        _settings_file().chmod(0o600)  # the key stays readable by this user only
    except Exception:
        pass
    return get_assistant()


@app.post("/system/assistant/warm")
def warm_assistant():
    """Called when the AI tab opens: loads the local model in the background."""
    from ..ai.assistant import warm_local

    cfg = _assistant_cfg()
    if cfg.get("provider", "auto") in ("auto", "ollama") and not cfg.get("anthropic_api_key"):
        threading.Thread(target=warm_local, args=(cfg,), daemon=True).start()
    return {"ok": True}


class AssistantIn(BaseModel):
    message: str
    history: list[dict] = []
    level: str | None = None


@app.post("/projects/{pid}/assistant")
def assistant_preview(pid: str, body: AssistantIn):
    import uuid

    from ..ai.assistant import preview

    if not body.message.strip():
        raise HTTPException(422, "say what you'd like to change")
    b = store.get(pid)
    pv = preview(b, body.message.strip()[:2000], body.level, body.history, _assistant_cfg())
    token = uuid.uuid4().hex[:12]
    if pv["steps"] or pv["jobs"]:
        _assist_cache[token] = {"pid": pid, **pv}
        while len(_assist_cache) > 30:
            _assist_cache.pop(next(iter(_assist_cache)))
    return {"token": token if (pv["steps"] or pv["jobs"]) else None,
            **{k: v for k, v in pv.items() if k != "steps"}, "step_count": len(pv["steps"])}


@app.post("/projects/{pid}/assistant/{token}/apply")
def assistant_apply(pid: str, token: str):
    from ..ai.assistant import replay

    pv = _assist_cache.pop(token, None)
    if not pv or pv["pid"] != pid:
        raise HTTPException(410, "that suggestion has expired; ask again")
    b = store.get(pid)
    if b.revision != pv["base_revision"]:
        raise HTTPException(409, "the project changed since this suggestion; ask again")
    if pv["steps"]:
        b = store._commit(pid, lambda cur: replay(cur, pv["steps"]), "assistant",
                          {"request": pv.get("reply", ""), "done": pv["done"]}, actor="assistant")
    started = []
    for jb in pv["jobs"]:
        try:
            started.append(jobs.create(_renders_dir(pid), b, {"kind": "board", "vary": jb["vary"], "hide": [],
                                                              "samples": 32, "width": 960, "height": 600},
                                       _score(), _quality()[1]))
        except ValueError as e:
            raise HTTPException(422, str(e))
    return {"building": b.model_dump(), "jobs": started}


def main():
    import uvicorn

    ap = argparse.ArgumentParser(description="CivilPlan local engine")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("The engine only listens on this computer (127.0.0.1).")
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
