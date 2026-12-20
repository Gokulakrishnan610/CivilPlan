# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Stair geometry shared by 3D, drawings, estimate and checks.

Two kinds, both described by a footprint (width × length, centred on position, local +y = the
way up from the bottom step):
  straight  one flight along +y.
  dogleg    two flights side by side with a half landing at the far end: up along +y on the
            left half, turn on the landing, up along -y on the right half. The landing counts as
            one tread position, so treads + 1 risers climb the full floor height either way.
"""

from __future__ import annotations

import math

GAP = 100.0  # between the two flights of a dog-leg (the well)


def flight_width(st) -> float:
    return (st.width - GAP) / 2 if getattr(st, "kind", "straight") == "dogleg" else st.width


def split(treads: int) -> tuple[int, int]:
    """Treads in the first and second flight of a dog-leg (the landing takes one position)."""
    rest = max(treads - 1, 2)
    n1 = math.ceil(rest / 2)
    return n1, rest - n1


def going(st) -> float:
    if getattr(st, "kind", "straight") == "dogleg":
        n1, _ = split(st.treads)
        return (st.length - flight_width(st)) / max(n1, 1)
    return st.length / max(st.treads, 1)


def length_for(kind: str, treads: int, going_mm: float, width: float) -> float:
    if kind == "dogleg":
        n1, _ = split(treads)
        return n1 * going_mm + (width - GAP) / 2
    return treads * going_mm


def steps(st, rise_total: float) -> list[tuple[float, float, float, float, float]]:
    """(x0, y0, x1, y1, top) for every tread and the landing, local mm, bottom step first."""
    n = max(st.treads, 1)
    h = rise_total / (n + 1)
    W, L = st.width, st.length
    g = going(st)
    out = []
    if getattr(st, "kind", "straight") != "dogleg":
        for i in range(n):
            y0 = -L / 2 + i * g
            out.append((-W / 2, y0, W / 2, y0 + g, (i + 1) * h))
        return out
    fw = flight_width(st)
    n1, n2 = split(n)
    for i in range(n1):
        y0 = -L / 2 + i * g
        out.append((-W / 2, y0, -W / 2 + fw, y0 + g, (i + 1) * h))
    out.append((-W / 2, L / 2 - fw, W / 2, L / 2, (n1 + 1) * h))  # the half landing
    for j in range(n2):
        y1 = L / 2 - fw - j * g
        out.append((W / 2 - fw, y1 - g, W / 2, y1, (n1 + 2 + j) * h))
    return out


def walk_line(st) -> list[tuple[float, float]]:
    """The path up the stair along its centre (local mm): for the plan arrow and railings."""
    W, L = st.width, st.length
    if getattr(st, "kind", "straight") != "dogleg":
        return [(0, -L / 2), (0, L / 2)]
    fw = flight_width(st)
    n1, n2 = split(st.treads)
    g = going(st)
    xa, xb = -W / 2 + fw / 2, W / 2 - fw / 2
    yl = L / 2 - fw / 2
    return [(xa, -L / 2), (xa, yl), (xb, yl), (xb, L / 2 - fw - n2 * g)]


def run_length(st, rise_total: float) -> float:
    """Sloped length walked on the flights (for waist slab and railing quantities)."""
    n = max(st.treads, 1)
    h = rise_total / (n + 1)
    g = going(st)
    if getattr(st, "kind", "straight") == "dogleg":
        n1, n2 = split(n)
        return math.hypot(n1 * g, n1 * h) + math.hypot(n2 * g, n2 * h) + flight_width(st)
    return math.hypot(n * g, n * h)


def to_plan(st, p: tuple[float, float]) -> tuple[float, float]:
    """Local stair mm → plan mm."""
    a = math.radians(st.rotation)
    c, s = math.cos(a), math.sin(a)
    return (st.position[0] + p[0] * c - p[1] * s, st.position[1] + p[0] * s + p[1] * c)
