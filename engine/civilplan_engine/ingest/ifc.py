# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""IFC (2x3 / 4 / 4.3) → CBR with IfcOpenShell.

Files we wrote carry a "CivilPlan" property set: those values are used as they are.
Other files (Revit, ArchiCAD, BlenderBIM...) are read from their geometry:
  storeys   → floors (by elevation)
  walls     → the long axis of the wall's footprint in plan; thickness = its short side
              (or the material layer thickness), height = its vertical extent
  openings  → projected onto their wall: offset, width, sill, height; door / window from the
              element that fills them, an empty opening is an open doorway
  spaces    → room names (and the room outline, kept while walls re-derive rooms)
  stairs    → footprint, width, length, number of treads
  furniture / sanitary terminals → matched to the asset library by name
Curved walls come in as straight walls along their chord.
"""

from __future__ import annotations

import math
import uuid
from pathlib import Path

import numpy as np
from shapely.geometry import MultiPoint, Polygon
from shapely.ops import unary_union

from ..cbr.models import Building, Furniture, Level, Opening, Provenance, Room, SourceInfo, Stair, Wall
from ..geometry import vec


def _settings():
    import ifcopenshell.geom

    s = ifcopenshell.geom.settings()
    for key in ("use-world-coords", "USE_WORLD_COORDS"):
        try:
            s.set(key if "-" in key else getattr(s, key), True)
            break
        except Exception:
            continue
    return s


def _verts(shape) -> np.ndarray:
    v = np.asarray(shape.geometry.verts, dtype=float).reshape(-1, 3)
    return v * 1000.0  # geometry comes out in metres


def _pset(el) -> dict:
    import ifcopenshell.util.element as E

    return (E.get_psets(el) or {}).get("CivilPlan") or {}


def read_ifc(path: Path, name: str) -> Building:
    import ifcopenshell
    import ifcopenshell.geom
    import ifcopenshell.util.element as E

    f = ifcopenshell.open(str(path))
    st = _settings()
    shapes: dict[int, np.ndarray] = {}

    def geom(el) -> np.ndarray | None:
        if el.id() in shapes:
            return shapes[el.id()]
        try:
            sh = ifcopenshell.geom.create_shape(st, el)
            v = _verts(sh)
            faces = np.asarray(sh.geometry.faces, dtype=int).reshape(-1, 3)
            shapes[el.id()] = v
            shapes[-el.id()] = faces  # keep triangles for footprints
            return v
        except Exception:
            shapes[el.id()] = None
            return None

    import ifcopenshell.util.unit as U

    scale_mm = U.calculate_unit_scale(f) * 1000.0  # file length unit → mm

    b = Building(id=uuid.uuid4().hex[:12], name=name, source=SourceInfo(filename=path.name, kind="ifc"))
    b.levels = []
    storeys = sorted(f.by_type("IfcBuildingStorey"), key=lambda s: float(s.Elevation or 0))
    level_of: dict[int, str] = {}
    for i, s in enumerate(storeys):
        lid = "L0" if i == 0 else b.new_id("L")
        b.levels.append(Level(id=lid, name=(s.Name or s.LongName or f"Floor {i}").strip()[:40],
                              elevation=round(float(s.Elevation or 0) * scale_mm, 1)))
        level_of[s.id()] = lid
    if not b.levels:
        b.levels = [Level()]
    elev = {lv.id: lv.elevation for lv in b.levels}

    def level_for(el, z_min: float | None = None) -> str:
        cont = E.get_container(el) or E.get_aggregate(el)
        for _ in range(8):
            if cont is None or cont.id() in level_of:
                break
            cont = E.get_container(cont) or E.get_aggregate(cont)
        if cont is not None:
            return level_of[cont.id()]
        if z_min is not None:  # nearest storey at or below
            below = [lv for lv in b.levels if lv.elevation <= z_min + 50]
            return max(below, key=lambda lv: lv.elevation).id if below else b.levels[0].id
        return b.levels[0].id

    # ---- walls
    wall_els = f.by_type("IfcWall")  # includes IfcWallStandardCase
    wall_by_el: dict[int, Wall] = {}
    for el in wall_els:
        ps = _pset(el)
        v = None if ps.get("start_x") is not None else geom(el)
        if ps.get("start_x") is not None:
            lid = level_for(el)
            w = Wall(id=b.new_id("w"), level=lid, start=(ps["start_x"], ps["start_y"]), end=(ps["end_x"], ps["end_y"]),
                     thickness=ps["thickness"], height=ps["height"],
                     status={"geometry": "measured", "thickness": "measured", "height": "measured"},
                     provenance=Provenance(source="ifc", handles=[el.GlobalId]))
        else:
            if v is None or len(v) < 4:
                continue
            hull = MultiPoint([tuple(p) for p in v[:, :2]]).minimum_rotated_rectangle
            if hull.geom_type != "Polygon":
                continue
            c = list(hull.exterior.coords)[:4]
            e1, e2 = vec.dist(c[0], c[1]), vec.dist(c[1], c[2])
            if e1 >= e2:
                a, z, t = vec.lerp(c[0], c[3], 0.5), vec.lerp(c[1], c[2], 0.5), e2
            else:
                a, z, t = vec.lerp(c[0], c[1], 0.5), vec.lerp(c[3], c[2], 0.5), e1
            layer_t = _layer_thickness(el)
            if layer_t:
                t = layer_t * scale_mm
            zmin, zmax = float(v[:, 2].min()), float(v[:, 2].max())
            lid = level_for(el, zmin)
            w = Wall(id=b.new_id("w"), level=lid, start=(round(a[0], 1), round(a[1], 1)), end=(round(z[0], 1), round(z[1], 1)),
                     thickness=round(max(50.0, min(1000.0, t)), 1), height=round(max(500.0, zmax - zmin), 1),
                     status={"geometry": "measured", "thickness": "measured", "height": "measured"},
                     confidence=0.9, provenance=Provenance(source="ifc", handles=[el.GlobalId], note=el.Name))
        if vec.dist(w.start, w.end) < 100:
            continue
        b.walls.append(w)
        wall_by_el[el.id()] = w

    # ---- openings
    for el_id, w in wall_by_el.items():
        el = f.by_id(el_id)
        d = vec.unit(vec.sub(w.end, w.start))
        L = vec.dist(w.start, w.end)
        for rel in getattr(el, "HasOpenings", []) or []:
            op = rel.RelatedOpeningElement
            fills = [r.RelatedBuildingElement for r in (getattr(op, "HasFillings", []) or [])]
            fill = fills[0] if fills else None
            ps = _pset(fill) if fill is not None else _pset(op)
            kind = "door" if fill is not None and fill.is_a("IfcDoor") else \
                "window" if fill is not None and fill.is_a("IfcWindow") else "void"
            if ps.get("offset") is not None:
                o = Opening(id=b.new_id("o"), wall_id=w.id, kind=ps.get("kind", kind), offset=ps["offset"], width=ps["width"],
                            height=ps["height"], sill=ps.get("sill", 0.0), hinge=ps.get("hinge", "start"),
                            swing=ps.get("swing", "left"),
                            status={"width": "measured", "height": "measured", "sill": "measured",
                                    "swing": "measured" if ps.get("swing") else "inferred"},
                            provenance=Provenance(source="ifc", handles=[op.GlobalId]))
            else:
                v = geom(op)
                if v is None and fill is not None:
                    v = geom(fill)
                if v is None:
                    continue
                s = (v[:, :2] - np.array(w.start)) @ np.array(d)
                s0, s1 = max(0.0, float(s.min())), min(L, float(s.max()))
                if s1 - s0 < 200:
                    continue
                zmin, zmax = float(v[:, 2].min()), float(v[:, 2].max())
                base = elev.get(w.level, 0.0)
                sill = max(0.0, zmin - base)
                if kind == "void" and sill > 300:
                    kind = "window"  # an empty hole above the floor is a window opening
                width = s1 - s0
                o = Opening(id=b.new_id("o"), wall_id=w.id, kind=kind, offset=round((s0 + s1) / 2, 1), width=round(width, 1),
                            height=round(min(zmax - zmin, w.height), 1), sill=round(sill if kind == "window" else 0.0, 1),
                            status={"width": "measured", "height": "measured", "sill": "measured", "swing": "inferred"},
                            provenance=Provenance(source="ifc", handles=[op.GlobalId]))
                if fill is not None and fill.is_a("IfcDoor") and (getattr(fill, "OperationType", "") or "").endswith("RIGHT"):
                    o.swing = "right"
            if any(x.wall_id == w.id and abs(x.offset - o.offset) < (x.width + o.width) / 2 for x in b.openings):
                continue
            b.openings.append(o)

    # ---- spaces → named rooms (kept by the room re-derivation)
    for el in f.by_type("IfcSpace"):
        nm = (el.LongName or el.Name or "").strip()
        if not nm:
            continue
        poly = _footprint(geom(el), shapes.get(-el.id()))
        if poly is None:
            continue
        lid = level_for(el)
        b.rooms.append(Room(id=b.new_id("r"), level=lid, name=nm[:60],
                            polygon=[(round(x, 1), round(y, 1)) for x, y in list(poly.exterior.coords)[:-1]],
                            name_status="measured", confidence=0.95))

    # ---- stairs
    for el in list(f.by_type("IfcStair")):
        ps = _pset(el)
        if ps.get("treads"):
            b.stairs.append(Stair(id=b.new_id("s"), level=level_for(el), position=(ps["x"], ps["y"]), rotation=ps["rotation"],
                                  width=ps["width"], length=ps["length"], treads=int(ps["treads"]),
                                  kind=ps.get("kind") if ps.get("kind") in ("straight", "dogleg") else "straight",
                                  status={"geometry": "measured", "direction": "measured"}, confidence=1.0,
                                  provenance=Provenance(source="ifc", handles=[el.GlobalId])))
            continue
        parts = [el] + [p for p in (E.get_decomposition(el) or []) if p.is_a("IfcStairFlight")]
        vs = [geom(p) for p in parts]
        vs = [x for x in vs if x is not None]
        if not vs:
            continue
        v = np.vstack(vs)
        rect = MultiPoint([tuple(p) for p in v[:, :2]]).minimum_rotated_rectangle
        if rect.geom_type != "Polygon":
            continue
        c = list(rect.exterior.coords)[:4]
        e1, e2 = vec.dist(c[0], c[1]), vec.dist(c[1], c[2])
        run_dir = vec.unit(vec.sub(c[1], c[0])) if e1 >= e2 else vec.unit(vec.sub(c[2], c[1]))
        width, length = min(e1, e2), max(e1, e2)
        treads = 0
        for p in parts:
            treads = max(treads, int(getattr(p, "NumberOfTreads", 0) or 0))
        if not treads:
            treads = max(3, round(length / 250))
        rot = (math.degrees(math.atan2(run_dir[1], run_dir[0])) - 90) % 360
        b.stairs.append(Stair(id=b.new_id("s"), level=level_for(el, float(v[:, 2].min())),
                              position=(round(rect.centroid.x, 1), round(rect.centroid.y, 1)), rotation=round(rot, 1),
                              width=round(width, 1), length=round(length, 1), treads=treads,
                              provenance=Provenance(source="ifc", handles=[el.GlobalId])))

    # ---- furniture and fixtures
    from ..assets.library import ASSETS
    from .dxf import fixture_asset

    for el in list(f.by_type("IfcFurnishingElement")) + list(f.by_type("IfcSanitaryTerminal")):
        ps = _pset(el)
        if ps.get("asset") in ASSETS:
            b.furniture.append(Furniture(
                id=b.new_id("f"), level=level_for(el), asset=ps["asset"], position=(ps["x"], ps["y"]), rotation=ps["rotation"],
                size=(ps["width"], ps["depth"], ps["height"]), status=ps.get("status", "measured"),
                provenance=Provenance(source="ifc", handles=[el.GlobalId])))
            continue
        asset = fixture_asset(" ".join(x for x in (el.Name, el.ObjectType, getattr(el, "PredefinedType", None) or "")
                                       if x and isinstance(x, str)))
        v = geom(el)
        if asset is None or v is None:
            continue
        rect = MultiPoint([tuple(p) for p in v[:, :2]]).minimum_rotated_rectangle
        if rect.geom_type != "Polygon":
            continue
        c = list(rect.exterior.coords)[:4]
        e1, e2 = vec.dist(c[0], c[1]), vec.dist(c[1], c[2])
        ang = math.degrees(math.atan2(c[1][1] - c[0][1], c[1][0] - c[0][0]))
        b.furniture.append(Furniture(
            id=b.new_id("f"), level=level_for(el, float(v[:, 2].min())), asset=asset,
            position=(round(rect.centroid.x, 1), round(rect.centroid.y, 1)), rotation=round(ang % 360, 1),
            size=(round(e1, 1), round(e2, 1), round(float(np.ptp(v[:, 2])), 1) or ASSETS[asset].size[2]),
            status="measured", provenance=Provenance(source="ifc", layer="geometry", handles=[el.GlobalId], note=el.Name)))

    if not b.walls:
        b.source.notes.append("No walls were found in this IFC file.")
    from ..cbr.commands import refresh
    from ..geometry.layout import back_to_wall, walls_union
    from ..cbr import levels as LV

    refresh(b)
    for lid in LV.level_ids(b):  # fixtures read from geometry face away from the nearest wall
        v = LV.level_view(b, lid)
        wu = walls_union(v)
        for fu in v.furniture:
            if fu.provenance.layer == "geometry":
                rot, (wd, dp) = back_to_wall(v, fu.position, fu.size, fu.rotation, wu)
                fu.rotation, fu.size = rot, (wd, dp, fu.size[2])
    return b


def _layer_thickness(el) -> float | None:
    import ifcopenshell.util.element as E

    try:
        m = E.get_material(el, should_skip_usage=True)
    except Exception:
        return None
    if m is not None and m.is_a("IfcMaterialLayerSet"):
        t = sum(float(lay.LayerThickness or 0) for lay in m.MaterialLayers)
        return t or None
    return None


def _footprint(v: np.ndarray | None, faces: np.ndarray | None) -> Polygon | None:
    if v is None or faces is None or not len(faces):
        return None
    tris = []
    for a, b_, c in faces:
        p = Polygon([tuple(v[a, :2]), tuple(v[b_, :2]), tuple(v[c, :2])])
        if p.is_valid and p.area > 1:
            tris.append(p)
    if not tris:
        return None
    g = unary_union(tris).buffer(1).buffer(-1)
    if g.geom_type == "MultiPolygon":
        g = max(g.geoms, key=lambda x: x.area)
    return g if g.geom_type == "Polygon" and g.area > 0.5e6 else None
