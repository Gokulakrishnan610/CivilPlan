# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""R2: door swings, auto-furnish, finishes, furnished GLB, tour, cameras, package, API."""

import io
import zipfile

import pytest
import trimesh
from fastapi.testclient import TestClient
from shapely.geometry import Point as SPoint, Polygon

from civilplan_engine.assets.library import ASSETS, build_parts
from civilplan_engine.cbr.commands import CommandError, apply_command
from civilplan_engine.design.tour import plan_tour
from civilplan_engine.geometry.build3d import Quality, export_glb
from civilplan_engine.geometry.layout import door_swing_poly, footprint, inner_polygon, rooms_beside, walls_union
from civilplan_engine.ingest import import_file
from civilplan_engine.render.jobs import camera_presets, estimate_seconds


@pytest.fixture
def b(sample_dxf):
    return import_file(sample_dxf)


@pytest.fixture
def furnished(b):
    return apply_command(b, "auto_furnish", {})


def test_every_asset_builds(b):
    for a in ASSETS.values():
        parts = build_parts(a.id, a.size, 8)
        assert parts, a.id
        lo = min(p[1].bounds[0][2] for p in parts)
        assert lo >= -1, f"{a.id} goes below the floor"


def test_door_swings_are_read_from_the_drawing(b):
    # every door in the sample has a swing arc, so none is a guess
    doors = [o for o in b.openings if o.kind == "door"]
    assert doors and all(o.status["swing"] == "measured" for o in doors)
    living = next(r for r in b.rooms if r.name == "Living")
    kitchen_door = next(o for o in doors
                        if {r.name for r in rooms_beside(b, o) if r} == {"Living", "Kitchen"})
    left, right = rooms_beside(b, kitchen_door)
    assert (left if kitchen_door.swing == "left" else right) is living  # drawn opening into the living


def test_guessed_doors_open_into_the_smaller_room(b):
    for o in b.openings:
        o.status["swing"] = "inferred"
    from civilplan_engine.geometry.layout import infer_door_swings

    infer_door_swings(b)
    for o in b.openings:
        if o.kind != "door":
            continue
        left, right = rooms_beside(b, o)
        into = left if o.swing == "left" else right
        assert into is not None, f"{o.id} opens to the outside"
        other = right if o.swing == "left" else left
        if other is not None:
            assert into.area_m2 <= other.area_m2


def test_user_swing_is_kept(b):
    o = next(x for x in b.openings if x.kind == "door")
    flip = "right" if o.swing == "left" else "left"
    nb = apply_command(b, "update_opening", {"id": o.id, "swing": flip})
    nb = apply_command(nb, "update_settings", {"wall_height": 3100})  # any later edit re-derives
    assert nb.find(o.id).swing == flip and nb.find(o.id).status["swing"] == "user"


def test_furnish_rules_hold(furnished):
    b = furnished
    assert len(b.furniture) >= 12
    walls = walls_union(b)
    swings = [door_swing_poly(b, o) for o in b.openings if o.kind == "door"]
    kinds_by_room = {}
    for f in b.furniture:
        fp = footprint(f.position, f.size, f.rotation)
        room = next(r for r in b.rooms if r.id == f.room_id)
        inner = inner_polygon(b, room, walls)
        assert inner.buffer(3).contains(fp), f"{f.asset} pokes out of {room.name}"
        for s in swings:
            assert fp.intersection(s).area < 1000, f"{f.asset} blocks a door swing"
        kinds_by_room.setdefault(room.name, set()).add(f.asset)
    # no two items overlap
    fps = [(f, footprint(f.position, f.size, f.rotation)) for f in b.furniture]
    for i, (fa, pa) in enumerate(fps):
        for fb, pb in fps[i + 1:]:
            assert pa.intersection(pb).area < 200, f"{fa.asset} overlaps {fb.asset}"
    assert any(a.startswith("bed_") for a in kinds_by_room["Bedroom 1"])
    assert "wc" in kinds_by_room["Toilet"]
    assert {"counter_sink", "counter_hob"} <= kinds_by_room["Kitchen"]
    assert any(a.startswith("sofa") for a in kinds_by_room["Living"])


def test_refurnish_keeps_user_items(furnished):
    f = next(x for x in furnished.furniture if x.asset.startswith("sofa"))
    moved = apply_command(furnished, "update_furniture", {"id": f.id, "rotation": f.rotation + 90})
    again = apply_command(moved, "auto_furnish", {})
    kept = again.find(f.id)
    assert kept.status == "user" and kept.rotation == (f.rotation + 90) % 360


def test_furniture_commands(furnished):
    room = next(r for r in furnished.rooms if r.name == "Living")
    nb = apply_command(furnished, "add_furniture", {"asset": "plant", "room_id": room.id})
    new = nb.furniture[-1]
    assert new.asset == "plant" and new.room_id == room.id
    nb = apply_command(nb, "delete_element", {"id": new.id})
    assert all(f.id != new.id for f in nb.furniture)
    with pytest.raises(CommandError):
        apply_command(nb, "add_furniture", {"asset": "spaceship", "room_id": room.id})
    bed = next(f for f in nb.furniture if f.asset.startswith("bed"))
    with pytest.raises(CommandError, match="fixed size"):
        apply_command(nb, "update_furniture", {"id": bed.id, "width": 3000})


def test_style_lighting_finishes(furnished):
    r = furnished.rooms[0]
    nb = apply_command(furnished, "set_style", {"style": "classic_indian"})
    nb = apply_command(nb, "set_lighting", {"lighting": "night"})
    nb = apply_command(nb, "set_room_finish", {"room_id": r.id, "floor": "kota_stone", "walls": "paint_sage"})
    assert nb.finishes.style == "classic_indian" and nb.finishes.lighting == "night"
    assert nb.finishes.rooms[r.id].floor == "kota_stone"
    with pytest.raises(CommandError):
        apply_command(nb, "set_style", {"style": "baroque"})
    with pytest.raises(CommandError):
        apply_command(nb, "set_room_finish", {"room_id": r.id, "floor": "lava"})


def test_furnished_glb(furnished):
    glb = export_glb(furnished, Quality(texture_px=256, segments=8))
    scene = trimesh.load(io.BytesIO(glb), file_type="glb")
    names = set(scene.graph.nodes_geometry)
    furn_ids = {n.split("__")[1] for n in names if n.startswith("furn__")}
    assert furn_ids == {f.id for f in furnished.furniture}
    # every wall piece is split into a left and right half for per-room paint
    assert any(n.endswith("l") for n in names if n.startswith("wall__"))
    assert any(n.endswith("r") for n in names if n.startswith("wall__"))
    assert len(glb) < 6 * 2**20


def test_tour_walks_through_every_room(furnished):
    t = plan_tour(furnished, fps=24)
    titles = [c["title"] for c in t["chapters"]]
    assert set(titles) >= {r.name for r in furnished.rooms}
    assert 20 < t["duration"] < 180
    # after the drone intro, the camera stays inside the house at eye height
    house = Polygon([(0, 0), (10000, 0), (10000, 8000), (0, 8000)]).buffer(3000)
    inside_from = t["chapters"][1]["frame"]
    for f in t["frames"][inside_from:]:
        assert abs(f[1] - 1.6) < 1e-6
        assert house.contains(SPoint(f[0] * 1000, -f[2] * 1000))


def test_cameras_and_estimates(furnished):
    cams = camera_presets(furnished)
    assert cams[0]["id"] == "aerial"
    assert {c["title"] for c in cams[1:]} >= {"Living", "Kitchen"}
    fast = estimate_seconds("video", "eevee", 1280, 720, 16, 1000, 200)
    slow = estimate_seconds("video", "eevee", 1280, 720, 16, 1000, 100)
    assert slow > fast > 0
    assert estimate_seconds("still", "cycles", 1920, 1080, 128, 1, 100) > 200


def test_api_design_flow(sample_dxf, tmp_path, monkeypatch):
    from civilplan_engine.api import server
    from civilplan_engine.store.projects import ProjectStore

    monkeypatch.setenv("HOME", str(tmp_path / "user"))
    server.store = ProjectStore()
    c = TestClient(server.app)
    cat = c.get("/catalogue").json()
    assert len(cat["assets"]) >= 20 and len(cat["styles"]) == 4 and cat["assets"][0]["licence"] == "CC0-1.0"

    pid = c.post("/projects/sample").json()["id"]
    b = c.post(f"/projects/{pid}/commands", json={"op": "auto_furnish", "params": {}}).json()
    assert b["furniture"]
    assert c.get(f"/projects/{pid}/model.glb").status_code == 200
    tour = c.get(f"/projects/{pid}/tour?fps=24").json()
    assert tour["frames"] and tour["chapters"]
    assert c.get(f"/projects/{pid}/cameras").json()["cameras"]

    # browser capture: create, send frames, finish → MP4
    job = c.post(f"/projects/{pid}/renders", json={"kind": "capture", "width": 320, "height": 240, "fps": 30, "pace": "short"}).json()
    assert job["status"] == "receiving"
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (320, 240), (200, 120, 60)).save(buf, "JPEG")
    n = job["frames_total"]
    for start in range(0, n, 50):
        k = min(50, n - start)
        files = [(f"f{i}", (f"{i}.jpg", buf.getvalue(), "image/jpeg")) for i in range(k)]
        assert c.post(f"/projects/{pid}/renders/{job['id']}/frames?start={start}", files=files).status_code == 200
    assert c.post(f"/projects/{pid}/renders/{job['id']}/finish").json()["status"] in ("queued", "encoding", "done")
    import time

    for _ in range(120):
        j = next(x for x in c.get(f"/projects/{pid}/renders").json()["renders"] if x["id"] == job["id"])
        if j["status"] in ("done", "failed"):
            break
        time.sleep(0.25)
    assert j["status"] == "done", j.get("error")
    assert c.get(f"/projects/{pid}/renders/{job['id']}/files/walkthrough.mp4").status_code == 200

    saved = c.post(f"/projects/{pid}/save", json={"what": "render", "render_id": job["id"]}).json()
    assert saved["path"].endswith(".mp4")
    pkg = c.post(f"/projects/{pid}/save", json={"what": "package"}).json()
    with zipfile.ZipFile(pkg["path"]) as z:
        names = set(z.namelist())
        assert {"index.html", "model.glb", "walkthrough.mp4", "README.txt"} <= names
        html = z.read("index.html").decode()
        assert "cp-data" in html and "Living" in html
    # reveal only works inside the exports folder
    assert c.post("/system/reveal", json={"path": "/etc/hosts"}).status_code == 403
