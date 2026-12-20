# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""DXF adapter (ezdxf). DWG arrives here after ODA conversion (R5)."""

from __future__ import annotations

import math
import re
from pathlib import Path

import ezdxf
from ezdxf import bbox, recover

from .raw import Label, Mark, RawDrawing, Segment, classify

# $INSUNITS → millimetres per drawing unit. 0 = unitless (we must infer).
INSUNITS_MM = {1: 25.4, 2: 304.8, 4: 1.0, 5: 10.0, 6: 1000.0, 14: 100.0}
UNIT_NAMES = {1: "inches", 2: "feet", 4: "mm", 5: "cm", 6: "m", 14: "dm"}

MAX_DEPTH = 4


def read_dxf(path: str | Path) -> tuple[RawDrawing, float | None]:
    """Parse a DXF. Returns the drawing in *drawing units* and mm-per-unit (None if unknown)."""
    path = Path(path)
    try:
        doc = ezdxf.readfile(path)
    except ezdxf.DXFStructureError:
        doc, _auditor = recover.readfile(path)  # damaged files: best effort
    units_code = int(doc.header.get("$INSUNITS", 0) or 0)
    factor = INSUNITS_MM.get(units_code)
    d = RawDrawing(source="dxf", filename=path.name)
    d.units = UNIT_NAMES.get(units_code, "unknown")
    _walk(doc.modelspace(), d, inherited_layer=None, depth=0)
    return d, factor


def _layer_of(e, inherited: str | None) -> str:
    layer = e.dxf.get("layer", "0")
    if layer == "0" and inherited:  # entities on layer 0 inside a block take the INSERT's layer
        return inherited
    return layer


def _walk(entities, d: RawDrawing, inherited_layer: str | None, depth: int) -> None:
    for e in entities:
        t = e.dxftype()
        layer = _layer_of(e, inherited_layer)
        handle = e.dxf.get("handle", "") or ""
        try:
            if t == "LINE":
                a, b = e.dxf.start, e.dxf.end
                _add_line(d, (a.x, a.y), (b.x, b.y), layer, handle)
            elif t in ("LWPOLYLINE", "POLYLINE"):
                pts = [(p[0], p[1]) for p in (e.get_points("xy") if t == "LWPOLYLINE" else
                                                  [(v.dxf.location.x, v.dxf.location.y) for v in e.vertices])]
                closed = e.closed if t == "LWPOLYLINE" else e.is_closed
                if closed and len(pts) > 2:
                    pts.append(pts[0])
                for a, b in zip(pts, pts[1:]):
                    _add_line(d, a, b, layer, handle)
            elif t == "ARC":
                if classify(layer) == "door":
                    c = e.dxf.center
                    r = e.dxf.radius
                    sp, ep = e.start_point, e.end_point
                    d.marks.append(Mark("door", [(c.x, c.y), (sp.x, sp.y), (ep.x, ep.y)], layer, handle, r))
            elif t in ("TEXT", "MTEXT"):
                text = e.plain_text() if t == "MTEXT" else e.dxf.text
                if text and text.strip():
                    p = e.dxf.insert
                    h = e.dxf.get("char_height" if t == "MTEXT" else "height", 0) or 0
                    d.labels.append(Label(text.strip(), (p.x, p.y), float(h)))
            elif t == "INSERT":
                _insert(e, d, layer, handle, depth)
        except Exception as ex:  # one bad entity must not sink the import
            d.warnings.append(f"skipped {t} {handle}: {ex}")


def _add_line(d: RawDrawing, a, b, layer: str, handle: str) -> None:
    if math.hypot(b[0] - a[0], b[1] - a[1]) < 1e-6:
        return
    kind = classify(layer)
    if kind == "window":
        d.marks.append(Mark("window", [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), a, b], layer, handle))
    elif kind == "door":
        d.marks.append(Mark("door", [a, b], layer, handle))
    else:
        d.segments.append(Segment(a, b, layer, handle))


FIXTURE_NAMES = [  # block/layer name → asset (checked in order)
    (re.compile(r"(^|[^a-z])(e?wc|iwc|w\.c)([^a-z]|$)|toilet|commode|closet", re.I), "wc"),
    (re.compile(r"basin|whb|lav(atory)?|wash ?hand", re.I), "basin"),
    (re.compile(r"shower", re.I), "shower"),
    (re.compile(r"bath ?tub|\btub\b|bathtub", re.I), "bathtub"),
    (re.compile(r"sink", re.I), "counter_sink"),
    (re.compile(r"fridge|refrig", re.I), "fridge"),
    (re.compile(r"wash(ing)? ?mach|washer", re.I), "washing_machine"),
    (re.compile(r"double ?bed|queen|king|bed.?d(ou)?ble", re.I), "bed_double"),
    (re.compile(r"single ?bed|bed", re.I), "bed_single"),
    (re.compile(r"sofa|couch|settee", re.I), "sofa_3"),
    (re.compile(r"dining", re.I), "dining_6"),
    (re.compile(r"wardrobe|almirah|cupboard", re.I), "wardrobe"),
]


def fixture_asset(name: str | None) -> str | None:
    if not name:
        return None
    for rx, asset in FIXTURE_NAMES:
        if rx.search(name):
            return asset
    return None


def _fixture(e, d: RawDrawing, asset: str, layer: str, handle: str) -> None:
    """A fixture/furniture block: centre, footprint (in its own axes) and rotation."""
    ins = e.dxf.insert
    rot = float(e.dxf.get("rotation", 0) or 0)
    sx, sy = abs(float(e.dxf.get("xscale", 1) or 1)), abs(float(e.dxf.get("yscale", 1) or 1))
    size = None
    center = (ins.x, ins.y)
    try:
        blk = e.doc.blocks.get(e.dxf.name)
        box = bbox.extents(blk)
        if box.has_data:
            size = (box.size.x * sx, box.size.y * sy)
            # block-space centre → world (scale, rotate, move to the insert point)
            cx, cy = box.center.x * sx, box.center.y * sy
            r = math.radians(rot)
            center = (ins.x + cx * math.cos(r) - cy * math.sin(r), ins.y + cx * math.sin(r) + cy * math.cos(r))
    except Exception:
        pass
    d.marks.append(Mark("fixture", [center], layer, handle, None, asset, size, rot))


def _insert(e, d: RawDrawing, layer: str, handle: str, depth: int) -> None:
    if depth >= MAX_DEPTH:
        return
    kind = classify(e.dxf.name) or classify(layer)
    if kind in ("door", "window"):
        ins = e.dxf.insert
        pts = [(ins.x, ins.y)]
        radius = None
        try:
            virt = list(e.virtual_entities())
            box = bbox.extents(virt)
            if box.has_data:
                c = box.center
                pts.append((c.x, c.y))
            for v in virt:
                if v.dxftype() == "ARC":
                    radius = v.dxf.radius
                    pts += [(v.start_point.x, v.start_point.y), (v.end_point.x, v.end_point.y)]
        except Exception:
            pass
        d.marks.append(Mark(kind, pts, layer, handle, radius))
        return
    asset = fixture_asset(e.dxf.name) or fixture_asset(layer)
    if asset:
        _fixture(e, d, asset, layer, handle)
        return
    # Ordinary block (furniture, or the whole plan wrapped in a block): explode it.
    _walk(e.virtual_entities(), d, inherited_layer=layer, depth=depth + 1)
