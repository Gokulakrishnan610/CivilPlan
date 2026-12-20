# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Rule-based auto-furnish.

For each room: work out its usable floor (inside the walls), mark what must stay
clear (door swings, walk-through space at doors and doorways, windows for tall
items), then place the room type's items in priority order:

  against a wall   bed, sofa, wardrobe, counters, WC ...   (back to the wall, front into the room)
  next to another  bedside tables by the bed, coffee table in front of the sofa
  facing another   TV unit on the wall opposite the sofa
  free-standing    dining set in open floor

An item is only placed if its footprint fits, it keeps clear of everything above,
and the space in front of it (to sit, open doors, stand at a counter) is free.
Nothing is forced: a small room simply gets fewer items, and the result lists what
was skipped and why.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from shapely.geometry import Point as SPoint, Polygon
from shapely.affinity import rotate, translate
from shapely.geometry import box as sbox
from shapely.ops import unary_union

from ..assets.library import ASSETS
from ..assets.materials import room_kind
from ..cbr.models import Building, Furniture, Provenance, Room
from ..geometry import vec
from ..geometry.layout import (
    door_swing_poly,
    footprint,
    inner_polygon,
    opening_frame,
    passage_poly,
    rooms_beside,
    walls_union,
    window_zone,
)

GAP = 15  # mm between an item's back and the wall
STEP = 50  # mm sampling step along walls


@dataclass
class Placed:
    f: Furniture
    poly: Polygon
    front: Polygon


@dataclass
class Ctx:
    b: Building
    room: Room
    inner: Polygon
    hard: Polygon  # door swings + door passages: nothing may go here
    windows: Polygon  # tall items avoid
    door_pts: list[vec.Point]
    exterior_door: vec.Point | None
    placed: list[Placed] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    @property
    def solid(self):
        return unary_union([p.poly for p in self.placed]) if self.placed else Polygon()

    @property
    def fronts(self):
        return unary_union([p.front for p in self.placed]) if self.placed else Polygon()


def _front_zone(pos, size, rot, depth) -> Polygon:
    if depth <= 0:
        return Polygon()
    w, d = size[0], size[1]
    p = sbox(-w / 2, d / 2, w / 2, d / 2 + depth)
    return translate(rotate(p, rot, origin=(0, 0)), pos[0], pos[1])


FRONT = {  # space that must stay free in front of an item (mm)
    "bed_double": 600, "bed_single": 600, "wardrobe": 650, "sofa_3": 350, "sofa_2": 350, "armchair": 300,
    "counter_sink": 800, "counter_hob": 800, "counter": 800, "fridge": 750, "wc": 550, "basin": 600,
    "shower": 450, "washing_machine": 600, "pooja_unit": 700, "bookshelf": 500, "tv_unit": 0,
    "study_desk": 250, "shoe_rack": 450, "side_table": 0, "coffee_table": 0, "plant": 0,
}


def _ok(ctx: Ctx, asset_id: str, pos, size, rot, parent: Placed | None = None) -> tuple[bool, Polygon, Polygon]:
    poly = footprint(pos, size, rot)
    front = _front_zone(pos, size, rot, FRONT.get(asset_id, 300))
    if not ctx.inner.buffer(2).contains(poly):
        return False, poly, front
    if poly.intersects(ctx.hard) and poly.intersection(ctx.hard).area > 100:
        return False, poly, front
    if ASSETS[asset_id].tall and poly.intersects(ctx.windows) and poly.intersection(ctx.windows).area > 100:
        return False, poly, front
    for pl in ctx.placed:
        if poly.intersection(pl.poly).area > 100:
            return False, poly, front
        if pl is not parent and poly.intersection(pl.front).area > 2500:
            return False, poly, front
        if front.intersection(pl.poly).area > 2500 and pl is not parent:
            return False, poly, front
    # the item's own front must be on the floor and out of door swings (a sliver is fine)
    if not front.is_empty:
        inside = front.intersection(ctx.inner).area / max(front.area, 1)
        if inside < 0.8:
            return False, poly, front
    return True, poly, front


def _commit(ctx: Ctx, asset_id: str, pos, size, rot, poly, front) -> Placed:
    f = Furniture(
        id=ctx.b.new_id("f"),
        asset=asset_id,
        room_id=ctx.room.id,
        position=(round(pos[0], 1), round(pos[1], 1)),
        rotation=round(rot % 360, 3),
        size=tuple(round(x, 1) for x in size),
        status="inferred",
        provenance=Provenance(source="auto-furnish", note=f"rule: {room_kind(ctx.room.name)}"),
    )
    pl = Placed(f, poly, front)
    ctx.placed.append(pl)
    ctx.b.furniture.append(f)
    return pl


def _edges(ctx: Ctx):
    """Inner-room edges with direction u and inward normal m."""
    coords = list(ctx.inner.exterior.coords)
    out = []
    for a, z in zip(coords, coords[1:]):
        L = vec.dist(a, z)
        if L < 300:
            continue
        u = vec.unit(vec.sub(z, a))
        m = vec.perp(u)
        mid = vec.lerp(a, z, 0.5)
        if not ctx.inner.contains(SPoint(vec.add(mid, vec.mul(m, 20)))):
            m = (-m[0], -m[1])
        out.append((a, z, u, m, L))
    return out


def _rot_for(m) -> float:
    """Rotation that turns the asset's +y front towards inward normal m."""
    return math.degrees(math.atan2(m[1], m[0])) - 90


def against_wall(ctx: Ctx, asset_id: str, size=None, prefer="center", away_from_door=False, near=None,
                 edge_filter=None) -> Placed | None:
    a_ = ASSETS[asset_id]
    size = size or a_.size
    best = None
    for a, z, u, m, L in _edges(ctx):
        if L < size[0] + 10:
            continue
        if edge_filter and not edge_filter(a, z, u, m, L):
            continue
        rot = _rot_for(m)
        t = size[0] / 2 + 5
        while t <= L - size[0] / 2 - 5 + 1e-6:
            pos = vec.add(vec.add(a, vec.mul(u, t)), vec.mul(m, size[1] / 2 + GAP))
            ok, poly, front = _ok(ctx, asset_id, pos, size, rot)
            if ok:
                if prefer == "center":
                    score = -abs(t - L / 2) + L * 0.3
                elif prefer == "corner":
                    score = -min(t - size[0] / 2, L - size[0] / 2 - t)
                else:
                    score = 0.0
                if away_from_door and ctx.door_pts:
                    score += 0.6 * min(vec.dist(pos, d) for d in ctx.door_pts)
                if near is not None:
                    score -= 1.5 * vec.dist(pos, near)
                if best is None or score > best[0]:
                    best = (score, pos, rot, poly, front)
            t += STEP
    if best is None:
        return None
    _, pos, rot, poly, front = best
    return _commit(ctx, asset_id, pos, size, rot, poly, front)


def relative(ctx: Ctx, asset_id: str, parent: Placed, local: vec.Point, size=None, turn: float = 0) -> Placed | None:
    size = size or ASSETS[asset_id].size
    r = math.radians(parent.f.rotation)
    off = (local[0] * math.cos(r) - local[1] * math.sin(r), local[0] * math.sin(r) + local[1] * math.cos(r))
    pos = vec.add(parent.f.position, off)
    rot = parent.f.rotation + turn
    ok, poly, front = _ok(ctx, asset_id, pos, size, rot, parent=parent)
    if not ok:
        return None
    return _commit(ctx, asset_id, pos, size, rot, poly, front)


def free_standing(ctx: Ctx, asset_id: str, size=None, clearance: float = 0) -> Placed | None:
    size = size or ASSETS[asset_id].size
    c = ctx.inner.representative_point()
    minx, miny, maxx, maxy = ctx.inner.bounds
    best = None
    for rot in (0, 90):
        y = miny
        while y <= maxy:
            x = minx
            while x <= maxx:
                pos = (x, y)
                ok, poly, front = _ok(ctx, asset_id, pos, size, rot)
                if ok and clearance > 0:
                    g = poly.buffer(clearance, join_style=2)
                    ok = not g.intersects(ctx.solid) and g.intersection(ctx.hard).area < 100
                if ok:
                    score = -vec.dist(pos, (c.x, c.y))
                    if best is None or score > best[0]:
                        best = (score, pos, rot, poly, front)
                x += 150
            y += 150
    if best is None:
        return None
    _, pos, rot, poly, front = best
    return _commit(ctx, asset_id, pos, size, rot, poly, front)


def facing(ctx: Ctx, asset_id: str, target: Placed, size=None) -> Placed | None:
    """Against the wall the target looks at, centred on its line of sight."""
    size = size or ASSETS[asset_id].size
    tr = math.radians(target.f.rotation)
    look = (-math.sin(tr), math.cos(tr))  # target's front direction

    def opposite(a, z, u, m, L):
        return vec.dot(m, look) < -0.9

    return against_wall(ctx, asset_id, size, prefer="none", near=vec.add(target.f.position, vec.mul(look, 2500)),
                        edge_filter=opposite)


# ---- room recipes -------------------------------------------------------------------


def _bedroom(ctx: Ctx):
    minx, miny, maxx, maxy = ctx.inner.bounds
    short = min(maxx - minx, maxy - miny)
    big = ctx.inner.area >= 10e6 and short >= 2900
    bed_id = "bed_double" if big else "bed_single"
    bed = against_wall(ctx, bed_id, prefer="center", away_from_door=True)
    if bed is None and big:
        bed_id = "bed_single"
        bed = against_wall(ctx, bed_id, prefer="center", away_from_door=True)
    if bed is None:
        ctx.skipped.append("bed: no wall long enough with clear space")
    else:
        W, D = bed.f.size[0], bed.f.size[1]
        st = ASSETS["side_table"].size
        for sx in (-1, 1):
            relative(ctx, "side_table", bed, (sx * (W / 2 + st[0] / 2 + 20), -D / 2 + st[1] / 2))
    for w in (1800, 1500, 1200, 900):
        if against_wall(ctx, "wardrobe", (w, 600, 2100), prefer="corner"):
            break
    else:
        ctx.skipped.append("wardrobe: no free wall")
    if ctx.inner.area >= 13.5e6:
        against_wall(ctx, "study_desk", prefer="corner")


def _living(ctx: Ctx):
    area = ctx.inner.area / 1e6
    sofa = against_wall(ctx, "sofa_3" if area >= 14 else "sofa_2", prefer="center", away_from_door=True)
    if sofa is None:
        sofa = against_wall(ctx, "sofa_2", prefer="center")
    if sofa:
        D = sofa.f.size[1]
        ct = ASSETS["coffee_table"].size
        relative(ctx, "coffee_table", sofa, (0, D / 2 + 420 + ct[1] / 2))
        tv = None
        for w in (1800, 1500, 1200):
            tv = facing(ctx, "tv_unit", sofa, (w, 420, 500))
            if tv:
                break
        if not tv:
            ctx.skipped.append("TV unit: no wall opposite the sofa")
        else:  # keep the view from the sofa to the TV clear
            ctx.hard = unary_union([ctx.hard, Polygon([*footprint(sofa.f.position, sofa.f.size, sofa.f.rotation).exterior.coords,
                                                       *footprint(tv.f.position, tv.f.size, tv.f.rotation).exterior.coords]).convex_hull])
        if area >= 16:
            relative(ctx, "armchair", sofa, (sofa.f.size[0] / 2 + 650, D / 2 + 650), turn=90)
    else:
        ctx.skipped.append("sofa: no wall long enough")
    if ctx.exterior_door is not None:
        against_wall(ctx, "shoe_rack", (900, 350, 900), prefer="none", near=ctx.exterior_door)
    if area >= 20 and not any(room_kind(r.name) == "dining" for r in ctx.b.rooms):
        free_standing(ctx, "dining_4", clearance=200) or ctx.skipped.append("dining set: not enough open floor")
    against_wall(ctx, "plant", prefer="corner")


def _kitchen(ctx: Ctx):
    runs = 0
    for feature in ("counter_sink", "counter_hob"):
        placed = None
        for w in (3000, 2700, 2400, 2100, 1800, 1500, 1200, 900):
            placed = against_wall(ctx, feature, (w, 600, 850), prefer="corner")
            if placed:
                runs += 1
                break
        if not placed:
            ctx.skipped.append(f"{ASSETS[feature].name.lower()}: no free wall")
    against_wall(ctx, "fridge", prefer="corner") or ctx.skipped.append("fridge: no space")
    if ctx.inner.area >= 12e6 and not any(room_kind(r.name) == "dining" for r in ctx.b.rooms):
        free_standing(ctx, "dining_4", clearance=200)


def _dining(ctx: Ctx):
    free_standing(ctx, "dining_6", clearance=150) or free_standing(ctx, "dining_4", clearance=150) or \
        ctx.skipped.append("dining set: not enough open floor")
    against_wall(ctx, "plant", prefer="corner")


def _toilet(ctx: Ctx):
    if ctx.inner.area >= 3.2e6:
        against_wall(ctx, "shower", prefer="corner", away_from_door=True) or ctx.skipped.append("shower: no corner")
    against_wall(ctx, "wc", prefer="corner", away_from_door=True) or ctx.skipped.append("WC: no free wall")
    against_wall(ctx, "basin", prefer="none", near=ctx.door_pts[0] if ctx.door_pts else None) or \
        ctx.skipped.append("basin: no free wall")


def _pooja(ctx: Ctx):
    against_wall(ctx, "pooja_unit", prefer="center", away_from_door=True)


def _study(ctx: Ctx):
    against_wall(ctx, "study_desk", prefer="center", away_from_door=True)
    against_wall(ctx, "bookshelf", prefer="corner")


def _utility(ctx: Ctx):
    against_wall(ctx, "washing_machine", prefer="corner")
    against_wall(ctx, "basin", prefer="corner")


def _balcony(ctx: Ctx):
    against_wall(ctx, "plant", prefer="corner")
    against_wall(ctx, "plant", prefer="corner")


def _foyer(ctx: Ctx):
    against_wall(ctx, "shoe_rack", prefer="none", near=ctx.exterior_door)


RECIPES = {"bedroom": _bedroom, "living": _living, "kitchen": _kitchen, "dining": _dining, "toilet": _toilet,
           "pooja": _pooja, "study": _study, "utility": _utility, "balcony": _balcony, "foyer": _foyer}


def _context(b: Building, room: Room, walls) -> Ctx | None:
    inner = inner_polygon(b, room, walls)
    if inner.is_empty or inner.area < 1.5e6:
        return None
    hard, windows, doors = [], [], []
    ext_door = None
    for o in b.openings:
        left, right = rooms_beside(b, o)
        if room not in (left, right) and not inner.buffer(400).intersects(passage_poly(b, o, 0)):
            continue
        if o.kind in ("door", "void"):
            hard.append(passage_poly(b, o, 750))
            f = opening_frame(b, o)
            if f:
                doors.append(f[3])
                if (left is None) != (right is None) and o.kind == "door":
                    ext_door = f[3]
        if o.kind == "door":
            hard.append(door_swing_poly(b, o, 80))
        if o.kind == "window":
            windows.append(window_zone(b, o))
    for st in b.stairs:  # a flight and the landing in front of its first step
        fp = footprint(st.position, (st.width, st.length, 0), st.rotation)
        if fp.intersects(inner):
            hard.append(fp.buffer(450, join_style=2))
    return Ctx(b, room, inner, unary_union(hard) if hard else Polygon(),
               unary_union(windows) if windows else Polygon(), doors, ext_door)


def furnish(b: Building, room_ids: list[str] | None = None) -> dict:
    """Place furniture in the given rooms (all rooms by default). Furniture the user
    placed or moved is kept and worked around; earlier auto-placed items are replaced."""
    targets = [r for r in b.rooms if room_ids is None or r.id in room_ids]
    tid = {r.id for r in targets}
    b.furniture = [f for f in b.furniture if not (f.room_id in tid and f.status == "inferred")]
    walls = walls_union(b)
    report = {}
    for r in targets:
        kind = room_kind(r.name)
        recipe = RECIPES.get(kind)
        if recipe is None:
            report[r.id] = {"room": r.name, "kind": kind, "placed": 0, "skipped": ["no furniture rules for this room type"]}
            continue
        ctx = _context(b, r, walls)
        if ctx is None:
            report[r.id] = {"room": r.name, "kind": kind, "placed": 0, "skipped": ["room too small"]}
            continue
        # keep user furniture as obstacles
        for f in b.furniture:
            if f.room_id == r.id:
                ctx.placed.append(Placed(f, footprint(f.position, f.size, f.rotation),
                                         _front_zone(f.position, f.size, f.rotation, FRONT.get(f.asset, 300))))
        before = len(b.furniture)
        recipe(ctx)
        report[r.id] = {"room": r.name, "kind": kind, "placed": len(b.furniture) - before, "skipped": ctx.skipped}
    return report


def find_spot(b: Building, room: Room, asset_id: str, size=None) -> tuple[vec.Point, float] | None:
    """Somewhere sensible to drop a new item: against a wall if possible, else open floor."""
    ctx = _context(b, room, walls_union(b))
    if ctx is None:
        return None
    for f in b.furniture:
        if f.room_id == room.id:
            ctx.placed.append(Placed(f, footprint(f.position, f.size, f.rotation), Polygon()))
    n_before = len(b.furniture)
    p = against_wall(ctx, asset_id, size, prefer="center") or free_standing(ctx, asset_id, size)
    if p is None:
        return None
    # we only wanted the spot: undo the commit
    b.furniture = b.furniture[:n_before]
    return p.f.position, p.f.rotation
