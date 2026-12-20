# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Click-to-trace: the user clicks a wall in the scanned drawing, we measure it.

Two drawing styles:
  solid wall      the click lands on ink → thickness = the short run of ink through the
                  click, the wall runs along the long direction until the ink stops
  double-line     the click lands on paper between two parallel lines → thickness = the
                  distance between them, the wall runs while both lines continue

Returns plan coordinates (mm) for `add_wall`. Pure image measurement: instant, local, no model.
"""

from __future__ import annotations

import numpy as np


def _run(ink: np.ndarray, x: int, y: int, dx: int, dy: int, want: bool, limit: int) -> int:
    """Steps from (x, y) in direction (dx, dy) while ink == want (max limit)."""
    H, W = ink.shape
    n = 0
    while n < limit:
        nx, ny = x + dx * (n + 1), y + dy * (n + 1)
        if not (0 <= nx < W and 0 <= ny < H) or (ink[ny, nx] > 0) != want:
            break
        n += 1
    return n


def _band_has_ink(ink: np.ndarray, x: int, y: int, horizontal: bool, r: int = 2) -> bool:
    H, W = ink.shape
    if horizontal:
        return ink[max(0, y - r):min(H, y + r + 1), x].any() if 0 <= x < W else False
    return ink[y, max(0, x - r):min(W, x + r + 1)].any() if 0 <= y < H else False


def trace(ink: np.ndarray, px: float, py: float, max_t_px: int, min_len_px: int) -> dict | None:
    """Wall through image point (px, py): {'a': (x, y), 'b': (x, y), 't': px} in image pixels."""
    H, W = ink.shape
    x, y = int(round(px)), int(round(py))
    if not (0 <= x < W and 0 <= y < H):
        return None
    big = max(W, H)
    if ink[y, x]:
        # solid wall: short direction = thickness
        l, r = _run(ink, x, y, -1, 0, True, big), _run(ink, x, y, 1, 0, True, big)
        u, d = _run(ink, x, y, 0, -1, True, big), _run(ink, x, y, 0, 1, True, big)
        horiz = (l + r) > (u + d)
        if horiz:
            cy = y - u + (u + d) / 2
            t = u + d + 1
            a, b = (x - l, cy), (x + r + 1, cy)
        else:
            cx = x - l + (l + r) / 2
            t = l + r + 1
            a, b = (cx, y - u), (cx, y + d + 1)
        if t > max_t_px or max(abs(b[0] - a[0]), abs(b[1] - a[1])) < min_len_px:
            return None
        return {"a": a, "b": b, "t": float(t)}
    # double-line wall: nearest lines on both sides
    l, r = _run(ink, x, y, -1, 0, False, max_t_px), _run(ink, x, y, 1, 0, False, max_t_px)
    u, d = _run(ink, x, y, 0, -1, False, max_t_px), _run(ink, x, y, 0, 1, False, max_t_px)
    vert_ok = l < max_t_px and r < max_t_px  # lines left and right → a vertical wall
    hor_ok = u < max_t_px and d < max_t_px
    if not (vert_ok or hor_ok):
        return None
    vertical = vert_ok and (not hor_ok or (l + r) <= (u + d))
    if vertical:
        fx0, fx1 = x - l - 1, x + r + 1
        cx, t = (fx0 + fx1) / 2, fx1 - fx0
        y0 = y1 = y
        while y0 > 0 and _band_has_ink(ink, fx0, y0 - 1, False) and _band_has_ink(ink, fx1, y0 - 1, False):
            y0 -= 1
        while y1 < H - 1 and _band_has_ink(ink, fx0, y1 + 1, False) and _band_has_ink(ink, fx1, y1 + 1, False):
            y1 += 1
        a, b = (cx, y0), (cx, y1 + 1)
    else:
        fy0, fy1 = y - u - 1, y + d + 1
        cy, t = (fy0 + fy1) / 2, fy1 - fy0
        x0 = x1 = x
        while x0 > 0 and _band_has_ink(ink, x0 - 1, fy0, True) and _band_has_ink(ink, x0 - 1, fy1, True):
            x0 -= 1
        while x1 < W - 1 and _band_has_ink(ink, x1 + 1, fy0, True) and _band_has_ink(ink, x1 + 1, fy1, True):
            x1 += 1
        a, b = (x0, cy), (x1 + 1, cy)
    if max(abs(b[0] - a[0]), abs(b[1] - a[1])) < min_len_px:
        return None
    return {"a": a, "b": b, "t": float(t)}
