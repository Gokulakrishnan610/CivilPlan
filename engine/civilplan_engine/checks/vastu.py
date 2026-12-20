# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Vastu check (optional): which of the eight directions each room sits in, scored against the
commonly followed placements. Traditional guidance shown as suggestions, never as errors.

Directions are taken from the centre of each floor's outline to the room's centre, turned by the
site's north direction (plan up = north when no site is set).
"""

from __future__ import annotations

import math

from shapely.geometry import Polygon
from shapely.ops import unary_union

from ..assets.materials import room_kind
from ..cbr import levels as LV
from ..cbr.models import Building
from ..geometry import vec
from ..geometry.layout import inner_polygon, rooms_beside, walls_union

ZONES = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
NAMES = {"N": "north", "NE": "north-east", "E": "east", "SE": "south-east", "S": "south", "SW": "south-west",
         "W": "west", "NW": "north-west", "C": "centre"}

# kind: (best, acceptable, avoid). Anything else scores in between.
PLACES = {
    "kitchen": (["SE"], ["NW", "E"], ["NE", "SW", "N", "C"]),
    "master": (["SW"], ["S", "W"], ["NE", "SE", "C"]),
    "bedroom": (["SW", "S", "W"], ["NW", "N", "E"], ["NE", "SE", "C"]),
    "pooja": (["NE"], ["E", "N", "W"], ["S", "SW", "SE"]),
    "living": (["N", "NE", "E"], ["NW", "W"], ["SW"]),
    "dining": (["W"], ["E", "N", "S"], ["SW"]),
    "toilet": (["NW", "W"], ["S", "SE"], ["NE", "SW", "C"]),
    "stair": (["S", "W", "SW"], ["SE", "NW"], ["NE", "C"]),
    "store": (["SW", "S", "W"], ["NW"], ["NE", "C"]),
    "study": (["W", "NE", "E", "N"], ["NW", "SW"], ["SE"]),
    "entrance": (["N", "E", "NE"], ["NW", "W"], ["SW", "S"]),
}
WHY = {
    "kitchen": "fire (Agni) corner", "master": "the heaviest, most stable corner", "pooja": "the sacred north-east (Ishanya)",
    "toilet": "away from the north-east and the centre", "stair": "heavy climbing loads to the south / west",
    "living": "morning light and openness to the north and east", "entrance": "north or east facing entries",
}


def _zone(bearing: float) -> str:
    return ZONES[int(((bearing % 360) + 22.5) // 45) % 8]


def _kind(name: str) -> str | None:
    n = name.lower()
    if "master" in n:
        return "master"
    if "stair" in n:
        return "stair"
    k = room_kind(name)
    return {"bedroom": "bedroom", "kitchen": "kitchen", "pooja": "pooja", "living": "living", "dining": "dining",
            "toilet": "toilet", "store": "store", "study": "study"}.get(k)


def _score(kind: str, zone: str) -> int:
    best, ok, avoid = PLACES[kind]
    if zone in best:
        return 100
    if zone in ok:
        return 75
    if zone in avoid:
        return 25
    return 55


def check(b: Building) -> dict:
    north = b.site.north_deg if b.site else 0.0
    items = []

    def where(c, centre, size) -> str:
        dx, dy = c[0] - centre[0], c[1] - centre[1]
        if math.hypot(dx, dy) < 0.12 * size:
            return "C"
        plan_angle = math.degrees(math.atan2(dx, dy))  # clockwise from plan up
        return _zone(north + plan_angle)

    for lid in LV.level_ids(b):
        v = LV.level_view(b, lid)
        polys = [Polygon(r.polygon) for r in v.rooms if len(r.polygon) >= 3]
        if not polys:
            continue
        outline = unary_union(polys)
        cx, cy = outline.centroid.x, outline.centroid.y
        minx, miny, maxx, maxy = outline.bounds
        size = max(maxx - minx, maxy - miny)
        walls = walls_union(v)
        lname = LV.get_level(b, lid).name
        for r in v.rooms:
            kind = _kind(r.name)
            if kind is None:
                continue
            inner = inner_polygon(v, r, walls)
            if inner.is_empty:
                continue
            z = where((inner.centroid.x, inner.centroid.y), (cx, cy), size)
            sc = _score(kind, z)
            best = PLACES[kind][0]
            tip = "" if sc == 100 else f"Preferred: {', '.join(NAMES[x] for x in best)}" + (f" ({WHY[kind]})" if kind in WHY else "")
            items.append({"room_id": r.id, "name": r.name, "level": lname, "kind": kind, "zone": z,
                          "zone_name": NAMES[z], "score": sc, "tip": tip})
        # the main entrance: a door from outside, on the ground floor
        if lid == LV.first_level(b):
            for o in v.openings:
                if o.kind != "door":
                    continue
                left, right = rooms_beside(v, o)
                if (left is None) == (right is None):
                    continue
                w = v.wall(o.wall_id)
                d = vec.unit(vec.sub(w.end, w.start))
                c = vec.add(w.start, vec.mul(d, o.offset))
                z = where(c, (cx, cy), size * 0.5)
                sc = _score("entrance", z)
                items.append({"room_id": o.id, "name": "Entrance door", "level": lname, "kind": "entrance", "zone": z,
                              "zone_name": NAMES[z], "score": sc,
                              "tip": "" if sc == 100 else "Preferred: a north, east or north-east entrance"})
    score = round(sum(i["score"] for i in items) / len(items)) if items else None
    return {
        "enabled": b.checks.vastu, "north_deg": north, "north_set": b.site is not None, "score": score, "items": items,
        "note": "Traditional Vastu placements, offered as suggestions. North is taken from the plot settings"
                + ("" if b.site else " (not set yet: plan up is assumed to be north)") + ".",
    }
