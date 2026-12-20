# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Geometry kernel: CBR building → 3D scene (glTF/GLB).

Walls are split into boxes around their openings (solid piers, sill and
lintel parts) instead of boolean cuts: exact, fast and never fails on a house.
Each wall box is also split down its middle, so each face can carry the paint
of the room it faces. Plan (x, y) in mm maps to glTF (x, height, -y) in metres.

Node names encode what each mesh is, so the viewer can select and toggle:
  wall__<id>__<k>, door__<id>__<part>, window__<id>__<part>, furn__<id>__<mat>,
  floor__<room id>, ceiling__<room id>, slab__<k>
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image
from shapely.geometry import Polygon
from shapely.ops import unary_union
from trimesh.visual.material import PBRMaterial

from ..assets import materials as M
from ..assets.library import ASSETS, build_parts
from ..cbr.models import Building, Furniture, Opening, Stair, Wall
from . import vec
from .layout import inner_polygon, room_at, walls_union

MM = 0.001
# plan XY + extrude Z  →  glTF X, Y-up, -Z
TO_YUP = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], dtype=float)

FIXED = {
    "slab": ((0.55, 0.55, 0.53), 0.9, 0.0),
    "ceiling": ((0.97, 0.97, 0.96), 0.9, 0.0),
    "door": ((0.55, 0.36, 0.22), 0.6, 0.0),
    "door_frame": ((0.36, 0.24, 0.15), 0.6, 0.0),
    "window_frame": ((0.74, 0.76, 0.78), 0.4, 0.3),
}
EXTERIOR = {"warm_modern": "paint_ivory", "classic_indian": "paint_terracotta", "minimal_white": "paint_white",
            "dark_contemporary": "paint_greige"}


@dataclass
class Quality:
    texture_px: int = 1024
    segments: int = 12
    asset_dir: Path | None = None  # user GLBs that replace core assets: <asset id>.glb


@dataclass
class Mats:
    style: str
    q: Quality
    cache: dict = field(default_factory=dict)
    facade: str | None = None

    def flat(self, key: str, rgb, rough, metal, alpha: float = 1.0) -> PBRMaterial:
        k = ("flat", key)
        if k not in self.cache:
            self.cache[k] = PBRMaterial(
                name=key,
                # our colours are screen (sRGB) values; glTF factors are linear light
                baseColorFactor=[round(c ** 2.2 * 255) for c in rgb] + [int(alpha * 255)],
                metallicFactor=float(metal),
                roughnessFactor=float(rough),
                alphaMode="BLEND" if alpha < 1 else "OPAQUE",
                doubleSided=alpha < 1,
            )
        return self.cache[k]

    def named(self, key: str) -> PBRMaterial:
        if key == "glass":
            return self.flat("glass", (0.62, 0.80, 0.92), 0.05, 0.0, alpha=0.28)
        if key == "window_frame" and self.facade in M.FACADES:
            c, r = M.FACADES[self.facade]["frame"]
            return self.flat("facade_frame", c, r, 0.2)
        if key in FIXED:
            return self.flat(key, *FIXED[key])
        rgb, rough, metal = M.object_material(self.style, key)
        return self.flat(f"{self.style}:{key}", rgb, rough, metal)

    def surface(self, sid: str) -> tuple[PBRMaterial, float | None]:
        """Material for a floor/wall surface and the metres one texture repeat covers."""
        if sid == "facade:wall" and self.facade in M.FACADES:
            c, r = M.FACADES[self.facade]["wall"]
            return self.flat("facade_wall", c, r, 0), None
        k = ("surf", sid)
        if k not in self.cache:
            spec = M.SURFACES.get(sid) or M.SURFACES["paint_white"]
            # floors are textured; walls have no UVs, so paints and wall tiles stay flat colours
            tex = M.texture_png(sid, self.q.texture_px) if sid in M.FLOOR_CHOICES else None
            if tex:
                img = Image.open(io.BytesIO(tex[0]))
                mat = PBRMaterial(name=sid, baseColorTexture=img, baseColorFactor=[255, 255, 255, 255],
                                  metallicFactor=0.0, roughnessFactor=float(spec["rough"]))
                self.cache[k] = (mat, tex[1])
            else:
                self.cache[k] = (self.flat(sid, spec["rgb"], spec["rough"], 0.0), None)
        return self.cache[k]


def _set(mesh: trimesh.Trimesh, mat: PBRMaterial, uv_unit: float | None = None) -> trimesh.Trimesh:
    if uv_unit:
        v = mesh.vertices  # glTF space, metres: floor plane is x, -z
        uv = np.column_stack([v[:, 0] / uv_unit, -v[:, 2] / uv_unit])
        mesh.visual = trimesh.visual.TextureVisuals(uv=uv, material=mat)
    else:
        mesh.visual = trimesh.visual.TextureVisuals(material=mat)
    return mesh


def _box_on_wall(a: vec.Point, d: vec.Point, s0: float, s1: float, z0: float, z1: float, t: float,
                 n_off: float = 0.0) -> trimesh.Trimesh:
    """Box aligned to direction d: s0..s1 along d (mm from a), z0..z1 high, t thick,
    centred n_off to the left of the line."""
    L, H = s1 - s0, z1 - z0
    box = trimesh.creation.box(extents=[max(L, 0.1) * MM, max(H, 0.1) * MM, max(t, 0.1) * MM])
    mid = vec.add(vec.add(a, vec.mul(d, (s0 + s1) / 2)), vec.mul(vec.perp(d), n_off))
    ang = math.atan2(d[1], d[0])  # plan angle; in Y-up space it's a rotation about +Y
    T = trimesh.transformations.rotation_matrix(ang, [0, 1, 0])
    T[:3, 3] = [mid[0] * MM, (z0 + z1) / 2 * MM, -mid[1] * MM]
    box.apply_transform(T)
    return box


def _end_extension(b: Building, w: Wall, P: vec.Point) -> float:
    """Extend a wall end that forms an L-corner by half the other wall's thickness."""
    ext = 0.0
    for o in b.walls:
        if o.id == w.id:
            continue
        if vec.dist(P, o.start) < 5 or vec.dist(P, o.end) < 5:
            if vec.angle_between_dirs(vec.sub(w.end, w.start), vec.sub(o.end, o.start)) > 30:
                ext = max(ext, o.thickness / 2 - 3)  # 3 mm short of the far face, so it never shows through
    return ext


def _junctions(b: Building, w: Wall, L: float) -> list[float]:
    """Stations along w where another wall meets or crosses it: paint may change there."""
    from shapely.geometry import LineString

    d = vec.unit(vec.sub(w.end, w.start))
    me = LineString([w.start, w.end])
    out = []
    for o in b.walls:
        if o.id == w.id:
            continue
        pts = []
        for P in (o.start, o.end):  # T-junction: the other wall ends on this one
            if vec.line_distance(P, w.start, d) < w.thickness / 2 + 5:
                pts.append(P)
        x = me.intersection(LineString([o.start, o.end]))  # X-junction: it passes through
        if x.geom_type == "Point":
            pts.append((x.x, x.y))
        for P in pts:
            s = vec.dot(vec.sub(P, w.start), d)
            if 1 < s < L - 1:
                out.append(s)
    return sorted(set(round(s, 1) for s in out))


def wall_parts(b: Building, w: Wall) -> list[tuple[float, float, float, float]]:
    """(s0, s1, z0, z1) solid pieces of a wall around its openings."""
    L = vec.dist(w.start, w.end)
    if L < 1:
        return []
    e0, e1 = _end_extension(b, w, w.start), _end_extension(b, w, w.end)
    ops = sorted((o for o in b.openings if o.wall_id == w.id), key=lambda o: o.offset)
    parts: list[tuple[float, float, float, float]] = []
    cursor = -e0
    for o in ops:
        o0 = max(0.0, o.offset - o.width / 2)
        o1 = min(L, o.offset + o.width / 2)
        if o1 <= o0:
            continue
        if o0 > cursor + 0.5:
            parts.append((cursor, o0, 0, w.height))
        sill = 0.0 if o.kind != "window" else min(o.sill, w.height)
        head = min(w.height, sill + o.height)
        if sill > 0.5:
            parts.append((o0, o1, 0, sill))
        if w.height - head > 0.5:
            parts.append((o0, o1, head, w.height))
        cursor = max(cursor, o1)
    if L + e1 > cursor + 0.5:
        parts.append((cursor, L + e1, 0, w.height))
    # split at T-junctions so each face can take the paint of the room it faces
    cuts = _junctions(b, w, L)
    out = []
    for s0, s1, z0, z1 in parts:
        edges = [s0] + [c for c in cuts if s0 + 1 < c < s1 - 1] + [s1]
        out += [(a, z, z0, z1) for a, z in zip(edges, edges[1:])]
    return out


def _paint_for(b: Building, mats: Mats, room) -> str:
    if room is None:
        return "facade:wall" if mats.facade in M.FACADES else EXTERIOR.get(mats.style, "paint_white")
    fin = b.finishes.rooms.get(room.id)
    if fin and fin.walls:
        return fin.walls
    return M.walls_for(mats.style, M.room_kind(room.name))


def wall_meshes(b: Building, w: Wall, mats: Mats) -> list[tuple[str, trimesh.Trimesh]]:
    d = vec.unit(vec.sub(w.end, w.start))
    n = vec.perp(d)
    out = []
    probe = w.thickness / 2 + 150
    for k, (s0, s1, z0, z1) in enumerate(wall_parts(b, w)):
        mid = vec.add(w.start, vec.mul(d, (max(s0, 0) + s1) / 2))
        for side, sign in (("l", 1), ("r", -1)):
            room = room_at(b, vec.add(mid, vec.mul(n, sign * probe)))
            mat, _ = mats.surface(_paint_for(b, mats, room))
            m = _box_on_wall(w.start, d, s0, s1, z0, z1, w.thickness / 2, n_off=sign * w.thickness / 4)
            out.append((f"wall__{w.id}__{k}{side}", _set(m, mat)))
    return out


def opening_meshes(b: Building, o: Opening, mats: Mats) -> list[tuple[str, trimesh.Trimesh]]:
    w = next((x for x in b.walls if x.id == o.wall_id), None)
    if w is None or o.kind == "void":
        return []
    d = vec.unit(vec.sub(w.end, w.start))
    n = vec.perp(d)
    o0, o1 = o.offset - o.width / 2, o.offset + o.width / 2
    fw = 50.0  # frame width
    F = mats.named
    out = []
    if o.kind == "door":
        top = o.height
        out += [
            (f"door__{o.id}__jamb0", _set(_box_on_wall(w.start, d, o0, o0 + fw, 0, top, w.thickness + 10), F("door_frame"))),
            (f"door__{o.id}__jamb1", _set(_box_on_wall(w.start, d, o1 - fw, o1, 0, top, w.thickness + 10), F("door_frame"))),
            (f"door__{o.id}__head", _set(_box_on_wall(w.start, d, o0, o1, top - fw, top, w.thickness + 10), F("door_frame"))),
        ]
        # Leaf shown open 90° on its swing side, hinged at its hinge jamb.
        side = 1 if o.swing == "left" else -1
        s_sign = 1 if o.hinge == "start" else -1
        leaf_w = o.width - 2 * fw - 10
        s_h = o0 + fw if o.hinge == "start" else o1 - fw
        hinge = vec.add(vec.add(w.start, vec.mul(d, s_h)), vec.mul(n, side * w.thickness / 2))
        nd = vec.mul(n, side)
        leaf = _box_on_wall(hinge, nd, 0, leaf_w, 5, top - fw - 5, 40, n_off=-s_sign * side * 20)
        out.append((f"door__{o.id}__leaf", _set(leaf, F("door"))))
    else:  # window
        z0, z1 = o.sill, o.sill + o.height
        t = w.thickness * 0.5
        wf = F("window_frame")
        out += [
            (f"window__{o.id}__f0", _set(_box_on_wall(w.start, d, o0, o0 + fw, z0, z1, t), wf)),
            (f"window__{o.id}__f1", _set(_box_on_wall(w.start, d, o1 - fw, o1, z0, z1, t), wf)),
            (f"window__{o.id}__f2", _set(_box_on_wall(w.start, d, o0, o1, z0, z0 + fw, t), wf)),
            (f"window__{o.id}__f3", _set(_box_on_wall(w.start, d, o0, o1, z1 - fw, z1, t), wf)),
            (f"window__{o.id}__mullion", _set(_box_on_wall(w.start, d, o.offset - 20, o.offset + 20, z0, z1, t), wf)),
            (f"window__{o.id}__glass", _set(_box_on_wall(w.start, d, o0 + fw, o1 - fw, z0 + fw, z1 - fw, 8), F("glass"))),
            (f"window__{o.id}__sill", _set(_box_on_wall(w.start, d, o0 - 50, o1 + 50, z0 - 30, z0, w.thickness + 60), wf)),
        ]
    return out


def _place(f: Furniture) -> np.ndarray:
    """Asset local (mm, z-up) → glTF (m, y-up)."""
    R = trimesh.transformations.rotation_matrix(math.radians(f.rotation), [0, 0, 1])
    R[:3, 3] = [f.position[0], f.position[1], 0]
    S = np.diag([MM, MM, MM, 1.0])
    return TO_YUP @ S @ R


def _override(q: Quality, f: Furniture) -> trimesh.Trimesh | None:
    """A user-supplied GLB for this asset, scaled into the item's footprint."""
    if q.asset_dir is None:
        return None
    p = q.asset_dir / f"{f.asset}.glb"
    if not p.is_file():
        return None
    try:
        sc = trimesh.load(p, file_type="glb", force="scene")
        mesh = sc.to_geometry() if hasattr(sc, "to_geometry") else sc.dump(concatenate=True)
    except Exception:
        return None
    # GLB is y-up metres; bring it to our z-up mm frame, fit to the footprint
    mesh.apply_transform(np.linalg.inv(TO_YUP))
    lo, hi = mesh.bounds
    ext = np.maximum(hi - lo, 1e-6)
    k = min(f.size[0] / ext[0], f.size[1] / ext[1], f.size[2] / ext[2])
    mesh.apply_translation([-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2]])
    mesh.apply_scale(k)
    return mesh


def furniture_meshes(f: Furniture, mats: Mats) -> list[tuple[str, trimesh.Trimesh]]:
    if f.asset not in ASSETS:
        return []
    T = _place(f)
    ov = _override(mats.q, f)
    if ov is not None:
        ov.apply_transform(T)
        return [(f"furn__{f.id}__model", ov)]
    by_mat: dict[str, list[trimesh.Trimesh]] = {}
    for _, mesh, key in build_parts(f.asset, f.size, mats.q.segments):
        by_mat.setdefault(key, []).append(mesh)
    out = []
    for key, meshes in by_mat.items():
        m = trimesh.util.concatenate(meshes)
        m.apply_transform(T)
        out.append((f"furn__{f.id}__{key}", _set(m, mats.named(key))))
    return out


def stair_meshes(b: Building, st: Stair, mats: Mats, rise_total: float | None = None) -> list[tuple[str, trimesh.Trimesh]]:
    """Solid steps rising along local +y to the floor above (or the ceiling on the top floor)."""
    if rise_total is None:
        rise_total = min((w.height for w in b.walls), default=b.settings.wall_height) + b.settings.slab_thickness
    from ..cbr.stairs import steps as stair_steps

    T = _place(Furniture(id=st.id, asset="", position=st.position, rotation=st.rotation, size=(st.width, st.length, 0)))
    steps = []
    for x0, y0, x1, y1, top in stair_steps(st, rise_total):
        box = trimesh.creation.box(extents=[x1 - x0, y1 - y0, top])
        box.apply_translation([(x0 + x1) / 2, (y0 + y1) / 2, top / 2])
        steps.append(box)
    m = trimesh.util.concatenate(steps)
    m.apply_transform(T)
    return [(f"stair__{st.id}__steps", _set(m, mats.named("wood")))]


def stair_hole(st: Stair) -> Polygon:
    """Where the floor above is left open over a flight (its top two-thirds plus headroom)."""
    from .layout import footprint

    return footprint(st.position, (st.width + 100, st.length + 100, 0), st.rotation)


def _extrude(poly: Polygon, z0: float, z1: float) -> trimesh.Trimesh:
    m = trimesh.creation.extrude_polygon(poly, height=(z1 - z0) * MM)
    m.apply_scale([MM, MM, 1])  # polygon is in mm, height already metres
    m.apply_translation([0, 0, z0 * MM])
    m.apply_transform(TO_YUP)
    return m


def floor_surface(b: Building, room) -> str:
    fin = b.finishes.rooms.get(room.id)
    if fin and fin.floor:
        return fin.floor
    return M.floor_for(b.finishes.style, M.room_kind(room.name))


def _level_scene(b: Building, mats: Mats, add, rise: float, holes: Polygon | None, roof: bool, lid: str) -> None:
    """One floor at elevation 0: walls, openings, furniture, stairs, floors, ceilings, its slab."""
    for w in b.walls:
        for name, m in wall_meshes(b, w, mats):
            add(name, m)
    for o in b.openings:
        for name, m in opening_meshes(b, o, mats):
            add(name, m)
    for f in b.furniture:
        for name, m in furniture_meshes(f, mats):
            add(name, m)
    for st in b.stairs:
        for name, m in stair_meshes(b, st, mats, rise):
            add(name, m)

    max_t = max((w.thickness for w in b.walls), default=230)
    s = b.settings
    walls = walls_union(b)
    room_polys = []
    ceil_h = min((w.height for w in b.walls), default=s.wall_height)
    for r in b.rooms:
        if len(r.polygon) < 3:
            continue
        poly = Polygon(r.polygon)
        if not poly.is_valid or poly.area <= 0:
            continue
        room_polys.append(poly)
        inner = inner_polygon(b, r, walls)
        if inner.is_empty:
            inner = poly
        # floor runs a little under the walls so there is never a crack
        floor = inner.buffer(20, join_style="mitre").intersection(poly)
        if holes is not None and not holes.is_empty:
            floor = floor.difference(holes)
        for k, g in enumerate(_polys(floor)):
            mat, unit = mats.surface(floor_surface(b, r))
            add(f"floor__{r.id}" + (f"__{k}" if k else ""), _set(_extrude(g, 0, 10), mat, unit))
        cut = inner
        for st in b.stairs:  # the ceiling is open above a flight going up
            cut = cut.difference(stair_hole(st))
        for k, g in enumerate(_polys(cut)):
            add(f"ceiling__{r.id}" + (f"__{k}" if k else ""), _set(_extrude(g, ceil_h - 10, ceil_h), mats.named("ceiling")))
    if room_polys:
        footprint = unary_union(room_polys).buffer(max_t / 2, join_style="mitre")
        slab = footprint.difference(holes) if holes is not None and not holes.is_empty else footprint
        for k, g in enumerate(_polys(slab)):
            add(f"slab__{lid}__{k}", _set(_extrude(g, -s.slab_thickness, 0), mats.named("slab")))
        if roof:
            for k, g in enumerate(_polys(footprint)):
                add(f"roof__{lid}__{k}", _set(_extrude(g, ceil_h, ceil_h + s.slab_thickness), mats.named("slab")))


def _polys(g) -> list[Polygon]:
    if g is None or g.is_empty:
        return []
    if g.geom_type == "Polygon":
        return [g] if g.area > 1 else []
    return [x for x in getattr(g, "geoms", []) if x.geom_type == "Polygon" and x.area > 1]


def build_scene(b: Building, q: Quality | None = None) -> trimesh.Scene:
    """Every floor, stacked at its elevation. The top floor gets a roof slab (the viewer hides
    roofs and ceilings in the cut-away view)."""
    from ..cbr.levels import level_ids, level_view

    q = q or Quality()
    mats = Mats(b.finishes.style, q, facade=b.finishes.facade)
    scene = trimesh.Scene()
    hip = (M.FACADES.get(b.finishes.facade or "") or {}).get("roof") == "hip"
    ids = level_ids(b)
    elev = {lv.id: lv.elevation for lv in b.levels}
    multi = len(ids) > 1
    for i, lid in enumerate(ids):
        v = level_view(b, lid)
        up = ids[i + 1] if i + 1 < len(ids) else None
        rise = (elev[up] - elev[lid]) if up else None
        below = level_view(b, ids[i - 1]) if i > 0 else None
        holes = unary_union([stair_hole(st) for st in below.stairs]) if below and below.stairs else None
        lift = trimesh.transformations.translation_matrix([0, elev[lid] * MM, 0])

        def add(name, mesh, _T=lift):
            if elev[lid]:
                mesh.apply_transform(_T)
            scene.add_geometry(mesh, node_name=name, geom_name=name)

        _level_scene(v, mats, add, rise, holes, roof=multi and up is None and not hip, lid=lid)

    from .exterior import facade_meshes, site_meshes

    def add_level(lid, name, mesh):
        if elev[lid]:
            mesh.apply_transform(trimesh.transformations.translation_matrix([0, elev[lid] * MM, 0]))
        scene.add_geometry(mesh, node_name=name, geom_name=name)

    facade_meshes(b, mats, lambda n, m: add_level(ids[-1], n, m), add_level)
    site_meshes(b, mats, lambda n, m: scene.add_geometry(m, node_name=n, geom_name=n))
    return scene


def export_glb(b: Building, q: Quality | None = None) -> bytes:
    scene = build_scene(b, q)
    if not scene.geometry:
        # An empty but valid GLB so the viewer can still load.
        scene.add_geometry(trimesh.creation.box(extents=[0.001] * 3), node_name="empty")
    buf = io.BytesIO()
    scene.export(buf, file_type="glb")
    return buf.getvalue()


def scene_stats(b: Building, q: Quality | None = None) -> dict:
    scene = build_scene(b, q)
    tris = sum(len(g.faces) for g in scene.geometry.values())
    return {"nodes": len(scene.geometry), "triangles": int(tris)}
