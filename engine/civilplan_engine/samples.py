# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Generate realistic sample drawings (a 2BHK house) as DXF and vector PDF.

Drawn the way an engineer's AutoCAD file looks: double-line walls trimmed at
corners and T-junctions, gaps at openings, door/window blocks, room labels,
furniture and a dimension on their own layers. Used by tests and by the
"Open sample project" button.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import ezdxf
import pymupdf

from .geometry import vec

EXT, INT = 230.0, 115.0


@dataclass
class W:
    a: tuple[float, float]
    b: tuple[float, float]
    t: float


# Counter-clockwise exterior (so "outside" is always the right-hand side), then partitions.
WALLS = [
    W((0, 0), (10000, 0), EXT),        # 0 front
    W((10000, 0), (10000, 8000), EXT),  # 1 right
    W((10000, 8000), (0, 8000), EXT),   # 2 back
    W((0, 8000), (0, 0), EXT),          # 3 left
    W((0, 4500), (10000, 4500), INT),   # 4 corridor line
    W((6000, 0), (6000, 4500), INT),    # 5 living | kitchen
    W((4000, 4500), (4000, 8000), INT),  # 6 bed1 | toilet
    W((6000, 4500), (6000, 8000), INT),  # 7 toilet | bed2
]

# (wall index, centre distance from wall start, width, kind)
OPENINGS = [
    (0, 2500, 1000, "door"),
    (0, 4500, 1500, "window"),
    (0, 8000, 1200, "window"),
    (1, 6500, 1200, "window"),
    (2, 2000, 1500, "window"),
    (2, 5000, 600, "window"),
    (2, 8000, 1500, "window"),
    (3, 5800, 1500, "window"),
    (4, 2000, 900, "door"),
    (4, 5000, 750, "door"),
    (4, 8000, 900, "door"),
    (5, 2500, 900, "door"),
]

LABELS = [
    ("LIVING", "6.00 X 4.50", (3000, 2250)),
    ("KITCHEN", "4.00 X 4.50", (8000, 2250)),
    ("BEDROOM 1", "4.00 X 3.50", (2000, 6250)),
    ("TOILET", "2.00 X 3.50", (5000, 6250)),
    ("BEDROOM 2", "4.00 X 3.50", (8000, 6250)),
]

FURNITURE = [  # rectangles on the furniture layer (must be ignored as walls)
    ((300, 5000), (1900, 7000)),     # bed 1
    ((8100, 5000), (9700, 7000)),    # bed 2
    ((400, 300), (2400, 1100)),      # sofa
    ((6300, 3700), (9700, 4300)),    # kitchen counter
]


def _dir(w: W):
    return vec.unit(vec.sub(w.b, w.a))


def _face_segments(i: int) -> list[tuple[tuple, tuple]]:
    """Both face lines of wall i, trimmed at joins and cut at openings."""
    w = WALLS[i]
    d = _dir(w)
    L = vec.dist(w.a, w.b)
    n = vec.perp(d)
    out = []
    for side in (1, -1):
        lo, hi = 0.0, L
        for end_s, P in ((0, w.a), (1, w.b)):
            delta = 0.0
            for j, o in enumerate(WALLS):
                if j == i or vec.seg_point_distance(P, o.a, o.b) > 1:
                    continue
                if vec.dist(P, o.a) < 1 or vec.dist(P, o.b) < 1:  # corner
                    far = o.b if vec.dist(P, o.a) < 1 else o.a
                    inner = 1 if vec.cross(d, vec.sub(far, P)) > 0 else -1
                    delta = -o.t / 2 if side == inner else o.t / 2
                else:  # tee into o
                    delta = -o.t / 2
            if end_s == 0:
                lo -= delta
            else:
                hi += delta
        cuts = []
        # partitions teeing into this face
        for j, o in enumerate(WALLS):
            if j == i:
                continue
            for P, far in ((o.a, o.b), (o.b, o.a)):
                if vec.seg_point_distance(P, w.a, w.b) > 1 or vec.dist(P, w.a) < 1 or vec.dist(P, w.b) < 1:
                    continue
                s_side = 1 if vec.cross(d, vec.sub(far, P)) > 0 else -1
                if s_side == side:
                    s = vec.project_param(P, w.a, d)
                    cuts.append((s - o.t / 2, s + o.t / 2))
        for wi, c, width, _k in OPENINGS:
            if wi == i:
                cuts.append((c - width / 2, c + width / 2))
        ivs = [(lo, hi)]
        for c0, c1 in sorted(cuts):
            nxt = []
            for a, b in ivs:
                if c1 <= a or c0 >= b:
                    nxt.append((a, b))
                    continue
                if a < c0:
                    nxt.append((a, c0))
                if c1 < b:
                    nxt.append((c1, b))
            ivs = nxt
        off = vec.mul(n, side * w.t / 2)
        for a, b in ivs:
            out.append((vec.add(vec.add(w.a, vec.mul(d, a)), off), vec.add(vec.add(w.a, vec.mul(d, b)), off)))
    return out


def write_sample_dxf(path: str | Path) -> Path:
    path = Path(path)
    doc = ezdxf.new("R2018", setup=True)
    doc.header["$INSUNITS"] = 4  # millimetres
    for name, color in (("A-WALL", 7), ("A-DOOR", 3), ("A-GLAZ", 5), ("A-ANNO", 2), ("A-FURN", 8), ("A-DIMS", 1)):
        doc.layers.add(name, color=color)
    msp = doc.modelspace()

    for i in range(len(WALLS)):
        for a, b in _face_segments(i):
            msp.add_line(a, b, dxfattribs={"layer": "A-WALL"})

    for wi, c, width, kind in OPENINGS:
        w = WALLS[wi]
        d = _dir(w)
        ang = math.degrees(math.atan2(d[1], d[0]))
        if kind == "door":
            name = f"DOOR_{int(width)}"
            if name not in doc.blocks:
                blk = doc.blocks.new(name)
                blk.add_line((0, 0), (0, width))  # open leaf
                blk.add_arc((0, 0), width, 0, 90)  # swing
            hinge = vec.add(w.a, vec.mul(d, c - width / 2))
            msp.add_blockref(name, hinge, dxfattribs={"layer": "A-DOOR", "rotation": ang})
        else:
            name = f"WINDOW_{int(width)}x{int(w.t)}"
            if name not in doc.blocks:
                blk = doc.blocks.new(name)
                for y in (-w.t / 2, 0, w.t / 2):
                    blk.add_line((-width / 2, y), (width / 2, y))
            centre = vec.add(w.a, vec.mul(d, c))
            msp.add_blockref(name, centre, dxfattribs={"layer": "A-GLAZ", "rotation": ang})

    for name, size, (x, y) in LABELS:
        msp.add_text(name, height=200, dxfattribs={"layer": "A-ANNO"}).set_placement((x, y + 150), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
        msp.add_text(size, height=150, dxfattribs={"layer": "A-ANNO"}).set_placement((x, y - 200), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
    for (x0, y0), (x1, y1) in FURNITURE:
        msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs={"layer": "A-FURN"})
    dim = msp.add_linear_dim(base=(0, -1200), p1=(-115, -115), p2=(10115, -115), dxfattribs={"layer": "A-DIMS"})
    dim.render()
    doc.saveas(path)
    return path


def write_sample_pdf(path: str | Path, ratio: int = 50) -> Path:
    """Same plan as a vector PDF at 1:ratio on an A3 sheet, with a scale note."""
    path = Path(path)
    k = 72 / 25.4 / ratio  # real mm → PDF points
    doc = pymupdf.open()
    page = doc.new_page(width=1191, height=842)  # A3 landscape
    ox, oy = 150, 720  # plan origin on the page (PDF y grows downward)

    def P(p):
        return pymupdf.Point(ox + p[0] * k, oy - p[1] * k)

    shape = page.new_shape()
    for i in range(len(WALLS)):
        for a, b in _face_segments(i):
            shape.draw_line(P(a), P(b))
    for wi, c, width, kind in OPENINGS:
        w = WALLS[wi]
        d = _dir(w)
        n = vec.perp(d)
        if kind == "door":
            hinge = vec.add(w.a, vec.mul(d, c - width / 2))
            closed = vec.add(hinge, vec.mul(d, width))
            open_ = vec.add(hinge, vec.mul(n, width))
            shape.draw_line(P(hinge), P(open_))
            kk = 0.5523 * width
            shape.draw_bezier(P(closed), P(vec.add(closed, vec.mul(n, kk))), P(vec.add(open_, vec.mul(d, kk))), P(open_))
        else:
            centre = vec.add(w.a, vec.mul(d, c))
            for y in (-w.t / 2, 0, w.t / 2):
                o = vec.mul(n, y)
                shape.draw_line(P(vec.add(vec.add(centre, vec.mul(d, -width / 2)), o)),
                                P(vec.add(vec.add(centre, vec.mul(d, width / 2)), o)))
    for (x0, y0), (x1, y1) in FURNITURE:
        shape.draw_rect(pymupdf.Rect(P((x0, y1)), P((x1, y0))))
    shape.finish(color=(0, 0, 0), width=0.5)
    shape.commit()
    for name, size, (x, y) in LABELS:
        p = P((x, y))
        page.insert_text(pymupdf.Point(p.x - 25, p.y), name, fontsize=7)
        page.insert_text(pymupdf.Point(p.x - 22, p.y + 9), size, fontsize=6)
    # Sheet border + title block, like a real drawing sheet.
    frame = page.new_shape()
    frame.draw_rect(pymupdf.Rect(20, 20, 1171, 822))
    frame.draw_rect(pymupdf.Rect(30, 30, 1161, 812))
    frame.draw_rect(pymupdf.Rect(860, 760, 1161, 812))
    frame.finish(color=(0, 0, 0), width=0.8)
    frame.commit()
    page.insert_text(pymupdf.Point(870, 780), "PROJECT: SAMPLE 2BHK RESIDENCE", fontsize=9)
    page.insert_text(pymupdf.Point(870, 800), f"GROUND FLOOR PLAN   SCALE 1:{ratio}", fontsize=10)
    doc.save(path)
    doc.close()
    return path


def extras_building():
    """A second test house with what the first lacks: a 45° wall, a curved sit-out, a staircase
    and sanitary/kitchen fixtures. Built through the command bus, so it is a valid CBR."""
    import math as _m
    import uuid as _uuid

    from .cbr.commands import apply_command, refresh
    from .cbr.models import Building, SourceInfo

    b = Building(id=_uuid.uuid4().hex[:12], name="Extras test house", source=SourceInfo(kind="sample", filename="extras"))
    refresh(b)
    E, I = 230, 115  # exterior, interior walls

    def wall(a, c, t):
        nonlocal b
        b = apply_command(b, "add_wall", {"start": a, "end": c, "thickness": t})
        return b.walls[-1].id

    w_bottom = wall((0, 0), (12000, 0), E)
    w_right = wall((12000, 0), (12000, 6500), E)
    w_chamfer = wall((12000, 6500), (10500, 8000), E)  # 45°
    w_top = wall((10500, 8000), (0, 8000), E)
    w_left = wall((0, 8000), (0, 0), E)
    # curved sit-out: half circle r = 2000 around (0, 3000), outside the left wall
    n = 12
    pts = [(-2000 * _m.sin(_m.pi * k / n), 3000 - 2000 * _m.cos(_m.pi * k / n)) for k in range(n + 1)]
    for a, c in zip(pts, pts[1:]):
        wall((round(a[0], 1), round(a[1], 1)), (round(c[0], 1), round(c[1], 1)), E)
    w_mid = wall((7000, 0), (7000, 8000), I)
    w_kit = wall((7000, 4500), (12000, 4500), I)
    w_hall = wall((0, 5500), (7000, 5500), I)
    w_toilet = wall((3000, 5500), (3000, 8000), I)

    def opening(wid, kind, offset, width):
        nonlocal b
        b = apply_command(b, "add_opening", {"wall_id": wid, "kind": kind, "offset": offset, "width": width})

    opening(w_bottom, "door", 3500, 1000)  # entrance
    opening(w_bottom, "window", 9500, 1200)
    opening(w_right, "window", 5500, 1200)
    opening(w_chamfer, "window", 1060, 1000)
    opening(w_top, "window", 9000, 600)  # toilet (top wall runs right→left: x = 10500 - offset)
    opening(w_top, "window", 5500, 1200)
    opening(w_left, "void", 5000, 1500)  # living ↔ sit-out (left wall runs top→bottom: y = 8000 - offset)
    opening(w_mid, "door", 2500, 900)  # living ↔ kitchen
    opening(w_mid, "door", 6800, 900)  # hall ↔ bedroom
    opening(w_hall, "door", 5000, 900)  # living ↔ hall
    opening(w_toilet, "door", 6800 - 5500, 750)  # hall ↔ toilet
    b = apply_command(b, "add_stair", {"position": [5000, 6900], "rotation": 270, "width": 1000, "treads": 10, "going": 250})
    for asset, pos, rot in (("wc", (600, 7535), 180), ("basin", (1600, 7660), 180), ("shower", (2420, 6150), 0),
                            ("counter_sink", (9500, 415), 0)):
        b = apply_command(b, "add_furniture", {"asset": asset, "position": list(pos), "rotation": rot})
    names = {(3500, 2500): "LIVING", (-1000, 3000): "SIT-OUT", (9500, 2200): "KITCHEN", (9500, 6200): "BEDROOM",
             (1500, 6700): "TOILET", (5000, 6900): "STAIRCASE"}
    from .geometry.layout import room_at

    for p, nm in names.items():
        r = room_at(b, p)
        if r is not None:
            b = apply_command(b, "rename_room", {"id": r.id, "name": nm.title()})
    b.source.labels = [(nm, p) for p, nm in names.items()]
    return b


def write_two_plan_dxf(path: str | Path) -> Path:
    """The sample house twice, side by side, titled like a real sheet: tests splitting
    several plans in one CAD drawing."""
    path = Path(path)
    one = write_sample_dxf(path.with_name(path.stem + "-one.dxf"))
    doc = ezdxf.readfile(one)
    msp = doc.modelspace()
    xs = [p[0] for e in msp.query("LINE") for p in (e.dxf.start, e.dxf.end)]
    ys = [p[1] for e in msp.query("LINE") for p in (e.dxf.start, e.dxf.end)]
    dx = max(xs) - min(xs) + 6000
    for e in list(msp):
        c = e.copy()
        c.translate(dx, 0, 0)
        msp.add_entity(c)
    for i, title in enumerate(("GROUND FLOOR PLAN", "FIRST FLOOR PLAN")):
        msp.add_text(title, height=300, dxfattribs={"layer": "A-ANNO",
                                                    "insert": (min(xs) + i * dx + 1000, min(ys) - 1500)})
    doc.saveas(path)
    one.unlink(missing_ok=True)
    return path
