# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Floors (levels).

Most of the engine (rooms, door swings, auto-furnish, tours, 3D) works on one floor plan.
`level_view` hands it a Building holding only one floor's elements (the same element
objects, so edits to them stick); `merge_level` puts back what the step added or removed.
"""

from __future__ import annotations

from contextlib import contextmanager

from .models import Building, Level


def level_ids(b: Building) -> list[str]:
    return [lv.id for lv in sorted(b.levels, key=lambda lv: lv.elevation)]


def get_level(b: Building, lid: str) -> Level:
    for lv in b.levels:
        if lv.id == lid:
            return lv
    raise KeyError(f"level {lid} not found")


def first_level(b: Building) -> str:
    return level_ids(b)[0] if b.levels else "L0"


def level_view(b: Building, lid: str) -> Building:
    walls = [w for w in b.walls if w.level == lid]
    wall_ids = {w.id for w in walls}
    view = b.model_copy(update={
        "walls": walls,
        "openings": [o for o in b.openings if o.wall_id in wall_ids],
        "rooms": [r for r in b.rooms if r.level == lid],
        "furniture": [f for f in b.furniture if f.level == lid],
        "stairs": [s for s in b.stairs if s.level == lid],
        "levels": [lv for lv in b.levels if lv.id == lid] or [Level(id=lid)],
        # labels read from the drawing belong to the floor it was imported as
        "source": b.source if lid == first_level(b) else b.source.model_copy(update={"labels": []}),
    })
    return view


def merge_level(b: Building, view: Building, lid: str) -> None:
    for name in ("walls", "rooms", "furniture", "stairs"):
        items = getattr(view, name)
        for it in items:
            it.level = lid
        setattr(b, name, [x for x in getattr(b, name) if x.level != lid] + items)
    view_walls = {w.id for w in view.walls}
    others = [o for o in b.openings if o.wall_id not in view_walls and any(w.id == o.wall_id for w in b.walls)]
    b.openings = others + view.openings
    b.next_id = max(b.next_id, view.next_id)
    b.finishes = view.finishes


@contextmanager
def on_level(b: Building, lid: str):
    view = level_view(b, lid)
    yield view
    merge_level(b, view, lid)


def level_top(b: Building, lid: str) -> float:
    """Height of a floor's walls (its storey height without the slab above)."""
    hs = [w.height for w in b.walls if w.level == lid]
    return min(hs) if hs else b.settings.wall_height


def next_elevation(b: Building) -> float:
    if not b.levels:
        return 0.0
    top = max(b.levels, key=lambda lv: lv.elevation)
    return top.elevation + level_top(b, top.id) + b.settings.slab_thickness


def default_name(i: int) -> str:
    names = ["Ground floor", "First floor", "Second floor", "Third floor", "Fourth floor", "Fifth floor"]
    return names[i] if i < len(names) else f"Floor {i}"
