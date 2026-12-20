# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Render jobs: Blender stills/videos and browser-captured videos.

One worker thread runs heavy jobs one at a time (the 8 GB rule: Blender never runs
next to another heavy job). Every job lives in <project>/renders/<job id>/ with a
job.json that survives restarts, so the UI can always list past renders.

Job kinds
  still    Blender, one PNG (Eevee preview or Cycles final)
  video    Blender Eevee, PNG frames → MP4 (H.264)
  capture  frames rendered by the app's own 3D viewer, uploaded, → MP4
"""

from __future__ import annotations

import json
import math
import os
import queue
import re
import shutil
import signal
import subprocess
import threading
import time
import uuid
from pathlib import Path

from ..assets.materials import LIGHTING
from ..cbr.models import Building
from ..design.tour import plan_tour
from ..geometry.build3d import Quality
from ..geometry.decor import export_render_glb
from ..geometry.layout import inner_polygon, walls_union

from . import looks

SCRIPT = Path(__file__).with_name("blender_scene.py")
TERMINAL = ("done", "failed", "cancelled")

# Calibrated on the reference Mac (§9.1): M2 8 GB = speed score 100.
EEVEE_1080P_S = 2.45 * 1.6  # s/frame at 64 samples, ×1.6 for a furnished, textured house
CYCLES_1080P_S = 197 * 1.3  # s at 128 samples


def ffmpeg_exe() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def estimate_seconds(kind: str, engine: str, width: int, height: int, samples: int, frames: int, score: float) -> float:
    px = width * height / (1920 * 1080)
    speed = 100.0 / max(score or 100.0, 10.0)
    if kind == "capture":
        return frames * 0.06 + 5
    if engine == "cycles":
        per = CYCLES_1080P_S * px * samples / 128 * speed
    else:
        per = EEVEE_1080P_S * px * max(samples, 4) / 64 * speed + 0.15
    return per * frames + 20  # + Blender start-up and scene import


class JobManager:
    def __init__(self):
        self.q: queue.Queue[tuple[Path, Path]] = queue.Queue()
        self.procs: dict[str, subprocess.Popen] = {}
        self.mine: set[str] = set()  # jobs created by this engine process
        self.lock = threading.Lock()
        self.worker = threading.Thread(target=self._run, daemon=True, name="render-worker")
        self.worker.start()

    # ---- state on disk --------------------------------------------------------
    @staticmethod
    def read(job_dir: Path) -> dict:
        return json.loads((job_dir / "job.json").read_text())

    def write(self, job_dir: Path, job: dict) -> None:
        with self.lock:
            tmp = job_dir / "job.json.tmp"
            tmp.write_text(json.dumps(job, indent=1))
            tmp.replace(job_dir / "job.json")

    def update(self, job_dir: Path, **kw) -> dict:
        job = self.read(job_dir)
        job.update(kw)
        self.write(job_dir, job)
        return job

    def list(self, renders_dir: Path) -> list[dict]:
        out = []
        if renders_dir.is_dir():
            for d in renders_dir.iterdir():
                if (d / "job.json").exists():
                    try:
                        out.append(self.read(d))
                    except Exception:
                        continue
        return sorted(out, key=lambda j: j["created"], reverse=True)

    def recover(self, renders_dir: Path) -> None:
        """Jobs left running/queued by a previous engine process can't continue."""
        for j in self.list(renders_dir):
            if j["status"] in ("queued", "running", "receiving", "encoding") and j["id"] not in self.mine:
                self.update(renders_dir / j["id"], status="failed", error="The app was closed while this was rendering.")

    # ---- creating jobs ---------------------------------------------------------------
    def create(self, renders_dir: Path, b: Building, req: dict, score: float, quality: Quality) -> dict:
        kind = req["kind"]
        jid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        d = renders_dir / jid
        d.mkdir(parents=True)
        engine = req.get("engine", "eevee")
        width, height = int(req.get("width", 1280)), int(req.get("height", 720))
        samples = int(req.get("samples", 16 if kind != "still" else 64))
        fps = int(req.get("fps", 30 if kind == "capture" else 24))
        variants: list[dict] = []
        if kind == "board":
            variants = board_variants(b, req.get("vary", "facades"))
            frames = [req.get("camera") or exterior_camera(b)]
            fov = float(req.get("fov", 50))
        elif kind == "still":
            frames = [req["camera"]]
            fov = float(req.get("fov", 70))
        else:
            tour = plan_tour(b, fps=fps, pace=req.get("pace", "standard"))
            frames = tour["frames"]
            fov = 75
            if not frames:
                raise ValueError("there are no rooms to walk through yet")
        job = {
            "id": jid,
            "project": b.id,
            "revision": b.revision,
            "kind": kind,
            "engine": "browser" if kind == "capture" else engine,
            "title": req.get("title") or {"still": "Still", "board": "Design board"}.get(kind, "Walkthrough"),
            "width": width, "height": height, "samples": samples, "fps": fps,
            "frames_total": len(variants) or len(frames),
            "lighting": b.finishes.lighting,
            "style": b.finishes.style,
            "status": "receiving" if kind == "capture" else "queued",
            "progress": 0.0,
            "created": time.time(),
            "started": None, "finished": None,
            "estimate_s": round(estimate_seconds(kind, engine, width, height, samples, len(variants) or len(frames), score)
                                + 12 * len(variants)),
            "variants": [v["label"] for v in variants],
            "eta_s": None,
            "outputs": [],
            "error": None,
        }
        self.write(d, job)
        self.mine.add(jid)
        if kind != "capture":
            glb = d / "scene.glb"
            data, extra = export_render_glb(b, quality)
            glb.write_bytes(data)
            vspec = []
            for k, v in enumerate(variants):
                vg = d / f"v{k}.glb"
                vg.write_bytes(export_render_glb(v["building"], quality)[0])
                vspec.append({"glb": str(vg), "lighting": LIGHTING.get(v["building"].finishes.lighting, LIGHTING["day"]),
                              "mood": v["building"].finishes.lighting, "label": v["label"]})
            spec = {
                "glb": str(glb), "out_dir": str(d), "kind": kind if kind in ("still", "board") else "video",
                "variants": vspec,
                "engine": engine, "width": width, "height": height, "samples": samples, "fps": fps, "fov": fov,
                "frames": frames, "lighting": LIGHTING.get(b.finishes.lighting, LIGHTING["day"]),
                "rooms": room_lights(b), "hide": req.get("hide", []), "mood": b.finishes.lighting, **extra,
            }
            spec.update(view_settings(b, kind, frames[0], spec["hide"]))
            (d / "spec.json").write_text(json.dumps(spec))
            self.q.put((d, d / "spec.json"))
        return job

    # ---- browser capture: frames arrive from the UI -------------------------------------
    def add_frames(self, job_dir: Path, start: int, blobs: list[bytes]) -> dict:
        fd = job_dir / "frames"
        fd.mkdir(exist_ok=True)
        for i, data in enumerate(blobs):
            (fd / f"f_{start + i + 1:04d}.jpg").write_bytes(data)
        job = self.read(job_dir)
        n = len(list(fd.glob("f_*.jpg")))
        return self.update(job_dir, progress=round(0.9 * n / max(job["frames_total"], 1), 3), started=job["started"] or time.time())

    def finish_capture(self, job_dir: Path) -> dict:
        self.update(job_dir, status="queued")
        self.q.put((job_dir, None))
        return self.read(job_dir)

    def cancel(self, job_dir: Path) -> dict:
        job = self.read(job_dir)
        if job["status"] in TERMINAL:
            return job
        p = self.procs.get(job["id"])
        job = self.update(job_dir, status="cancelled", finished=time.time())
        if p and p.poll() is None:
            try:
                p.send_signal(signal.SIGTERM)
            except Exception:
                pass
        return job

    # ---- worker -------------------------------------------------------------------------
    def _run(self):
        while True:
            job_dir, spec_path = self.q.get()
            try:
                job = self.read(job_dir)
                if job["status"] == "cancelled":
                    continue
                if job["kind"] == "capture":
                    self._encode(job_dir, job, ext="jpg", base=0.9)
                else:
                    self._blender(job_dir, job, spec_path)
            except Exception as e:  # never let one job kill the worker
                try:
                    if self.read(job_dir)["status"] != "cancelled":
                        self.update(job_dir, status="failed", error=str(e)[:500], finished=time.time())
                except Exception:
                    pass

    def _blender(self, job_dir: Path, job: dict, spec_path: Path):
        from ..hardware.profile import _find_blender

        bl = _find_blender()
        if not bl:
            raise RuntimeError("Blender isn't installed. Install Blender 4.2 or newer from blender.org, then try again.")
        exe = bl["path"] if isinstance(bl, dict) else str(bl)
        self.update(job_dir, status="running", started=time.time())
        looks.ensure()  # skies, textures and plants: fetched the first time only
        spec = json.loads(spec_path.read_text())
        spec["look"] = looks.available()
        spec_path.write_text(json.dumps(spec))
        if self.read(job_dir)["status"] == "cancelled":
            return
        log = open(job_dir / "blender.log", "w")
        p = subprocess.Popen([exe, "-b", "--factory-startup", "--python", str(SCRIPT), "--", str(spec_path)],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        self.procs[job["id"]] = p
        t0 = time.time()
        first_frame_t = None
        total = job["frames_total"]
        share = 0.9 if job["kind"] == "video" else 1.0  # the last 10% of a video is encoding
        for line in p.stdout:  # type: ignore[union-attr]
            log.write(line)
            m = re.match(r"CP_PROGRESS (\d+) (\d+)", line)
            if m:
                done, total = int(m.group(1)), int(m.group(2))
                now = time.time()
                if first_frame_t is None:
                    first_frame_t = now
                per = (now - first_frame_t) / max(done - 1, 1) if done > 1 else (now - t0)
                self.update(job_dir, progress=round(share * done / total, 3), eta_s=round(per * (total - done)))
            elif line.startswith("CP_START"):
                self.update(job_dir, eta_s=job["estimate_s"])
        p.wait()
        log.close()
        self.procs.pop(job["id"], None)
        if self.read(job_dir)["status"] == "cancelled":
            return
        if p.returncode != 0:
            tail = (job_dir / "blender.log").read_text()[-600:]
            raise RuntimeError(f"Blender stopped with an error (code {p.returncode}). Last output: {tail}")
        if job["kind"] == "board":
            self._compose_board(job_dir, job)
            for f in job_dir.glob("*.glb"):
                f.unlink(missing_ok=True)
            return
        if job["kind"] == "still":
            out = job_dir / "still.png"
            if not out.exists():
                raise RuntimeError("Blender finished but wrote no image.")
            self.update(job_dir, status="done", progress=1.0, eta_s=0, finished=time.time(),
                        outputs=[{"name": "still.png", "type": "image"}], thumb="still.png")
            (job_dir / "scene.glb").unlink(missing_ok=True)
        else:
            self._encode(job_dir, self.read(job_dir), ext="png", base=0.9)

    def _compose_board(self, job_dir: Path, job: dict):
        """Put the variant renders side by side with their names: one image to show a client."""
        from PIL import Image, ImageDraw, ImageFont

        imgs = [(job_dir / f"v{k}.png", lab) for k, lab in enumerate(job.get("variants", []))]
        imgs = [(p, lab) for p, lab in imgs if p.exists()]
        if not imgs:
            raise RuntimeError("Blender finished but wrote no images.")
        first = Image.open(imgs[0][0])
        w, h = first.size
        cols = 2 if len(imgs) <= 4 else 3
        rows = math.ceil(len(imgs) / cols)
        pad, cap = 24, 56
        sheet = Image.new("RGB", (cols * w + (cols + 1) * pad, rows * (h + cap) + (rows + 1) * pad + 40), (246, 244, 240))
        dr = ImageDraw.Draw(sheet)
        try:
            font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 30)
            small = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 20)
        except Exception:
            font = small = ImageFont.load_default()
        for i, (pth, lab) in enumerate(imgs):
            x = pad + (i % cols) * (w + pad)
            y = pad + (i // cols) * (h + cap + pad)
            sheet.paste(Image.open(pth).convert("RGB"), (x, y))
            dr.text((x, y + h + 12), f"{chr(65 + i)}  {lab}", fill=(30, 30, 30), font=font)
        dr.text((pad, sheet.height - 40), "CivilPlan design board · rendered in Blender from the same model",
                fill=(120, 120, 120), font=small)
        sheet.save(job_dir / "board.png")
        outs = [{"name": "board.png", "type": "image"}] + [{"name": p.name, "type": "image"} for p, _ in imgs]
        self.update(job_dir, status="done", progress=1.0, eta_s=0, finished=time.time(), outputs=outs, thumb="board.png")

    def _encode(self, job_dir: Path, job: dict, ext: str, base: float):
        fd = job_dir / "frames"
        files = sorted(fd.glob(f"f_*.{ext}"))
        if not files:
            raise RuntimeError("No frames were rendered.")
        self.update(job_dir, status="encoding", progress=base, started=job.get("started") or time.time())
        # thumbnail: a frame ~40% in (usually inside the house)
        thumb_src = files[min(len(files) - 1, int(len(files) * 0.4))]
        thumb = job_dir / f"thumb.{ext}"
        shutil.copy(thumb_src, thumb)
        out = job_dir / "walkthrough.mp4"
        cmd = [ffmpeg_exe(), "-y", "-loglevel", "error", "-framerate", str(job["fps"]),
               "-i", str(fd / f"f_%04d.{ext}"),
               "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p",
               "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-movflags", "+faststart", str(out)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0 or not out.exists():
            raise RuntimeError(f"Video encoding failed: {r.stderr[-400:]}")
        shutil.rmtree(fd, ignore_errors=True)
        (job_dir / "scene.glb").unlink(missing_ok=True)
        size_mb = round(out.stat().st_size / 2**20, 1)
        self.update(job_dir, status="done", progress=1.0, eta_s=0, finished=time.time(),
                    outputs=[{"name": "walkthrough.mp4", "type": "video", "size_mb": size_mb}], thumb=thumb.name)


def view_settings(b: Building, kind: str, frame: list[float], hide: list[str]) -> dict:
    """How a photographer would set up this view: level camera, sun and exposure."""
    from shapely.geometry import Point, Polygon

    from ..cbr.levels import level_view
    from ..geometry.layout import opening_frame, rooms_beside

    x, y = frame[0] * 1000, -frame[2] * 1000
    lid = max((lv for lv in b.levels if lv.elevation / 1000 <= frame[1]), key=lambda lv: lv.elevation, default=None)
    v = level_view(b, lid.id) if lid else b
    room = next((r for r in v.rooms if len(r.polygon) >= 3 and Polygon(r.polygon).contains(Point(x, y))), None)
    night = b.finishes.lighting == "night"
    if kind == "video":
        return {"outside": False, "upright": False, "exposure": 0.2}
    if room is not None:
        out = {"outside": False, "upright": True, "exposure": -1.4 if night else 0.2 if b.finishes.lighting == "golden" else 0.65, "sun_elev": 30, "white": 5400 if night else 5300}
        best = 0.0
        for o in v.openings:  # let the sun in through the room's largest outside window
            f = opening_frame(v, o) if o.kind == "window" else None
            sides = rooms_beside(v, o) if f else ()
            if f and None in sides and any(r is room for r in sides) and o.width * o.height > best:
                best = o.width * o.height
                k = 1 if sides[0] is None else -1  # the normal points left
                out["sun_azim"] = (math.degrees(math.atan2(k * f[2][0], k * f[2][1])) + 28) % 360
        return out
    out = {"outside": True, "upright": not hide, "exposure": 0.9 if night else -0.6}
    if not hide:  # sun over the photographer's shoulder: the front lit, one side in shade
        out["sun_azim"] = (math.degrees(math.atan2(frame[0] - frame[3], frame[5] - frame[2])) + 58) % 360
    return out


def room_lights(b: Building) -> list[dict]:
    """One ceiling light per room on every floor, in Blender coordinates (z-up, metres)."""
    from ..cbr.levels import get_level, level_ids, level_view

    out = []
    for lid in level_ids(b):
        z = get_level(b, lid).elevation / 1000
        for item in _room_lights(level_view(b, lid)):
            item["z"] += z
            out.append(item)
    return out


def _room_lights(b: Building) -> list[dict]:
    walls = walls_union(b)
    ceil = min((w.height for w in b.walls), default=b.settings.wall_height)
    out = []
    for r in b.rooms:
        inner = inner_polygon(b, r, walls)
        if inner.is_empty:
            continue
        c = inner.centroid if inner.contains(inner.centroid) else inner.representative_point()
        minx, miny, maxx, maxy = inner.bounds
        out.append({"x": c.x / 1000, "y": c.y / 1000, "z": (ceil - 60) / 1000, "area_m2": inner.area / 1e6,
                    "w": (maxx - minx) / 1000, "d": (maxy - miny) / 1000})
    return out


def camera_presets(b: Building) -> list[dict]:
    """Ready-made still views: an aerial cut-away and one interior view per room, every floor."""
    from ..cbr.levels import get_level, level_ids, level_view

    ids = level_ids(b)
    front = {"id": "front", "title": "Front view (outside)", "hide": [], "fov": 50, "camera": exterior_camera(b)}
    if len(ids) == 1:
        cams = _camera_presets(b)
        return cams[:1] + [front] + cams[1:] if cams else []
    out = []
    for i, lid in enumerate(ids):
        lv = get_level(b, lid)
        z = lv.elevation / 1000
        for c in _camera_presets(level_view(b, lid)):
            if c["id"] == "aerial":
                if i:
                    continue
                c["hide"] = ["ceiling", "roof"]
                for k in (1, 4):  # the top floor is the one you look into
                    c["camera"][k] += max(lv_.elevation for lv_ in b.levels) / 1000
                out.append(c)
                out.append(front)
                continue
            c["camera"][1] += z
            c["camera"][4] += z
            c["title"] = f"{c['title']} ({lv.name})"
            out.append(c)
    return out


def _door_leaf(b: Building, o):
    """The open door leaf in plan (build3d draws it at 90 degrees on its swing side)."""
    from shapely.geometry import LineString, Polygon

    from ..geometry import vec
    from ..geometry.layout import opening_frame

    f = opening_frame(b, o) if o.kind == "door" else None
    if f is None:
        return Polygon()
    w, d, n, c = f
    n = vec.mul(n, 1 if o.swing == "left" else -1)
    h = vec.add(vec.add(c, vec.mul(d, (-1 if o.hinge == "start" else 1) * (o.width / 2 - 50))), vec.mul(n, w.thickness / 2))
    return LineString([h, vec.add(h, vec.mul(n, o.width - 100))]).buffer(60)


def _camera_presets(b: Building) -> list[dict]:
    from shapely.geometry import LineString, Point as SPoint, Polygon
    from shapely.ops import unary_union

    from ..geometry import vec
    from ..geometry.layout import footprint, opening_frame, rooms_beside

    if not b.walls:
        return []
    xs = [p[0] for w in b.walls for p in (w.start, w.end)]
    ys = [p[1] for w in b.walls for p in (w.start, w.end)]
    mid = ((max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2)
    size = max(max(xs) - min(xs), max(ys) - min(ys))
    M = lambda p, h: [p[0] / 1000, h / 1000, -p[1] / 1000]  # noqa: E731
    out = [{
        "id": "aerial", "title": "Aerial cut-away", "hide": ["ceiling", "roof"], "fov": 45,
        "camera": M((mid[0] - size * 0.65, mid[1] - size * 1.2), size * 1.7 + 1500) + M(mid, 300),
    }]
    walls = walls_union(b)
    for r in b.rooms:
        inner = inner_polygon(b, r, walls)
        if inner.is_empty or inner.area < 2.5e6:
            continue
        coords = list(inner.exterior.coords)[:-1]
        c = inner.centroid
        blocked = unary_union([footprint(f.position, f.size, f.rotation).buffer(250)
                               for f in b.furniture if f.room_id == r.id] or [Polygon()])
        edge = inner.exterior
        tall = unary_union([footprint(f.position, f.size, f.rotation) for f in b.furniture
                            if f.room_id == r.id and f.size[2] > 800]
                           + [g for o in b.openings if not (g := _door_leaf(b, o)).is_empty and g.intersects(inner)] or [Polygon()])
        cands = []
        # 1) just inside each door of the room, like a person stepping in
        for o in b.openings:
            if o.kind not in ("door", "void"):
                continue
            left, right = rooms_beside(b, o)
            if r not in (left, right):
                continue
            w, d, n, oc = opening_frame(b, o)
            side = 1 if left is r else -1
            cands.append(vec.add(oc, vec.mul(n, side * (w.thickness / 2 + 350))))
        # 2) corners pulled 450 mm in
        cands += [vec.add(p, vec.mul(vec.unit(vec.sub((c.x, c.y), p)), 450)) for p in coords]
        best = None
        for i, q in enumerate(cands):
            if not inner.contains(SPoint(q)) or blocked.contains(SPoint(q)) or tall.distance(SPoint(q)) < 150:
                continue
            # how far the lens sees, averaged across its view: walls and big furniture cut it short
            ahead = math.atan2(c.y - q[1], c.x - q[0])
            total = 0.0
            for k in range(-4, 5):
                t = ahead + math.radians(39) * k / 4
                ray = LineString([q, (q[0] + 15000 * math.cos(t), q[1] + 15000 * math.sin(t))])
                total += min(SPoint(q).distance(ray.intersection(g)) if ray.intersects(g) else 15000 for g in (edge, tall))
            far = total / 9 + (600 if i < len(cands) - len(coords) else 0)
            if best is None or far > best[0]:
                best = (far, q)
        if best is None:
            continue
        q = best[1]
        tgt = vec.add(q, vec.mul(vec.unit(vec.sub((c.x, c.y), q)), 3000))
        out.append({"id": f"room:{r.id}", "title": r.name, "hide": [], "fov": 78,
                    "camera": M(q, 1450) + M(tgt, 1200)})
    return out


def board_variants(b: Building, vary: str) -> list[dict]:
    """Copies of the building that differ in one thing, for a side-by-side board."""
    from ..assets.materials import FACADES, STYLES

    out = []
    if vary == "facades":
        for fid, f in FACADES.items():
            nb = b.model_copy(deep=True)
            nb.finishes.facade = fid
            if nb.site is not None:
                nb.finishes.landscape = True
            out.append({"label": f["name"], "building": nb})
    elif vary == "lighting":
        for lid, L in LIGHTING.items():
            nb = b.model_copy(deep=True)
            nb.finishes.lighting = lid
            out.append({"label": L["name"], "building": nb})
    elif vary == "styles":
        for sid, st in STYLES.items():
            nb = b.model_copy(deep=True)
            nb.finishes.style = sid
            out.append({"label": st["name"], "building": nb})
    else:
        raise ValueError("vary must be facades, lighting or styles")
    return out


def exterior_camera(b: Building) -> list[float]:
    """A three-quarter view from the road, a little above eye level: the view clients expect."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    polys = [Polygon(r.polygon) for r in b.rooms if len(r.polygon) >= 3]
    if not polys:
        return [10, 4, 10, 0, 0, 0]
    minx, miny, maxx, maxy = unary_union(polys).bounds
    cx, cy = (minx + maxx) / 2, (miny + maxy) / 2
    size = max(maxx - minx, maxy - miny)
    top = max((lv.elevation for lv in b.levels), default=0) + b.settings.wall_height
    side = (b.site.road_sides[0] if b.site and b.site.road_sides else "bottom")
    fwd = {"bottom": (0, -1), "top": (0, 1), "left": (-1, 0), "right": (1, 0)}[side]
    lat = (-fwd[1], fwd[0])
    # from the road: far enough for the whole front, near enough to feel like standing there
    front = (maxx - minx if fwd[0] == 0 else maxy - miny)
    deep = (maxy - miny if fwd[0] == 0 else maxx - minx)
    dist = deep / 2 + max(front * 1.35, (top + 1500) * 2.5)
    ex = cx + fwd[0] * dist + lat[0] * front * 0.62
    ey = cy + fwd[1] * dist + lat[1] * front * 0.62
    M = lambda x, y, h: [x / 1000, h / 1000, -y / 1000]  # noqa: E731
    return M(ex, ey, 3000) + M(cx, cy, (top + 400) * 0.45)
