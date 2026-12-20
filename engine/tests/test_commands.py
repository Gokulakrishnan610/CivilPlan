# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import pytest

from civilplan_engine.cbr.commands import CommandError, apply_command
from civilplan_engine.ingest import import_file


@pytest.fixture
def b(sample_dxf):
    return import_file(sample_dxf)


def test_confirm_wall_height_clears_issue(b):
    assert any(i.code == "height_assumed" for i in b.issues)
    nb = apply_command(b, "confirm_values", {"field": "wall_height", "value": 3200})
    assert all(w.height == 3200 for w in nb.walls)
    assert not any(i.code == "height_assumed" for i in nb.issues)
    assert nb.revision == b.revision + 1
    assert all(w.height == 3000 for w in b.walls)  # original untouched


def test_drag_corner_keeps_rest_and_reports_free_ends(b):
    corner = (10000.0, 8000.0)
    w = next(w for w in b.walls if tuple(w.end) == corner or tuple(w.start) == corner)
    end = "end" if tuple(w.end) == corner else "start"
    nb = apply_command(b, "move_wall_endpoint", {"id": w.id, "end": end, "to": [11000, 8000]})
    ends = [tuple(p) for x in nb.walls for p in (x.start, x.end)]
    assert (11000.0, 8000.0) in ends and corner not in ends
    assert {r.name for r in nb.rooms} <= {r.name for r in b.rooms}  # surviving rooms keep names


def test_move_wall_stretches_attached_walls(b):
    right = next(w for w in b.walls if w.start[0] == w.end[0] == 10000)
    nb = apply_command(b, "move_wall", {"id": right.id, "delta": [1000, 0]})
    moved = nb.wall(right.id)
    assert moved.start[0] == moved.end[0] == 11000
    assert {r.name for r in nb.rooms} == {r.name for r in b.rooms}  # every room still closed
    area = {r.name: r.area_m2 for r in nb.rooms}
    old = {r.name: r.area_m2 for r in b.rooms}
    assert area["Kitchen"] > old["Kitchen"] + 4 and area["Bedroom 2"] > old["Bedroom 2"] + 3
    assert area["Living"] == old["Living"]
    # openings in the moved wall keep their offsets; free-end warnings don't appear
    assert not any(i.code == "wall_free_end" for i in nb.issues)


def test_add_and_validate_openings(b):
    b = apply_command(b, "add_wall", {"start": [0, -3000], "end": [4000, -3000]})
    w = b.walls[-1]
    nb = apply_command(b, "add_opening", {"wall_id": w.id, "kind": "window", "width": 1000, "offset": 800})
    o = nb.openings[-1]
    assert o.kind == "window" and o.sill == nb.settings.window_sill
    with pytest.raises(CommandError, match="past the end"):
        apply_command(nb, "update_opening", {"id": o.id, "offset": 100})
    with pytest.raises(CommandError):
        apply_command(nb, "update_opening", {"id": o.id, "width": 50000})
    # shrinking the wall afterwards is allowed and reported
    nb2 = apply_command(nb, "move_wall_endpoint", {"id": w.id, "end": "end", "to": [1000, -3000]})
    assert any(i.code == "opening_outside_wall" for i in nb2.issues)


def test_openings_cannot_stack(b):
    o = next(x for x in b.openings if x.kind == "door")
    with pytest.raises(CommandError, match="already a door"):
        apply_command(b, "add_opening", {"wall_id": o.wall_id, "kind": "window", "offset": o.offset})
    other = next((x for x in b.openings if x.wall_id == o.wall_id and x.id != o.id), None)
    if other:
        with pytest.raises(CommandError, match="already a"):
            apply_command(b, "update_opening", {"id": o.id, "offset": other.offset})
    nb = apply_command(b, "update_opening", {"id": o.id, "kind": "window"})
    assert nb.find(o.id).kind == "window"


def test_delete_wall_removes_its_openings_and_opens_rooms(b):
    w = max(b.walls, key=lambda w: sum(1 for o in b.openings if o.wall_id == w.id))
    nb = apply_command(b, "delete_element", {"id": w.id})
    assert not any(o.wall_id == w.id for o in nb.openings)
    assert len(nb.rooms) < len(b.rooms)


def test_calibrate_scale(b):
    w = b.walls[0]
    L = ((w.end[0] - w.start[0]) ** 2 + (w.end[1] - w.start[1]) ** 2) ** 0.5
    nb = apply_command(b, "calibrate_scale", {"a": w.start, "b": w.end, "real_mm": L * 2})
    assert abs(nb.walls[0].thickness - w.thickness * 2) < 1e-6
    assert sum(r.area_m2 for r in nb.rooms) > 3.5 * sum(r.area_m2 for r in b.rooms)


def test_unknown_and_invalid_commands(b):
    with pytest.raises(CommandError):
        apply_command(b, "explode", {})
    with pytest.raises(CommandError):
        apply_command(b, "rename_room", {"id": b.rooms[0].id, "name": ""})
    with pytest.raises(CommandError):
        apply_command(b, "add_wall", {"start": [0, 0], "end": [10, 0]})



def test_room_names_follow_drawing_labels_when_walls_change(b):
    # delete the wall between Bedroom 1 and the Toilet, then draw it back
    bed = next(r for r in b.rooms if r.name == "Bedroom 1")
    toilet = next(r for r in b.rooms if r.name == "Toilet")
    from shapely.geometry import Polygon

    shared = next(w for w in b.walls
                  if Polygon(bed.polygon).buffer(5).contains(Polygon([w.start, w.end, w.end]).centroid)
                  and Polygon(toilet.polygon).buffer(5).intersects(Polygon([w.start, w.end, w.end]).centroid.buffer(1))
                  and abs(w.start[0] - w.end[0]) < 1)
    merged = apply_command(b, "delete_element", {"id": shared.id})
    assert len(merged.rooms) == len(b.rooms) - 1
    again = apply_command(merged, "add_wall", {"start": shared.start, "end": shared.end, "thickness": shared.thickness})
    assert sorted(r.name for r in again.rooms) == sorted(r.name for r in b.rooms)
