# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Canonical Building Representation (CBR).

The one source of truth for a building. Importers write it, the command bus
edits it, the geometry kernel and every export read it.

Units: millimetres. Plan coordinates are (x, y) with y pointing "up" on the
drawing; the 3D exporter maps them to glTF (x, height, -y) in metres.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

Point = tuple[float, float]

# How we know a value. Drives the review UI ("confirm what we assumed").
ValueStatus = Literal["measured", "inferred", "confirmed", "user"]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Provenance(BaseModel):
    source: str = "user"  # "dxf" | "pdf" | "user" | "sample"
    layer: str | None = None
    handles: list[str] = Field(default_factory=list)
    note: str | None = None


class Settings(BaseModel):
    wall_height: float = 3000
    door_height: float = 2100
    window_sill: float = 900
    window_height: float = 1200
    slab_thickness: float = 150
    default_wall_thickness: float = 230


class Level(BaseModel):
    id: str = "L0"
    name: str = "Ground floor"
    elevation: float = 0


class Wall(BaseModel):
    id: str
    level: str = "L0"
    start: Point
    end: Point
    thickness: float
    height: float
    status: dict[str, ValueStatus] = Field(
        default_factory=lambda: {"geometry": "measured", "thickness": "measured", "height": "inferred"}
    )
    confidence: float = 1.0
    provenance: Provenance = Field(default_factory=Provenance)


class Opening(BaseModel):
    id: str
    wall_id: str
    kind: Literal["door", "window", "void"]
    offset: float  # centre of the opening, measured from wall.start along the wall
    width: float
    height: float
    sill: float = 0
    # Doors only. hinge: which jamb (wall-start side or wall-end side) carries the hinges.
    # swing: which side of the wall the leaf opens into, looking from wall.start to wall.end.
    hinge: Literal["start", "end"] = "start"
    swing: Literal["left", "right"] = "left"
    status: dict[str, ValueStatus] = Field(
        default_factory=lambda: {"width": "measured", "height": "inferred", "sill": "inferred", "swing": "inferred"}
    )
    confidence: float = 1.0
    provenance: Provenance = Field(default_factory=Provenance)


class Room(BaseModel):
    id: str
    level: str = "L0"
    name: str
    polygon: list[Point]  # wall-centreline boundary
    area_m2: float = 0  # carpet (inner) area
    name_status: ValueStatus = "measured"
    confidence: float = 1.0


class Furniture(BaseModel):
    """A placed asset. position is the footprint centre; rotation turns the asset's
    local front (+y) counter-clockwise, in degrees."""

    id: str
    level: str = "L0"
    asset: str
    room_id: str | None = None
    position: Point
    rotation: float = 0
    size: tuple[float, float, float]  # width (local x), depth (local y), height, mm
    status: ValueStatus = "inferred"  # inferred = placed by auto-furnish
    provenance: Provenance = Field(default_factory=lambda: Provenance(source="auto-furnish"))


class Stair(BaseModel):
    """A straight flight. position = footprint centre; rotation turns local +y (the way up)
    counter-clockwise, degrees; width across the treads, length along the run."""

    id: str
    level: str = "L0"
    # straight: one flight. dogleg: two flights side by side and a half landing (see cbr/stairs.py);
    # width is then both flights and the well, length is the flight plus the landing.
    kind: Literal["straight", "dogleg"] = "straight"
    position: Point
    rotation: float = 0
    width: float
    length: float
    treads: int
    status: dict[str, ValueStatus] = Field(default_factory=lambda: {"geometry": "measured", "direction": "inferred"})
    confidence: float = 0.8
    provenance: Provenance = Field(default_factory=Provenance)


class RoomFinish(BaseModel):
    floor: str | None = None  # material id; None = from the style
    walls: str | None = None  # paint id; None = from the style


class Finishes(BaseModel):
    style: str = "warm_modern"
    lighting: str = "day"  # day | golden | night
    # Outside look: None = plain walls (as drawn); else a facade preset id (roof, parapet, sunshades…)
    facade: str | None = None
    landscape: bool = False  # compound wall, gate, drive, lawn and trees on the plot (needs a site)
    rooms: dict[str, RoomFinish] = Field(default_factory=dict)


class Site(BaseModel):
    """The plot, as a rectangle in plan coordinates (mm). Sides are named by the plan:
    top = +y, bottom = -y, left = -x, right = +x."""

    width: float  # along plan x
    depth: float  # along plan y
    origin: Point = (0.0, 0.0)  # the plot's bottom-left corner
    road_sides: list[Literal["top", "bottom", "left", "right"]] = Field(default_factory=lambda: ["bottom"])
    road_width: float = 9000
    # Compass bearing of the plan's up direction, degrees clockwise from true north
    # (0 = plan up is north, 90 = plan up is east).
    north_deg: float = 0


class Estimate(BaseModel):
    pack: str = "sample"
    overrides: dict[str, float] = Field(default_factory=dict)  # item code -> rate


class Checks(BaseModel):
    bylaw_pack: str = "sample_residential"
    bylaw_overrides: dict[str, float] = Field(default_factory=dict)
    vastu: bool = True


class TitleBlock(BaseModel):
    """Per-project text for drawing sheets (the engineer's own details live in app settings)."""

    client: str = ""
    site_address: str = ""
    job_no: str = ""


class Issue(BaseModel):
    id: str
    severity: Literal["error", "warning", "info"]
    code: str
    message: str
    element_ids: list[str] = Field(default_factory=list)
    # Optional one-click fix the UI can offer: a command (op + params).
    fix: dict | None = None


class SourceInfo(BaseModel):
    filename: str | None = None
    kind: str | None = None  # dxf | pdf | sample | empty
    units: str = "mm"
    units_status: ValueStatus = "measured"
    scale_note: str | None = None
    # Things the importer could not place or understand, shown as review issues.
    notes: list[str] = Field(default_factory=list)
    # Drawing coordinates of our (0, 0): add it back when exporting to CAD.
    origin_offset: tuple[float, float] = (0.0, 0.0)
    # drawing units → mm factor the importer used (to map plan mm back to the drawing)
    unit_factor: float | None = None
    # Scanned/photographed drawings: how the cleaned image maps onto the plan.
    # plan x = px * mm_per_px - ox, plan y = (h - py) * mm_per_px - oy
    underlay: dict | None = None
    reader: str | None = None
    # Room labels from the drawing (text, plan point): used to name rooms whenever walls change
    labels: list[tuple[str, tuple[float, float]]] = Field(default_factory=list)  # e.g. "vision: apple-vision OCR, scale from 3 room sizes"


class Building(BaseModel):
    id: str
    name: str
    created_at: str = Field(default_factory=now_iso)
    updated_at: str = Field(default_factory=now_iso)
    revision: int = 0
    settings: Settings = Field(default_factory=Settings)
    levels: list[Level] = Field(default_factory=lambda: [Level()])
    walls: list[Wall] = Field(default_factory=list)
    openings: list[Opening] = Field(default_factory=list)
    rooms: list[Room] = Field(default_factory=list)
    furniture: list[Furniture] = Field(default_factory=list)
    stairs: list[Stair] = Field(default_factory=list)
    finishes: Finishes = Field(default_factory=Finishes)
    site: Site | None = None
    estimate: Estimate = Field(default_factory=Estimate)
    checks: Checks = Field(default_factory=Checks)
    title_block: TitleBlock = Field(default_factory=TitleBlock)
    # An option (branch) made from another project: {"parent_id", "parent_name", "from"}
    branch_of: dict | None = None
    issues: list[Issue] = Field(default_factory=list)
    source: SourceInfo = Field(default_factory=SourceInfo)
    # Monotonic counter so new element ids never collide.
    next_id: int = 1

    def new_id(self, prefix: str) -> str:
        i = self.next_id
        self.next_id += 1
        return f"{prefix}{i}"

    def wall(self, wall_id: str) -> Wall:
        for w in self.walls:
            if w.id == wall_id:
                return w
        raise KeyError(f"wall {wall_id} not found")

    def find(self, element_id: str):
        for coll in (self.walls, self.openings, self.rooms, self.furniture, self.stairs):
            for e in coll:
                if e.id == element_id:
                    return e
        raise KeyError(f"element {element_id} not found")
