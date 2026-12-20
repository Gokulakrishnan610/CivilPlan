# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""R5: floors, estimate, building rules, Vastu, IFC, DWG, drawing sheets, versions and options."""

from __future__ import annotations

import io

import pytest

from civilplan_engine.cbr.commands import CommandError, apply_command, refresh
from civilplan_engine.cbr.models import Building, Level
from civilplan_engine.samples import extras_building


def box_house() -> Building:
    """10 × 8 m outer walls (centre lines), 230 thick, 3 m high, one 900 door, one 1200 window."""
    b = Building(id="t1", name="Box")
    for a, c in (((0, 0), (10000, 0)), ((10000, 0), (10000, 8000)), ((10000, 8000), (0, 8000)), ((0, 8000), (0, 0))):
        b = apply_command(b, "add_wall", {"start": a, "end": c, "thickness": 230, "height": 3000})
    w0 = b.walls[0].id
    b = apply_command(b, "add_opening", {"wall_id": w0, "kind": "door", "offset": 3000, "width": 900})
    b = apply_command(b, "add_opening", {"wall_id": b.walls[2].id, "kind": "window", "offset": 5000, "width": 1200})
    b = apply_command(b, "rename_room", {"id": b.rooms[0].id, "name": "Living"})
    return b


# ---- floors -------------------------------------------------------------------------------------


def test_floors_add_copy_stack_and_delete():
    from civilplan_engine.geometry.build3d import build_scene

    b = extras_building()
    n_ground = len(b.walls)
    b = apply_command(b, "add_level", {"copy": "outline"})
    up = b.levels[1]
    assert up.name == "First floor" and up.elevation == pytest.approx(3000 + 150)
    outer = [w for w in b.walls if w.level == up.id]
    assert 0 < len(outer) < n_ground
    assert all(b.find(o.wall_id).level for o in b.openings)
    assert not any(o.kind == "door" for o in b.openings if b.find(o.wall_id).level == up.id)  # outline copies windows only
    assert any(r.level == up.id for r in b.rooms)  # the copied outline closes into a room

    b = apply_command(b, "add_level", {"copy": "all", "copy_from": "L0"})
    top = b.levels[2]
    assert sum(w.level == top.id for w in b.walls) == n_ground
    names_top = sorted(r.name for r in b.rooms if r.level == top.id)
    assert names_top == sorted(r.name for r in b.rooms if r.level == "L0")  # names come along

    # walls on different floors never join each other
    b = apply_command(b, "add_wall", {"start": [0, 0], "end": [1000, 0], "level": top.id})
    assert b.walls[-1].level == top.id
    with pytest.raises(CommandError):
        apply_command(b, "add_wall", {"start": [0, 0], "end": [1000, 0], "level": "nope"})

    scene = build_scene(b)
    names = list(scene.geometry)
    assert sum(n.startswith("slab__") for n in names) >= 3 and any(n.startswith(f"roof__{top.id}") for n in names)
    # the first floor's slab is open above the ground-floor stair
    ground_slab = sum(scene.geometry[n].area for n in names if n.startswith("slab__L0"))
    first_slab = sum(scene.geometry[n].area for n in names if n.startswith(f"slab__{up.id}"))
    assert first_slab < ground_slab
    # upper floors sit at their elevation (glTF y = height in metres)
    zs = [scene.geometry[n].bounds[0][1] for n in names if n.startswith("wall__") and b.find(n.split("__")[1]).level == top.id]
    assert min(zs) == pytest.approx(top.elevation / 1000, abs=0.01)

    b = apply_command(b, "delete_level", {"id": up.id})
    assert len(b.levels) == 2 and not any(w.level == up.id for w in b.walls)
    with pytest.raises(CommandError):
        apply_command(Building(id="x", name="x"), "delete_level", {"id": "L0"})


def test_plan_from_another_project_becomes_a_floor():
    a, other = extras_building(), extras_building()
    shifted = other.model_copy(deep=True)
    for w in shifted.walls:  # the first-floor plan sits elsewhere on its sheet
        w.start, w.end = (w.start[0] + 50000, w.start[1] + 7000), (w.end[0] + 50000, w.end[1] + 7000)
    for r in shifted.rooms:
        r.polygon = [(x + 50000, y + 7000) for x, y in r.polygon]
    b = apply_command(a, "add_level_from", {"building": shifted.model_dump(), "name": "First floor"})
    up = b.levels[1]
    mine = [w for w in b.walls if w.level == up.id]
    assert len(mine) == len(other.walls)
    xs = [p[0] for w in mine for p in (w.start, w.end)]
    assert min(xs) == pytest.approx(min(p[0] for w in a.walls for p in (w.start, w.end)), abs=1)  # lined up
    assert sorted(r.name for r in b.rooms if r.level == up.id) == sorted(r.name for r in other.rooms)


# ---- estimate -------------------------------------------------------------------------------------


def test_takeoff_quantities_and_rates():
    from openpyxl import load_workbook

    from civilplan_engine.boq.rates import parse_csv
    from civilplan_engine.boq.takeoff import takeoff, to_csv, to_xlsx

    b = box_house()
    t = takeoff(b)
    q = {r["code"]: r["qty"] for r in t["rows"]}
    # walls: outline 10.23×8.23 − 9.77×7.77 = 8.2788 m² × 3 m, less the door, window and lintels
    holes = 0.9 * 2.1 + 1.2 * 1.2
    lintels = (0.9 + 0.3) * 0.15 + (1.2 + 0.3) * 0.15
    expect = 8.2788 * 3 - (holes + lintels) * 0.23
    assert q["brick_230"] == pytest.approx(expect, rel=0.01)
    inner_perim = 2 * (9.77 + 7.77)
    assert q["plaster_int"] == pytest.approx(inner_perim * 3 - holes, rel=0.01)
    assert q["plaster_ext"] == pytest.approx(2 * (10.23 + 8.23) * 3 - holes, rel=0.01)
    assert q["rcc_slab"] == pytest.approx(10.23 * 8.23 * 0.15, rel=0.01)
    assert q["door"] == pytest.approx(0.9 * 2.1) and q["window"] == pytest.approx(1.44)
    assert q["steel"] > 0 and t["total"] > t["subtotal"] > 0

    b2 = apply_command(b, "set_estimate", {"rates": {"brick_230": 10000, "contingency_pct": 0}})
    t2 = takeoff(b2)
    row = next(r for r in t2["rows"] if r["code"] == "brick_230")
    assert row["rate"] == 10000 and row["rate_source"] == "yours" and t2["contingency"] == 0
    with pytest.raises(CommandError):
        apply_command(b, "set_estimate", {"pack": "nope"})

    assert parse_csv("code,description,rate\nbrick_230,Brickwork,8100\nsteel,Steel,\"95\"\njunk,1,2\n") == \
        {"brick_230": 8100.0, "steel": 95.0}
    wb = load_workbook(io.BytesIO(to_xlsx(b2)))
    cells = [c.value for row in wb.active.iter_rows() for c in row if isinstance(c.value, str)]
    assert any(v.startswith("=ROUND(") for v in cells) and any(v.startswith("=SUM(") for v in cells)
    assert b"brick_230" in to_csv(b2)


# ---- building rules and Vastu ------------------------------------------------------------------------


def test_bylaw_checklist():
    from civilplan_engine.checks.bylaws import check

    b = box_house()
    r = check(b)
    assert any(i["title"] == "Plot details" and i["status"] == "na" for i in r["items"])
    # 16 × 14 m plot, house centred: 3 m clear left/right, 3 m front/back (outer faces)
    b = apply_command(b, "set_site", {"width": 16230, "depth": 14230, "road_sides": ["bottom"]})
    r = check(b)
    by = {i["title"]: i for i in r["items"]}
    assert by["Front setback (bottom edge)"]["actual"] == "3.00 m" and by["Front setback (bottom edge)"]["status"] == "pass"
    assert by["Side setback (left edge)"]["status"] == "pass"
    assert by["Ground coverage"]["status"] == "pass"
    living = [i for i in r["items"] if i["title"].startswith("Living")]
    assert {i["status"] for i in living if "area" in i["title"]} == {"pass"}
    assert any(i["title"] == "Living: windows" and i["status"] == "fail" for i in r["items"])  # 1.44 < 7.6 m²
    # the engineer's own value wins
    b = apply_command(b, "set_checks", {"values": {"front_setback_m": 4.5}})
    assert {i["title"]: i for i in check(b)["items"]}["Front setback (bottom edge)"]["status"] == "fail"
    # a stair that's too steep
    b = apply_command(b, "add_stair", {"position": [5000, 4000], "treads": 8, "width": 800})
    s = {i["title"]: i for i in check(b)["items"]}
    sid = b.stairs[0].id
    assert s[f"Stair {sid}: riser"]["status"] == "fail" and s[f"Stair {sid}: width"]["status"] == "fail"


def test_vastu_zones_follow_north():
    from civilplan_engine.checks.vastu import _zone, check

    assert [_zone(a) for a in (0, 44, 90, 135, 180, 225, 270, 315, 350)] == \
        ["N", "NE", "E", "SE", "S", "SW", "W", "NW", "N"]
    b = extras_building()
    k = next(r for r in b.rooms if r.name == "Kitchen")
    z0 = next(i for i in check(b)["items"] if i["room_id"] == k.id)["zone"]
    b = apply_command(b, "set_site", {"width": 20000, "depth": 20000, "north_deg": 90})  # plan up is east
    z1 = next(i for i in check(b)["items"] if i["room_id"] == k.id)["zone"]
    order = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
    assert order.index(z1) == (order.index(z0) + 2) % 8
    assert check(b)["score"] is not None


# ---- IFC and DWG --------------------------------------------------------------------------------------


def _ifc_house():
    b = extras_building()
    b = apply_command(b, "auto_furnish", {})
    return apply_command(b, "add_level", {"copy": "all"})


def test_ifc_round_trip(tmp_path):
    from civilplan_engine.export.ifc import to_ifc
    from civilplan_engine.ingest import import_file

    b = _ifc_house()
    p = tmp_path / "house.ifc"
    p.write_bytes(to_ifc(b))
    g = import_file(p)
    assert g.source.kind == "ifc"
    assert [lv.elevation for lv in g.levels] == [lv.elevation for lv in b.levels]
    assert (len(g.walls), len(g.openings), len(g.stairs), len(g.furniture)) == \
        (len(b.walls), len(b.openings), len(b.stairs), len(b.furniture))
    assert sorted((r.name, r.area_m2) for r in g.rooms) == sorted((r.name, r.area_m2) for r in b.rooms)


def test_ifc_from_other_programs_is_read_from_geometry(tmp_path):
    """Strip our own property sets: walls, openings, rooms and stairs still come back."""
    import ifcopenshell
    import ifcopenshell.api.pset as P

    from civilplan_engine.cbr.levels import level_ids, level_view
    from civilplan_engine.export.ifc import to_ifc
    from civilplan_engine.ingest import import_file
    from civilplan_engine.vision.evaluate import score

    b = _ifc_house()
    src = tmp_path / "ours.ifc"
    src.write_bytes(to_ifc(b))
    f = ifcopenshell.open(str(src))
    for ps in [p for p in f.by_type("IfcPropertySet") if p.Name == "CivilPlan"]:
        for rel in list(ps.DefinesOccurrence or []):
            P.remove_pset(f, product=rel.RelatedObjects[0], pset=ps)
            break
    foreign = tmp_path / "foreign.ifc"
    f.write(str(foreign))
    g = import_file(foreign)
    for lb, lg in zip(level_ids(b), level_ids(g)):
        s = score(level_view(b, lb), level_view(g, lg))
        assert s["wall_recall"] >= 0.98 and s["wall_precision"] >= 0.98
        assert s["opening_recall"] == 1.0 and s["rooms_named"] == len(level_view(b, lb).rooms)
    assert len(g.stairs) == 1 and abs(g.stairs[0].width - b.stairs[0].width) < 20


def test_dwg_needs_a_converter(tmp_path, monkeypatch):
    from civilplan_engine.ingest import dwg

    monkeypatch.setattr(dwg, "_oda", lambda: None)
    monkeypatch.setattr(dwg.shutil, "which", lambda name: None)
    assert dwg.converter()["read"] is False
    with pytest.raises(dwg.ConverterMissing, match="ODA"):
        dwg.dxf_to_dwg(b"0\nEOF\n", "x")


# ---- drawing sheets -------------------------------------------------------------------------------------


def test_drawing_sheets_pdf():
    import pymupdf

    from civilplan_engine.boq.takeoff import takeoff
    from civilplan_engine.export.sheets import to_pdf

    b = _ifc_house()
    b = apply_command(b, "set_site", {"width": 16000, "depth": 20000, "road_sides": ["bottom"]})
    b = apply_command(b, "set_title_block", {"client": "Test client", "job_no": "J-7"})
    doc = pymupdf.open(stream=to_pdf(b, {"firm": "Test Firm", "engineer": "Er. Test"}, takeoff(b)), filetype="pdf")
    assert doc.page_count == len(b.levels) + 3  # plans + elevations + section + schedules
    text = [p.get_text() for p in doc]
    assert "GROUND FLOOR PLAN" in text[0] and "KITCHEN" in text[0] and "ROAD 9.0 m WIDE" in text[0]
    assert "FIRST FLOOR PLAN" in text[1]
    assert "FRONT ELEVATION" in text[2] and "+3.15 First floor" in text[2]
    assert "SECTION A-A" in text[3] and "STAIRCASE" in text[3]
    assert "DOOR AND WINDOW SCHEDULE" in text[4] and "Estimated cost" in text[4]
    assert all("Test Firm".upper() in t and "Test client" in t for t in text)


# ---- versions, options, API --------------------------------------------------------------------------------


def test_versions_options_and_exports_api(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("CIVILPLAN_HOME", str(tmp_path))
    import importlib

    from civilplan_engine.api import server

    importlib.reload(server)
    (tmp_path / "exports").mkdir()
    monkeypatch.setattr(server, "exports_dir", lambda: tmp_path / "exports")
    c = TestClient(server.app)
    pid = c.post("/projects/sample").json()["id"]
    v1 = c.post(f"/projects/{pid}/versions", json={"name": "Client v1"}).json()
    b = c.post(f"/projects/{pid}/commands", json={"op": "add_level", "params": {"copy": "outline"}}).json()
    assert len(b["levels"]) == 2
    d = c.get(f"/projects/{pid}/compare", params={"version": v1["id"]}).json()
    assert d["floors"]["added"] == ["First floor"] and d["walls"]["added"] and d["cost"]["after"] > d["cost"]["before"]

    # an option from the saved version, changed, then adopted back into the main design
    opt = c.post(f"/projects/{pid}/options", json={"name": "Bigger kitchen", "version_id": v1["id"]}).json()
    assert opt["branch_of"]["parent_id"] == pid and len(opt["levels"]) == 1
    w = opt["walls"][0]
    c.post(f"/projects/{opt['id']}/commands", json={"op": "update_wall", "params": {"id": w["id"], "thickness": 300}})
    cmp = c.get(f"/projects/{opt['id']}/compare", params={"other": pid}).json()
    assert w["id"] in cmp["walls"]["changed"] and cmp["floors"]["removed"] == ["First floor"]
    main = c.post(f"/projects/{opt['id']}/adopt").json()
    assert main["id"] == pid and len(main["levels"]) == 1
    assert next(x for x in main["walls"] if x["id"] == w["id"])["thickness"] == 300
    assert c.post(f"/projects/{pid}/undo").json()["levels"].__len__() == 2  # adopting can be undone

    restored = c.post(f"/projects/{pid}/versions/{v1['id']}/restore").json()
    assert len(restored["levels"]) == 1
    assert [v["name"] for v in c.get(f"/projects/{pid}/versions").json()["versions"]] == ["Client v1"]

    # estimate, checks, exports
    est = c.get(f"/projects/{pid}/estimate").json()
    assert est["total"] > 0 and est["rows"]
    up = c.post(f"/projects/{pid}/estimate/rates", files={"file": ("r.csv", b"brick_230,9000\n", "text/csv")}).json()
    assert up["updated"] == 1 and up["building"]["estimate"]["overrides"]["brick_230"] == 9000
    chk = c.get(f"/projects/{pid}/checks").json()
    assert chk["bylaws"]["items"] and chk["vastu"]["items"]
    c.put("/system/engineer", json={"firm": "Firm", "engineer": "Er. X", "licence": "", "contact": ""})
    for what, magic in (("dxf", b"SECTION"), ("ifc", b"ISO-10303-21"), ("pdf", b"%PDF"),
                        ("xlsx", b"PK"), ("csv", b"code")):
        r = c.get(f"/projects/{pid}/export/{what}")
        assert r.status_code == 200 and magic in r.content[:400], what
        saved = c.post(f"/projects/{pid}/save", json={"what": what}).json()
        assert saved["path"].endswith("." + what)
    assert c.get("/system/dwg").json().keys() >= {"read", "write"}


def test_several_plans_in_one_dxf(tmp_path):
    from civilplan_engine.ingest import import_files
    from civilplan_engine.samples import write_two_plan_dxf

    plans = import_files(write_two_plan_dxf(tmp_path / "two.dxf"))
    assert [p.name.split("– ")[-1] for p in plans] == ["Ground Floor Plan", "First Floor Plan"]
    assert all(len(p.rooms) == 5 and len(p.walls) == 7 for p in plans)
