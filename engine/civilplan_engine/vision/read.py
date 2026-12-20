# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Scanned PDFs, images and phone photos → building.

  1. clean-up (image.py): sheet perspective, lighting, deskew, ink mask
  2. OCR (ocr.py): room names, room sizes ("4.00 X 3.50"), the "SCALE 1:N" note
  3. vectorise (vectorise.py): ink → face lines, same as a vector PDF
  4. pass 1: build with a provisional scale (scale note + DPI, else wall-thickness guess)
  5. scale solve: every room-size note votes mm-per-pixel against the room it sits in;
     the scale note votes too. The biggest agreeing cluster wins.
  6. pass 2: rebuild with the solved scale
  7. door swings: every unlabelled gap is tested for a quarter-circle swing arc in the
     image (4 candidates: hinge at either jamb × either side) → door with measured swing

Geometry is never invented by a model: every wall comes from lines in the image, and
everything uncertain is flagged for review like any other import.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from shapely.geometry import Point as SPoint

from ..cbr.models import Building
from ..geometry import vec
from ..geometry.layout import inner_polygon, room_at, walls_union
from ..ingest.raw import Label, Mark, RawDrawing, Segment
from ..understand.build import build_building
from . import ocr as O
from .image import Page, prepare
from .vectorise import dominant_wall_width, segments

ASSUMED_WALL_MM = 230.0  # Indian brick wall; only used when nothing on the sheet gives the scale


@dataclass
class Vote:
    mm_per_px: float
    weight: float
    why: str
    rx: float = 0.0  # mm per px along x and y separately (room sizes give both)
    ry: float = 0.0


def _px_to_plan(b: Building, mmpp: float, h: int):
    ox, oy = b.source.origin_offset
    return lambda x, y: (x * mmpp - ox, (h - y) * mmpp - oy)


def _plan_to_px(b: Building, mmpp: float, h: int):
    ox, oy = b.source.origin_offset
    return lambda p: ((p[0] + ox) / mmpp, h - (p[1] + oy) / mmpp)


def _fix_label(t: str) -> str:
    """OCR reads a trailing room number '1' as I/l/| ('BEDROOMI')."""
    return re.sub(r"(?i)^((?:bed ?room|room|bath(?:room)?|toilet|flat|unit)\s*)[il|]$", r"\g<1> 1", t.strip()).replace("  ", " ")


def _raw(page: Page, texts: list[O.Text], name: str) -> tuple[RawDrawing, dict]:
    h = page.ink.shape[0]
    segs, stats = segments(page.ink, [(t.x, t.y, t.w, t.h) for t in texts])
    d = RawDrawing(source="image", filename=name, segments=segs, walls=stats.pop("walls", []))
    if stats.get("solid_faces", 0) >= 8:
        d.pair_kinds = {"face"}
    for t in texts:
        if O.is_label(t.text) and not O.SCALE_RE.search(t.text) and len(t.text) <= 40:
            cx, cy = t.center
            d.labels.append(Label(_fix_label(t.text), (cx, h - cy), t.h))
    return d, stats


def _window_lines(raw: RawDrawing, f: float) -> RawDrawing:
    """Window = a short line centred between two wall faces. Turn it into a window mark and
    cut the faces there, so the wall gets a gap the opening logic can fill."""
    segs = raw.segments
    H = [i for i, s in enumerate(segs) if abs(s.a[1] - s.b[1]) < 0.5]
    V = [i for i, s in enumerate(segs) if abs(s.a[0] - s.b[0]) < 0.5]
    cuts: dict[int, list[tuple[float, float]]] = {}
    marks, drop = [], set()

    def span(s, ax):
        return min(s.a[ax], s.b[ax]), max(s.a[ax], s.b[ax])

    for group, ax, cx in ((H, 0, 1), (V, 1, 0)):
        for i in group:
            m = segs[i]
            m0, m1 = span(m, ax)
            L = (m1 - m0) * f
            if not 300 <= L <= 3600:
                continue
            c = m.a[cx]
            above, below = [], []
            for j in group:
                if j == i:
                    continue
                s = segs[j]
                s0, s1 = span(s, ax)
                ext = 150 / f  # wall faces run well past a window; stair treads (equal lengths) don't
                if s0 > m0 - ext or s1 < m1 + ext:
                    continue
                off = (s.a[cx] - c) * f
                if 35 <= abs(off) <= 300:
                    (above if off > 0 else below).append((abs(off), j))
            pair = next(((ja, jb) for oa, ja in sorted(above) for ob, jb in sorted(below) if abs(oa - ob) <= 2.5 * f), None)
            if pair is None:
                continue
            drop.add(i)
            for j in pair:
                cuts.setdefault(j, []).append((m0, m1))
            mid = ((m.a[0] + m.b[0]) / 2, (m.a[1] + m.b[1]) / 2)
            marks.append(Mark("window", [mid, m.a, m.b]))
    out: list[Segment] = []
    for k, s in enumerate(segs):
        if k in drop:
            continue
        if k not in cuts:
            out.append(s)
            continue
        ax = 0 if abs(s.a[1] - s.b[1]) < 0.5 else 1
        lo, hi = span(s, ax)
        pieces = [(lo, hi)]
        for c0, c1 in cuts[k]:
            nxt = []
            for a, b in pieces:
                if c1 <= a or c0 >= b:
                    nxt.append((a, b))
                    continue
                if a < c0:
                    nxt.append((a, c0))
                if c1 < b:
                    nxt.append((c1, b))
            pieces = nxt
        for a, b in pieces:
            if b - a > 1:
                if ax == 0:
                    out.append(Segment((a, s.a[1]), (b, s.a[1]), s.layer, s.handle))
                else:
                    out.append(Segment((s.a[0], a), (s.a[0], b), s.layer, s.handle))
    return RawDrawing(source=raw.source, filename=raw.filename, segments=out, marks=raw.marks + marks,
                      labels=raw.labels, warnings=raw.warnings, walls=raw.walls, pair_kinds=raw.pair_kinds)


def _provisional(page: Page, texts: list[O.Text], segs, stats: dict | None = None) -> tuple[float, list[Vote], str]:
    votes: list[Vote] = []
    note = None
    for t in texts:
        m = O.SCALE_RE.search(t.text)
        if m:
            note = f"1:{m.group(1)}"
            if page.dpi:
                votes.append(Vote(25.4 / page.dpi * float(m.group(1)), 2.0, f"scale note {note} at {page.dpi:.0f} dpi"))
    if votes:
        return votes[0].mm_per_px, votes, note or ""
    if stats and stats.get("solid_faces", 0) >= 8 and stats.get("wall_px", 0) > 3:
        # solid walls measure themselves: the thickest common fill is the outer wall
        return ASSUMED_WALL_MM / stats["wall_px"], votes, note or ""
    peaks = dominant_wall_width(segs, max_px=max(page.ink.shape) / 25)
    if not peaks:
        return 10.0, votes, ""
    # two strong peaks about 2:1 apart are 230 mm and 115 mm walls; of all such pairs, the one
    # carrying the most wall length wins
    big, best_w = peaks[0][0], 0.0
    for i, (wa, ka) in enumerate(peaks[:3]):
        for wb, kb in peaks[i + 1:3]:
            lo, hi = sorted((wa, wb))
            if 1.7 < hi / lo < 2.3 and ka + kb > best_w:
                big, best_w = hi, ka + kb
    return ASSUMED_WALL_MM / big, votes, note or ""


def _room_size_votes(b: Building, texts: list[O.Text], mmpp: float, h: int) -> list[Vote]:
    """Each room-size note votes for mm-per-pixel. Sheets write either clear (inner) sizes or
    centreline sizes, so both readings are tried; the one whose votes agree best wins."""
    to_plan = _px_to_plan(b, mmpp, h)
    walls = walls_union(b)
    readings: dict[str, list[Vote]] = {"inner": [], "centreline": []}
    for t in texts:
        size = O.parse_size(t.text)
        if not size:
            continue
        r = room_at(b, to_plan(*t.center))
        if r is None:
            continue
        inner = inner_polygon(b, r, walls)
        if inner.is_empty:
            continue
        from shapely.geometry import Polygon

        for kind, poly in (("inner", inner), ("centreline", Polygon(r.polygon))):
            minx, miny, maxx, maxy = poly.bounds
            w, d = maxx - minx, maxy - miny
            best = None
            for a, c in (size, size[::-1]):  # "4.00 X 3.50" may be width×depth or depth×width
                r1, r2 = a / w, c / d
                spread = abs(r1 - r2) / ((r1 + r2) / 2)
                if best is None or spread < best[0]:
                    best = (spread, (r1 + r2) / 2, r1, r2)
            if best and best[0] < 0.12:
                readings[kind].append(Vote(mmpp * best[1], 1.0, f"{kind} room size '{t.text}' in {r.name}",
                                           rx=mmpp * best[2], ry=mmpp * best[3]))

    def spread(vs: list[Vote]) -> float:
        if len(vs) < 2:
            return 1.0
        m = sorted(v.mm_per_px for v in vs)[len(vs) // 2]
        return sum(abs(v.mm_per_px - m) / m for v in vs) / len(vs)

    kind = min(readings, key=lambda k: (spread(readings[k]), -len(readings[k])))
    return readings[kind]


def _solve(votes: list[Vote]) -> tuple[Vote | None, int]:
    """Largest cluster of votes agreeing within 4%; returns its weighted mean and size."""
    best = None
    for v in votes:
        group = [u for u in votes if abs(u.mm_per_px - v.mm_per_px) / v.mm_per_px < 0.04]
        wsum = sum(u.weight for u in group)
        if best is None or wsum > best[0]:
            best = (wsum, group)
    if not best:
        return None, 0
    wsum, group = best
    mean = sum(u.mm_per_px * u.weight for u in group) / wsum
    return Vote(mean, wsum, "; ".join(u.why for u in group[:3])), len(group)


def _detect_doors(b: Building, page: Page, mmpp: float, sketch: bool = False) -> int:
    """Turn unlabelled gaps into doors where a swing arc is drawn; set hinge and side."""
    h = page.ink.shape[0]
    to_px = _plan_to_px(b, mmpp, h)
    k_ = 11 if sketch else 7  # pencil arcs wobble
    ink = cv2.dilate(page.ink, np.ones((k_, k_), np.uint8))
    H, W = ink.shape
    found = 0
    for o in b.openings:
        if o.kind not in ("void", "door"):
            continue
        w = next((x for x in b.walls if x.id == o.wall_id), None)
        if w is None:
            continue
        d = vec.unit(vec.sub(w.end, w.start))
        n = vec.perp(d)
        s0, s1 = o.offset - o.width / 2, o.offset + o.width / 2
        P = lambda s, t: vec.add(vec.add(w.start, vec.mul(d, s)), vec.mul(n, t))  # noqa: E731
        best = None
        for hinge in ("start", "end"):
            for inset in (0.0, 0.05, 0.1):  # the leaf is often drawn a little narrower than the gap
                R = o.width * (1 - inset)
                sh = (s0 + o.width * inset / 2) if hinge == "start" else (s1 - o.width * inset / 2)
                dirn = 1 if hinge == "start" else -1
                for swing, sg in (("left", 1), ("right", -1)):
                    hits = total = 0
                    for i in range(3, 23):
                        a = (i / 25) * (math.pi / 2)
                        face = 0.0 if sketch else w.thickness / 2  # a sketch draws the wall as one line
                        q = P(sh + dirn * math.cos(a) * R, sg * (face + math.sin(a) * R))
                        x, y = to_px(q)
                        if 0 <= x < W and 0 <= y < H:
                            total += 1
                            hits += ink[int(y), int(x)] > 0
                    score = hits / total if total else 0
                    if best is None or score > best[0]:
                        best = (score, hinge, swing)
        if best and best[0] >= (0.5 if sketch else 0.6):
            o.kind = "door"
            o.hinge, o.swing = best[1], best[2]
            o.status["swing"] = "measured"
            o.confidence = round(min(0.95, 0.5 + best[0] * 0.45), 2)
            o.provenance.note = f"swing arc found in the image ({best[0]:.0%} of the arc)"
            if o.status.get("height") == "inferred":
                o.height = b.settings.door_height
            found += 1
    return found


def _detect_fixtures(b: Building, page: Page, mmpp: float, texts: list[O.Text]) -> int:
    """Sanitary and kitchen symbols drawn inside rooms → measured furniture items."""
    from ..assets.materials import room_kind
    from ..cbr.models import Furniture, Provenance
    from ..geometry.layout import back_to_wall, footprint
    from shapely.geometry import Point as SPoint

    H, W = page.ink.shape
    to_px = _plan_to_px(b, mmpp, H)
    to_plan = _px_to_plan(b, mmpp, H)
    mask = page.ink.copy()
    # remove walls (with their openings' symbols), text and stairs
    for wl in b.walls:
        from ..geometry.layout import wall_poly

        poly = wall_poly(wl, extra=40)
        if poly.is_empty:
            continue
        pts = np.array([to_px(p) for p in list(poly.exterior.coords)], np.int32)
        cv2.fillPoly(mask, [pts], 0)
    for t in texts:
        cv2.rectangle(mask, (t.x - 3, t.y - 3), (t.x + t.w + 3, t.y + t.h + 3), 0, -1)
    for st in b.stairs:
        poly = footprint(st.position, (st.width, st.length, 0), st.rotation).buffer(250)
        if poly.is_empty:
            continue
        cv2.fillPoly(mask, [np.array([to_px(p) for p in list(poly.exterior.coords)], np.int32)], 0)
    from ..geometry.layout import door_swing_poly

    for o in b.openings:  # door leaves and swing arcs are not fixtures: erase just those strokes
        if o.kind != "door":
            continue
        wl = next((x for x in b.walls if x.id == o.wall_id), None)
        if wl is None:
            continue
        dv = vec.unit(vec.sub(wl.end, wl.start))
        nv = vec.perp(dv)
        sg = 1 if o.swing == "left" else -1
        sh = o.offset - o.width / 2 if o.hinge == "start" else o.offset + o.width / 2
        dirn = 1 if o.hinge == "start" else -1
        Pp = lambda s_, t_: to_px(vec.add(vec.add(wl.start, vec.mul(dv, s_)), vec.mul(nv, t_)))  # noqa: E731
        thick = max(5, int(70 / mmpp))
        for R in (o.width, o.width * 0.95, o.width * 0.9):
            arc = [Pp(sh + dirn * math.cos(k / 24 * math.pi / 2) * R, sg * (wl.thickness / 2 + math.sin(k / 24 * math.pi / 2) * R))
                   for k in range(25)]
            cv2.polylines(mask, [np.array(arc, np.int32)], False, 0, thick)
            cv2.line(mask, tuple(int(v) for v in Pp(sh, sg * wl.thickness / 2)), tuple(int(v) for v in arc[-1]), 0, thick)
    if os.environ.get("CP_DEBUG_FIXTURES"):
        cv2.imwrite(os.environ["CP_DEBUG_FIXTURES"], mask)
    # a symbol's parts (cistern + bowl) sit close together: group them
    kg = max(5, int(100 / mmpp) | 1)  # parts of one symbol lie within ~100 mm of each other
    grp = cv2.dilate(mask, np.ones((kg, kg), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(grp, 8)
    walls = walls_union(b)
    found = 0
    for i in range(1, n):
        x, y, w, h, _ = stats[i]
        Lmm, Smm = max(w, h) * mmpp, min(w, h) * mmpp
        if not (250 <= Lmm <= 2100 and Smm >= 250):
            continue
        comp = ((lab[y:y + h, x:x + w] == i) & (mask[y:y + h, x:x + w] > 0)).astype(np.uint8) * 255
        ys_, xs_ = np.nonzero(comp)  # tight box around the ink (the grouping blob is grown)
        if len(xs_) < 10:
            continue
        comp = comp[ys_.min():ys_.max() + 1, xs_.min():xs_.max() + 1]
        x, y = x + int(xs_.min()), y + int(ys_.min())
        h, w = comp.shape
        Lmm, Smm = max(w, h) * mmpp, min(w, h) * mmpp
        if not (250 <= Lmm <= 2100 and Smm >= 250):
            continue
        cx, cy = x + w / 2, y + h / 2
        centre = to_plan(cx, cy)
        room = room_at(b, centre)
        if room is None:
            continue
        kind = room_kind(room.name)
        cnts, hier = cv2.findContours(comp, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
        holes = [c for c, hh in zip(cnts, hier[0]) if hh[3] >= 0 and cv2.contourArea(c) > 30] if hier is not None else []
        outer = [c for c, hh in zip(cnts, hier[0]) if hh[3] < 0 and cv2.contourArea(c) > 30] if hier is not None else []
        big = max(outer, key=cv2.contourArea) if outer else None
        if big is not None:
            (_, _), (oa, ob), _ = cv2.minAreaRect(big)
            outer_fill = cv2.contourArea(big) / max(oa * ob, 1)
        else:
            outer_fill = 0.0
        ellipses, rects = [], []
        for c in holes:
            area = cv2.contourArea(c)
            (ex, ey), (ea, eb), _ = cv2.minAreaRect(c)
            box_fill = area / max(ea * eb, 1)
            if 0.68 < box_fill < 0.86 and len(c) >= 12:  # π/4 ≈ 0.785 for an ellipse
                ellipses.append((max(ea, eb) / max(min(ea, eb), 1), area))
            elif box_fill >= 0.86:
                rects.append(area)
        # curved strokes (a bowl): what's left after removing straight horizontal/vertical strokes
        k9 = max(7, int(90 / mmpp))
        straight = cv2.morphologyEx(comp, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (k9, 1))) | \
            cv2.morphologyEx(comp, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, k9)))
        curvy = cv2.bitwise_and(comp, cv2.bitwise_not(cv2.dilate(straight, np.ones((3, 3), np.uint8))))
        bowl = None
        if cv2.countNonZero(curvy) > max(20, 0.2 * cv2.countNonZero(comp)):
            ys_, xs_ = np.nonzero(curvy)
            bowl = (xs_.min(), ys_.min(), xs_.max(), ys_.max())
        # crossed diagonals (shower tray symbol)
        diag = 0
        for (x0, y0, x1, y1) in ((0, 0, w - 1, h - 1), (w - 1, 0, 0, h - 1)):
            ts = np.linspace(0.15, 0.85, 30)
            hits = sum(comp[int(y0 + (y1 - y0) * t), int(x0 + (x1 - x0) * t)] > 0 or
                       comp[min(h - 1, int(y0 + (y1 - y0) * t) + 1), int(x0 + (x1 - x0) * t)] > 0 for t in ts)
            diag += hits / len(ts) > 0.7
        asset = None
        if diag == 2 and Smm / Lmm > 0.75 and 600 <= Lmm <= 1400:
            asset = "shower"
        elif bowl is not None and Lmm <= 950 and kind in ("toilet", "utility", "other"):
            # straight ink around the bowl: on every side → basin (bowl set in a slab);
            # mostly on one side → WC (the cistern behind the bowl)
            margins = [bowl[0], bowl[1], w - 1 - bowl[2], h - 1 - bowl[3]]
            big = sum(m * mmpp > 70 for m in margins)
            asset = "basin" if big >= 3 else "wc"
        elif rects and 1400 <= Lmm <= 2100 and 600 <= Smm <= 950 and kind != "kitchen":
            asset = "bathtub"
        elif rects and 450 <= Lmm <= 1600 and 250 <= Smm <= 800 and kind in ("kitchen", "utility"):
            asset = "counter_sink"  # the sink bowl (the counter's back edge merges with the wall)
        if os.environ.get("CP_DEBUG_FIXTURES"):
            print("fixture?", (x, y, w, h), round(Lmm), round(Smm), kind, "bowl", bowl is not None, "fill", round(outer_fill, 2), "ell", [round(e[0], 2) for e in ellipses], "rects", len(rects), "diag", diag, "->", asset)
        if asset is None:
            continue
        # footprint axes: WC's depth is its long side; the others are wider than deep
        size = (Smm, Lmm) if asset == "wc" else (Lmm, Smm)
        if asset in ("wc", "counter_sink"):  # we saw only the bowl: use the full item size
            from ..assets.library import ASSETS

            size = ASSETS[asset].size[:2]
        if (w >= h) == (asset != "wc"):
            rot0 = 0.0
        else:
            rot0 = 90.0
        rot, (fw, fd) = back_to_wall(b, centre, size, rot0, walls)
        if asset in ("wc", "counter_sink"):  # slide back until it touches the wall
            r_ = math.radians(rot)
            back_dir = (math.sin(r_), -math.cos(r_))
            edge = walls.boundary
            for _ in range(40):
                probe = vec.add(centre, vec.mul(back_dir, fd / 2 + 10))
                if edge.distance(SPoint(probe)) < 15 or walls.contains(SPoint(probe)):
                    break
                centre = vec.add(centre, vec.mul(back_dir, 10))
        if any(f.status == "measured" and f.asset == asset and vec.dist(f.position, centre) < 300 for f in b.furniture):
            continue
        b.furniture.append(Furniture(
            id=b.new_id("f"), asset=asset, room_id=room.id, position=(round(centre[0], 1), round(centre[1], 1)),
            rotation=round(rot % 360, 2), size=(round(fw), round(fd), {"wc": 780, "basin": 850, "shower": 2000,
                                                                       "bathtub": 550, "counter_sink": 850}[asset]),
            status="measured", provenance=Provenance(source="image", note="symbol in the drawing")))
        found += 1
    return found


def _close_free_ends(b: Building, reach: float = 900.0) -> int:
    """A wall end that meets nothing is extended along its own direction to the first wall
    it would hit (curved walls traced from images stop a little short of their neighbours)."""
    from shapely.geometry import LineString

    fixed = 0
    for w in b.walls:
        for end in ("start", "end"):
            E = getattr(w, end)
            other = w.start if end == "end" else w.end
            near = [(vec.seg_point_distance(E, o.start, o.end), o) for o in b.walls if o is not w]
            if any(d_ < 3 for d_, _ in near):
                continue  # exactly on another wall: connected
            # overshoot (pencil runs past the corner): cut back to the last wall it crossed
            seg = LineString([other, E])
            cut = None
            for o in b.walls:
                if o is w:
                    continue
                x = seg.intersection(LineString([o.start, o.end]))
                if x.geom_type == "Point":
                    d_ = vec.dist(E, (x.x, x.y))
                    if 3 < d_ < 400 and (cut is None or d_ < cut[0]):
                        cut = (d_, (round(x.x, 1), round(x.y, 1)))
            if cut:
                setattr(w, end, cut[1])
                fixed += 1
                continue
            close = [(d_, o) for d_, o in near if d_ < o.thickness / 2 + w.thickness]
            if close:  # almost touching: snap onto that wall (its end if close to one)
                d_, o = min(close, key=lambda t: t[0])
                tgt = min((o.start, o.end), key=lambda p: vec.dist(E, p))
                if vec.dist(E, tgt) > o.thickness + w.thickness:
                    od = vec.unit(vec.sub(o.end, o.start))
                    tgt = vec.add(o.start, vec.mul(od, vec.project_param(E, o.start, od)))
                setattr(w, end, (round(tgt[0], 1), round(tgt[1], 1)))
                fixed += 1
                continue
            dv = vec.unit(vec.sub(E, other))
            ray = LineString([E, vec.add(E, vec.mul(dv, reach))])
            best = None
            for o in b.walls:
                if o is w:
                    continue
                x = ray.intersection(LineString([o.start, o.end]))
                if x.geom_type == "Point":
                    d_ = vec.dist(E, (x.x, x.y))
                    if best is None or d_ < best[0]:
                        best = (d_, (round(x.x, 1), round(x.y, 1)))
            if best:
                setattr(w, end, best[1])
                fixed += 1
    return fixed


def _drop_stray_walls(b: Building) -> None:
    """Short pieces touching no other wall are furniture or text edges, not walls."""
    ends = lambda w: (w.start, w.end)  # noqa: E731
    keep = []
    for w in b.walls:
        L = vec.dist(w.start, w.end)
        touches = any(
            o is not w and any(vec.seg_point_distance(p, o.start, o.end) < o.thickness / 2 + 60 for p in ends(w))
            for o in b.walls)
        if L < 600 and not touches:
            b.openings = [o for o in b.openings if o.wall_id != w.id]
            continue
        keep.append(w)
    b.walls = keep


def _sketch_raw(page: Page, texts: list[O.Text], name: str) -> tuple[RawDrawing, list[tuple]]:
    from . import sketch as SK

    h = page.ink.shape[0]
    walls, ticks = SK.strokes(page.ink, [(t.x, t.y, t.w, t.h) for t in texts])
    t_px = max(4.0, math.hypot(*page.ink.shape) * 0.012)  # placeholder thickness, replaced later
    d = RawDrawing(source="image", filename=name, walls=[((a[0], h - a[1]), (b[0], h - b[1]), t_px) for a, b in walls])
    d.pair_kinds = set()  # nothing to pair: every wall is a stroke
    for t in texts:
        if O.is_label(t.text) and not O.SCALE_RE.search(t.text) and len(t.text) <= 40:
            cx, cy = t.center
            d.labels.append(Label(_fix_label(t.text), (cx, h - cy), t.h))
    return d, ticks


def _quality(b: Building) -> tuple:
    named = sum(r.name_status != "inferred" for r in b.rooms)
    return (named, len(b.rooms), sum(r.area_m2 for r in b.rooms))


TITLE = re.compile(r"plan|floor|level|storey|block|unit|flat|terrace|basement|stilt", re.I)


def _clusters(b: Building) -> list[list]:
    """Groups of walls that touch each other: separate plans on one sheet."""
    from shapely.ops import unary_union

    from ..geometry.layout import wall_poly

    blobs = unary_union([wall_poly(w, extra=150) for w in b.walls])
    parts = [blobs] if blobs.geom_type == "Polygon" else list(getattr(blobs, "geoms", []))
    out = []
    for part in parts:
        ws = [w for w in b.walls if part.intersects(wall_poly(w))]
        rooms = [r for r in b.rooms if part.buffer(200).contains(SPoint(*r.polygon[0]))] if b.rooms else []
        if ws and rooms and sum(r.area_m2 for r in rooms) >= 8:
            out.append((part.bounds, ws, rooms))
    return out


def _sub_raw(raw: RawDrawing, box_px, h: int) -> RawDrawing:
    x0, y0, x1, y1 = box_px  # y-up pixel box
    inside = lambda p: x0 <= p[0] <= x1 and y0 <= p[1] <= y1  # noqa: E731
    return RawDrawing(source=raw.source, filename=raw.filename,
                      segments=[s_ for s_ in raw.segments if inside(s_.a) and inside(s_.b)],
                      marks=[m for m in raw.marks if all(inside(p) for p in m.points)],
                      labels=[lb for lb in raw.labels if inside(lb.at)],
                      walls=[wl for wl in raw.walls if inside(wl[0]) and inside(wl[1])],
                      warnings=list(raw.warnings), pair_kinds=raw.pair_kinds)


def read_images(path: Path, name: str) -> list[Building]:
    """Every floor plan on the sheet (most sheets have one)."""
    try:
        page = prepare(path)
    except (OSError, ValueError, cv2.error) as e:
        raise ValueError(f"couldn't open this image ({type(e).__name__}). Is the file complete?") from e
    texts, engine = O.read_text(page.gray)
    raw, stats = _raw(page, texts, path.name)
    h, w = page.ink.shape
    f0, votes, scale_note = _provisional(page, texts, raw.segments, stats)
    mode = "drawn"
    ticks: list[tuple] = []

    def build(f: float) -> Building:
        rr = raw if mode == "sketch" else _window_lines(raw, f)
        b_ = build_building(rr, f, name, units_status="inferred")
        if mode == "sketch":
            from . import sketch as SK

            SK.assume_thickness(b_)
        return b_

    # pass 1 (provisional scale) → rooms → room-size votes
    b1 = build(f0)
    room_votes = _room_size_votes(b1, texts, f0, h)
    if len(b1.rooms) < 2 or stats.get("axis_cover", 1) < 0.5:
        # few rooms from ruled lines: maybe a freehand sketch. Read it as strokes and keep
        # whichever reading finds more (named) rooms.
        sraw, sticks = _sketch_raw(page, texts, path.name)
        fs = 15000 / max(w, h)  # a sketched house is ~15 m across the sheet; room sizes fix it
        from . import sketch as SK

        def sketch_build(f_):
            b_ = build_building(sraw, f_, name, units_status="inferred")
            SK.assume_thickness(b_)  # room sizes on the sheet are clear sizes: walls need real thickness
            return b_

        bs = sketch_build(fs)
        svotes = _room_size_votes(bs, texts, fs, h)
        for _ in range(2):  # the first guess can be far off: solve, rebuild, solve again
            best_s, _n = _solve(svotes)
            if best_s is None:
                break
            fs = best_s.mm_per_px
            bs = sketch_build(fs)
            svotes = _room_size_votes(bs, texts, fs, h)
        if _quality(bs) > _quality(b1):
            mode, raw, ticks, f0, b1, room_votes = "sketch", sraw, sticks, fs, bs, svotes
            votes = [v for v in votes if "scale note" in v.why]
            page.notes.append("Read as a freehand sketch: wall thicknesses are assumed (outer 230 mm, inner 115 mm).")
    if mode == "drawn" and page.photo and len(room_votes) >= 2:
        # an angled photo can't be unwarped to the paper's true aspect ratio: room sizes
        # measure x and y separately, so stretch the image until they agree, then read again
        ratios = sorted(v.ry / v.rx for v in room_votes)
        k = ratios[len(ratios) // 2]
        if abs(k - 1) > 0.01 and (ratios[-1] - ratios[0]) < 0.06:
            new_h = int(round(h * k))
            page.gray = cv2.resize(page.gray, (w, new_h), interpolation=cv2.INTER_CUBIC)
            page.ink = cv2.resize(page.ink, (w, new_h), interpolation=cv2.INTER_NEAREST)
            for t in texts:
                t.y, t.h = int(t.y * k), int(t.h * k)
            page.notes.append(f"Corrected the photo's aspect ratio by {abs(k - 1) * 100:.1f}% using the room sizes.")
            raw, stats = _raw(page, texts, path.name)
            h = new_h
            f0 = sorted(v.rx for v in room_votes)[len(room_votes) // 2]  # x was right all along
            b1 = build(f0)
            room_votes = _room_size_votes(b1, texts, f0, h)
    note_votes = list(votes)
    if note_votes:
        # a printed scale on a sheet of known DPI is exact; room sizes only cross-check it
        best, n = note_votes[0], 2
        off = [v for v in room_votes if abs(v.mm_per_px - best.mm_per_px) / best.mm_per_px > 0.06]
        if room_votes and len(off) > len(room_votes) / 2:
            page.notes.append("The room sizes written on the sheet don't match its scale note. Check the scale with Calibrate.")
    else:
        votes += room_votes
        best, n = _solve(votes)
    if best is not None and abs(best.mm_per_px - f0) / f0 > 0.005:
        f = best.mm_per_px
        b = build(f)
    else:
        f, b = f0, b1
    solid = best is not None and (n >= 2 or any("scale note" in v.why for v in votes))

    # several plans on one sheet → one building each
    plans: list[tuple[Building, str]] = []
    groups = _clusters(b)
    if len(groups) >= 2:
        to_px = _plan_to_px(b, f, h)
        for (minx, miny, maxx, maxy), _, _ in sorted(groups, key=lambda g: (g[0][0], -g[0][3])):
            margin = 600
            (px0, py0), (px1, py1) = to_px((minx - margin, miny - margin)), to_px((maxx + margin, maxy + margin))
            box = (min(px0, px1), h - max(py0, py1), max(px0, px1), h - min(py0, py1))  # y-up px
            # a title just below (or above) the plan names it
            title = None
            bw, bh = box[2] - box[0], box[3] - box[1]
            for lb in raw.labels:
                if TITLE.search(lb.text) and box[0] - 0.1 * bw <= lb.at[0] <= box[2] + 0.1 * bw \
                        and (box[1] - 0.25 * bh <= lb.at[1] < box[1] or box[3] < lb.at[1] <= box[3] + 0.25 * bh):
                    title = lb.text.strip().title()
            sub = _sub_raw(raw if mode == "sketch" else _window_lines(raw, f), box, h)
            pb = build_building(sub, f, f"{name} – {title}" if title else f"{name} – plan {len(plans) + 1}",
                                units_status="inferred")
            if pb.rooms:
                plans.append((pb, title or ""))
        if len(plans) < 2:
            plans = [(b, "")]
        else:
            page.notes.append(f"This sheet has {len(plans)} plans; each became its own project.")
    else:
        plans = [(b, "")]

    from ..cbr.commands import refresh

    out = []
    for pb, _title in plans:
        _close_free_ends(pb)
        _drop_stray_walls(pb)
        refresh(pb)  # rooms close now that free ends are joined
        if mode == "sketch":
            from . import sketch as SK

            to_plan = _px_to_plan(pb, f, h)
            SK.finish(pb, [(to_plan(*a), to_plan(*c)) for a, c in ticks])
            refresh(pb)
        doors = _detect_doors(pb, page, f, sketch=mode == "sketch")
        fixtures = _detect_fixtures(pb, page, f, texts)
        pb.source.kind = "image" if not path.read_bytes()[:4] == b"%PDF" else "scan-pdf"
        pb.source.units_status = "measured" if solid else "inferred"
        pb.source.scale_note = None if solid else (
            f"Scale guessed from a {ASSUMED_WALL_MM:.0f} mm wall thickness. Calibrate with a dimension you know."
            if best is None else "Only one size on the sheet gave the scale. Check it with Calibrate.")
        pb.source.notes = page.notes + pb.source.notes
        if engine is None:
            pb.source.notes.append("No OCR on this computer, so room names weren't read. Name rooms in the Rooms tab.")
        pb.source.underlay = {"w": int(w), "h": int(h), "mm_per_px": f,
                              "ox": pb.source.origin_offset[0], "oy": pb.source.origin_offset[1]}
        how = best.why if best else "assumed wall thickness"
        pb.source.reader = (f"vision ({mode}) · OCR {engine or 'off'} · scale {f:.2f} mm/px from {how} · "
                            f"{len(texts)} texts · {doors} door arcs · {len(pb.stairs)} stairs · {fixtures} fixtures")
        for wl in pb.walls:  # image-derived geometry is never 'sure'
            wl.confidence = round(min(wl.confidence, 0.7 if mode == "sketch" else 0.8), 2)
            wl.provenance.source = "image"
        for o in pb.openings:
            o.provenance.source = "image"
        refresh(pb)
        out.append(pb)
    return out


def read_image(path: Path, name: str) -> Building:
    return read_images(path, name)[0]


def underlay_image(path: Path, w: int, h: int) -> np.ndarray:
    """The cleaned, straightened image the plan was read from, at the size it was read
    (a photo may have had its aspect ratio corrected)."""
    page = prepare(path)
    gray = page.gray
    if gray.shape != (h, w):
        gray = cv2.resize(gray, (w, h), interpolation=cv2.INTER_CUBIC)
    return gray


def underlay_png(path: Path, w: int, h: int) -> bytes:
    ok, png = cv2.imencode(".png", underlay_image(path, w, h), [cv2.IMWRITE_PNG_COMPRESSION, 6])
    return png.tobytes()
