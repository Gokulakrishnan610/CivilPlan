# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Ink mask → straight line segments, in the same form the vector-PDF reader produces.

Plans are drawn on two axes, so lines are found with long horizontal and vertical
morphological openings (robust to noise, text and hatching). Each surviving band is
split into rectangles of constant thickness:

  thin band  (a drawn line)  → one centre line
  thick band (a filled wall) → its two faces

Both cases end up as face lines, so the existing wall-pairing logic (built for vector
PDFs) does the rest: double-line walls and solid walls read the same way.
"""

from __future__ import annotations

import cv2
import numpy as np

from ..ingest.raw import Segment


def stroke_width(ink: np.ndarray) -> float:
    """Typical width of a drawn line (px): median of 2× the distance to background on thin strokes."""
    dist = cv2.distanceTransform(ink, cv2.DIST_L2, 3)
    sk = dist[(dist > 0) & (dist < 6)]
    if sk.size == 0:
        return 2.0
    # local maxima ≈ half stroke width; use a high percentile of small values
    return float(max(1.5, np.percentile(sk, 85) * 2))


def _bands(mask: np.ndarray, horizontal: bool, min_len: int) -> list[tuple]:
    """Constant-thickness rectangles inside each band, in the band's frame (for horizontal
    bands along = x, across = y): (along0, along1, top, bottom, lines). `lines` is None for a
    filled rectangle, or the across-positions of the thin lines in a hollow one (a window's
    three lines drawn inside a solid wall)."""
    m = mask if horizontal else mask.T
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m, 8)
    out = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if w < min_len:
            continue
        sub = lab[y:y + h, x:x + w] == i
        cols = sub.any(0)
        top = np.where(cols, sub.argmax(0), -1)
        bot = np.where(cols, h - 1 - sub[::-1].argmax(0), -1)
        fill = np.where(cols, sub.sum(0) / np.maximum(bot - top + 1, 1), 0)
        solid = fill > 0.75
        start = None
        ref = None  # first column of the current rectangle: a slow drift (a diagonal) must break it
        for c in range(w + 1):
            cur = (int(top[c]), int(bot[c]), bool(solid[c])) if c < w and cols[c] else None
            same = (cur is not None and ref is not None and abs(cur[0] - ref[0]) <= 2
                    and abs(cur[1] - ref[1]) <= 2 and cur[2] == ref[2])
            if start is not None and not same:
                c0, c1 = start, c - 1
                if c1 - c0 + 1 >= min_len:
                    t0 = float(np.median(top[c0:c1 + 1]))
                    b0 = float(np.median(bot[c0:c1 + 1])) + 1
                    lines = None
                    if not solid[c0:c1 + 1].mean() > 0.5:
                        rows = sub[:, c0:c1 + 1].mean(1) > 0.8
                        lines, r = [], 0
                        while r < h:
                            if rows[r]:
                                r1 = r
                                while r1 + 1 < h and rows[r1 + 1]:
                                    r1 += 1
                                lines.append(y + (r + r1 + 1) / 2)
                                r = r1 + 1
                            else:
                                r += 1
                    out.append((x + c0, x + c1 + 1, y + t0, y + b0, lines))
                start = None
            if cur is not None and start is None:
                start = c
                ref = cur
            if cur is None:
                ref = None
    return out


def segments(ink: np.ndarray, text_boxes: list[tuple[int, int, int, int]] | None = None) -> tuple[list[Segment], dict]:
    """Return y-up segments in pixel units and some stats about the drawing."""
    h, w = ink.shape
    work = ink.copy()
    for (x, y, bw, bh) in text_boxes or []:  # OCR'd text is not geometry
        cv2.rectangle(work, (x - 2, y - 2), (x + bw + 2, y + bh + 2), 0, -1)
    min_len = max(12, int(max(h, w) * 0.008))
    # The opening kernel must be longer than the thickest solid wall, or a vertical wall survives
    # the horizontal opening (it is that many pixels wide) and merges with the horizontal walls.
    dist = cv2.distanceTransform(work, cv2.DIST_L2, 3)
    solid_w = float(np.percentile(dist[dist > 0], 99.5)) * 2 if (dist > 0).any() else 0.0
    min_len = max(min_len, int(solid_w * 1.6) + 2)
    hk = cv2.getStructuringElement(cv2.MORPH_RECT, (min_len, 1))
    vk = cv2.getStructuringElement(cv2.MORPH_RECT, (1, min_len))
    hor = _bands(cv2.morphologyEx(work, cv2.MORPH_OPEN, hk), True, min_len)
    ver = _bands(cv2.morphologyEx(work, cv2.MORPH_OPEN, vk), False, min_len)
    # A drawn line's width = the thinnest common band; anything clearly thicker is a solid wall.
    thick = np.array([b - t for _, _, t, b, _ in hor + ver] or [2.0])
    # Pen lines are 1–6 px at usual scan resolutions; solid walls are wider (≥ 7 px even for a
    # 115 mm wall at 1:100, 150 dpi). Cap the threshold so wall-heavy sheets can't fool it.
    line_w = float(np.percentile(thick, 10))
    thin_max = float(np.clip(line_w * 2.0, 4.5, 8.0))
    segs: list[Segment] = []
    faces = 0

    def emit(a0, a1, t, b, lines, horizontal):
        nonlocal faces
        if lines is not None and b - t > thin_max:
            items = [(c, "line") for c in lines]  # hollow: its own thin lines (e.g. a window)
        else:
            items = [((t + b) / 2, "line")] if b - t <= thin_max else [(t, "face"), (b, "face")]
        for c, kind in items:
            if horizontal:
                segs.append(Segment((a0, h - c), (a1, h - c), layer="", handle=kind))
            else:  # transposed: along = y, across = x
                segs.append(Segment((c, h - a0), (c, h - a1), layer="", handle=kind))
            faces += kind == "face"

    for a0, a1, t, b, lines in hor:
        emit(a0, a1, t, b, lines, True)
    for a0, a1, t, b, lines in ver:
        emit(a0, a1, t, b, lines, False)
    sw = line_w
    segs, frame = _drop_border(segs, w, h)
    # angled/curved walls: wall size from the solid fills or the double-line spacing
    peaks = dominant_wall_width(segs, max_px=max(h, w) / 25)
    wall_px = max(solid_w, max((p for p, _ in peaks[:2]), default=0.0))
    extra = angled_walls(work, hor, ver, wall_px, min_len)
    walls = [((a[0], h - a[1]), (b[0], h - b[1]), t) for a, b, t in extra]
    covered = sum((a1 - a0) * (b - t) for a0, a1, t, b, _ in hor + ver)
    return segs, {"walls": walls, "axis_cover": round(min(1.0, covered / max(cv2.countNonZero(work), 1)), 3),
                  "wall_px": round(wall_px, 1), "border_lines": frame, "stroke_px": round(sw, 2), "thin_max_px": round(thin_max, 2), "solid_faces": faces,
                  "min_len_px": min_len}


def dominant_wall_width(segs: list[Segment], max_px: float) -> list[tuple[float, float]]:
    """Histogram of distances between parallel overlapping lines (px), strongest first.

    Returns [(width_px, weight)] for the top peaks — wall thicknesses in pixels."""
    H = [s for s in segs if abs(s.a[1] - s.b[1]) < 0.5]
    V = [s for s in segs if abs(s.a[0] - s.b[0]) < 0.5]
    hist = np.zeros(int(max_px) + 2)
    for group, along, across in ((H, 0, 1), (V, 1, 0)):
        items = sorted(((min(s.a[along], s.b[along]), max(s.a[along], s.b[along]), s.a[across]) for s in group), key=lambda t: t[2])
        for i, (a0, a1, c) in enumerate(items):
            for b0, b1, d in items[i + 1:]:
                gap = d - c
                if gap > max_px:
                    break
                if gap < 2:
                    continue
                ov = min(a1, b1) - max(a0, b0)
                if ov > 0:
                    hist[int(round(gap))] += ov
    sm = np.convolve(hist, [0.25, 0.5, 0.25], mode="same")
    peaks = []
    for i in range(2, len(sm) - 1):
        if sm[i] >= sm[i - 1] and sm[i] >= sm[i + 1] and sm[i] > 0:
            peaks.append((float(i), float(sm[i])))
    peaks.sort(key=lambda p: -p[1])
    return peaks[:4]


def _drop_border(segs: list[Segment], w: int, h: int) -> tuple[list[Segment], int]:
    """Sheet borders: long lines close to the image edge (printed frames sit within a few % of
    the paper edge; a building's outer wall on a borderless sheet sits well inside)."""
    edge = 0.06
    out, n = [], 0
    for s in segs:
        horiz = abs(s.a[1] - s.b[1]) < 0.5
        L = abs(s.a[0] - s.b[0]) if horiz else abs(s.a[1] - s.b[1])
        c = s.a[1] if horiz else s.a[0]
        size = h if horiz else w
        span = w if horiz else h
        if L > 0.5 * span and (c < edge * size or c > (1 - edge) * size):
            n += 1
            continue
        out.append(s)
    return out, n


# ---- angled and curved walls ---------------------------------------------------------


def skeleton_paths(mask: np.ndarray, min_px: int) -> list[np.ndarray]:
    """Centreline paths of a mask: skeletonise, cut at junctions, order each piece end to end.
    Returns arrays of (x, y) pixel coordinates (y down)."""
    from skimage.morphology import skeletonize

    sk = skeletonize(mask > 0).astype(np.uint8)
    # junctions by crossing number (ink/paper transitions around the pixel ≥ 3): neighbour
    # counts alone would also fire on the stair-steps of every slanted line
    p = np.pad(sk, 1)
    ring = [p[0:-2, 1:-1], p[0:-2, 2:], p[1:-1, 2:], p[2:, 2:], p[2:, 1:-1], p[2:, 0:-2], p[1:-1, 0:-2], p[0:-2, 0:-2]]
    cn = sum(((ring[i] == 0) & (ring[(i + 1) % 8] == 1)).astype(np.uint8) for i in range(8))
    junction = (sk > 0) & (cn >= 3)
    sk[cv2.dilate(junction.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0] = 0  # cut: simple paths only
    n, lab = cv2.connectedComponents(sk, connectivity=8)
    paths = []
    for i in range(1, n):
        ys, xs = np.nonzero(lab == i)
        if len(xs) < min_px:
            continue
        pts = {(int(x), int(y)) for x, y in zip(xs, ys)}

        def nbrs(p):
            x, y = p
            return [(x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if (dx or dy) and (x + dx, y + dy) in pts]

        ends = [p for p in pts if len(nbrs(p)) <= 1]
        cur = ends[0] if ends else next(iter(pts))
        seen = {cur}
        order = [cur]
        while True:
            nxt = [q for q in nbrs(cur) if q not in seen]
            if not nxt:
                break
            # prefer 4-neighbours so diagonal shortcuts don't skip pixels
            nxt.sort(key=lambda q: abs(q[0] - cur[0]) + abs(q[1] - cur[1]))
            cur = nxt[0]
            seen.add(cur)
            order.append(cur)
        if len(order) >= min_px:
            paths.append(np.array(order, dtype=np.float32))
    return paths


def angled_walls(work: np.ndarray, hor, ver, wall_px: float, min_len: int) -> list[tuple]:
    """Walls the axis pass can't see (angled or curved): (a, b, thickness) in px, y down."""
    h, w = work.shape
    axis = np.zeros_like(work)
    for a0, a1, t, b, _ in hor:
        axis[int(t):int(b) + 1, int(a0):int(a1)] = 255
    for a0, a1, t, b, _ in ver:
        axis[int(a0):int(a1), int(t):int(b) + 1] = 255
    axis = cv2.dilate(axis, np.ones((5, 5), np.uint8))
    resid = cv2.bitwise_and(work, cv2.bitwise_not(axis))
    if cv2.countNonZero(resid) < 50 or wall_px < 3:
        return []
    kc = max(3, int(round(wall_px * 1.3)) | 1)
    closed = cv2.morphologyEx(resid, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kc, kc)))
    dist = cv2.distanceTransform(closed, cv2.DIST_L2, 3)
    thick = closed.copy()
    thick[dist < max(1.5, wall_px * 0.3)] = 0  # only wall-thick material keeps a centreline
    # grow back to full width so the skeleton runs down the middle of the wall
    thick = cv2.bitwise_and(cv2.dilate(thick, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kc, kc))), closed)
    out = []
    for path in skeleton_paths(thick, int(wall_px * 2.5)):
        poly = cv2.approxPolyDP(path.reshape(-1, 1, 2), max(1.5, wall_px * 0.2), False).reshape(-1, 2)
        for a, b in zip(poly, poly[1:]):
            L = float(np.hypot(*(b - a)))
            if L < max(wall_px * 1.5, min_len * 0.5):
                continue
            # thickness = 2 × distance to background along the piece
            ts = []
            for t_ in np.linspace(0.2, 0.8, 5):
                x, y = (a + (b - a) * t_).astype(int)
                if 0 <= x < w and 0 <= y < h and dist[y, x] > 0:
                    ts.append(dist[y, x] * 2)
            if not ts:
                continue
            ang = abs(np.degrees(np.arctan2(b[1] - a[1], b[0] - a[0]))) % 90
            if min(ang, 90 - ang) < 3 and L > min_len * 3:
                continue  # long axis-aligned leftovers belong to the axis pass
            out.append(((float(a[0]), float(a[1])), (float(b[0]), float(b[1])), float(np.median(ts))))
    return out
