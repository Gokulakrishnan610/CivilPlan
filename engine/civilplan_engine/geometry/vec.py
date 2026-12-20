# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Small 2D vector helpers (plain floats, no numpy, for clarity in hot loops)."""

from __future__ import annotations

import math

Point = tuple[float, float]


def sub(a: Point, b: Point) -> Point:
    return (a[0] - b[0], a[1] - b[1])


def add(a: Point, b: Point) -> Point:
    return (a[0] + b[0], a[1] + b[1])


def mul(a: Point, k: float) -> Point:
    return (a[0] * k, a[1] * k)


def dot(a: Point, b: Point) -> float:
    return a[0] * b[0] + a[1] * b[1]


def cross(a: Point, b: Point) -> float:
    return a[0] * b[1] - a[1] * b[0]


def length(a: Point) -> float:
    return math.hypot(a[0], a[1])


def dist(a: Point, b: Point) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def unit(a: Point) -> Point:
    n = length(a)
    return (a[0] / n, a[1] / n) if n > 1e-12 else (0.0, 0.0)


def perp(a: Point) -> Point:
    """Left-hand normal."""
    return (-a[1], a[0])


def lerp(a: Point, b: Point, t: float) -> Point:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def project_param(p: Point, a: Point, d: Point) -> float:
    """Signed distance of p's projection along unit direction d from a."""
    return dot(sub(p, a), d)


def line_distance(p: Point, a: Point, d: Point) -> float:
    """Unsigned perpendicular distance of p from the infinite line (a, unit d)."""
    return abs(cross(d, sub(p, a)))


def seg_point_distance(p: Point, a: Point, b: Point) -> float:
    ab = sub(b, a)
    L2 = dot(ab, ab)
    if L2 < 1e-12:
        return dist(p, a)
    t = max(0.0, min(1.0, dot(sub(p, a), ab) / L2))
    return dist(p, lerp(a, b, t))


def line_intersection(a: Point, da: Point, b: Point, db: Point) -> Point | None:
    """Intersection of infinite lines a + s*da and b + t*db."""
    den = cross(da, db)
    if abs(den) < 1e-9:
        return None
    s = cross(sub(b, a), db) / den
    return add(a, mul(da, s))


def angle_between_dirs(d1: Point, d2: Point) -> float:
    """Angle in degrees between two undirected lines (0..90)."""
    c = abs(dot(unit(d1), unit(d2)))
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))
