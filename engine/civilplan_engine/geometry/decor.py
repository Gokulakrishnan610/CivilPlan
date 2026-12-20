# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""What a photographer would find that a floor plan doesn't show: skirting, false ceilings with cove light,
downlights, curtains, rugs, wall art, the street and the neighbours.

Only for Blender renders: none of this is in the model, the estimate or any export.
Node names: decor__*, ceiling__* (hidden in cut-away views), ctx__* (surroundings), ctx__across__* (houses
opposite, left out of outside views because the camera stands there).
"""

from __future__ import annotations

import io
import math
import zlib

import numpy as np
import trimesh
from shapely.affinity import affine_transform
from shapely.geometry import LineString, Point, Polygon, box as sbox
from shapely.ops import unary_union

from ..assets import materials as M
from ..cbr import levels as LV
from ..cbr.models import Building
from . import vec
from .exterior import GROUND, _ext, _polys, level_footprint
from .layout import footprint, inner_polygon, opening_frame, rooms_beside, wall_poly, walls_union

SOFT = ("bedroom", "living", "dining", "study")  # rooms with curtains and a false ceiling
CURTAIN = {"warm_modern": (0.72, 0.62, 0.50), "classic_indian": (0.62, 0.30, 0.20), "minimal_white": (0.80, 0.80, 0.78),
           "dark_contemporary": (0.20, 0.27, 0.25)}
RUG = {"warm_modern": (0.66, 0.58, 0.48), "classic_indian": (0.45, 0.14, 0.12), "minimal_white": (0.72, 0.72, 0.70),
       "dark_contemporary": (0.25, 0.25, 0.26)}
ART = [(0.72, 0.42, 0.28), (0.24, 0.36, 0.40), (0.52, 0.50, 0.36), (0.36, 0.28, 0.36)]


def _paint(mesh, mat):
    mesh.visual = trimesh.visual.TextureVisuals(material=mat)
    return mesh


def _ring(inner: Polygon, w: float):
    return inner.difference(inner.buffer(-w, join_style="mitre"))


def _curtain(p0, p1, z0, z1, n, folds: int) -> trimesh.Trimesh:
    """A pleated panel from p0 to p1 (plan mm), bulging along n."""
    k = folds * 8
    t = np.linspace(0, 1, k + 1)
    wave = 38 * np.sin(t * folds * 2 * math.pi)
    xy = np.outer(1 - t, p0) + np.outer(t, p1) + np.outer(wave, n)
    rows = []
    for z, gather in ((z0, 1.0), ((z0 + z1) / 2, 0.92), (z1, 1.0)):
        mid = (np.asarray(p0) + np.asarray(p1)) / 2
        q = mid + (xy - mid) * gather
        rows.append(np.column_stack([q, np.full(len(q), z)]))
    V = np.vstack(rows) * 0.001
    m = k + 1
    F = [f for r in range(2) for i in range(k)
         for f in ([r * m + i, r * m + i + 1, (r + 1) * m + i + 1], [r * m + i, (r + 1) * m + i + 1, (r + 1) * m + i])]
    mesh = trimesh.Trimesh(vertices=np.column_stack([V[:, 0], V[:, 2], -V[:, 1]]), faces=F, process=False)
    return mesh


def interior(b: Building, mats, add) -> dict:
    """Adds interior dressing; returns extras for Blender: ceiling fans [x, y, z] in metres (z-up)."""
    st = b.finishes.style
    skirt = mats.flat("decor_skirting", (0.86, 0.85, 0.82), 0.4, 0)
    board = mats.flat("decor_falseceiling", (0.95, 0.95, 0.94), 0.9, 0)
    cove = mats.flat("emit_cove", (1.0, 0.95, 0.88), 0.5, 0)
    spot = mats.flat("emit_spot", (1.0, 0.96, 0.90), 0.5, 0)
    cloth = mats.flat("decor_curtain", CURTAIN.get(st, CURTAIN["warm_modern"]), 0.95, 0)
    sheer = mats.flat("decor_sheer", (0.93, 0.93, 0.91), 0.9, 0)
    rod = mats.flat("decor_rod", (0.20, 0.18, 0.16), 0.35, 0.8)
    rug_m = mats.flat("decor_rug", RUG.get(st, RUG["warm_modern"]), 1.0, 0)
    fans = []
    for lid in LV.level_ids(b):
        v = LV.level_view(b, lid)
        z = LV.get_level(b, lid).elevation
        put = lambda name, mesh, mat, _z=z: add(name, _paint(mesh, mat), _z)  # noqa: E731
        walls = walls_union(v)
        ceil = min((w.height for w in v.walls), default=b.settings.wall_height)
        doors = [wall_poly(f[0], o.offset - o.width / 2, o.offset + o.width / 2, 60)
                 for o in v.openings if o.kind != "window" and (f := opening_frame(v, o))]
        doors = unary_union(doors) if doors else Polygon()
        windows = [o for o in v.openings if o.kind == "window" and opening_frame(v, o)]
        stairs = unary_union([footprint(s.position, (s.width + 100, s.length + 100, 0), s.rotation) for s in v.stairs]) \
            if v.stairs else Polygon()
        for r in v.rooms:
            kind = M.room_kind(r.name)
            inner = inner_polygon(v, r, walls)
            if inner.is_empty or inner.area < 2e6 or kind == "balcony" or "stair" in r.name.lower():
                continue
            items = [f for f in v.furniture if f.room_id == r.id]
            if kind != "toilet":
                for k, g in enumerate(_polys(_ring(inner, 14).difference(doors))):
                    put(f"decor__skirt__{r.id}__{k}", _ext(g, 10, 95), skirt)
            minx, miny, maxx, maxy = inner.bounds
            if kind in SOFT and min(maxx - minx, maxy - miny) > 2300 and stairs.disjoint(inner):
                for k, g in enumerate(_polys(_ring(inner, 420))):
                    put(f"ceiling__{r.id}__false{k}", _ext(g, ceil - 130, ceil - 10), board)
                glow = inner.buffer(-425, join_style="mitre")
                for k, g in enumerate(_polys(glow.difference(glow.buffer(-30, join_style="mitre")))):
                    put(f"ceiling__{r.id}__cove{k}", _ext(g, ceil - 60, ceil - 30), cove)
                path = inner.buffer(-210, join_style="mitre")
                if path.geom_type == "Polygon" and not path.is_empty:
                    L = path.exterior.length
                    n = max(4, int(L / 1500))
                    for k in range(n):
                        p = path.exterior.interpolate(L * (k + 0.5) / n)
                        put(f"ceiling__{r.id}__spot{k}", _ext(p.buffer(45, 8), ceil - 133, ceil - 128), spot)
                c = inner.centroid
                if inner.contains(c.buffer(800)):
                    fans.append([c.x / 1000, c.y / 1000, (z + ceil - 10) / 1000])
            if kind in SOFT:
                _rugs(inner, items, doors, put, r, rug_m)
                _pillows(b, items, put, mats)
                _art(inner, items, windows, v, put, r, rod, mats)
        for o in windows:
            w, d, n, c = opening_frame(v, o)
            left, right = rooms_beside(v, o)
            room, side = (left, 1) if left is not None else (right, -1)
            if room is None or (left is not None and right is not None) or M.room_kind(room.name) not in SOFT or o.height < 700:
                continue
            inner = inner_polygon(v, room, walls)
            nn = vec.mul(n, side)
            face = vec.add(c, vec.mul(nn, w.thickness / 2 + 125))
            near = wall_poly(w, o.offset - o.width / 2 - 350, o.offset + o.width / 2 + 350, 200)
            blocked = any(near.intersects(footprint(f.position, f.size, f.rotation)) for f in v.furniture)
            top = min(ceil - 150, o.sill + o.height + 160)
            z0 = o.sill - 180 if blocked else 30
            half = o.width / 2
            for s in (-1, 1):
                a, e = vec.add(face, vec.mul(d, s * (half - 90))), vec.add(face, vec.mul(d, s * (half + 260)))
                if not inner.contains(Point(e)):
                    e = vec.add(face, vec.mul(d, s * (half - 20)))
                    a = vec.add(face, vec.mul(d, s * (half - 260)))
                if inner.contains(Point(e)):
                    put(f"decor__curtain__{o.id}{s}", _curtain(a, e, z0, top, nn, 4), cloth)
            back = vec.add(c, vec.mul(nn, w.thickness / 2 + 60))
            put(f"decor__sheer__{o.id}", _curtain(vec.add(back, vec.mul(d, -half)), vec.add(back, vec.mul(d, half)), z0, top,
                                                  vec.mul(nn, 0.35), max(6, int(o.width / 130))), sheer)
            line = LineString([vec.add(face, vec.mul(d, -half - 320)), vec.add(face, vec.mul(d, half + 320))]).intersection(inner)
            if not line.is_empty and line.geom_type == "LineString":
                put(f"decor__rod__{o.id}", _ext(line.buffer(13), top, top + 26), rod)
    return {"fans": fans}


def _rugs(inner, items, doors, put, r, rug_m):
    for f in items:
        a = math.radians(f.rotation)
        if f.asset == "coffee_table":
            p, size = f.position, (f.size[0] + 1300, f.size[1] + 1200, 0)
        elif f.asset.startswith("bed"):
            d = 350
            p, size = (f.position[0] - d * math.sin(a), f.position[1] + d * math.cos(a)), (f.size[0] + 1100, f.size[1] * 0.75, 0)
        else:
            continue
        shape = footprint(p, size, f.rotation).intersection(inner.buffer(-60)).difference(doors.buffer(250))
        for k, g in enumerate(_polys(shape)[:1]):
            put(f"decor__rug__{r.id}__{f.id}{k}", _ext(g.buffer(-30).buffer(30), 10, 24), rug_m)


PILLOW = {"warm_modern": (0.56, 0.36, 0.26), "classic_indian": (0.20, 0.38, 0.36), "minimal_white": (0.35, 0.42, 0.45),
          "dark_contemporary": (0.72, 0.52, 0.24)}


def _pillows(b, items, put, mats):
    mat = mats.flat("decor_pillow", PILLOW.get(b.finishes.style, PILLOW["warm_modern"]), 0.95, 0)
    for f in items:
        if not f.asset.startswith("sofa"):
            continue
        for s in (-1, 1):
            m = trimesh.creation.box(extents=[0.44, 0.13, 0.42])
            m.apply_transform(trimesh.transformations.rotation_matrix(math.radians(22), [1, 0, 0]))
            m.apply_transform(trimesh.transformations.rotation_matrix(math.radians(-18 * s), [0, 0, 1]))
            m.apply_translation([s * (f.size[0] / 2 - 430) / 1000, (-f.size[1] / 2 + 440) / 1000, 0.64])
            m.apply_transform(trimesh.transformations.rotation_matrix(math.radians(f.rotation), [0, 0, 1]))
            m.apply_translation([f.position[0] / 1000, f.position[1] / 1000, 0])
            m.apply_transform(trimesh.transformations.rotation_matrix(-math.pi / 2, [1, 0, 0]))
            put(f"decor__pillow__{f.id}{s}", m, mat)


def _art(inner, items, windows, v, put, r, rod, mats):
    for f in items:
        if not f.asset.startswith(("sofa", "bed")):
            continue
        a = math.radians(f.rotation)
        back = (f.position[0] + f.size[1] / 2 * math.sin(a), f.position[1] - f.size[1] / 2 * math.cos(a))
        wall = inner.exterior
        s = wall.project(Point(back))
        q = wall.interpolate(s)
        if q.distance(Point(back)) > 350:
            continue
        near = Point(q.x, q.y).buffer(1100)
        if any(near.intersects(Point(opening_frame(v, o)[3]).buffer(o.width / 2)) for o in v.openings if opening_frame(v, o)):
            continue
        u = (math.cos(a), math.sin(a))
        n = (-math.sin(a), math.cos(a))
        seed = zlib.crc32(f.id.encode())
        n_pics = 2 if f.size[0] > 1500 else 1
        z = 1750 if f.asset.startswith("bed") else 1650
        for i in range(n_pics):
            off = (i - (n_pics - 1) / 2) * 640
            cx, cy = q.x + u[0] * off, q.y + u[1] * off

            def slab(hw, t0, t1, z0, z1):
                pts = [(cx + u[0] * x + n[0] * t, cy + u[1] * x + n[1] * t)  # noqa: B023
                       for x, t in ((-hw, t0), (hw, t0), (hw, t1), (-hw, t1))]
                return _ext(Polygon(pts), z0, z1)

            k = (seed + i) % len(ART)
            put(f"decor__frame__{f.id}{i}", slab(270, 2, 26, z - 370, z + 370), rod)
            put(f"decor__mat__{f.id}{i}", slab(250, 24, 29, z - 350, z + 350), mats.flat("decor_mat", (0.93, 0.92, 0.89), 0.8, 0))
            put(f"decor__art__{f.id}{i}", slab(180, 27, 31, z - 270, z + 270), mats.flat(f"decor_art{k}", ART[k], 0.7, 0))


# ---- the street ------------------------------------------------------------------------------


def _house(add, name, rect, floors, wall, trim, glass, flip_gap=2600.0):
    """A plain neighbouring house: storeys, window bays with frames and sunshades, parapet, water tank."""
    x0, y0, x1, y1 = rect
    g, h = GROUND - 100, 3100
    top = g + 450 + floors * h
    add(f"{name}__body", _ext(sbox(*rect), g, top), wall)
    for f in range(1, floors + 1):
        z = g + 450 + f * h
        add(f"{name}__band{f}", _ext(sbox(x0 - 90, y0 - 90, x1 + 90, y1 + 90), z - 160, z), trim)
    add(f"{name}__parapet", _ext(sbox(*rect).difference(sbox(x0 + 150, y0 + 150, x1 - 150, y1 - 150)), top, top + 950), wall)
    add(f"{name}__plinth", _ext(sbox(x0 - 40, y0 - 40, x1 + 40, y1 + 40), g, g + 450), trim)
    add(f"{name}__stairhead", _ext(sbox(x0 + 400, y1 - 3200, x0 + 3200, y1 - 400), top, top + 2500), wall)
    add(f"{name}__tank", _ext(Point(x1 - 1800, y1 - 1800).buffer(650, 16), top + 300, top + 1700), trim)
    for f in range(floors):
        z = g + 450 + f * h + 900
        for horiz, lo, hi, faces in ((True, x0, x1, (y0, y1)), (False, y0, y1, (x0, x1))):
            n = max(1, int((hi - lo) / flip_gap))
            for k in range(n):
                c = lo + (hi - lo) * (k + 0.5) / n
                for face in faces:
                    out = -1 if face in (x0, y0) else 1
                    R = (lambda a, t0, t1: sbox(c - a, min(face + out * t0, face + out * t1), c + a, max(face + out * t0, face + out * t1))) \
                        if horiz else \
                        (lambda a, t0, t1: sbox(min(face + out * t0, face + out * t1), c - a, max(face + out * t0, face + out * t1), c + a))
                    tag = f"{name}__{f}{int(horiz)}{k}{'a' if out < 0 else 'b'}"
                    add(tag + "f", _ext(R(720, -20, 45), z - 60, z + 1410), trim)
                    add(tag + "g", _ext(R(640, -10, 55), z + 20, z + 1330), glass)
                    add(tag + "m", _ext(R(25, -10, 62), z + 20, z + 1330), trim)
                    add(tag + "c", _ext(R(850, -20, 450), z + 1480, z + 1560), wall)


def context(b: Building, mats, add) -> None:
    """Ground, street and neighbouring houses. Everything is laid out with the road at the bottom,
    then turned to the side the road is really on."""
    grass = mats.flat("ctx_ground", (0.30, 0.36, 0.18), 1.0, 0)
    ids = LV.level_ids(b)
    s = b.site
    if s is None or not b.finishes.landscape:
        foot = level_footprint(LV.level_view(b, ids[0]))
        c = foot.centroid if foot is not None else Point(0, 0)
        z = -b.settings.slab_thickness - 10
        add("ctx__ground", _paint(_ext(Point(c.x, c.y).buffer(150000, 48), z - 50, z), grass), 0)
        return
    side = s.road_sides[0] if s.road_sides else "bottom"
    W, D = (s.width, s.depth) if side in ("bottom", "top") else (s.depth, s.width)
    ox, oy = s.origin
    # (u along the road, v into the plot) → plan
    T = {"bottom": [1, 0, 0, 1, ox, oy], "top": [1, 0, 0, -1, ox, oy + s.depth],
         "left": [0, 1, 1, 0, ox, oy], "right": [0, -1, 1, 0, ox + s.width, oy]}[side]
    asphalt = mats.flat("site_road", (0.2, 0.2, 0.21), 0.9, 0)
    kerb = mats.flat("ctx_kerb", (0.62, 0.60, 0.56), 0.9, 0)
    paint = mats.flat("ctx_line", (0.85, 0.85, 0.82), 0.7, 0)
    glass = mats.flat("ctx_window", (0.05, 0.07, 0.09), 0.08, 0)
    walls = [mats.flat(f"ctx_wall{i}", c, 0.9, 0) for i, c in enumerate(
        ((0.86, 0.80, 0.68), (0.78, 0.80, 0.80), (0.84, 0.66, 0.52), (0.90, 0.88, 0.82)))]
    trims = [mats.flat(f"ctx_trim{i}", c, 0.8, 0) for i, c in enumerate(((0.40, 0.28, 0.22), (0.30, 0.32, 0.35), (0.92, 0.91, 0.88)))]
    n = [0]

    def put(name, poly, z0, z1, mat):
        for g in _polys(affine_transform(poly, T)):
            n[0] += 1
            add(f"ctx__{name}__{n[0]}", _paint(_ext(g, z0, z1), mat), 0)

    rw = s.road_width
    z = GROUND - 100
    # ground with the plot left out (its lawn and paving are already there)
    c = affine_transform(Point(W / 2, D / 2).buffer(160000, 48), [1, 0, 0, 1, 0, 0])
    put("ground", c.difference(sbox(0, 0, W, D)).difference(sbox(-160000, -rw, W + 160000, 0)), GROUND - 160, GROUND - 60, grass)
    put("road", sbox(-120000, -rw, W + 120000, 0), z - 60, z - 4, asphalt)
    for v0 in (-rw - 150,):
        put("kerb", sbox(-120000, v0, W + 120000, v0 + 150), z - 60, GROUND + 20, kerb)
    put("path", sbox(-120000, -rw - 1500, W + 120000, -rw - 150), z - 60, GROUND + 10, kerb)
    put("kerb", sbox(-120000, -150, 0, 0), z - 60, GROUND + 20, kerb)
    put("kerb", sbox(W, -150, W + 120000, 0), z - 60, GROUND + 20, kerb)
    for u in range(-60000, int(W) + 60000, 6000):
        put("line", sbox(u, -rw / 2 - 60, u + 3000, -rw / 2 + 60), z - 4, z - 1, paint)

    def house(tag, rect, floors, k):
        def put_mesh(name, mesh, mat):
            add(f"ctx__{name}", _paint(mesh, mat), 0)

        g = affine_transform(sbox(*rect), T).bounds
        _house(put_mesh, tag, g, floors, walls[k % 4], trims[k % 3], glass)

    def compound(u0, u1, k):
        ring = sbox(u0, 0, u1, D).difference(sbox(u0 + 200, 200, u1 - 200, D - 200)).difference(sbox((u0 + u1) / 2 - 1600, -1, (u0 + u1) / 2 + 1600, 300))
        put("wall", ring, GROUND - 60, GROUND + 1350, walls[k % 4])

    for i, sgn in enumerate((-1, 1, -1, 1)):
        gap = 400 + (i // 2) * (W + 400)
        u0, u1 = (W + gap, W + gap + W) if sgn > 0 else (-gap - W, -gap)
        compound(u0, u1, i + 1)
        house(f"next{i}", (u0 + 1500, 3800 + i * 500, u1 - 1500, D - 2500), 1 + (i + 1) % 2, i)
    for i in range(-2, 3):  # behind, and across the road
        u0 = i * (W + 800)
        house(f"behind{i}", (u0 + 1200, D + 2500, u0 + W - 1200, D + 2500 + D * 0.65), 1 + (i % 2), i + 3)
        house(f"across__{i}", (u0 + 1200, -rw - 5500 - D * 0.6, u0 + W - 1200, -rw - 5500), 1 + ((i + 1) % 2), i + 1)


def tree_spots(b: Building) -> list[list[float]]:
    """Street and background trees, [x, y, z, height] in metres (z-up)."""
    s = b.site
    rng = np.random.default_rng(7)
    out = []
    if s is None or not b.finishes.landscape:
        foot = level_footprint(LV.level_view(b, LV.level_ids(b)[0]))
        if foot is None:
            return []
        x0, y0, x1, y1 = foot.bounds
        r = max(x1 - x0, y1 - y0) / 2000
        cx, cy = (x0 + x1) / 2000, (y0 + y1) / 2000
        for k in range(14):  # a loose arc behind the house (the cameras look from -y)
            a = math.pi * (k / 13)
            q = r + rng.uniform(9, 22)
            out.append([cx + math.cos(a) * q, cy + math.sin(a) * q, -b.settings.slab_thickness / 1000, rng.uniform(5, 8.5)])
        return out
    side = s.road_sides[0] if s.road_sides else "bottom"
    W, D = (s.width, s.depth) if side in ("bottom", "top") else (s.depth, s.width)
    ox, oy = s.origin
    f = {"bottom": lambda u, v: (ox + u, oy + v), "top": lambda u, v: (ox + u, oy + s.depth - v),
         "left": lambda u, v: (ox + v, oy + u), "right": lambda u, v: (ox + s.width - v, oy + u)}[side]
    spots = [(-1400, 1600), (W + W + 2200, 1500), (-W - 1800, 1800), (-W * 0.55, D + 700), (W * 0.25, D + 1300), (W * 0.8, D + 1500),
             (W * 1.5, D + 900), (-W * 1.6, D * 0.6), (W * 2.7, D * 0.4), (-W * 2.6, 1700), (W * 3.3, 1500)]
    spots += [(u, D * 2.1 + rng.uniform(0, 5000)) for u in np.linspace(-W * 4, W * 5, 14)]
    for u, v in spots:
        x, y = f(u, v)
        out.append([x / 1000, y / 1000, (GROUND - 60) / 1000, float(rng.uniform(5.0, 8.0))])
    return out


def export_render_glb(b: Building, q=None) -> tuple[bytes, dict]:
    """The model dressed for a Blender render, and what Blender adds itself (fans, trees)."""
    from .build3d import Mats, Quality, build_scene

    q = q or Quality()
    scene = build_scene(b, q)
    mats = Mats(b.finishes.style, q, facade=b.finishes.facade)

    def add(name, mesh, z):
        if z:
            mesh.apply_translation([0, z * 0.001, 0])
        scene.add_geometry(mesh, node_name=name, geom_name=name)

    extra = interior(b, mats, add)
    context(b, mats, add)
    extra["trees"] = tree_spots(b)
    buf = io.BytesIO()
    scene.export(buf, file_type="glb")
    return buf.getvalue(), extra
