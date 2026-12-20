# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Format-neutral drawing primitives.

Every adapter (DXF, vector PDF, later raster vision) turns its file into a
RawDrawing; `understand.build_building` turns that into a CBR building.
All coordinates are already converted to millimetres.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

Point = tuple[float, float]

WALL_LAYER = re.compile(r"wall|wand|mur|brick|partition|masonry|a-wall|^w$|^walls?\b", re.I)
DOOR_LAYER = re.compile(r"door|^dr$|a-door|tür|porte", re.I)
WINDOW_LAYER = re.compile(r"window|^win|glaz|a-glaz|fenster|fenetre|ventilator|^vent", re.I)


def classify(name: str | None) -> str | None:
    """Map a layer or block name to 'wall' | 'door' | 'window' | None."""
    if not name:
        return None
    # Check openings first: "WALL-DOOR" style names mean a door.
    if DOOR_LAYER.search(name):
        return "door"
    if WINDOW_LAYER.search(name):
        return "window"
    if WALL_LAYER.search(name):
        return "wall"
    return None


@dataclass
class Segment:
    a: Point
    b: Point
    layer: str = ""
    handle: str = ""


@dataclass
class Mark:
    """Evidence of an opening: a door/window symbol reduced to a few points."""

    kind: str  # door | window
    points: list[Point]
    layer: str = ""
    handle: str = ""
    size_hint: float | None = None  # e.g. door swing radius
    # fixtures/furniture symbols (kind "fixture"): which asset, its footprint and rotation
    asset: str | None = None
    size: tuple[float, float] | None = None
    rotation: float = 0.0


@dataclass
class Label:
    text: str
    at: Point
    height: float = 0


@dataclass
class RawDrawing:
    source: str  # dxf | pdf
    filename: str
    segments: list[Segment] = field(default_factory=list)
    marks: list[Mark] = field(default_factory=list)
    labels: list[Label] = field(default_factory=list)
    # walls already known as centreline + thickness (curved/angled walls traced in images, sketches)
    walls: list[tuple[Point, Point, float]] = field(default_factory=list)
    # images with solid walls: only these segment kinds (Segment.handle) may pair into walls
    pair_kinds: set[str] | None = None
    units: str = "mm"
    units_status: str = "measured"  # measured | inferred
    scale_note: str | None = None
    warnings: list[str] = field(default_factory=list)


def scale_drawing(d: RawDrawing, k: float) -> RawDrawing:
    """Return a copy with every coordinate multiplied by k (unit conversion)."""

    def s(p: Point) -> Point:
        return (p[0] * k, p[1] * k)

    return RawDrawing(
        source=d.source,
        filename=d.filename,
        segments=[Segment(s(g.a), s(g.b), g.layer, g.handle) for g in d.segments],
        marks=[
            Mark(m.kind, [s(p) for p in m.points], m.layer, m.handle, m.size_hint * k if m.size_hint else None,
                 m.asset, (m.size[0] * k, m.size[1] * k) if m.size else None, m.rotation)
            for m in d.marks
        ],
        walls=[(s(a), s(b), t * k) for a, b, t in d.walls],
        pair_kinds=d.pair_kinds,
        labels=[Label(l.text, s(l.at), l.height * k) for l in d.labels],
        units=d.units,
        units_status=d.units_status,
        scale_note=d.scale_note,
        warnings=list(d.warnings),
    )
