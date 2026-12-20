# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""The outside of the house: facade presets (roof, parapet, sunshades, pillars, plinth) and the
plot around it (compound wall, gate, drive, lawn, trees, road).

Node names: roof__* (flat roof, parapet, hipped roof; hidden by the viewer's cut-away like the
roof slab), chajja__<opening id>, pillar__<opening id>__k, plinth__k, site__*.
"""

from __future__ import annotations

import math

import numpy as np
import trimesh
from shapely.geometry import Polygon, box as sbox
from shapely.ops import unary_union

from ..assets.materials import FACADES
from ..cbr import levels as LV
from ..cbr.models import Building
from . import vec
from .layout import room_at

MM = 0.001
TO_YUP = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], dtype=float)
GROUND = -450.0  # finished ground level below the ground floor (a 450 mm plinth)

SITE_MATS = {
    "lawn": ((0.33, 0.50, 0.24), 0.95), "paving": ((0.66, 0.64, 0.60), 0.8), "road": ((0.20, 0.20, 0.21), 0.9),
    "compound": ((0.88, 0.86, 0.80), 0.9), "gate": ((0.12, 0.12, 0.13), 0.4), "trunk": ((0.36, 0.25, 0.17), 0.9),
    "leaf": ((0.20, 0.40, 0.18), 0.85), "shrub": ((0.26, 0.47, 0.22), 0.9), "soil": ((0.45, 0.36, 0.27), 0.95),
}


def facade(b: Building) -> dict | None:
    return FACADES.get(b.finishes.facade or "")


def _ext(poly: Polygon, z0: float, z1: float) -> trimesh.Trimesh:
    m = trimesh.creation.extrude_polygon(poly, height=(z1 - z0) * MM)
    m.apply_scale([MM, MM, 1])
    m.apply_translation([0, 0, z0 * MM])
    m.apply_transform(TO_YUP)
    return m


def _at(mesh: trimesh.Trimesh, x: float, y: float, z: float) -> trimesh.Trimesh:
    """mesh built z-up in metres around the origin → placed at plan (x, y) mm, height z mm."""
    mesh.apply_translation([x * MM, y * MM, z * MM])
    mesh.apply_transform(TO_YUP)
    return mesh


def _polys(g) -> list[Polygon]:
    if g is None or g.is_empty:
        return []
    if g.geom_type == "Polygon":
        return [g] if g.area > 1 else []
    return [x for x in getattr(g, "geoms", []) if x.geom_type == "Polygon" and x.area > 1]


def level_footprint(v: Building) -> Polygon | None:
    polys = [Polygon(r.polygon) for r in v.rooms if len(r.polygon) >= 3]
    polys = [p for p in polys if p.is_valid and p.area > 0]
    if not polys:
        return None
    t = max((w.thickness for w in v.walls), default=230)
    return unary_union(polys).buffer(t / 2, join_style="mitre")


def is_outside(v: Building, w, o) -> int:
    """Which side of the wall is outdoors: +1 (left normal), -1, or 0 (both rooms)."""
    d = vec.unit(vec.sub(w.end, w.start))
    n = vec.perp(d)
    c = vec.add(w.start, vec.mul(d, o.offset))
    probe = w.thickness / 2 + 200
    left = room_at(v, vec.add(c, vec.mul(n, probe)))
    right = room_at(v, vec.add(c, vec.mul(n, -probe)))
    if left is None and right is not None:
        return 1
    if right is None and left is not None:
        return -1
    return 0


def hip_roof(rect: tuple[float, float, float, float], z: float, pitch: float) -> trimesh.Trimesh:
    """A hipped roof over an axis-aligned rectangle (mm), eaves at height z, as a closed solid."""
    x0, y0, x1, y1 = rect
    w, d = x1 - x0, y1 - y0
    h = min(w, d) / 2 * math.tan(math.radians(pitch))
    if w >= d:
        r0, r1 = (x0 + d / 2, (y0 + y1) / 2), (x1 - d / 2, (y0 + y1) / 2)
    else:
        r0, r1 = ((x0 + x1) / 2, y0 + w / 2), ((x0 + x1) / 2, y1 - w / 2)
    V = np.array([[x0, y0, z], [x1, y0, z], [x1, y1, z], [x0, y1, z],
                  [r0[0], r0[1], z + h], [r1[0], r1[1], z + h]], dtype=float) * MM
    if w >= d:
        F = [[0, 1, 5], [0, 5, 4], [1, 2, 5], [2, 3, 4], [2, 4, 5], [3, 0, 4], [0, 2, 1], [0, 3, 2]]
    else:
        F = [[0, 1, 4], [1, 2, 5], [1, 5, 4], [2, 3, 5], [3, 0, 4], [3, 4, 5], [0, 2, 1], [0, 3, 2]]
    m = trimesh.Trimesh(vertices=V, faces=F, process=True)
    m.fix_normals()
    m.apply_transform(TO_YUP)
    return m


def facade_meshes(b: Building, mats, add_top, add_level) -> None:
    """add_top(name, mesh): in building coordinates at the top floor's elevation;
    add_level(lid, name, mesh): lifted to that level."""
    F = facade(b)
    if F is None:
        return
    wall_m = mats.flat("facade_wall", F["wall"][0], F["wall"][1], 0)
    acc_m = mats.flat("facade_accent", F["accent"][0], F["accent"][1], 0)
    frame_m = mats.flat("facade_frame", F["frame"][0], F["frame"][1], 0.2)
    ids = LV.level_ids(b)
    # sunshades and pillars, every floor
    for lid in ids:
        v = LV.level_view(b, lid)
        for o in v.openings:
            w = next((x for x in v.walls if x.id == o.wall_id), None)
            if w is None:
                continue
            side = is_outside(v, w, o)
            if side == 0:
                continue
            d = vec.unit(vec.sub(w.end, w.start))
            n = vec.perp(d)
            if o.kind == "window" and F.get("chajja"):
                from .build3d import _box_on_wall

                head = min(w.height, o.sill + o.height)
                m = _box_on_wall(w.start, d, o.offset - o.width / 2 - 150, o.offset + o.width / 2 + 150,
                                 head + 60, head + 135, 500, n_off=side * (w.thickness / 2 + 250))
                m.visual = trimesh.visual.TextureVisuals(material=wall_m)
                add_level(lid, f"chajja__{o.id}", m)
            if o.kind == "void" and LV.get_level(b, lid).elevation > 0:
                # an upstairs balcony needs a railing: glass infill under a steel top rail
                from .build3d import _box_on_wall

                s0, s1 = o.offset - o.width / 2, o.offset + o.width / 2
                glass = mats.named("glass")
                rail = mats.flat("rail_steel", (0.55, 0.56, 0.58), 0.3, 0.9)
                g = _box_on_wall(w.start, d, s0, s1, 100, 950, 20, n_off=side * (w.thickness / 2 - 30))
                g.visual = trimesh.visual.TextureVisuals(material=glass)
                add_level(lid, f"railing__{o.id}__glass", g)
                r = _box_on_wall(w.start, d, s0, s1, 950, 1000, 60, n_off=side * (w.thickness / 2 - 30))
                r.visual = trimesh.visual.TextureVisuals(material=rail)
                add_level(lid, f"railing__{o.id}__rail", r)
            if o.kind == "void" and F.get("pillars") and o.width >= 1800:
                k = max(2, math.ceil(o.width / 2200) + 1)
                for i in range(k):
                    s = o.offset - o.width / 2 + 180 + (o.width - 360) * i / (k - 1)
                    p = vec.add(w.start, vec.mul(d, s))
                    cyl = trimesh.creation.cylinder(radius=0.13, height=o.height * MM, sections=16)
                    cyl = _at(cyl, p[0], p[1], o.height / 2)
                    cyl.visual = trimesh.visual.TextureVisuals(material=frame_m)
                    add_level(lid, f"pillar__{o.id}__{i}", cyl)
    # roof on the top floor
    top = ids[-1]
    v = LV.level_view(b, top)
    foot = level_footprint(v)
    if foot is None:
        return
    s = b.settings
    ceil_h = min((w.height for w in v.walls), default=s.wall_height)
    if F["roof"] == "hip":
        ov = F.get("overhang", 750)
        x0, y0, x1, y1 = foot.bounds
        m = hip_roof((x0 - ov, y0 - ov, x1 + ov, y1 + ov), ceil_h, F.get("pitch", 30))
        roof_m = mats.flat("roof_tiles", F["roof_color"][0], F["roof_color"][1], 0)
        m.visual = trimesh.visual.TextureVisuals(material=roof_m)
        add_top("roof__hip", m)
        # fascia board along the eaves
        ring = sbox(x0 - ov, y0 - ov, x1 + ov, y1 + ov).difference(sbox(x0 - ov + 60, y0 - ov + 60, x1 + ov - 60, y1 + ov - 60))
        for k, g in enumerate(_polys(ring)):
            fm = _ext(g, ceil_h - 180, ceil_h)
            fm.visual = trimesh.visual.TextureVisuals(material=frame_m)
            add_top(f"roof__fascia__{k}", fm)
    else:
        z = ceil_h + s.slab_thickness
        if len(ids) == 1:  # a single-storey house gets its roof slab here (multi-storey has one already)
            for k, g in enumerate(_polys(foot.buffer(150, join_style="mitre"))):
                m = _ext(g, ceil_h, z)
                m.visual = trimesh.visual.TextureVisuals(material=wall_m)
                add_top(f"roof__slab__{k}", m)
        ph = F.get("parapet", 900)
        if ph:
            outer = foot.buffer(150 if len(ids) == 1 else 0, join_style="mitre")
            ring = outer.difference(outer.buffer(-115, join_style="mitre"))
            for k, g in enumerate(_polys(ring)):
                m = _ext(g, z, z + ph - 75)
                m.visual = trimesh.visual.TextureVisuals(material=wall_m)
                add_top(f"roof__parapet__{k}", m)
                cap = _ext(g.buffer(25, join_style="mitre"), z + ph - 75, z + ph)
                cap.visual = trimesh.visual.TextureVisuals(material=acc_m)
                add_top(f"roof__coping__{k}", cap)
    # plinth under the ground floor (only when there's ground to stand on)
    if b.finishes.landscape and b.site is not None:
        g0 = level_footprint(LV.level_view(b, ids[0]))
        for k, g in enumerate(_polys(g0)):
            m = _ext(g, GROUND, -b.settings.slab_thickness)
            m.visual = trimesh.visual.TextureVisuals(material=acc_m)
            add_level(ids[0], f"plinth__{k}", m)


# ---- the plot -------------------------------------------------------------------------------

def _entrance_x(b: Building, side: str) -> float | None:
    """Where the gate goes along the road edge: the car porch, else the main entrance."""
    v = LV.level_view(b, LV.level_ids(b)[0])
    horiz = side in ("bottom", "top")
    porch = next((r for r in v.rooms if "porch" in r.name.lower() and len(r.polygon) >= 3), None)
    if porch:
        c = Polygon(porch.polygon).centroid
        return c.x if horiz else c.y
    for o in v.openings:
        if o.kind not in ("door", "void"):
            continue
        w = next((x for x in v.walls if x.id == o.wall_id), None)
        if w is None or is_outside(v, w, o) == 0:
            continue
        p = vec.add(w.start, vec.mul(vec.unit(vec.sub(w.end, w.start)), o.offset))
        return p[0] if horiz else p[1]
    return None


def site_meshes(b: Building, mats, add) -> None:
    s = b.site
    if s is None or not b.finishes.landscape:
        return
    M = {k: mats.flat(f"site_{k}", c, r, 0.3 if k == "gate" else 0) for k, (c, r) in SITE_MATS.items()}

    def put(name, mesh, mat):
        mesh.visual = trimesh.visual.TextureVisuals(material=M[mat])
        add(name, mesh)

    ox, oy = s.origin
    plot = sbox(ox, oy, ox + s.width, oy + s.depth)
    ids = LV.level_ids(b)
    foot = level_footprint(LV.level_view(b, ids[0]))
    house = foot if foot is not None else Polygon()
    T = 230.0
    inner = plot.buffer(-T, join_style="mitre")
    side = s.road_sides[0] if s.road_sides else "bottom"
    horiz = side in ("bottom", "top")
    ex = _entrance_x(b, side)
    lo, hi = (ox, ox + s.width) if horiz else (oy, oy + s.depth)
    gate_w = 3600.0
    gc = min(max(ex if ex is not None else (lo + hi) / 2, lo + gate_w / 2 + 300), hi - gate_w / 2 - 300)

    # the drive: from the gate straight to the house
    if horiz:
        edge_y = oy if side == "bottom" else oy + s.depth
        hy = house.bounds[1] if side == "bottom" else house.bounds[3]
        drive = sbox(gc - 1500, min(edge_y, hy), gc + 1500, max(edge_y, hy))
    else:
        edge_x = ox if side == "left" else ox + s.width
        hx = house.bounds[0] if side == "left" else house.bounds[2]
        drive = sbox(min(edge_x, hx), gc - 1500, max(edge_x, hx), gc + 1500)
    drive = drive.intersection(plot).difference(house)
    for k, g in enumerate(_polys(drive)):
        put(f"site__drive__{k}", _ext(g, GROUND, GROUND + 15), "paving")
    # a paved apron round the house
    apron = house.buffer(600, join_style="mitre").difference(house).intersection(plot)
    for k, g in enumerate(_polys(apron)):
        put(f"site__apron__{k}", _ext(g, GROUND, GROUND + 12), "paving")
    lawn = plot.difference(house.buffer(600, join_style="mitre")).difference(drive)
    for k, g in enumerate(_polys(lawn)):
        put(f"site__lawn__{k}", _ext(g, GROUND - 20, GROUND + 5), "lawn")
    # road outside
    rw = s.road_width
    road = {"bottom": sbox(ox - 3000, oy - rw, ox + s.width + 3000, oy),
            "top": sbox(ox - 3000, oy + s.depth, ox + s.width + 3000, oy + s.depth + rw),
            "left": sbox(ox - rw, oy - 3000, ox, oy + s.depth + 3000),
            "right": sbox(ox + s.width, oy - 3000, ox + s.width + rw, oy + s.depth + 3000)}[side]
    put("site__road", _ext(road, GROUND - 120, GROUND - 100), "road")
    # compound wall with a gate opening and two gate posts
    ring = plot.difference(inner)
    gap = sbox(gc - gate_w / 2, oy - 10, gc + gate_w / 2, oy + T + 10) if side == "bottom" else \
        sbox(gc - gate_w / 2, oy + s.depth - T - 10, gc + gate_w / 2, oy + s.depth + 10) if side == "top" else \
        sbox(ox - 10, gc - gate_w / 2, ox + T + 10, gc + gate_w / 2) if side == "left" else \
        sbox(ox + s.width - T - 10, gc - gate_w / 2, ox + s.width + 10, gc + gate_w / 2)
    for k, g in enumerate(_polys(ring.difference(gap))):
        put(f"site__compound__{k}", _ext(g, GROUND, GROUND + 1500), "compound")
    gx0, gy0, gx1, gy1 = gap.bounds
    posts = ([(gx0 - 175, (gy0 + gy1) / 2), (gx1 + 175, (gy0 + gy1) / 2)] if horiz
             else [((gx0 + gx1) / 2, gy0 - 175), ((gx0 + gx1) / 2, gy1 + 175)])
    for k, (px, py) in enumerate(posts):
        put(f"site__gatepost__{k}", _ext(sbox(px - 175, py - 175, px + 175, py + 175), GROUND, GROUND + 1800), "compound")
    # the gate: two leaves standing open into the plot
    for k, (px, py) in enumerate(posts):
        sgn = 1 if k == 0 else -1
        L = gate_w / 2 - 50
        if horiz:
            inward = 1 if side == "bottom" else -1
            a, z = (px + sgn * 175, py), (px + sgn * 175 + sgn * L * 0.5, py + inward * L * 0.86)
        else:
            inward = 1 if side == "left" else -1
            a, z = (px, py + sgn * 175), (px + inward * L * 0.86, py + sgn * 175 + sgn * L * 0.5)
        from .build3d import _box_on_wall

        d = vec.unit(vec.sub(z, a))
        L_ = vec.dist(a, z)
        # a steel gate leaf: frame, a mid rail and vertical bars you can see through
        parts = [_box_on_wall(a, d, 0, L_, GROUND + 100, GROUND + 160, 50),
                 _box_on_wall(a, d, 0, L_, GROUND + 1440, GROUND + 1500, 50),
                 _box_on_wall(a, d, 0, L_, GROUND + 760, GROUND + 800, 40),
                 _box_on_wall(a, d, 0, 60, GROUND + 100, GROUND + 1500, 50),
                 _box_on_wall(a, d, L_ - 60, L_, GROUND + 100, GROUND + 1500, 50)]
        nbars = max(3, int(L_ / 130))
        for i in range(1, nbars):
            s_ = L_ * i / nbars
            parts.append(_box_on_wall(a, d, s_ - 12, s_ + 12, GROUND + 160, GROUND + 1440, 24))
        put(f"site__gate__{k}", trimesh.util.concatenate(parts), "gate")
    # trees and shrubs in the open ground
    free = inner.difference(house.buffer(1800)).difference(drive.buffer(900))
    spots = []
    x0, y0, x1, y1 = inner.bounds
    for fx, fy in ((0.12, 0.9), (0.88, 0.9), (0.5, 0.94), (0.06, 0.55), (0.94, 0.55), (0.08, 0.12)):
        p = (x0 + (x1 - x0) * fx, y0 + (y1 - y0) * fy)
        from shapely.geometry import Point

        if free.contains(Point(p).buffer(900)) and all(math.dist(p, q) > 3000 for q in spots):
            spots.append(p)
    for k, (px, py) in enumerate(spots[:5]):
        trunk = trimesh.creation.cylinder(radius=0.12, height=2.4, sections=10)
        put(f"site__tree__{k}__trunk", _at(trunk, px, py, GROUND + 1200), "trunk")
        crown = trimesh.creation.icosphere(subdivisions=2, radius=1.5)
        crown.apply_scale([1, 1, 0.8])
        put(f"site__tree__{k}__crown", _at(crown, px, py, GROUND + 3300), "leaf")
    # a row of shrubs inside the front wall
    fl = (x1 - x0) if horiz else (y1 - y0)
    for k in range(int(fl // 1600)):
        if horiz:
            px = x0 + 800 + k * 1600
            py = (y0 + 500) if side == "bottom" else (y1 - 500)
        else:
            py = y0 + 800 + k * 1600
            px = (x0 + 500) if side == "left" else (x1 - 500)
        from shapely.geometry import Point

        if not free.contains(Point(px, py)):
            continue
        bush = trimesh.creation.icosphere(subdivisions=1, radius=0.45)
        put(f"site__shrub__{k}", _at(bush, px, py, GROUND + 350), "shrub")
