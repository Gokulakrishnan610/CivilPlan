# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Drawing sheet set as a PDF (A3 landscape), drawn from the building model with PyMuPDF.

Sheets: one plan per floor (walls, doors with swings, windows, stairs, furniture, room names
and sizes, dimension chains, north arrow, plot and setbacks on the ground floor, the section
line), elevations from the four sides, section A-A (through the stair), and a schedules sheet (area statement, rooms, doors and windows, cost
summary). Every sheet has a title block with the engineer's details and a stamp box.
Scales are picked from 1:50 / 1:75 / 1:100 / 1:150 / 1:200 / 1:250 / 1:500 to fit.
"""

from __future__ import annotations

import math
from datetime import date

import pymupdf
from shapely.geometry import Polygon
from shapely.ops import unary_union

from ..cbr import levels as LV
from ..cbr.models import Building
from ..geometry import vec
from ..geometry.layout import footprint, inner_polygon, room_at, wall_poly, walls_union

PT = 72 / 25.4  # points per mm of paper
W, H = 420 * PT, 297 * PT  # A3 landscape
M = 10 * PT  # border margin
TB = 72 * PT  # title block width
SCALES = [50, 75, 100, 150, 200, 250, 500]
INK, GREY, LIGHT = (0, 0, 0), (0.45, 0.45, 0.45), (0.75, 0.75, 0.75)
WALL_FILL = (0.32, 0.32, 0.32)


def _t(s: str) -> str:
    """Text the built-in PDF font can show."""
    return (s.replace("≥", ">=").replace("≤", "<=").replace("–", "-").replace("—", "-").replace("₹", "Rs. ")
             .replace("’", "'"))


class Sheet:
    def __init__(self, doc, b: Building, title: str, number: str, scale: str, info: dict):
        self.page = doc.new_page(width=W, height=H)
        self.b, self.info = b, info
        self.sh = self.page.new_shape()
        self._frame(title, number, scale)

    # -- primitives ---------------------------------------------------------------------
    def line(self, a, c, w=0.5, color=INK, dashes=None):
        self.sh.draw_line(a, c)
        self.sh.finish(color=color, width=w, dashes=dashes)

    def poly(self, pts, w=0.5, color=INK, fill=None, closed=True):
        if len(pts) < 2:
            return
        self.sh.draw_polyline(list(pts) + ([pts[0]] if closed else []))
        self.sh.finish(color=color, fill=fill, width=w, closePath=closed)

    def text(self, p, s, size=7, color=INK, align="left", bold=False, rotate=0):
        self.commit()  # keep drawing order: shapes drawn so far go under this text
        s = _t(s)
        font = "hebo" if bold else "helv"
        tw = pymupdf.get_text_length(s, fontname=font, fontsize=size)
        x, y = p
        if rotate == 0:
            x -= {"left": 0, "center": tw / 2, "right": tw}[align]
            self.page.insert_text((x, y), s, fontsize=size, fontname=font, color=color)
        else:  # rotate 90: reads bottom-to-top
            y += {"left": 0, "center": tw / 2, "right": tw}[align]
            self.page.insert_text((x, y), s, fontsize=size, fontname=font, color=color, rotate=90)

    def commit(self):
        self.sh.commit()
        self.sh = self.page.new_shape()

    # -- frame and title block ----------------------------------------------------------
    def _frame(self, title, number, scale):
        b, info = self.b, self.info
        self.poly([(M, M), (W - M, M), (W - M, H - M), (M, H - M)], w=1.2)
        x0 = W - M - TB
        self.line((x0, M), (x0, H - M), w=1.0)
        y = M + 8 * PT
        self.text((x0 + 4 * PT, y), (info.get("firm") or "").upper(), 9, bold=True)
        y += 5 * PT
        for s in (info.get("engineer"), info.get("licence"), info.get("contact")):
            if s:
                self.text((x0 + 4 * PT, y), s, 6.5)
                y += 3.6 * PT
        rows = [("PROJECT", b.name), ("CLIENT", b.title_block.client), ("SITE", b.title_block.site_address),
                ("JOB NO.", b.title_block.job_no), ("DRAWING", title), ("SCALE", scale),
                ("DATE", date.today().strftime("%d %b %Y")), ("SHEET", number)]
        ry = H - M - 150 * PT
        for k, v in rows:
            self.line((x0, ry), (W - M, ry), w=0.4)
            self.text((x0 + 3 * PT, ry + 3.2 * PT), k, 5, GREY)
            self.text((x0 + 3 * PT, ry + 8 * PT), (v or "-")[:46], 8 if k in ("DRAWING", "SHEET") else 7,
                      bold=k in ("DRAWING", "SHEET", "PROJECT"))
            ry += 11 * PT
        self.line((x0, ry), (W - M, ry), w=0.4)
        # stamp box
        sy = ry + 3 * PT
        self.poly([(x0 + 4 * PT, sy), (W - M - 4 * PT, sy), (W - M - 4 * PT, H - M - 14 * PT), (x0 + 4 * PT, H - M - 14 * PT)],
                  w=0.4, color=GREY)
        self.text((x0 + 6 * PT, sy + 4 * PT), "ENGINEER'S SIGNATURE AND STAMP", 5, GREY)
        self.text((x0 + 4 * PT, H - M - 8 * PT), "Drawn with CivilPlan. Check all dimensions on site.", 5, GREY)
        self.text((x0 + 4 * PT, H - M - 4 * PT), "Not for construction until signed.", 5, GREY)

    @property
    def area(self):
        """Drawing area (x0, y0, x1, y1) in points."""
        return (M + 6 * PT, M + 6 * PT, W - M - TB - 6 * PT, H - M - 6 * PT)


def _fit_scale(span_x_mm, span_y_mm, box_w_pt, box_h_pt) -> int:
    for s in SCALES:
        if span_x_mm / s * PT <= box_w_pt and span_y_mm / s * PT <= box_h_pt:
            return s
    return SCALES[-1]


class PlanXform:
    def __init__(self, minx, miny, maxx, maxy, scale, box):
        self.s = scale
        bw = (maxx - minx) / scale * PT
        bh = (maxy - miny) / scale * PT
        self.ox = box[0] + (box[2] - box[0] - bw) / 2
        self.oy = box[1] + (box[3] - box[1] - bh) / 2
        self.minx, self.maxy = minx, maxy

    def __call__(self, p):
        return (self.ox + (p[0] - self.minx) / self.s * PT, self.oy + (self.maxy - p[1]) / self.s * PT)

    def len(self, mm):
        return mm / self.s * PT


def _rings(g):
    for poly in getattr(g, "geoms", [g]):
        if poly.geom_type != "Polygon" or poly.is_empty:
            continue
        yield list(poly.exterior.coords)
        for r in poly.interiors:
            yield list(r.coords)


def _dim(sh: Sheet, a, c, label, off_pt, horizontal=True):
    """A dimension line between page points a and c, offset by off_pt (outward)."""
    if horizontal:
        y = a[1] + off_pt
        A, C = (a[0], y), (c[0], y)
        sh.line((a[0], a[1] + (2 if off_pt > 0 else -2)), (a[0], y + (2 if off_pt > 0 else -2)), 0.25, GREY)
        sh.line((c[0], c[1] + (2 if off_pt > 0 else -2)), (c[0], y + (2 if off_pt > 0 else -2)), 0.25, GREY)
        sh.line(A, C, 0.3)
        for P in (A, C):
            sh.line((P[0] - 1.5, P[1] + 1.5), (P[0] + 1.5, P[1] - 1.5), 0.6)
        if abs(C[0] - A[0]) > 14:
            sh.text(((A[0] + C[0]) / 2, y - 1.5), label, 5.5, align="center")
    else:
        x = a[0] + off_pt
        A, C = (x, a[1]), (x, c[1])
        sh.line((a[0] + (2 if off_pt > 0 else -2), a[1]), (x + (2 if off_pt > 0 else -2), a[1]), 0.25, GREY)
        sh.line((c[0] + (2 if off_pt > 0 else -2), c[1]), (x + (2 if off_pt > 0 else -2), c[1]), 0.25, GREY)
        sh.line(A, C, 0.3)
        for P in (A, C):
            sh.line((P[0] - 1.5, P[1] + 1.5), (P[0] + 1.5, P[1] - 1.5), 0.6)
        if abs(C[1] - A[1]) > 14:
            sh.text((x - 1.5, (A[1] + C[1]) / 2), label, 5.5, align="center", rotate=90)


def _fmt(mm: float) -> str:
    return f"{mm / 1000:.2f}" if mm >= 1000 else f"{mm:.0f}"


def _north(sh: Sheet, center, deg):
    r = 7 * PT
    a = math.radians(-deg)  # plan up is `deg` clockwise from north → north arrow turned back
    tip = (center[0] + r * math.sin(a), center[1] - r * math.cos(a))
    left = (center[0] + r * 0.45 * math.sin(a - 2.4), center[1] - r * 0.45 * math.cos(a - 2.4))
    right = (center[0] + r * 0.45 * math.sin(a + 2.4), center[1] - r * 0.45 * math.cos(a + 2.4))
    sh.sh.draw_circle(center, r)
    sh.sh.finish(color=INK, width=0.4)
    sh.poly([tip, left, center], fill=INK, w=0.3)
    sh.poly([tip, right, center], w=0.3)
    sh.text((tip[0] + 2 * math.sin(a) - 2, tip[1] - 3 * math.cos(a) - 1), "N", 7, bold=True)


def _outline(v: Building):
    polys = [Polygon(r.polygon) for r in v.rooms if len(r.polygon) >= 3]
    if not polys:
        return None
    max_t = max((w.thickness for w in v.walls), default=230)
    return unary_union(polys).buffer(max_t / 2, join_style="mitre")


# ---- floor plan -----------------------------------------------------------------------------


def plan_sheet(doc, b: Building, lid: str, number: str, info: dict, ground: bool, cut_y: float | None = None):
    v = LV.level_view(b, lid)
    lv = LV.get_level(b, lid)
    pts = [p for w in v.walls for p in (w.start, w.end)]
    if not pts:
        return
    minx, miny = min(p[0] for p in pts), min(p[1] for p in pts)
    maxx, maxy = max(p[0] for p in pts), max(p[1] for p in pts)
    site = b.site if ground else None
    if site:
        minx, miny = min(minx, site.origin[0]), min(miny, site.origin[1])
        maxx, maxy = max(maxx, site.origin[0] + site.width), max(maxy, site.origin[1] + site.depth)
    pad = 2600  # room for dimension chains
    minx, miny, maxx, maxy = minx - pad, miny - pad, maxx + pad, maxy + pad
    box = (M + 6 * PT, M + 6 * PT, W - M - TB - 6 * PT, H - M - 6 * PT)
    scale = _fit_scale(maxx - minx, maxy - miny, box[2] - box[0], box[3] - box[1] - 10 * PT)
    sh = Sheet(doc, b, f"{lv.name} plan", number, f"1:{scale} on A3", info)
    X = PlanXform(minx, miny, maxx, maxy, scale, (box[0], box[1], box[2], box[3] - 10 * PT))

    # plot and setbacks
    if site:
        ox, oy = site.origin
        corners = [(ox, oy), (ox + site.width, oy), (ox + site.width, oy + site.depth), (ox, oy + site.depth)]
        sh.poly([X(p) for p in corners], w=0.6, color=GREY, fill=None)
        for side in site.road_sides:
            a, c = {"bottom": (corners[0], corners[1]), "top": (corners[3], corners[2]),
                    "left": (corners[0], corners[3]), "right": (corners[1], corners[2])}[side]
            mid = X(vec.lerp(a, c, 0.5))
            off = {"bottom": (0, 12), "top": (0, -8), "left": (-12, 0), "right": (12, 0)}[side]
            sh.text((mid[0] + off[0], mid[1] + off[1]), f"ROAD {site.road_width / 1000:.1f} m WIDE", 6.5, GREY,
                    align="center", rotate=90 if side in ("left", "right") else 0)
        out = _outline(v)
        if out is not None:
            fx0, fy0, fx1, fy1 = out.bounds
            cy, cx = (fy0 + fy1) / 2, (fx0 + fx1) / 2
            for a, c, horiz in (((ox, cy), (fx0, cy), True), ((fx1, cy), (ox + site.width, cy), True),
                                ((cx, oy), (cx, fy0), False), ((cx, fy1), (cx, oy + site.depth), False)):
                A, C = X(a), X(c)
                gap = abs(c[0] - a[0]) if horiz else abs(c[1] - a[1])
                if gap < 100:
                    continue
                sh.line(A, C, 0.3, GREY, dashes="[2 2] 0")
                mid = ((A[0] + C[0]) / 2, (A[1] + C[1]) / 2)
                sh.text((mid[0], mid[1] - 1.5) if horiz else (mid[0] - 1.5, mid[1]), _fmt(gap), 5.5, GREY,
                        align="center", rotate=0 if horiz else 90)

    # furniture (light, under everything)
    for f in v.furniture:
        fp = footprint(f.position, f.size, f.rotation)
        sh.poly([X(p) for p in list(fp.exterior.coords)[:-1]], w=0.3, color=LIGHT)
    # the stair from the floor below arrives here: its treads dashed and "DN"
    ids_ = LV.level_ids(b)
    if ids_.index(lid) > 0:
        from ..cbr.stairs import steps as _steps, to_plan as _tp, walk_line as _walk

        for st in LV.level_view(b, ids_[ids_.index(lid) - 1]).stairs:
            for x0_, y0_, x1_, y1_, _ in _steps(st, 3150):
                sh.poly([X(_tp(st, p_)) for p_ in ((x0_, y0_), (x1_, y0_), (x1_, y1_), (x0_, y1_))], w=0.25,
                        color=GREY)
            path = [X(_tp(st, p_)) for p_ in _walk(st)]
            for p0, p1 in zip(path, path[1:]):
                sh.line(p0, p1, 0.3, GREY)
            mid = path[len(path) // 2]
            sh.text((mid[0] - 4, mid[1] + 2), "DN", 5.5, GREY, bold=True)
    # stairs
    for st in v.stairs:
        r = math.radians(st.rotation)
        Lc = lambda x, y: X((st.position[0] + x * math.cos(r) - y * math.sin(r),  # noqa: E731
                              st.position[1] + x * math.sin(r) + y * math.cos(r)))
        from ..cbr.stairs import steps, walk_line

        w2, l2 = st.width / 2, st.length / 2
        sh.poly([Lc(-w2, -l2), Lc(w2, -l2), Lc(w2, l2), Lc(-w2, l2)], w=0.5)
        for x0, y0, x1, y1, _ in steps(st, 3150):
            sh.poly([Lc(x0, y0), Lc(x1, y0), Lc(x1, y1), Lc(x0, y1)], w=0.3)
        path = [Lc(*q) for q in walk_line(st)]
        for p0, p1 in zip(path, path[1:]):
            sh.line(p0, p1, 0.4)
        a, c = path[0], path[-1]
        d = vec.unit(vec.sub(c, path[-2]))
        n = vec.perp(d)
        sh.poly([c, vec.add(vec.sub(c, vec.mul(d, 4)), vec.mul(n, 2)), vec.sub(vec.sub(c, vec.mul(d, 4)), vec.mul(n, 2))], fill=INK, w=0.3)
        sh.text(vec.add(a, (2, 6)), "UP", 5.5, bold=True)

    # walls: one solid outline, cut at openings
    body = walls_union(v)
    cuts = []
    for o in v.openings:
        w = v.wall(o.wall_id)
        cuts.append(wall_poly(w, o.offset - o.width / 2, o.offset + o.width / 2, extra=2))
    if cuts:
        body = body.difference(unary_union(cuts))
    for ring in _rings(body):
        sh.sh.draw_polyline([X(p) for p in ring])
    sh.sh.finish(color=INK, fill=WALL_FILL, width=0.6, even_odd=True, closePath=True)

    # openings
    for o in v.openings:
        w = v.wall(o.wall_id)
        d = vec.unit(vec.sub(w.end, w.start))
        nrm = vec.perp(d)
        h = w.thickness / 2
        P = lambda s, t: X(vec.add(vec.add(w.start, vec.mul(d, s)), vec.mul(nrm, t)))  # noqa: E731
        a, z = o.offset - o.width / 2, o.offset + o.width / 2
        if o.kind == "window":
            for t in (-h, -h / 3, h / 3, h):
                sh.line(P(a, t), P(z, t), 0.35 if abs(t) < h else 0.5)
        elif o.kind == "door":
            sg = 1 if o.swing == "left" else -1
            sh_, sf = (a, z) if o.hinge == "start" else (z, a)
            hinge = vec.add(vec.add(w.start, vec.mul(d, sh_)), vec.mul(nrm, sg * h))
            tip = vec.add(hinge, vec.mul(nrm, sg * o.width))
            sh.line(X(hinge), X(tip), 0.6)
            start = math.atan2(*(vec.sub(vec.add(vec.add(w.start, vec.mul(d, sf)), vec.mul(nrm, sg * h)), hinge))[::-1])
            end = math.atan2(*(vec.sub(tip, hinge))[::-1])
            diff = (end - start + math.pi) % (2 * math.pi) - math.pi
            arc = [X(vec.add(hinge, (o.width * math.cos(start + diff * k / 16), o.width * math.sin(start + diff * k / 16))))
                   for k in range(17)]
            sh.poly(arc, w=0.3, closed=False)

    # room names and sizes
    walls = walls_union(v)
    for r in v.rooms:
        inner = inner_polygon(v, r, walls)
        if inner.is_empty:
            continue
        x0, y0, x1, y1 = inner.bounds
        free = inner
        for st in v.stairs:  # keep the label off the treads
            free = free.difference(footprint(st.position, (st.width + 300, st.length + 300, 0), st.rotation))
        if free.is_empty or free.area < 0.6e6:
            free = inner
        if free.geom_type == "MultiPolygon":
            free = max(free.geoms, key=lambda g: g.area)
        c = free.centroid if free.contains(free.centroid) else free.representative_point()
        p = X((c.x, c.y))
        sh.text((p[0], p[1] - 2), r.name.upper(), 7 if X.len(x1 - x0) > 40 else 5.5, align="center", bold=True)
        sh.text((p[0], p[1] + 5), f"{(x1 - x0) / 1000:.2f} x {(y1 - y0) / 1000:.2f}", 5.5, align="center")
        sh.text((p[0], p[1] + 11), f"{r.area_m2:.1f} m²", 5.5, GREY, align="center")

    # dimension chains (centre lines of walls), bottom and left, plus overall
    out = _outline(v)
    if out is not None:
        fx0, fy0, fx1, fy1 = out.bounds
        xs = sorted({round(p[0]) for w in v.walls for p in (w.start, w.end) if abs(w.start[0] - w.end[0]) < 1})
        ys = sorted({round(p[1]) for w in v.walls for p in (w.start, w.end) if abs(w.start[1] - w.end[1]) < 1})

        def thin(vals):
            outv = []
            for x in vals:
                if not outv or x - outv[-1] > 300:
                    outv.append(x)
            return outv

        xs, ys = thin(xs), thin(ys)
        base_b, base_l = X((fx0, fy0)), X((fx0, fy0))
        for a, c in zip(xs, xs[1:]):
            _dim(sh, (X((a, fy0))[0], base_b[1]), (X((c, fy0))[0], base_b[1]), _fmt(c - a), 8 * PT)
        _dim(sh, (X((fx0, fy0))[0], base_b[1]), (X((fx1, fy0))[0], base_b[1]), _fmt(fx1 - fx0), 14 * PT)
        for a, c in zip(ys, ys[1:]):
            _dim(sh, (base_l[0], X((fx0, a))[1]), (base_l[0], X((fx0, c))[1]), _fmt(c - a), -8 * PT, horizontal=False)
        _dim(sh, (base_l[0], X((fx0, fy0))[1]), (base_l[0], X((fx0, fy1))[1]), _fmt(fy1 - fy0), -14 * PT, horizontal=False)

    if cut_y is not None:
        _section_mark(sh, X, b, v, cut_y)
    x0, y0, x1, y1 = sh.area
    _north(sh, (x1 - 12 * PT, y0 + 12 * PT), b.site.north_deg if b.site else 0)
    sh.text((x0, y1 - 2 * PT), f"{lv.name.upper()} PLAN", 10, bold=True)
    sh.text((x0, y1 + 2 * PT), f"Scale 1:{scale}. Dimensions in metres (wall centre lines); sizes in rooms are clear inside.",
            5.5, GREY)
    sh.commit()


# ---- elevations -------------------------------------------------------------------------------


def _facade(b: Building, view: str):
    """Exterior walls seen from one side: [(depth, x0, x1, z0, z1, wall, level elevation, v)] and
    the horizontal extent. view: bottom / top / left / right (the side you stand on)."""
    look = {"bottom": (0, 1), "top": (0, -1), "left": (1, 0), "right": (-1, 0)}[view]
    # left-to-right on the sheet, as seen by someone standing on that side
    across = {"bottom": (1, 0), "top": (-1, 0), "left": (0, -1), "right": (0, 1)}[view]
    items = []
    for lid in LV.level_ids(b):
        v = LV.level_view(b, lid)
        z0 = LV.get_level(b, lid).elevation
        for w in v.walls:
            d = vec.unit(vec.sub(w.end, w.start))
            n = vec.perp(d)
            mid = vec.lerp(w.start, w.end, 0.5)
            outside = None
            for s in (1, -1):
                if room_at(v, vec.add(mid, vec.mul(n, s * (w.thickness / 2 + 250)))) is None:
                    outside = vec.mul(n, s)
            if outside is None or vec.dot(outside, look) > -0.2:
                continue  # inside wall, or facing away
            face = vec.add(mid, vec.mul(outside, w.thickness / 2))
            xa = vec.dot(vec.add(w.start, vec.mul(outside, w.thickness / 2)), across)
            xb = vec.dot(vec.add(w.end, vec.mul(outside, w.thickness / 2)), across)
            depth = vec.dot(face, look)
            items.append((depth, min(xa, xb), max(xa, xb), z0, z0 + w.height, w, v, xa > xb, across))
    return items, across


def elevation_sheet(doc, b: Building, number: str, info: dict):
    views = [("bottom", "FRONT"), ("top", "REAR"), ("left", "LEFT SIDE"), ("right", "RIGHT SIDE")]
    if b.site and b.site.road_sides:
        front = b.site.road_sides[0]
        opp = {"bottom": "top", "top": "bottom", "left": "right", "right": "left"}[front]
        side = [s for s in ("left", "right", "bottom", "top") if s not in (front, opp)]
        views = [(front, "FRONT"), (opp, "REAR"), (side[0], "SIDE"), (side[1], "SIDE")]
    data = [(_facade(b, v)[0], v, name) for v, name in views]
    if not any(d[0] for d in data):
        return
    top_z = max((it[4] for d in data for it in d[0]), default=3000) + b.settings.slab_thickness + 2200  # parapet / roof
    span = max((max(it[2] for it in d[0]) - min(it[1] for it in d[0])) for d in data if d[0])
    x0, y0, x1, y1 = (M + 6 * PT, M + 6 * PT, W - M - TB - 6 * PT, H - M - 6 * PT)
    cw, ch = (x1 - x0) / 2, (y1 - y0) / 2
    scale = _fit_scale(span + 2000, top_z + 1500, cw - 10 * PT, ch - 16 * PT)
    sh = Sheet(doc, b, "Elevations", number, f"1:{scale} on A3", info)
    for k, (items, view, name) in enumerate(data):
        if not items:
            continue
        cx0 = x0 + (k % 2) * cw
        cy0 = y0 + (k // 2) * ch
        lo = min(it[1] for it in items)
        hi = max(it[2] for it in items)
        gx = cx0 + (cw - (hi - lo) / scale * PT) / 2
        gy = cy0 + ch - 16 * PT  # ground line
        P = lambda x, z: (gx + (x - lo) / scale * PT, gy - z / scale * PT)  # noqa: E731
        # slab bands and roof
        for lid in LV.level_ids(b):
            lv = LV.get_level(b, lid)
            lvl_items = [it for it in items if it[3] == lv.elevation]
            if not lvl_items:
                continue
            a, c = min(it[1] for it in lvl_items), max(it[2] for it in lvl_items)
            if lv.elevation > 0:
                sh.poly([P(a, lv.elevation - b.settings.slab_thickness), P(c, lv.elevation - b.settings.slab_thickness),
                         P(c, lv.elevation), P(a, lv.elevation)], w=0.5, fill=(0.85, 0.85, 0.85))
        from ..assets.materials import FACADES

        F = FACADES.get(b.finishes.facade or "")
        wall_fill = tuple(min(1.0, 0.15 + 0.85 * ch_) for ch_ in F["wall"][0]) if F else (1, 1, 1)
        accent = F["accent"][0] if F else (0.6, 0.6, 0.6)
        # plinth band under the ground floor
        if F:
            ground_items = [it for it in items if it[3] == 0]
            if ground_items:
                pa, pc = min(it[1] for it in ground_items), max(it[2] for it in ground_items)
                sh.poly([P(pa, -450), P(pc, -450), P(pc, 0), P(pa, 0)], w=0.5, fill=accent)
        # walls far → near (nearer walls cover farther ones)
        for depth, a, c, z0, z1, w, v, rev, across in sorted(items, key=lambda t: -t[0]):
            sh.poly([P(a, z0), P(c, z0), P(c, z1), P(a, z1)], w=0.6, fill=wall_fill)
            d = vec.unit(vec.sub(w.end, w.start))
            for o in v.openings:
                if o.wall_id != w.id:
                    continue
                s0, s1 = o.offset - o.width / 2, o.offset + o.width / 2
                xa = vec.dot(vec.add(w.start, vec.mul(d, s0)), across)
                xb = vec.dot(vec.add(w.start, vec.mul(d, s1)), across)
                xa, xb = min(xa, xb), max(xa, xb)
                zb = z0 + (o.sill if o.kind == "window" else 0)
                zt = zb + o.height
                if o.kind == "window":
                    sh.poly([P(xa, zb), P(xb, zb), P(xb, zt), P(xa, zt)], w=0.5, fill=(0.86, 0.92, 0.96))
                    sh.line(P((xa + xb) / 2, zb), P((xa + xb) / 2, zt), 0.4)
                    sh.line(P(xa - 50, zb - 40), P(xb + 50, zb - 40), 0.6)
                    if F and F.get("chajja"):  # sunshade over the window
                        sh.poly([P(xa - 150, zt + 60), P(xb + 150, zt + 60), P(xb + 150, zt + 135), P(xa - 150, zt + 135)],
                                w=0.5, fill=(0.62, 0.62, 0.60))
                elif o.kind == "door":
                    sh.poly([P(xa, zb), P(xb, zb), P(xb, zt), P(xa, zt)], w=0.5, fill=(0.80, 0.68, 0.55))
                else:
                    # an open bay (sit-out, porch, balcony): you see into the shade behind it
                    sh.poly([P(xa, zb), P(xb, zb), P(xb, zt), P(xa, zt)], w=0.6, fill=(0.80, 0.79, 0.76))
                    if F and F.get("pillars") and o.width >= 1800:
                        k_ = max(2, math.ceil(o.width / 2200) + 1)
                        for i_ in range(k_):
                            px = xa + 180 + (xb - xa - 360) * i_ / (k_ - 1)
                            sh.poly([P(px - 120, zb), P(px + 120, zb), P(px + 120, zt), P(px - 120, zt)], w=0.4,
                                    fill=F["frame"][0])
                    if z0 > 0:  # upstairs: a railing across the balcony
                        sh.line(P(xa, zb + 1000), P(xb, zb + 1000), 0.9)
                        n_ = max(2, int((xb - xa) / 120))
                        for i_ in range(1, n_):
                            xx = xa + (xb - xa) * i_ / n_
                            sh.line(P(xx, zb), P(xx, zb + 1000), 0.25)
        # roof over the top floor: hipped tiles, or the slab with its parapet
        top_items = [it for it in items if it[3] == max(i[3] for i in items)]
        a, c = min(it[1] for it in top_items), max(it[2] for it in top_items)
        zt = max(it[4] for it in top_items)
        if F and F["roof"] == "hip":
            ov = F.get("overhang", 750)
            from shapely.ops import unary_union as _uu
            from shapely.geometry import Polygon as _Poly

            vt = LV.level_view(b, LV.level_ids(b)[-1])
            fp = _uu([_Poly(r.polygon) for r in vt.rooms if len(r.polygon) >= 3])
            bx0, by0, bx1, by1 = fp.bounds
            wid, dep = (bx1 - bx0, by1 - by0) if view in ("bottom", "top") else (by1 - by0, bx1 - bx0)
            hgt = min(wid, dep) / 2 * math.tan(math.radians(F.get("pitch", 30)))
            if wid >= dep:  # ridge runs across the view: a trapezoid
                inset = dep / 2
                pts = [P(a - ov, zt), P(c + ov, zt), P(c - inset + ov * 0, zt + hgt), P(a + inset, zt + hgt)]
            else:  # gable-like triangle seen end on
                mid = (a + c) / 2
                pts = [P(a - ov, zt), P(c + ov, zt), P(mid, zt + hgt)]
            sh.poly(pts, w=0.6, fill=F["roof_color"][0])
            sh.poly([P(a - ov, zt - 180), P(c + ov, zt - 180), P(c + ov, zt), P(a - ov, zt)], w=0.4, fill=F["frame"][0])
        else:
            st_ = b.settings.slab_thickness
            sh.poly([P(a - 150, zt), P(c + 150, zt), P(c + 150, zt + st_), P(a - 150, zt + st_)],
                    w=0.6, fill=(0.85, 0.85, 0.85))
            ph = F.get("parapet", 0) if F else 0
            if ph:
                sh.poly([P(a - 150, zt + st_), P(c + 150, zt + st_), P(c + 150, zt + st_ + ph - 75),
                         P(a - 150, zt + st_ + ph - 75)], w=0.6, fill=wall_fill)
                sh.poly([P(a - 175, zt + st_ + ph - 75), P(c + 175, zt + st_ + ph - 75), P(c + 175, zt + st_ + ph),
                         P(a - 175, zt + st_ + ph)], w=0.5, fill=accent)
        sh.line(P(lo - 1000, 0), P(hi + 1000, 0), 1.2)
        # level marks
        for lv in b.levels:
            q = P(hi + 1300, lv.elevation)
            sh.line((q[0], q[1]), (q[0] + 6, q[1]), 0.4)
            sh.text((q[0] + 7, q[1] + 2), f"+{lv.elevation / 1000:.2f} {lv.name}", 5.5)
        sh.text((cx0 + cw / 2, gy + 9 * PT), f"{name} ELEVATION", 8, align="center", bold=True)
    sh.text((x0, y1 + 2 * PT), f"Scale 1:{scale}. Levels in metres from ground floor.", 5.5, GREY)
    sh.commit()


# ---- section ----------------------------------------------------------------------------------


def section_y(b: Building) -> float | None:
    """Where section A-A cuts (a line of constant plan y): through the ground-floor stair if
    there is one, else through the middle, kept off wall lines."""
    v = LV.level_view(b, LV.first_level(b))
    out = _outline(v)
    if out is None:
        return None
    if v.stairs:
        y = v.stairs[0].position[1]
    else:
        y = (out.bounds[1] + out.bounds[3]) / 2
    for _ in range(20):
        near = [w for w in v.walls if abs(w.start[1] - w.end[1]) < 1 and abs(w.start[1] - y) < w.thickness / 2 + 250]
        if not near:
            break
        y += 350
    return y


def section_sheet(doc, b: Building, number: str, info: dict, yc: float):
    """Section A-A, looking towards plan +y: cut walls and slabs solid, walls beyond in outline."""
    from shapely.geometry import LineString

    ids = LV.level_ids(b)
    views = {lid: LV.level_view(b, lid) for lid in ids}
    elev = {lid: LV.get_level(b, lid).elevation for lid in ids}
    st_h = b.settings.slab_thickness
    outs = {lid: _outline(v) for lid, v in views.items()}
    xs = [x for g in outs.values() if g is not None for x in (g.bounds[0], g.bounds[2])]
    if not xs:
        return
    lo, hi = min(xs), max(xs)
    top = max(elev[l] + LV.level_top(views[l], l) for l in ids) + st_h
    x0, y0, x1, y1 = (M + 6 * PT, M + 6 * PT, W - M - TB - 6 * PT, H - M - 6 * PT)
    scale = _fit_scale(hi - lo + 5000, top + 2500, x1 - x0 - 30 * PT, y1 - y0 - 30 * PT)
    sh = Sheet(doc, b, "Section A-A", number, f"1:{scale} on A3", info)
    gx = x0 + (x1 - x0 - (hi - lo) / scale * PT) / 2
    gy = y0 + (y1 - y0 + top / scale * PT) / 2  # ground line: drawing centred on the sheet
    P = lambda x, z: (gx + (x - lo) / scale * PT, gy - z / scale * PT)  # noqa: E731
    cut = LineString([(lo - 10000, yc), (hi + 10000, yc)])
    CUT = (0.18, 0.18, 0.18)

    for lid in ids:
        v, z0 = views[lid], elev[lid]
        hgt = LV.level_top(v, lid)
        # walls beyond the cut, facing us: outline with their openings (nearest last)
        beyond = []
        for w in v.walls:
            if abs(w.start[1] - w.end[1]) > abs(w.start[0] - w.end[0]) * 0.3:
                continue  # only walls running across the view
            yw = (w.start[1] + w.end[1]) / 2
            if yw <= yc:
                continue
            beyond.append((yw, w))
        for yw, w in sorted(beyond, key=lambda t: -t[0]):
            a, c = sorted((w.start[0], w.end[0]))
            sh.poly([P(a, z0), P(c, z0), P(c, z0 + w.height), P(a, z0 + w.height)], w=0.3, color=GREY, fill=(1, 1, 1))
            d = vec.unit(vec.sub(w.end, w.start))
            for o in v.openings:
                if o.wall_id != w.id:
                    continue
                xa = w.start[0] + d[0] * (o.offset - o.width / 2)
                xb = w.start[0] + d[0] * (o.offset + o.width / 2)
                xa, xb = min(xa, xb), max(xa, xb)
                zb = z0 + (o.sill if o.kind == "window" else 0)
                sh.poly([P(xa, zb), P(xb, zb), P(xb, zb + o.height), P(xa, zb + o.height)], w=0.3, color=GREY,
                        fill=(0.90, 0.94, 0.97) if o.kind == "window" else (0.93, 0.89, 0.84))
        # stairs on this floor crossing the cut: their profile
        for st in v.stairs:
            fp = footprint(st.position, (st.width, st.length, 0), st.rotation)
            if not fp.intersects(cut):
                continue
            up = elev[ids[ids.index(lid) + 1]] - z0 if ids.index(lid) + 1 < len(ids) else hgt + st_h
            from shapely.geometry import LineString as _LS, Polygon as _P

            from ..cbr.stairs import steps as stair_steps, to_plan

            line = _LS([(-1e7, yc), (1e7, yc)])
            for x0_, y0_, x1_, y1_, step_top in stair_steps(st, up):
                q = _P([to_plan(st, p_) for p_ in ((x0_, y0_), (x1_, y0_), (x1_, y1_), (x0_, y1_))])
                seg = q.intersection(line)
                if seg.is_empty:
                    continue
                xa, xb = seg.bounds[0], seg.bounds[2]
                sh.poly([P(xa, z0), P(xb, z0), P(xb, z0 + step_top), P(xa, z0 + step_top)], w=0.4, fill=CUT)
        # floor slab of this floor (cut), roof over the top floor
        for g, zb, zt in ((outs[lid], z0 - st_h, z0),) + (((outs[lid], z0 + hgt, z0 + hgt + st_h),) if lid == ids[-1] else ()):
            if g is None:
                continue
            slab = g
            if zb == z0 - st_h and ids.index(lid) > 0:  # open over the stair below
                for st in views[ids[ids.index(lid) - 1]].stairs:
                    from ..geometry.build3d import stair_hole

                    slab = slab.difference(stair_hole(st))
            seg = slab.intersection(cut)
            for part in getattr(seg, "geoms", [seg]):
                if part.is_empty or part.geom_type != "LineString":
                    continue
                a, c = sorted((part.coords[0][0], part.coords[-1][0]))
                sh.poly([P(a, zb), P(c, zb), P(c, zt), P(a, zt)], w=0.5, fill=CUT)
        # cut walls: solid, with openings left open (sill below, lintel above)
        for w in v.walls:
            hit = LineString([w.start, w.end]).intersection(cut)
            if hit.is_empty or hit.geom_type != "Point":
                continue
            d = vec.unit(vec.sub(w.end, w.start))
            if abs(d[0]) > 0.97:
                continue  # parallel to the cut
            half = w.thickness / 2 / max(abs(d[1]), 0.2)
            xa, xb = hit.x - half, hit.x + half
            s_at = vec.dot(vec.sub((hit.x, hit.y), w.start), d)
            gaps = [(o.sill if o.kind == "window" else 0, (o.sill if o.kind == "window" else 0) + o.height)
                    for o in v.openings if o.wall_id == w.id and abs(o.offset - s_at) <= o.width / 2]
            zs = [0.0]
            for gb, gt in sorted(gaps):
                zs += [gb, gt]
            zs.append(w.height)
            for za, zz in zip(zs[0::2], zs[1::2]):
                if zz - za > 1:
                    sh.poly([P(xa, z0 + za), P(xb, z0 + za), P(xb, z0 + zz), P(xa, z0 + zz)], w=0.6, fill=CUT)
            for gb, gt in gaps:
                if gt - gb > 1:
                    sh.line(P(hit.x, z0 + gb), P(hit.x, z0 + gt), 0.25, GREY)
        # room names along the cut, at this floor
        for r in v.rooms:
            if len(r.polygon) < 3:
                continue
            seg = Polygon(r.polygon).intersection(cut)
            if seg.is_empty or seg.length < 900:
                continue
            q = P(seg.centroid.x, z0 + hgt - 450)
            sh.text(q, r.name.upper(), 6, GREY, align="center")
        # level mark and storey height
        q = P(hi + 900, z0)
        sh.line(q, (q[0] + 6, q[1]), 0.4)
        sh.text((q[0] + 7, q[1] + 2), f"+{z0 / 1000:.2f} {LV.get_level(b, lid).name}", 5.5)
        _dim(sh, P(lo - 300, z0), P(lo - 300, z0 + hgt), _fmt(hgt), -8 * PT, horizontal=False)
    sh.line(P(lo - 1500, 0), P(hi + 1500, 0), 1.2)
    q = P(hi + 900, top)
    sh.text((q[0] + 7, q[1] + 2), f"+{top / 1000:.2f} top of roof", 5.5)
    sh.text((x0, y1 - 2 * PT), "SECTION A-A", 10, bold=True)
    sh.text((x0, y1 + 2 * PT), f"Scale 1:{scale}. Cut parts solid; walls beyond in outline. Levels in metres.", 5.5, GREY)
    sh.commit()


def _section_mark(sh: Sheet, X, b: Building, v: Building, yc: float):
    """The A-A cut line on a plan, with arrows looking towards plan +y."""
    out = _outline(v)
    if out is None:
        return
    a, c = X((out.bounds[0] - 1200, yc)), X((out.bounds[2] + 1200, yc))
    sh.line(a, c, 0.5, INK, dashes="[8 2 2 2] 0")
    for p in (a, c):
        sh.line(p, (p[0], p[1] - 9), 0.9)
        sh.poly([(p[0] - 2.2, p[1] - 6), (p[0] + 2.2, p[1] - 6), (p[0], p[1] - 10)], fill=INK, w=0.3)
        sh.text((p[0] + (-6 if p is a else 3), p[1] + 3), "A", 8, bold=True)


# ---- schedules -----------------------------------------------------------------------------------


def _table(sh: Sheet, x, y, cols, rows, title, size=6.0):
    """cols: [(header, width_pt, align)], rows: list of lists of str. Returns the y below it."""
    sh.text((x, y), title, 8, bold=True)
    y += 4 * PT
    rh = 4.6 * PT
    tw = sum(c[1] for c in cols)
    sh.poly([(x, y), (x + tw, y), (x + tw, y + rh), (x, y + rh)], w=0.4, fill=(0.91, 0.93, 0.96))
    cx = x
    for hdr, wdt, al in cols:
        sh.text((cx + (wdt - 2 if al == "right" else 2), y + rh - 1.4 * PT), hdr, size, bold=True, align=al)
        cx += wdt
    y += rh
    for r in rows:
        bold = bool(r and isinstance(r[0], str) and r[0].startswith("**"))
        cx = x
        for (hdr, wdt, al), val in zip(cols, r):
            s = str(val).replace("**", "")
            sh.text((cx + (wdt - 2 if al == "right" else 2), y + rh - 1.4 * PT), s, size, bold=bold, align=al)
            cx += wdt
        y += rh
        sh.line((x, y), (x + tw, y), 0.2, LIGHT)
    return y + 6 * PT


def schedule_sheet(doc, b: Building, number: str, info: dict, estimate: dict | None):
    sh = Sheet(doc, b, "Schedules", number, "-", info)
    x0, y0, x1, y1 = sh.area
    colw = (x1 - x0 - 10 * PT) / 2
    # area statement
    rows = []
    built_total = 0.0
    for lid in LV.level_ids(b):
        v = LV.level_view(b, lid)
        out = _outline(v)
        built = out.area / 1e6 if out is not None else 0
        built_total += built
        carpet = sum(r.area_m2 for r in v.rooms)
        rows.append([LV.get_level(b, lid).name, f"{built:.1f}", f"{carpet:.1f}"])
    rows.append(["**Total", f"{built_total:.1f}", f"{sum(r.area_m2 for r in b.rooms):.1f}"])
    if b.site:
        plot = b.site.width * b.site.depth / 1e6
        rows.append([f"Plot {b.site.width / 1000:.2f} x {b.site.depth / 1000:.2f} m", f"{plot:.1f}", ""])
        rows.append(["FSI (built-up / plot)", f"{built_total / plot:.2f}", ""])
    y = _table(sh, x0, y0 + 4 * PT, [("Floor", colw * 0.5, "left"), ("Built-up m²", colw * 0.25, "right"),
                                       ("Carpet m²", colw * 0.25, "right")], rows, "AREA STATEMENT")
    # rooms
    rows = []
    for lid in LV.level_ids(b):
        for r in sorted((r for r in b.rooms if r.level == lid), key=lambda r: r.name):
            rows.append([LV.get_level(b, lid).name, r.name, f"{r.area_m2:.2f}"])
    y = _table(sh, x0, y, [("Floor", colw * 0.3, "left"), ("Room", colw * 0.45, "left"), ("Carpet m²", colw * 0.25, "right")],
               rows[:40], "ROOM SCHEDULE")

    # doors and windows, marked by size
    marks: dict[tuple, dict] = {}
    for o in b.openings:
        if o.kind == "void":
            continue
        key = (o.kind, round(o.width / 10) * 10, round(o.height / 10) * 10, round((o.sill if o.kind == "window" else 0) / 10) * 10)
        marks.setdefault(key, {"n": 0})["n"] += 1
    rows = []
    counters = {"door": 0, "window": 0}
    for key in sorted(marks, key=lambda k: (k[0], -k[1])):
        kind, wd, ht, sill = key
        counters[kind] += 1
        mark = f"{'D' if kind == 'door' else 'W'}{counters[kind]}"
        rows.append([mark, kind.title(), f"{wd:.0f} x {ht:.0f}", f"{sill:.0f}" if kind == "window" else "-", str(marks[key]["n"])])
    xr = x0 + colw + 10 * PT
    yr = _table(sh, xr, y0 + 4 * PT, [("Mark", colw * 0.14, "left"), ("Type", colw * 0.22, "left"),
                                        ("W x H (mm)", colw * 0.28, "left"), ("Sill (mm)", colw * 0.18, "right"),
                                        ("No.", colw * 0.18, "right")], rows, "DOOR AND WINDOW SCHEDULE")
    if estimate:
        rows = [[r["description"][:58], f"{r['qty']:,.2f} {r['unit']}", f"{r['amount']:,.0f}"] for r in estimate["rows"]]
        rows.append(["**Subtotal", "", f"{estimate['subtotal']:,.0f}"])
        rows.append([f"**Contingencies {estimate['contingency_pct']:g}%", "", f"{estimate['contingency']:,.0f}"])
        rows.append(["**Estimated cost", "", f"{estimate['total']:,.0f}"])
        yr = _table(sh, xr, yr, [("Item", colw * 0.56, "left"), ("Quantity", colw * 0.22, "right"),
                                 ("Amount (Rs.)", colw * 0.22, "right")], rows, "COST ESTIMATE (SUMMARY)", size=5.5)
        sh.text((xr, yr - 3 * PT), f"Rates: {estimate['pack_name']}.", 5, GREY)
        words, line, yy = estimate["excluded"].split(), "", yr + 0.5 * PT
        for wd in words:
            if len(line) + len(wd) > 110:
                sh.text((xr, yy), line, 5, GREY)
                line, yy = "", yy + 3 * PT
            line = f"{line} {wd}".strip()
        sh.text((xr, yy), line, 5, GREY)
    sh.commit()


def to_pdf(b: Building, info: dict | None = None, estimate: dict | None = None) -> bytes:
    info = info or {}
    doc = pymupdf.open()
    ids = LV.level_ids(b)
    n = 1
    yc = section_y(b)
    for i, lid in enumerate(ids):
        plan_sheet(doc, b, lid, f"A-{100 + n}", info, ground=i == 0, cut_y=yc)
        n += 1
    elevation_sheet(doc, b, f"A-{200 + 1}", info)
    if yc is not None:
        section_sheet(doc, b, "A-202", info, yc)
    schedule_sheet(doc, b, "A-301", info, estimate)
    doc.set_metadata({"title": f"{b.name} drawings", "creator": "CivilPlan"})
    return doc.tobytes(garbage=3, deflate=True)
