# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Plan-level geometry shared by door swing inference, auto-furnish and the tour planner.

Everything is in plan millimetres (x, y with y up).
"""

from __future__ import annotations

import math

from shapely.geometry import Point as SPoint, Polygon, box
from shapely.affinity import rotate, translate
from shapely.ops import unary_union

from ..cbr.models import Building, Opening, Room, Wall
from . import vec


def wall_poly(w: Wall, s0: float | None = None, s1: float | None = None, extra: float = 0.0) -> Polygon:
    """The wall's rectangle (optionally only s0..s1 along it), padded by `extra` each side."""
    L = vec.dist(w.start, w.end)
    if L < 1:
        return Polygon()
    d = vec.unit(vec.sub(w.end, w.start))
    n = vec.perp(d)
    a = 0.0 if s0 is None else s0
    z = L if s1 is None else s1
    h = w.thickness / 2 + extra
    P = lambda s, t: vec.add(vec.add(w.start, vec.mul(d, s)), vec.mul(n, t))  # noqa: E731
    return Polygon([P(a, -h), P(z, -h), P(z, h), P(a, h)])


def walls_union(b: Building):
    """All walls, with each end stretched by half its thickness so corners close."""
    polys = []
    for w in b.walls:
        L = vec.dist(w.start, w.end)
        if L >= 1:
            polys.append(wall_poly(w, -w.thickness / 2, L + w.thickness / 2))
    return unary_union(polys) if polys else Polygon()


def inner_polygon(b: Building, r: Room, walls=None) -> Polygon:
    """The usable floor of a room: its centreline polygon minus the wall bodies."""
    poly = Polygon(r.polygon)
    if not poly.is_valid:
        poly = poly.buffer(0)
    if poly.is_empty:
        return Polygon()
    inner = poly.difference(walls if walls is not None else walls_union(b))
    if inner.geom_type == "MultiPolygon":
        inner = max(inner.geoms, key=lambda g: g.area)
    if inner.geom_type != "Polygon" or inner.is_empty:
        return Polygon()
    return inner.simplify(1.0)


def opening_frame(b: Building, o: Opening):
    """(wall, d, n, centre point) for an opening; n is the wall's left normal."""
    w = next((x for x in b.walls if x.id == o.wall_id), None)
    if w is None:
        return None
    d = vec.unit(vec.sub(w.end, w.start))
    n = vec.perp(d)
    c = vec.add(w.start, vec.mul(d, o.offset))
    return w, d, n, c


def room_at(b: Building, p: vec.Point) -> Room | None:
    sp = SPoint(p)
    for r in b.rooms:
        if len(r.polygon) >= 3 and Polygon(r.polygon).contains(sp):
            return r
    return None


def rooms_beside(b: Building, o: Opening) -> tuple[Room | None, Room | None]:
    """(room on the left side, room on the right side) of an opening."""
    f = opening_frame(b, o)
    if f is None:
        return None, None
    w, d, n, c = f
    probe = w.thickness / 2 + 250
    return room_at(b, vec.add(c, vec.mul(n, probe))), room_at(b, vec.add(c, vec.mul(n, -probe)))


def door_swing_poly(b: Building, o: Opening, clearance: float = 0.0) -> Polygon:
    """Quarter-circle the door leaf sweeps (as a square, slightly generous), on its swing side."""
    f = opening_frame(b, o)
    if f is None or o.kind != "door":
        return Polygon()
    w, d, n, c = f
    side = 1 if o.swing == "left" else -1
    nn = vec.mul(n, side)
    a = vec.add(c, vec.mul(d, -o.width / 2))
    z = vec.add(c, vec.mul(d, o.width / 2))
    face = w.thickness / 2
    reach = o.width + clearance
    pts = [
        vec.add(a, vec.mul(nn, face)),
        vec.add(z, vec.mul(nn, face)),
        vec.add(z, vec.mul(nn, face + reach)),
        vec.add(a, vec.mul(nn, face + reach)),
    ]
    return Polygon(pts)


def passage_poly(b: Building, o: Opening, depth: float = 800) -> Polygon:
    """Walk-through clearance on both sides of a door or doorway."""
    f = opening_frame(b, o)
    if f is None:
        return Polygon()
    w, d, n, c = f
    return wall_poly(w, o.offset - o.width / 2, o.offset + o.width / 2, extra=depth)


def window_zone(b: Building, o: Opening, depth: float = 350) -> Polygon:
    f = opening_frame(b, o)
    if f is None:
        return Polygon()
    w, d, n, c = f
    return wall_poly(w, o.offset - o.width / 2 - 50, o.offset + o.width / 2 + 50, extra=depth)


def footprint(pos: vec.Point, size: tuple[float, float, float], rotation: float) -> Polygon:
    wd, dp = size[0], size[1]
    p = box(-wd / 2, -dp / 2, wd / 2, dp / 2)
    p = rotate(p, rotation, origin=(0, 0))
    return translate(p, pos[0], pos[1])


def back_to_wall(b: Building, pos, size, rotation: float, walls=None) -> tuple[float, tuple[float, float]]:
    """Of the four ways an item can face in the same footprint, the one with its back (local -y)
    against the nearest wall face. Returns (rotation, (width, depth))."""
    walls = walls if walls is not None else walls_union(b)
    if walls.is_empty:
        return rotation, (size[0], size[1])
    edge = walls.boundary
    best = None
    for k in range(4):
        rot = (rotation + 90 * k) % 360
        w, d = (size[0], size[1]) if k % 2 == 0 else (size[1], size[0])
        r = math.radians(rot)
        back = (pos[0] + (d / 2) * math.sin(r), pos[1] - (d / 2) * math.cos(r))  # local (0, -d/2)
        dist = edge.distance(SPoint(back))
        if best is None or dist < best[0]:
            best = (dist, rot, (w, d))
    return best[1], best[2]


# ---- door swing inference ----------------------------------------------------


def infer_door_swings(b: Building) -> None:
    """Doors whose swing is still 'inferred' open into the smaller room (or inward from
    outside), hinged on the jamb nearer a room corner so the leaf folds against a wall."""
    for o in b.openings:
        if o.kind != "door" or o.status.get("swing", "inferred") != "inferred":
            continue
        f = opening_frame(b, o)
        if f is None:
            continue
        w, d, n, c = f
        left, right = rooms_beside(b, o)
        if left and right:
            target = "left" if left.area_m2 <= right.area_m2 else "right"
        elif left or right:
            target = "left" if left else "right"
        else:
            continue
        o.swing = target
        room = left if target == "left" else right
        poly = Polygon(room.polygon)
        a = vec.add(c, vec.mul(d, -o.width / 2))
        z = vec.add(c, vec.mul(d, o.width / 2))

        def corner_dist(p: vec.Point) -> float:
            # distance along the wall to the nearest room corner on this wall line
            best = math.inf
            for q in poly.exterior.coords:
                if vec.line_distance(q, w.start, d) < w.thickness:
                    best = min(best, vec.dist(p, q))
            return best

        o.hinge = "start" if corner_dist(a) <= corner_dist(z) else "end"
