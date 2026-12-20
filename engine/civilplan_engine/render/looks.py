# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Free (CC0) skies, textures and plant models from Poly Haven for Blender renders.

Nothing ships with the app: files are fetched once (about 70 MB) into <data>/render-assets, then work
offline. Without internet, renders still work: Blender falls back to its own sky and plain materials.
"""

from __future__ import annotations

import hashlib
import json
import os
import ssl
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..store.projects import data_dir

API = "https://api.polyhaven.com/files/"
UA = {"User-Agent": "plan-renderer/1.0"}

HDRI = {"day": ("kloofendal_48d_partly_cloudy_puresky", "4k"), "golden": ("qwantani_sunset_puresky", "2k"),
        "night": ("qwantani_night_puresky", "2k")}
TEXTURES = {  # our name → Poly Haven id
    "plaster": "white_plaster_02", "stucco": "white_stucco_02", "asphalt": "asphalt_02", "pavers": "concrete_pavers_02",
    "grass": "leafy_grass", "roof": "clay_roof_tiles_02", "wood": "oak_veneer_01", "planks": "laminate_floor_02",
    "fabric": "waffle_pique_cotton", "marble": "marble_01", "concrete": "concrete_wall_008", "walltile": "long_white_tiles",
}
MODELS = {"plant_a": "potted_plant_01", "plant_b": "potted_plant_02", "fan": "ceiling_fan"}
MAPS = {"diff": "Diffuse", "rough": "Rough", "disp": "Displacement"}


def folder() -> Path:
    return data_dir() / "render-assets"


def _context() -> ssl.SSLContext:
    try:  # the packaged app has no system certificate path
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30, context=_context()) as r:
        return r.read()


def _save(url: str, md5: str | None, path: Path) -> None:
    if path.exists():
        return
    data = _get(url)
    if md5 and hashlib.md5(data).hexdigest() != md5:
        raise OSError(f"{path.name} arrived damaged")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _inside(root: Path, rel: str) -> Path:
    p = (root / rel).resolve()
    if not p.is_relative_to(root.resolve()):
        raise OSError("unexpected file path from the asset server")
    return p


def _fetch(kind: str, key: str, root: Path) -> None:
    out = root / kind / key
    done = out / "files.json"
    if done.exists():
        return
    found: dict[str, str] = {}
    if kind == "hdri":
        aid, res = HDRI[key]
        f = json.loads(_get(API + aid))["hdri"][res]["hdr"]
        _save(f["url"], f["md5"], out / "sky.hdr")
        found["sky"] = "sky.hdr"
    elif kind == "tex":
        j = json.loads(_get(API + TEXTURES[key]))
        for m, name in MAPS.items():
            if name not in j:
                continue
            f = j[name]["1k"]["jpg"]
            _save(f["url"], f["md5"], out / f"{m}.jpg")
            found[m] = f"{m}.jpg"
    else:
        f = json.loads(_get(API + MODELS[key]))["gltf"]["1k"]["gltf"]
        for rel, inc in f["include"].items():
            _save(inc["url"], inc["md5"], _inside(out, rel))
        _save(f["url"], f["md5"], out / "model.gltf")
        found["model"] = "model.gltf"
    done.write_text(json.dumps(found))  # last, so a half-fetched asset is fetched again


def ensure(progress=None) -> None:
    """Fetch whatever is missing. Never raises: a render without an asset is better than no render."""
    if os.environ.get("CIVILPLAN_OFFLINE"):
        return
    root = folder()
    todo = [(k, x) for k, group in (("hdri", HDRI), ("tex", TEXTURES), ("model", MODELS)) for x in group
            if not (root / k / x / "files.json").exists()]
    if not todo:
        return
    done = 0
    with ThreadPoolExecutor(4) as pool:
        jobs = [pool.submit(_fetch, k, x, root) for k, x in todo]
        for j in jobs:
            try:
                j.result()
            except Exception:
                pass
            done += 1
            if progress:
                progress(done, len(todo))


def available() -> dict:
    """{"hdri": {name: path}, "tex": {name: {diff, rough, disp}}, "model": {name: path}} of what's on disk."""
    root = folder()
    out: dict = {"hdri": {}, "tex": {}, "model": {}}
    for kind, names in (("hdri", HDRI), ("tex", TEXTURES), ("model", MODELS)):
        for n in names:
            try:
                d = root / kind / n
                files = {k: str(d / v) for k, v in json.loads((d / "files.json").read_text()).items()}
            except (OSError, ValueError):
                continue
            out[kind][n] = files if kind == "tex" else next(iter(files.values()))
    return out
