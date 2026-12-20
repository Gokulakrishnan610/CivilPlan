# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""CBR → DXF with proper AIA-style layers, so the model goes back into AutoCAD cleanly.

Layers: A-WALL (wall faces, cut at openings), A-DOOR (door blocks: leaf + swing arc),
A-GLAZ (window lines), A-STRS (stair treads + outline + UP arrow), A-FURN (one block per
furniture item, named after the asset), A-ANNO (room names and areas). Units: millimetres
($INSUNITS 4). Coordinates go back to the original drawing's position (origin_offset).
"""

from __future__ import annotations

import io
import math

import ezdxf

from ..cbr.models import Building
from ..geometry import vec
from ..geometry.layout import inner_polygon, walls_union

LAYERS = {"A-WALL": 7, "A-DOOR": 3, "A-GLAZ": 4, "A-STRS": 6, "A-FURN": 8, "A-ANNO": 2}


def to_dxf(b: Building) -> bytes:
    doc = ezdxf.new("R2018", setup=True)
    doc.header["$INSUNITS"] = 4
    for name, color in LAYERS.items():
        doc.layers.add(name, color=color)
    msp = doc.modelspace()
    ox, oy = b.source.origin_offset
    O = lambda p: (p[0] + ox, p[1] + oy)  # noqa: E731

    # walls: two faces per solid range, end caps at free ends and openings
    for w in b.walls:
        L = vec.dist(w.start, w.end)
        if L < 1:
            continue
        d = vec.unit(vec.sub(w.end, w.start))
        n = vec.perp(d)
        h = w.thickness / 2
        P = lambda s, t: O(vec.add(vec.add(w.start, vec.mul(d, s)), vec.mul(n, t)))  # noqa: E731
        ops = sorted((o for o in b.openings if o.wall_id == w.id), key=lambda o: o.offset)
        cur = 0.0
        ranges = []
        for o in ops:
            ranges.append((cur, max(cur, o.offset - o.width / 2)))
            cur = o.offset + o.width / 2
        ranges.append((cur, L))
        for k, (a, z) in enumerate(ranges):
            if z - a < 1:
                continue
            for t in (-h, h):
                msp.add_line(P(a, t), P(z, t), dxfattribs={"layer": "A-WALL"})
            if k > 0:  # jamb at an opening
                msp.add_line(P(a, -h), P(a, h), dxfattribs={"layer": "A-WALL"})
            if k < len(ranges) - 1:
                msp.add_line(P(z, -h), P(z, h), dxfattribs={"layer": "A-WALL"})
        for o in ops:
            a, z = o.offset - o.width / 2, o.offset + o.width / 2
            if o.kind == "window":
                for t in (-h, 0, h):
                    msp.add_line(P(a, t), P(z, t), dxfattribs={"layer": "A-GLAZ"})
            elif o.kind == "door":
                sg = 1 if o.swing == "left" else -1
                sh, sf = (a, z) if o.hinge == "start" else (z, a)
                hinge = P(sh, sg * h)
                tip = P(sh, sg * (h + o.width))
                free = P(sf, sg * h)
                msp.add_line(hinge, tip, dxfattribs={"layer": "A-DOOR"})
                a0 = math.degrees(math.atan2(free[1] - hinge[1], free[0] - hinge[0]))
                a1 = math.degrees(math.atan2(tip[1] - hinge[1], tip[0] - hinge[0]))
                if (a1 - a0) % 360 > 180:
                    a0, a1 = a1, a0
                msp.add_arc(hinge, o.width, a0, a1, dxfattribs={"layer": "A-DOOR"})

    # stairs: outline, treads, arrow
    for st in b.stairs:
        r = math.radians(st.rotation)
        L = lambda x, y: O((st.position[0] + x * math.cos(r) - y * math.sin(r),  # noqa: E731
                             st.position[1] + x * math.sin(r) + y * math.cos(r)))
        from ..cbr.stairs import steps, walk_line

        w2, l2 = st.width / 2, st.length / 2
        msp.add_lwpolyline([L(-w2, -l2), L(w2, -l2), L(w2, l2), L(-w2, l2)], close=True, dxfattribs={"layer": "A-STRS"})
        for x0, y0, x1, y1, _ in steps(st, 3150):
            msp.add_lwpolyline([L(x0, y0), L(x1, y0), L(x1, y1), L(x0, y1)], close=True, dxfattribs={"layer": "A-STRS"})
        msp.add_lwpolyline([L(*q) for q in walk_line(st)], dxfattribs={"layer": "A-STRS"})
        msp.add_text("UP", height=150, dxfattribs={"layer": "A-STRS", "insert": L(walk_line(st)[0][0], -l2 - 250)})

    # furniture: one block per asset, inserted with rotation
    for f in b.furniture:
        bname = f"CP_{f.asset.upper()}"
        if bname not in doc.blocks:
            blk = doc.blocks.new(bname)
        else:
            blk = None
        # block geometry = footprint at origin; sizes can differ per item → scale the insert
        if blk is not None:
            blk.add_lwpolyline([(-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5)], close=True)
            blk.add_line((-0.5, -0.35), (0.5, -0.35))  # back edge marker
        msp.add_blockref(bname, O(f.position), dxfattribs={
            "layer": "A-FURN", "rotation": f.rotation, "xscale": f.size[0], "yscale": f.size[1]})

    # room names + areas
    walls = walls_union(b)
    for rm in b.rooms:
        inner = inner_polygon(b, rm, walls)
        c = inner.representative_point() if not inner.is_empty else None
        if c is None:
            continue
        msp.add_text(rm.name.upper(), height=200, dxfattribs={"layer": "A-ANNO", "insert": O((c.x - 400, c.y + 50))})
        msp.add_text(f"{rm.area_m2:.1f} m²", height=140, dxfattribs={"layer": "A-ANNO", "insert": O((c.x - 400, c.y - 250))})
    buf = io.StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")
