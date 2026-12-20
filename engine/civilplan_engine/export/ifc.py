# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""CBR → IFC4 (BIM handoff) with IfcOpenShell.

Project › Site › Building › one IfcBuildingStorey per floor, holding IfcWall (extruded, with
an Axis line and a material layer of the wall's thickness), IfcOpeningElement voids filled by
IfcDoor / IfcWindow, IfcSpace per room (name, carpet area), IfcSlab per floor, IfcStair and
IfcFurniture / IfcSanitaryTerminal. Every element also carries a "CivilPlan" property set with
our own values, so a file we wrote comes back without loss. Length unit: millimetre.
"""

from __future__ import annotations

import math
import tempfile
from pathlib import Path

import numpy as np

from ..cbr import levels as LV
from ..cbr.models import Building
from ..geometry import vec

SANITARY = {"wc", "basin", "shower", "bathtub", "kitchen_sink", "counter_sink"}


def _matrix(x_mm: float, y_mm: float, z_mm: float, angle_rad: float) -> np.ndarray:
    m = np.eye(4)
    c, s = math.cos(angle_rad), math.sin(angle_rad)
    m[0, 0], m[0, 1], m[1, 0], m[1, 1] = c, -s, s, c
    m[:3, 3] = [x_mm / 1000, y_mm / 1000, z_mm / 1000]
    return m


def to_ifc(b: Building) -> bytes:
    import ifcopenshell
    from ifcopenshell.api import aggregate, context, feature, geometry, material, project, pset, root, spatial, unit

    f = project.create_file(version="IFC4")
    proj = root.create_entity(f, ifc_class="IfcProject", name=b.name)
    unit.assign_unit(f, length={"is_metric": True, "raw": "MILLIMETERS"})
    model = context.add_context(f, context_type="Model")
    body = context.add_context(f, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW", parent=model)
    axis_ctx = context.add_context(f, context_type="Model", context_identifier="Axis", target_view="GRAPH_VIEW", parent=model)
    site = root.create_entity(f, ifc_class="IfcSite", name="Site")
    bld = root.create_entity(f, ifc_class="IfcBuilding", name=b.name)
    aggregate.assign_object(f, products=[site], relating_object=proj)
    aggregate.assign_object(f, products=[bld], relating_object=site)

    def props(el, values: dict):
        ps = pset.add_pset(f, product=el, name="CivilPlan")
        pset.edit_pset(f, pset=ps, properties={k: v for k, v in values.items() if v is not None})

    layer_sets: dict[float, object] = {}

    def layers(t: float):
        if t not in layer_sets:
            mat = material.add_material(f, name=f"Masonry {t:.0f} mm")
            ls = material.add_material_set(f, name=f"Wall {t:.0f}", set_type="IfcMaterialLayerSet")
            lay = material.add_layer(f, layer_set=ls, material=mat)
            material.edit_layer(f, layer=lay, attributes={"LayerThickness": float(t)})
            layer_sets[t] = ls
        return layer_sets[t]

    ids = LV.level_ids(b)
    for lid in ids:
        lv = LV.get_level(b, lid)
        v = LV.level_view(b, lid)
        storey = root.create_entity(f, ifc_class="IfcBuildingStorey", name=lv.name)
        storey.Elevation = float(lv.elevation)
        aggregate.assign_object(f, products=[storey], relating_object=bld)
        geometry.edit_object_placement(f, product=storey, matrix=_matrix(0, 0, lv.elevation, 0))
        z0 = lv.elevation

        for w in v.walls:
            L = vec.dist(w.start, w.end)
            if L < 1:
                continue
            ang = math.atan2(w.end[1] - w.start[1], w.end[0] - w.start[0])
            el = root.create_entity(f, ifc_class="IfcWall", name=f"Wall {w.id}")
            el.PredefinedType = "STANDARD"
            rep = geometry.add_wall_representation(f, context=body, length=L / 1000, height=w.height / 1000,
                                                   thickness=w.thickness / 1000, offset=-w.thickness / 2000)
            geometry.assign_representation(f, product=el, representation=rep)
            ax = geometry.add_axis_representation(f, context=axis_ctx, axis=((0.0, 0.0), (L / 1000, 0.0)))
            geometry.assign_representation(f, product=el, representation=ax)
            geometry.edit_object_placement(f, product=el, matrix=_matrix(w.start[0], w.start[1], z0, ang))
            spatial.assign_container(f, products=[el], relating_structure=storey)
            material.assign_material(f, products=[el], type="IfcMaterialLayerSetUsage", material=layers(w.thickness))
            props(el, {"id": w.id, "start_x": w.start[0], "start_y": w.start[1], "end_x": w.end[0], "end_y": w.end[1],
                       "thickness": w.thickness, "height": w.height})
            # the standard property sets FreeCAD, Bonsai and Revit read
            ext = _is_external(v, w)
            ps = pset.add_pset(f, product=el, name="Pset_WallCommon")
            pset.edit_pset(f, pset=ps, properties={"IsExternal": ext, "LoadBearing": w.thickness >= 200,
                                                   "Reference": f"{w.thickness:.0f} mm masonry"})
            q = pset.add_qto(f, product=el, name="Qto_WallBaseQuantities")
            pset.edit_qto(f, qto=q, properties={"Length": L / 1000, "Width": w.thickness / 1000, "Height": w.height / 1000,
                                                "GrossSideArea": L * w.height / 1e6})
            for o in (o for o in v.openings if o.wall_id == w.id):
                sill = o.sill if o.kind == "window" else 0.0
                s0 = o.offset - o.width / 2
                op = root.create_entity(f, ifc_class="IfcOpeningElement", name=f"Opening {o.id}")
                orep = geometry.add_wall_representation(f, context=body, length=o.width / 1000, height=o.height / 1000,
                                                        thickness=(w.thickness + 20) / 1000, offset=-(w.thickness + 20) / 2000)
                geometry.assign_representation(f, product=op, representation=orep)
                P = vec.add(w.start, vec.mul(vec.unit(vec.sub(w.end, w.start)), s0))
                geometry.edit_object_placement(f, product=op, matrix=_matrix(P[0], P[1], z0 + sill, ang))
                feature.add_feature(f, feature=op, element=el)
                if o.kind == "void":
                    props(op, {"id": o.id, "kind": "void", "offset": o.offset, "width": o.width, "height": o.height})
                    continue
                cls = "IfcDoor" if o.kind == "door" else "IfcWindow"
                fill = root.create_entity(f, ifc_class=cls, name=f"{o.kind.title()} {o.id}")
                fill.OverallWidth, fill.OverallHeight = float(o.width), float(o.height)
                try:
                    if o.kind == "door":
                        frep = geometry.add_door_representation(
                            f, context=body, overall_width=o.width / 1000, overall_height=o.height / 1000,
                            operation_type="SINGLE_SWING_LEFT" if o.swing == "left" else "SINGLE_SWING_RIGHT")
                    else:
                        frep = geometry.add_window_representation(f, context=body, overall_width=o.width / 1000,
                                                                  overall_height=o.height / 1000)
                except Exception:
                    frep = geometry.add_wall_representation(f, context=body, length=o.width / 1000,
                                                            height=o.height / 1000, thickness=0.05, offset=-0.025)
                if frep is not None:
                    geometry.assign_representation(f, product=fill, representation=frep)
                geometry.edit_object_placement(f, product=fill, matrix=_matrix(P[0], P[1], z0 + sill, ang))
                feature.add_filling(f, opening=op, element=fill)
                spatial.assign_container(f, products=[fill], relating_structure=storey)
                props(fill, {"id": o.id, "kind": o.kind, "offset": o.offset, "width": o.width, "height": o.height,
                             "sill": o.sill, "hinge": o.hinge, "swing": o.swing})
                ps = pset.add_pset(f, product=fill, name="Pset_DoorCommon" if o.kind == "door" else "Pset_WindowCommon")
                pset.edit_pset(f, pset=ps, properties={"IsExternal": ext})

        for r in v.rooms:
            if len(r.polygon) < 3:
                continue
            sp = root.create_entity(f, ifc_class="IfcSpace", name=r.name)
            sp.LongName = r.name
            rep = geometry.add_slab_representation(f, context=body, depth=LV.level_top(v, lid) / 1000,
                                                   polyline=[(x / 1000, y / 1000) for x, y in r.polygon])
            geometry.assign_representation(f, product=sp, representation=rep)
            geometry.edit_object_placement(f, product=sp, matrix=_matrix(0, 0, z0, 0))
            aggregate.assign_object(f, products=[sp], relating_object=storey)
            props(sp, {"id": r.id, "carpet_area_m2": r.area_m2})
            q = pset.add_qto(f, product=sp, name="Qto_SpaceBaseQuantities")
            pset.edit_qto(f, qto=q, properties={"NetFloorArea": float(r.area_m2),
                                                "Height": LV.level_top(v, lid) / 1000})
            ps = pset.add_pset(f, product=sp, name="Pset_SpaceCommon")
            pset.edit_pset(f, pset=ps, properties={"Reference": r.name, "IsExternal": False})

        outline = _outline(v)
        if outline is not None:
            for k, g in enumerate(getattr(outline, "geoms", [outline])):
                sl = root.create_entity(f, ifc_class="IfcSlab", name=f"{lv.name} slab {k + 1}")
                sl.PredefinedType = "FLOOR"
                rep = geometry.add_slab_representation(f, context=body, depth=b.settings.slab_thickness / 1000,
                                                       polyline=[(x / 1000, y / 1000) for x, y in list(g.exterior.coords)[:-1]])
                geometry.assign_representation(f, product=sl, representation=rep)
                geometry.edit_object_placement(f, product=sl, matrix=_matrix(0, 0, z0 - b.settings.slab_thickness, 0))
                spatial.assign_container(f, products=[sl], relating_structure=storey)

        for st in v.stairs:
            el = root.create_entity(f, ifc_class="IfcStair", name=f"Stair {st.id}")
            el.PredefinedType = "HALF_TURN_STAIR" if st.kind == "dogleg" else "STRAIGHT_RUN_STAIR"
            r = math.radians(st.rotation)
            # local box from (-w/2, -l/2): the run goes along local +y
            corner = (st.position[0] + (-st.width / 2) * math.cos(r) - (-st.length / 2) * math.sin(r),
                      st.position[1] + (-st.width / 2) * math.sin(r) + (-st.length / 2) * math.cos(r))
            rep = geometry.add_slab_representation(f, context=body, depth=0.2, polyline=[
                (0, 0), (st.width / 1000, 0), (st.width / 1000, st.length / 1000), (0, st.length / 1000)])
            geometry.assign_representation(f, product=el, representation=rep)
            geometry.edit_object_placement(f, product=el, matrix=_matrix(corner[0], corner[1], z0, r))
            spatial.assign_container(f, products=[el], relating_structure=storey)
            props(el, {"id": st.id, "x": st.position[0], "y": st.position[1], "rotation": st.rotation,
                       "width": st.width, "length": st.length, "treads": st.treads, "kind": st.kind})
            from ..cbr.stairs import going as _going

            up = (LV.get_level(b, ids[ids.index(lid) + 1]).elevation - z0) if ids.index(lid) + 1 < len(ids) \
                else LV.level_top(v, lid) + b.settings.slab_thickness
            ps = pset.add_pset(f, product=el, name="Pset_StairCommon")
            pset.edit_pset(f, pset=ps, properties={"NumberOfRiser": st.treads + 1, "NumberOfTreads": st.treads,
                                                   "RiserHeight": up / (st.treads + 1) / 1000, "TreadLength": _going(st) / 1000})

        for o in v.openings:
            if o.kind != "void" or z0 <= 0:
                continue
            w = v.wall(o.wall_id)
            if not _is_external(v, w):  # only a balcony's open side to the outside needs a guard rail
                continue
            ang = math.atan2(w.end[1] - w.start[1], w.end[0] - w.start[0])
            P = vec.add(w.start, vec.mul(vec.unit(vec.sub(w.end, w.start)), o.offset - o.width / 2))
            el = root.create_entity(f, ifc_class="IfcRailing", name=f"Balcony railing {o.id}")
            el.PredefinedType = "GUARDRAIL"
            rep_ = geometry.add_wall_representation(f, context=body, length=o.width / 1000, height=1.0, thickness=0.05,
                                                    offset=-0.025)
            geometry.assign_representation(f, product=el, representation=rep_)
            geometry.edit_object_placement(f, product=el, matrix=_matrix(P[0], P[1], z0, ang))
            spatial.assign_container(f, products=[el], relating_structure=storey)
        if lid == ids[-1] and outline is not None:
            from ..assets.materials import FACADES

            F = FACADES.get(b.finishes.facade or "") or {}
            for k, g in enumerate(getattr(outline, "geoms", [outline])):
                rf = root.create_entity(f, ifc_class="IfcRoof", name=f"Roof {k + 1}")
                rf.PredefinedType = "HIP_ROOF" if F.get("roof") == "hip" else "FLAT_ROOF"
                top = z0 + LV.level_top(v, lid)
                rep_ = geometry.add_slab_representation(f, context=body, depth=b.settings.slab_thickness / 1000,
                                                        polyline=[(x / 1000, y / 1000) for x, y in list(g.exterior.coords)[:-1]])
                geometry.assign_representation(f, product=rf, representation=rep_)
                geometry.edit_object_placement(f, product=rf, matrix=_matrix(0, 0, top, 0))
                spatial.assign_container(f, products=[rf], relating_structure=storey)

        for fu in v.furniture:
            cls = "IfcSanitaryTerminal" if fu.asset in SANITARY else "IfcFurniture"
            el = root.create_entity(f, ifc_class=cls, name=fu.asset.replace("_", " ").title())
            r = math.radians(fu.rotation)
            wd, dp, ht = fu.size
            corner = (fu.position[0] - wd / 2 * math.cos(r) + dp / 2 * math.sin(r),
                      fu.position[1] - wd / 2 * math.sin(r) - dp / 2 * math.cos(r))
            rep = geometry.add_slab_representation(f, context=body, depth=ht / 1000, polyline=[
                (0, 0), (wd / 1000, 0), (wd / 1000, dp / 1000), (0, dp / 1000)])
            geometry.assign_representation(f, product=el, representation=rep)
            geometry.edit_object_placement(f, product=el, matrix=_matrix(corner[0], corner[1], z0, r))
            spatial.assign_container(f, products=[el], relating_structure=storey)
            props(el, {"id": fu.id, "asset": fu.asset, "x": fu.position[0], "y": fu.position[1], "rotation": fu.rotation,
                       "width": wd, "depth": dp, "height": ht, "status": fu.status})

    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "model.ifc"
        f.write(str(p))
        _ = ifcopenshell  # keep the import explicit for packagers
        return p.read_bytes()


def _is_external(v: Building, w) -> bool:
    from ..geometry.layout import room_at

    d = vec.unit(vec.sub(w.end, w.start))
    n = vec.perp(d)
    mid = vec.lerp(w.start, w.end, 0.5)
    return any(room_at(v, vec.add(mid, vec.mul(n, s_ * (w.thickness / 2 + 250)))) is None for s_ in (1, -1))


def _outline(v: Building):
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    polys = [Polygon(r.polygon) for r in v.rooms if len(r.polygon) >= 3]
    if not polys:
        return None
    max_t = max((w.thickness for w in v.walls), default=230)
    g = unary_union(polys).buffer(max_t / 2, join_style="mitre")
    return g if not g.is_empty else None
