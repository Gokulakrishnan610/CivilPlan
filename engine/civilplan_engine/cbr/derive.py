# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Derived data: rooms from walls, and validation issues.

Both run after every import and every command, so the model is always
self-consistent and the review panel is always current.
"""

from __future__ import annotations

import re

from shapely.geometry import LineString, Point as SPoint, Polygon
from shapely.ops import polygonize, unary_union

from ..geometry import vec
from .models import Building, Issue, Room

MIN_ROOM_AREA_MM2 = 1.0e6  # 1 m²

ROOM_WORDS = re.compile(
    r"bed|living|hall|kitchen|dining|bath|toilet|wc|store|utility|pooja|puja|study|office|"
    r"lobby|foyer|balcony|sit[- ]?out|verandah|porch|garage|parking|dress|master|guest|"
    r"family|lounge|drawing|room|wash|laundry|stair|corridor|passage",
    re.I,
)


def _room_polygons(b: Building) -> list[Polygon]:
    lines = [LineString([w.start, w.end]) for w in b.walls if vec.dist(w.start, w.end) > 1]
    if not lines:
        return []
    merged = unary_union(lines)  # nodes the lines at every crossing
    polys = [p for p in polygonize(merged) if p.area >= MIN_ROOM_AREA_MM2]
    # Drop degenerate slivers (e.g. the gap between two parallel walls).
    out = []
    for p in polys:
        minx, miny, maxx, maxy = p.bounds
        if min(maxx - minx, maxy - miny) < 600:
            continue
        out.append(p)
    return out


def _carpet_area_m2(b: Building, poly: Polygon) -> float:
    ts = [w.thickness for w in b.walls] or [230]
    half = (sum(ts) / len(ts)) / 2
    inner = poly.buffer(-half, join_style="mitre")
    return round((inner.area if not inner.is_empty else poly.area) / 1e6, 2)


def recompute_rooms(b: Building, labels: list[tuple[str, tuple[float, float]]] | None = None) -> None:
    """Rebuild room polygons from walls, keeping names of rooms that still exist.

    labels: optional (text, point) pairs from the source drawing, used on import.
    """
    if labels is None:
        labels = [(t, tuple(p)) for t, p in b.source.labels]
    old = list(b.rooms)
    new_rooms: list[Room] = []
    used_old: set[str] = set()

    def label_at(name: str):
        return next((p for t, p in labels or [] if _clean_label(t).lower() == name.lower()), None)

    for poly in _room_polygons(b):
        rep = poly.representative_point()
        # 1) keep an existing room whose old polygon contains this one's interior point, unless
        #    its name came from a drawing label that now sits in a different room
        match = None
        for r in old:
            if r.id in used_old or len(r.polygon) < 3:
                continue
            if Polygon(r.polygon).buffer(1).contains(rep):
                lp = label_at(r.name) if r.name_status == "measured" else None
                if lp is not None and not poly.contains(SPoint(lp)):
                    continue
                match = r
                break
        coords = [(round(x, 1), round(y, 1)) for x, y in list(poly.exterior.coords)[:-1]]
        if match:
            used_old.add(match.id)
            new_rooms.append(
                match.model_copy(update={"polygon": coords, "area_m2": _carpet_area_m2(b, poly)})
            )
            continue
        # 2) new room: name it from drawing labels inside the polygon
        name, status, conf = None, "inferred", 0.6
        if labels:
            inside = [t for t, p in labels if poly.contains(SPoint(p))]
            named = [t for t in inside if ROOM_WORDS.search(t)]
            pick = named or inside
            if pick:
                name, status, conf = pick[0].strip(), "measured", 0.95 if named else 0.75
        if not name and any(poly.contains(SPoint(st.position)) for st in b.stairs):
            name, status, conf = "Staircase", "inferred", 0.8
        if not name:
            name = f"Room {len(new_rooms) + 1}"
        new_rooms.append(
            Room(
                id=b.new_id("r"),
                name=_clean_label(name),
                polygon=coords,
                area_m2=_carpet_area_m2(b, poly),
                name_status=status,
                confidence=conf,
            )
        )
    b.rooms = new_rooms


def _clean_label(t: str) -> str:
    t = re.sub(r"\\[A-Za-z][^;]*;|[{}]", "", t)  # strip MTEXT formatting codes
    t = re.sub(r"\s+", " ", t).strip()
    return t.title() if t.isupper() else t


def validate(b: Building) -> None:
    issues: list[Issue] = []
    n = 0

    def add(sev, code, msg, ids=(), fix=None):
        nonlocal n
        n += 1
        issues.append(Issue(id=f"i{n}", severity=sev, code=code, message=msg, element_ids=list(ids), fix=fix))

    if not b.walls:
        add("error", "no_walls", "No walls were found. Check the layer names, or draw walls with the Wall tool.")

    if b.source.units_status == "inferred":
        add("warning", "units_inferred",
            f"The drawing has no unit setting; we assumed {b.source.units}. Measure a known wall to check.")
    if b.source.scale_note:
        add("warning", "scale_assumed", b.source.scale_note)
    for note in b.source.notes:
        add("warning", "import_note", note)

    inferred_h = [w.id for w in b.walls if w.status.get("height") == "inferred"]
    if inferred_h:
        add("info", "height_assumed",
            f"Wall height {b.settings.wall_height:.0f} mm was assumed for {len(inferred_h)} walls. Confirm or change it.",
            inferred_h, fix={"op": "confirm_values", "params": {"field": "wall_height"}})
    inferred_o = [o.id for o in b.openings if o.status.get("height") == "inferred"]
    if inferred_o:
        add("info", "opening_heights_assumed",
            f"Door height {b.settings.door_height:.0f} mm, window sill {b.settings.window_sill:.0f} mm and "
            f"window height {b.settings.window_height:.0f} mm were assumed for {len(inferred_o)} openings.",
            inferred_o, fix={"op": "confirm_values", "params": {"field": "openings"}})

    for w in b.walls:
        L = vec.dist(w.start, w.end)
        if L < 50:
            add("error", "wall_too_short", f"Wall {w.id} is shorter than 50 mm.", [w.id],
                fix={"op": "delete_element", "params": {"id": w.id}})

    low = [w.id for w in b.walls if w.confidence < 0.8]
    if low:
        add("warning", "walls_low_confidence",
            f"{len(low)} walls were found from unlabelled lines (no wall layer). Check them in the plan view.", low)

    # Free wall ends: an end that touches no other wall.
    for w in b.walls:
        for end in (w.start, w.end):
            touching = any(
                o.id != w.id and o.level == w.level and vec.seg_point_distance(end, o.start, o.end) <= max(o.thickness, w.thickness) / 2 + 5
                for o in b.walls
            )
            if not touching:
                add("warning", "wall_free_end",
                    f"Wall {w.id} ends without meeting another wall. Rooms next to it may not close.", [w.id])
                break

    walls_by_id = {w.id: w for w in b.walls}
    for o in b.openings:
        w = walls_by_id.get(o.wall_id)
        if not w:
            add("error", "opening_orphan", f"Opening {o.id} is not in a wall.", [o.id],
                fix={"op": "delete_element", "params": {"id": o.id}})
            continue
        L = vec.dist(w.start, w.end)
        if o.offset - o.width / 2 < -1 or o.offset + o.width / 2 > L + 1:
            add("error", "opening_outside_wall", f"Opening {o.id} extends past the end of wall {w.id}.", [o.id, w.id])
        if o.kind != "void" and o.sill + o.height > w.height + 1:
            add("error", "opening_too_tall", f"Opening {o.id} is taller than its wall.", [o.id, w.id])
        if o.kind == "void" and o.confidence < 0.8:
            add("warning", "opening_unlabelled",
                f"Gap in wall {w.id} ({o.width:.0f} mm) has no door or window symbol; treated as an open doorway.",
                [o.id], fix={"op": "update_opening", "params": {"id": o.id, "kind": "door"}})
    # Overlapping openings in the same wall.
    by_wall: dict[str, list] = {}
    for o in b.openings:
        by_wall.setdefault(o.wall_id, []).append(o)
    for wid, ops in by_wall.items():
        ops.sort(key=lambda o: o.offset)
        for a, c in zip(ops, ops[1:]):
            if a.offset + a.width / 2 > c.offset - c.width / 2 + 1:
                add("error", "openings_overlap", f"Openings {a.id} and {c.id} overlap in wall {wid}.", [a.id, c.id])

    for r in b.rooms:
        if r.name_status == "inferred":
            add("info", "room_unnamed", f"{r.name} has no label in the drawing. Name it.", [r.id])

    if b.walls and not b.rooms:
        add("warning", "no_rooms", "Walls don't form any closed rooms yet. Look for free wall ends.")
    for lv in b.levels:
        if len(b.levels) > 1 and any(w.level == lv.id for w in b.walls) and not any(r.level == lv.id for r in b.rooms):
            add("warning", "level_no_rooms", f"{lv.name}: the walls don't form closed rooms yet.",
                [w.id for w in b.walls if w.level == lv.id][:20])
    if len(b.levels) > 1:
        for lv in sorted(b.levels, key=lambda x: x.elevation)[:-1]:
            if not any(s.level == lv.id for s in b.stairs):
                above = min((x for x in b.levels if x.elevation > lv.elevation), key=lambda x: x.elevation)
                add("info", "no_stair", f"There's no stair from {lv.name} up to {above.name}. Add one with the Stair tool.")

    for st in b.stairs:
        if st.status.get("direction") == "inferred":
            add("info", "stair_direction", f"Stair {st.id}: {st.treads} treads found. Check which way is up.",
                [st.id], fix={"op": "update_stair", "params": {"id": st.id, "flip": True}})
    fixtures = [f for f in b.furniture if f.status == "measured"]
    if fixtures:
        add("info", "fixtures_read", f"{len(fixtures)} fixtures were read from the drawing's symbols. Check their types.",
            [f.id for f in fixtures[:20]])

    b.issues = issues
