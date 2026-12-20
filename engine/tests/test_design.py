# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""R7: plan generator, design assistant, facades/landscape, design boards."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from civilplan_engine.ai.assistant import preview, replay, rule_plan
from civilplan_engine.cbr import levels as LV
from civilplan_engine.design.generate import FT, generate, parse_brief
from civilplan_engine.geometry.build3d import build_scene
from civilplan_engine.render.jobs import board_variants, exterior_camera

RULES = {"provider": "rules"}


@pytest.fixture(scope="module")
def house():
    br, _ = parse_brief("40x60 east facing 3bhk single floor pooja")
    opts = generate(br, 2)
    assert opts
    return opts[0]["building"]


def test_parse_brief_reads_the_usual_words():
    b, got = parse_brief("30x40 north-east facing 2BHK G+1 with pooja, car parking, no vastu")
    assert (round(b.plot_w), round(b.plot_d)) == (round(30 * FT), round(40 * FT))
    assert b.bhk == 2 and b.floors == 2 and b.facing == "north-east"
    assert b.pooja and b.parking and not b.vastu
    m, _ = parse_brief("9 x 12 m west facing 1bhk")
    assert (m.plot_w, m.plot_d, m.facing) == (9000, 12000, "west")
    # road at the bottom of the plan: plan-down must point the way the house faces
    assert m.north_deg == 90


def test_generated_options_are_complete_buildings(house):
    names = [r.name for r in house.rooms]
    for want in ("Living", "Kitchen", "Dining", "Master bedroom", "Bedroom 2", "Bedroom 3"):
        assert want in names
    assert not [i for i in house.issues if i.severity == "error"]
    assert house.site is not None and house.site.north_deg == 270
    # every room has a way in (a door or opening on one of its walls)
    from civilplan_engine.geometry.layout import rooms_beside

    reach = set()
    for o in house.openings:
        if o.kind in ("door", "void"):
            for r in rooms_beside(house, o):
                if r:
                    reach.add(r.id)
    assert all(r.id in reach for r in house.rooms)
    # footprint inside the plot's setbacks
    xs = [p[0] for w in house.walls for p in (w.start, w.end)]
    assert min(xs) >= 1000 - 1 and max(xs) <= house.site.width - 1000 + 1


def test_two_storey_options_stack_with_a_stair():
    br, _ = parse_brief("40x60 north facing 3bhk G+1")
    o = generate(br, 1)[0]
    b = o["building"]
    assert len(b.levels) == 2 and len(b.stairs) == 1
    up = [r.name for r in b.rooms if r.level == "L1"]
    assert "Family lounge" in up and "Staircase" in up


def test_small_plot_says_what_it_left_out():
    br, _ = parse_brief("30x40 east 2bhk pooja car parking")
    o = generate(br, 1)[0]
    assert any("porch" in n for n in o["summary"]["notes"])
    assert "Car porch" in [r.name for r in o["building"].rooms]


def test_assistant_resizes_without_merging_rooms(house):
    p = preview(house, "make the kitchen bigger by 0.5 m", "L0", [], RULES)
    assert p["steps"] and not p["problems"]
    after = replay(house, p["steps"])
    k0 = next(r for r in house.rooms if r.name == "Kitchen").area_m2
    k1 = next(r for r in after.rooms if r.name == "Kitchen").area_m2
    assert k1 > k0 + 0.5
    assert sorted(r.name for r in after.rooms) == sorted(r.name for r in house.rooms)


def test_assistant_swaps_adds_and_styles(house):
    p = preview(house, "swap bedroom 2 and bedroom 3. add a store room. chettinad facade with a garden, golden hour",
                "L0", [], RULES)
    assert len(p["done"]) == 4, p["problems"]
    after = replay(house, p["steps"])
    assert "Store" in [r.name for r in after.rooms]
    assert after.finishes.facade == "chettinad" and after.finishes.landscape and after.finishes.lighting == "golden"


def test_assistant_board_request_is_a_job(house):
    reply, acts = rule_plan("show me facade options", house)
    assert acts == [{"do": "render_board", "vary": "facades"}]


def test_facades_and_landscape_in_3d(house):
    b = house.model_copy(deep=True)
    b.finishes.facade, b.finishes.landscape = "kerala", True
    names = list(build_scene(b).geometry)
    assert "roof__hip" in names and any(n.startswith("pillar__") for n in names)
    assert any(n.startswith("site__compound") for n in names) and any(n.startswith("site__gate") for n in names)
    b.finishes.facade = "contemporary_indian"
    names = list(build_scene(b).geometry)
    assert any(n.startswith("chajja__") for n in names) and any(n.startswith("roof__parapet") for n in names)


def test_board_variants_and_front_camera(house):
    vs = board_variants(house, "facades")
    assert len(vs) == 5 and len({v["building"].finishes.facade for v in vs}) == 5
    cam = exterior_camera(house)
    assert len(cam) == 6 and cam[1] > cam[4]  # looking down at the house from above eye level


def test_design_api_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("CIVILPLAN_HOME", str(tmp_path))
    import importlib

    import civilplan_engine.api.server as srv

    importlib.reload(srv)
    c = TestClient(srv.app)
    br = c.post("/design/parse", json={"text": "40x50 east 2bhk"}).json()["brief"]
    r = c.post("/design/generate", json={"brief": br, "count": 2}).json()
    assert len(r["options"]) == 2
    made = c.post("/design/create", json={"token": r["token"], "keys": ["A", "B"]}).json()
    pid = made["project"]["id"]
    assert len(made["created"]) == 2
    projects = {p["id"]: p for p in c.get("/projects").json()["projects"]}
    assert projects[made["created"][1]]["branch_of"]["parent_id"] == pid
    c.put("/system/assistant", json={"provider": "rules"})
    pv = c.post(f"/projects/{pid}/assistant", json={"message": "make the living bigger", "level": "L0"}).json()
    assert pv["token"] and pv["done"]
    rev = made["project"]["revision"]
    b = c.post(f"/projects/{pid}/assistant/{pv['token']}/apply").json()["building"]
    assert b["revision"] == rev + 1
    assert c.post(f"/projects/{pid}/undo").json()["revision"] == rev


def test_dogleg_stair_climbs_a_full_floor_in_a_compact_box():
    from civilplan_engine.cbr.commands import apply_command
    from civilplan_engine.cbr.models import Building
    from civilplan_engine.cbr.stairs import going, steps

    b = apply_command(Building(id="s", name="s"), "add_stair", {"position": (0, 0), "kind": "dogleg", "treads": 17})
    st = b.stairs[0]
    assert st.kind == "dogleg" and st.width == 2100 and st.length == 3000 and going(st) == 250
    ss = steps(st, 3150)
    assert len(ss) == 17 and abs(ss[-1][4] - 17 * 3150 / 18) < 1  # the 18th riser reaches the floor above
    assert all(-1050 <= x0 < x1 <= 1050 and -1500 <= y0 < y1 <= 1500 for x0, y0, x1, y1, _ in ss)
    # switching kind keeps the going and recomputes the box
    b = apply_command(b, "update_stair", {"id": st.id, "kind": "straight"})
    assert b.stairs[0].kind == "straight" and b.stairs[0].length == 17 * 250


def test_generated_two_storey_uses_a_dogleg_and_l_shaped_bedrooms():
    br, _ = parse_brief("40x60 east 3bhk G+1 pooja study")
    b = generate(br, 1)[0]["building"]
    assert b.stairs[0].kind == "dogleg"
    from civilplan_engine.checks.bylaws import check

    stairs = [i for i in check(b)["items"] if i["group"] == "Stairs"]
    assert stairs and all(i["status"] == "pass" for i in stairs)
    # an L-shaped bedroom is one room, not a bedroom plus a sliver
    names = [r.name for r in b.rooms]
    assert len(names) == len(set((r.level, r.name) for r in b.rooms))
    assert not any(n.startswith(("Wardrobe", "Dress")) for n in names)


def test_tight_plot_shrinks_before_dropping():
    br, _ = parse_brief("35x45 south-west 2bhk pooja parking")
    notes = generate(br, 1)[0]["summary"]["notes"]
    assert any("share one hall" in n for n in notes)
    # notes describe the final programme only
    assert not (any(n.startswith("a compact pooja") for n in notes) and any(n.startswith("no room for a pooja") for n in notes))


def test_first_floor_rooms_all_get_a_window():
    """Every habitable room upstairs reaches an outside wall, even on a tight G+1."""
    from civilplan_engine.cbr import levels as LV
    from civilplan_engine.ai.assistant import _edges, _neighbour

    for brief in ("30x50 west 3bhk G+1 pooja parking", "40x60 east 3bhk G+1 pooja study"):
        br, _ = parse_brief(brief)
        o = generate(br, 1)[0]
        assert not any("no outside wall" in n for n in o["summary"]["notes"]), (brief, o["summary"]["notes"])
        b = o["building"]
        v = LV.level_view(b, "L1")
        for r in v.rooms:
            if any(k in r.name.lower() for k in ("bedroom", "lounge", "study")):
                assert any(_neighbour(v, a, z, n) is None for a, z, n in _edges(r)), (brief, r.name)


def test_setbacks_step_with_plot_width_and_can_be_overridden():
    from civilplan_engine.checks.bylaws import pack_values, values
    from civilplan_engine.design.generate import rule_setbacks

    assert pack_values("sample_residential", 9.0)["side_setback_m"] == 0.6
    assert pack_values("sample_residential", 12.0)["side_setback_m"] == 1.0
    assert pack_values("sample_residential", 15.0)["rear_setback_m"] == 2.0
    br, _ = parse_brief("30x50 south 2bhk")
    assert rule_setbacks(br)["side"] == 0.6
    br.setbacks = {"side": 1.2}
    assert rule_setbacks(br)["side"] == 1.2 and rule_setbacks(br)["front"] == 1.5
    b = generate(br, 1)[0]["building"]
    assert values(b)["side_setback_m"] == 1.2  # the engineer's own setbacks travel to Checks


def test_assistant_reads_clear_commands_exactly_and_never_guesses_a_numbered_room(house):
    from civilplan_engine.ai.assistant import find_room, rules_cover

    assert rules_cover("swap bedroom 2 and bedroom 3", house) == [{"do": "swap_rooms", "a": "bedroom 2", "b": "bedroom 3"}]
    assert rules_cover("could you maybe make things feel more open and airy", house) is None
    assert find_room(house, "bedroom 9", "L0") is None


def test_ifc_carries_standard_property_sets_roof_and_railings():
    import tempfile
    from pathlib import Path

    import ifcopenshell
    import ifcopenshell.util.element as E

    from civilplan_engine.export.ifc import to_ifc

    b = generate(parse_brief("40x60 east 3bhk G+1 kerala")[0], 1)[0]["building"]
    p = Path(tempfile.mktemp(suffix=".ifc"))
    p.write_bytes(to_ifc(b))
    f = ifcopenshell.open(str(p))
    walls = f.by_type("IfcWall")
    assert all("Pset_WallCommon" in E.get_psets(w) for w in walls)
    assert any(E.get_psets(w)["Pset_WallCommon"]["IsExternal"] for w in walls)
    assert f.by_type("IfcRoof")[0].PredefinedType == "HIP_ROOF"
    assert f.by_type("IfcStair")[0].PredefinedType == "HALF_TURN_STAIR"
    assert f.by_type("IfcRailing")
