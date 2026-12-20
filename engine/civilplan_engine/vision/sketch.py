# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Freehand pencil sketches: one wobbly stroke per wall, gaps for doors, ticks for windows.

Strokes are thinned to centrelines, simplified, snapped to the axes when nearly straight,
and pieces of the same wall are merged (door gaps stay open). Curved short strokes are door
arcs or symbols and are left to the door/fixture steps. Short strokes across a wall are
window ticks. Wall thickness isn't drawn in a sketch: it's assumed afterwards (outer 230 mm,
inner 115 mm) and flagged for review.
"""

from __future__ import annotations

import math

import cv2
import numpy as np

from ..cbr.models import Building, Opening, Provenance
from ..geometry import vec
from ..geometry.layout import room_at
from .vectorise import skeleton_paths

SNAP_DEG = 12.0


def strokes(ink: np.ndarray, text_boxes) -> tuple[list[tuple], list[tuple]]:
    """(walls, ticks) in image pixels (y down): walls are (a, b), ticks are (a, b)."""
    h, w = ink.shape
    diag = math.hypot(h, w)
    work = ink.copy()
    for (x, y, bw, bh) in text_boxes:
        cv2.rectangle(work, (x - 3, y - 3), (x + bw + 3, y + bh + 3), 0, -1)
    work = cv2.morphologyEx(work, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))  # pencil skips
    walls, ticks = [], []
    for path in skeleton_paths(work, int(diag * 0.006)):
        L_path = float(np.sum(np.hypot(*np.diff(path, axis=0).T)))
        chord = float(np.hypot(*(path[-1] - path[0])))
        extent = max(np.ptp(path[:, 0]), np.ptp(path[:, 1]))
        if L_path > 0 and chord / L_path < 0.93 and extent < diag * 0.1:
            continue  # a short bent stroke: door arc or symbol, not a wall
        poly = cv2.approxPolyDP(path.reshape(-1, 1, 2), max(2.0, diag * 0.004), False).reshape(-1, 2)
        for a, b in zip(poly, poly[1:]):
            a, b = a.astype(float), b.astype(float)
            L = float(np.hypot(*(b - a)))
            if L < diag * 0.004:
                continue
            ang = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 180
            m = (a + b) / 2
            if min(ang, 180 - ang) < SNAP_DEG:
                a, b = np.array([m[0] - L / 2, m[1]]), np.array([m[0] + L / 2, m[1]])
            elif abs(ang - 90) < SNAP_DEG:
                a, b = np.array([m[0], m[1] - L / 2]), np.array([m[0], m[1] + L / 2])
            (ticks if L < diag * 0.035 else walls).append((tuple(a), tuple(b)))
    return _merge(walls, diag), ticks


def _merge(segs: list[tuple], diag: float) -> list[tuple]:
    """Pieces of the same wall (same axis line, overlapping or a small gap) become one."""
    tol, gap = max(6.0, diag * 0.007), diag * 0.012
    out = []
    for horiz in (True, False):
        items = []
        for a, b in segs:
            if horiz and abs(a[1] - b[1]) < 0.5:
                items.append([min(a[0], b[0]), max(a[0], b[0]), (a[1] + b[1]) / 2])
            elif not horiz and abs(a[0] - b[0]) < 0.5:
                items.append([min(a[1], b[1]), max(a[1], b[1]), (a[0] + b[0]) / 2])
        items.sort(key=lambda t: t[2])
        lines: list[list] = []  # [coord, [[lo, hi], ...], weight]
        for lo, hi, c in items:
            for ln in lines:
                if abs(ln[0] - c) <= tol:
                    wsum = ln[2] + (hi - lo)
                    ln[0] = (ln[0] * ln[2] + c * (hi - lo)) / wsum
                    ln[2] = wsum
                    ln[1].append([lo, hi])
                    break
            else:
                lines.append([c, [[lo, hi]], hi - lo])
        for c, ivs, _ in lines:
            ivs.sort()
            cur = ivs[0][:]
            for lo, hi in ivs[1:]:
                if lo <= cur[1] + gap:
                    cur[1] = max(cur[1], hi)
                else:
                    out.append(((cur[0], c), (cur[1], c)) if horiz else ((c, cur[0]), (c, cur[1])))
                    cur = [lo, hi]
            out.append(((cur[0], c), (cur[1], c)) if horiz else ((c, cur[0]), (c, cur[1])))
    # angled strokes pass through unchanged
    for a, b in segs:
        if abs(a[1] - b[1]) >= 0.5 and abs(a[0] - b[0]) >= 0.5:
            out.append((a, b))
    return out


def assume_thickness(b: Building) -> None:
    """Outer walls 230 mm, inner 115 mm (the usual Indian brick walls), flagged as assumed."""
    from ..cbr.derive import recompute_rooms

    for w in b.walls:
        d = vec.unit(vec.sub(w.end, w.start))
        n = vec.perp(d)
        mid = vec.lerp(w.start, w.end, 0.5)
        sides = [room_at(b, vec.add(mid, vec.mul(n, s * 400))) for s in (1, -1)]
        w.thickness = 230.0 if None in sides else 115.0
        w.status["thickness"] = "inferred"
    for r in b.rooms:  # carpet areas follow the new thicknesses
        r.area_m2 = 0
    recompute_rooms(b)


def finish(b: Building, ticks_plan: list[tuple]) -> int:
    """After the build: assumed wall thicknesses and windows from tick pairs."""
    assume_thickness(b)
    added = 0
    for w in b.walls:
        L = vec.dist(w.start, w.end)
        d = vec.unit(vec.sub(w.end, w.start))
        hits = []
        for a, c in ticks_plan:
            td = vec.unit(vec.sub(c, a))
            if vec.angle_between_dirs(d, td) < 60:
                continue
            m = vec.lerp(a, c, 0.5)
            if vec.line_distance(m, w.start, d) > 250:
                continue
            s = vec.project_param(m, w.start, d)
            if 0 < s < L:
                hits.append(s)
        hits.sort()
        dedup = []
        for s_ in hits:  # a tick cut in two where it crosses the wall stroke counts once
            if not dedup or s_ - dedup[-1] > 100:
                dedup.append(s_)
        hits = dedup
        k = 0
        while k + 1 < len(hits):
            s0, s1 = hits[k], hits[k + 1]
            if 400 <= s1 - s0 <= 2500:
                c, width = (s0 + s1) / 2, s1 - s0
                if not any(o.wall_id == w.id and abs(o.offset - c) < (o.width + width) / 2 for o in b.openings):
                    b.openings.append(Opening(
                        id=b.new_id("o"), wall_id=w.id, kind="window", offset=round(c, 1), width=round(width, 1),
                        height=b.settings.window_height, sill=b.settings.window_sill, confidence=0.6,
                        provenance=Provenance(source="image", note="window ticks in a sketch")))
                    added += 1
                k += 2
            else:
                k += 1
    return added
