# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""The command bus.

Every change to a building goes through `apply_command`: UI clicks, the AI
agent, MCP tools, plugins and CAD connectors all send the same operations.
That single path gives undo/redo, history, audit and validation for free.
"""

from __future__ import annotations

from typing import Any, Callable

from ..geometry import vec
from .derive import recompute_rooms, validate
from . import levels as LV
from .models import Building, Furniture, Level, Opening, Provenance, Room, RoomFinish, Site, Stair, Wall, now_iso


class CommandError(ValueError):
    pass


Handler = Callable[[Building, dict[str, Any]], None]
REGISTRY: dict[str, Handler] = {}


def command(name: str):
    def deco(fn: Handler) -> Handler:
        REGISTRY[name] = fn
        return fn

    return deco


def _num(params: dict, key: str, lo: float | None = None, hi: float | None = None) -> float | None:
    if key not in params or params[key] is None:
        return None
    try:
        v = float(params[key])
    except (TypeError, ValueError):
        raise CommandError(f"{key} must be a number")
    if lo is not None and v < lo:
        raise CommandError(f"{key} must be at least {lo:g}")
    if hi is not None and v > hi:
        raise CommandError(f"{key} must be at most {hi:g}")
    return v


def _pt(v) -> tuple[float, float]:
    try:
        x, y = v
        return (float(x), float(y))
    except Exception:
        raise CommandError("point must be [x, y]")


def _level(b: Building, p: dict) -> str:
    lid = p.get("level")
    if lid is None:
        return LV.first_level(b)
    if not any(lv.id == lid for lv in b.levels):
        raise CommandError(f"level {lid} not found")
    return lid


def _get(b: Building, element_id: str):
    try:
        return b.find(element_id)
    except KeyError as e:
        raise CommandError(str(e))


# ---- walls -----------------------------------------------------------------


@command("add_wall")
def add_wall(b: Building, p: dict) -> None:
    s, e = _pt(p.get("start")), _pt(p.get("end"))
    if vec.dist(s, e) < 100:
        raise CommandError("a wall must be at least 100 mm long")
    t = _num(p, "thickness", 50, 1000) or b.settings.default_wall_thickness
    h = _num(p, "height", 500, 20000) or b.settings.wall_height
    b.walls.append(
        Wall(
            id=b.new_id("w"),
            level=_level(b, p),
            start=s,
            end=e,
            thickness=t,
            height=h,
            status={"geometry": "user", "thickness": "user", "height": "user" if "height" in p else "inferred"},
            provenance=Provenance(source="user"),
        )
    )


@command("update_wall")
def update_wall(b: Building, p: dict) -> None:
    w = _get(b, p.get("id"))
    if not isinstance(w, Wall):
        raise CommandError("not a wall")
    t = _num(p, "thickness", 50, 1000)
    h = _num(p, "height", 500, 20000)
    if t is not None:
        w.thickness, w.status["thickness"] = t, "user"
    if h is not None:
        w.height, w.status["height"] = h, "user"


@command("move_wall_endpoint")
def move_wall_endpoint(b: Building, p: dict) -> None:
    w = _get(b, p.get("id"))
    if not isinstance(w, Wall):
        raise CommandError("not a wall")
    which = p.get("end")
    if which not in ("start", "end"):
        raise CommandError("end must be 'start' or 'end'")
    to = _pt(p.get("to"))
    old = getattr(w, which)
    moves = [(w, which)]
    if p.get("connected", True):
        # Drag joined corners together: any other wall end at the same spot moves too.
        for o in b.walls:
            if o.id == w.id or o.level != w.level:
                continue
            for end in ("start", "end"):
                if vec.dist(getattr(o, end), old) <= max(o.thickness, w.thickness) / 2:
                    moves.append((o, end))
    for wall, end in moves:
        other = wall.end if end == "start" else wall.start
        if vec.dist(other, to) < 100:
            raise CommandError("that would make a wall shorter than 100 mm")
    for wall, end in moves:
        old_len = vec.dist(wall.start, wall.end)
        setattr(wall, end, to)
        new_len = vec.dist(wall.start, wall.end)
        if end == "start":  # keep openings where they were relative to the fixed end
            for o in b.openings:
                if o.wall_id == wall.id:
                    o.offset += new_len - old_len
        wall.status["geometry"] = "user"


def _set_end(b: Building, wall: Wall, end: str, to) -> None:
    old_len = vec.dist(wall.start, wall.end)
    setattr(wall, end, (round(to[0], 1), round(to[1], 1)))
    if end == "start":  # openings are measured from start: keep them in place
        delta = vec.dist(wall.start, wall.end) - old_len
        for o in b.openings:
            if o.wall_id == wall.id:
                o.offset += delta
    wall.status["geometry"] = "user"


@command("move_wall")
def move_wall(b: Building, p: dict) -> None:
    """Slide a wall sideways; walls joined to it stretch along their own lines to stay attached.

    params: id, and either `distance` (mm along the wall's left normal) or `delta` [dx, dy].
    """
    w = _get(b, p.get("id"))
    if not isinstance(w, Wall):
        raise CommandError("not a wall")
    d = vec.unit(vec.sub(w.end, w.start))
    n = vec.perp(d)
    if p.get("distance") is not None:
        dist = _num(p, "distance", -50000, 50000)
    else:
        dist = vec.dot(_pt(p.get("delta")), n)  # only the sideways part moves a wall
    if abs(dist) < 0.5:
        return
    shift = vec.mul(n, dist)
    new_a, new_b = vec.add(w.start, shift), vec.add(w.end, shift)

    # Every other wall end that touches this wall moves to the new wall line.
    attached = []
    for o in b.walls:
        if o.id == w.id or o.level != w.level:
            continue
        do = vec.unit(vec.sub(o.end, o.start))
        if vec.angle_between_dirs(d, do) < 5:
            continue  # parallel walls don't follow
        for end in ("start", "end"):
            E = getattr(o, end)
            if vec.seg_point_distance(E, w.start, w.end) <= max(w.thickness, o.thickness) / 2 + 5:
                X = vec.line_intersection(new_a, d, o.start, do)
                if X is not None:
                    attached.append((o, end, X))
    # This wall's own ends follow the corner partners' lines.
    for end, P in (("start", w.start), ("end", w.end)):
        target = vec.add(P, shift)
        for o, oend, X in attached:
            if vec.dist(getattr(o, oend), P) <= max(w.thickness, o.thickness) / 2 + 5:
                target = X
                break
        if end == "start":
            new_a = target
        else:
            new_b = target
    if vec.dist(new_a, new_b) < 100:
        raise CommandError("that would make the wall shorter than 100 mm")
    for o, oend, X in attached:
        other = o.end if oend == "start" else o.start
        if vec.dist(other, X) < 100:
            raise CommandError(f"that would make wall {o.id} shorter than 100 mm")
    for o, oend, X in attached:
        _set_end(b, o, oend, X)
    _set_end(b, w, "start", new_a)
    _set_end(b, w, "end", new_b)


# ---- openings --------------------------------------------------------------


KIND_NAME = {"door": "door", "window": "window", "void": "open doorway"}


def _check_fit(b: Building, w: Wall, oid: str | None, offset: float, width: float) -> None:
    """An opening must sit inside its wall and must not overlap another opening."""
    L = vec.dist(w.start, w.end)
    if width > L - 1:
        raise CommandError(f"the opening ({width:.0f} mm) is wider than the wall ({L:.0f} mm)")
    a, z = offset - width / 2, offset + width / 2
    if a < -1 or z > L + 1:
        raise CommandError("the opening would stick out past the end of the wall")
    for o in b.openings:
        if o.id == oid or o.wall_id != w.id:
            continue
        if a < o.offset + o.width / 2 - 1 and z > o.offset - o.width / 2 + 1:
            raise CommandError(
                f"there is already a {KIND_NAME[o.kind]} ({o.id}) there; "
                "select it to change its type, or move it first"
            )


def _opening_defaults(b: Building, kind: str) -> tuple[float, float, float]:
    """width, height, sill"""
    s = b.settings
    if kind == "window":
        return 1200, s.window_height, s.window_sill
    if kind == "door":
        return 900, s.door_height, 0
    return 900, s.door_height, 0


@command("add_opening")
def add_opening(b: Building, p: dict) -> None:
    w = _get(b, p.get("wall_id"))
    if not isinstance(w, Wall):
        raise CommandError("wall_id must be a wall")
    kind = p.get("kind", "door")
    if kind not in ("door", "window", "void"):
        raise CommandError("kind must be door, window or void")
    dw, dh, ds = _opening_defaults(b, kind)
    L = vec.dist(w.start, w.end)
    width = _num(p, "width", 300, 6000) or dw
    offset = _num(p, "offset")
    if offset is None:
        offset = L / 2
    offset = max(width / 2, min(L - width / 2, offset))
    _check_fit(b, w, None, offset, width)
    b.openings.append(
        Opening(
            id=b.new_id("o"),
            wall_id=w.id,
            kind=kind,
            offset=offset,
            width=width,
            height=_num(p, "height", 300, 10000) or dh,
            sill=_num(p, "sill", 0, 5000) if p.get("sill") is not None else ds,
            status={"width": "user", "height": "user", "sill": "user"},
            provenance=Provenance(source="user"),
        )
    )


@command("update_opening")
def update_opening(b: Building, p: dict) -> None:
    o = _get(b, p.get("id"))
    if not isinstance(o, Opening):
        raise CommandError("not an opening")
    kind = p.get("kind")
    if kind is not None:
        if kind not in ("door", "window", "void"):
            raise CommandError("kind must be door, window or void")
        if kind != o.kind:
            _, dh, ds = _opening_defaults(b, kind)
            o.kind, o.height, o.sill = kind, dh, ds
            o.status.update({"height": "inferred", "sill": "inferred"})
        o.confidence = 1.0  # the user has decided what this opening is
    if p.get("hinge") is not None or p.get("swing") is not None:
        if p.get("hinge") not in (None, "start", "end") or p.get("swing") not in (None, "left", "right"):
            raise CommandError("hinge must be start/end and swing left/right")
        o.hinge = p.get("hinge") or o.hinge
        o.swing = p.get("swing") or o.swing
        o.status["swing"] = "user"
    new_off, new_w = _num(p, "offset"), _num(p, "width", 300, 6000)
    if new_off is not None or new_w is not None:
        w = next((x for x in b.walls if x.id == o.wall_id), None)
        if w is not None:
            _check_fit(b, w, o.id, o.offset if new_off is None else new_off, o.width if new_w is None else new_w)
    for key, lo, hi in (("offset", None, None), ("width", 300, 6000), ("height", 300, 10000), ("sill", 0, 5000)):
        v = _num(p, key, lo, hi)
        if v is not None:
            setattr(o, key, v)
            if key in o.status:
                o.status[key] = "user"


# ---- rooms, project ---------------------------------------------------------


@command("rename_room")
def rename_room(b: Building, p: dict) -> None:
    r = _get(b, p.get("id"))
    name = str(p.get("name", "")).strip()
    if not name or len(name) > 60:
        raise CommandError("room name must be 1–60 characters")
    r.name, r.name_status, r.confidence = name, "user", 1.0


@command("rename_project")
def rename_project(b: Building, p: dict) -> None:
    name = str(p.get("name", "")).strip()
    if not name or len(name) > 80:
        raise CommandError("project name must be 1–80 characters")
    b.name = name


@command("delete_element")
def delete_element(b: Building, p: dict) -> None:
    eid = p.get("id")
    e = _get(b, eid)
    if isinstance(e, Wall):
        b.walls = [w for w in b.walls if w.id != eid]
        b.openings = [o for o in b.openings if o.wall_id != eid]
    elif isinstance(e, Opening):
        b.openings = [o for o in b.openings if o.id != eid]
    elif isinstance(e, Furniture):
        b.furniture = [f for f in b.furniture if f.id != eid]
    elif isinstance(e, Stair):
        b.stairs = [s for s in b.stairs if s.id != eid]
    else:
        raise CommandError("rooms are derived from walls; delete or move walls instead")


@command("update_settings")
def update_settings(b: Building, p: dict) -> None:
    """Change project defaults; elements still using an assumed value follow."""
    s = b.settings
    for key, lo, hi in (
        ("wall_height", 1000, 20000),
        ("door_height", 1500, 4000),
        ("window_sill", 0, 3000),
        ("window_height", 300, 4000),
        ("default_wall_thickness", 50, 1000),
    ):
        v = _num(p, key, lo, hi)
        if v is None:
            continue
        setattr(s, key, v)
        if key == "wall_height":
            for w in b.walls:
                if w.status.get("height") == "inferred":
                    w.height = v
        for o in b.openings:
            if o.status.get("height") == "inferred":
                if key == "door_height" and o.kind != "window":
                    o.height = v
                if key == "window_height" and o.kind == "window":
                    o.height = v
            if key == "window_sill" and o.kind == "window" and o.status.get("sill") == "inferred":
                o.sill = v


@command("confirm_values")
def confirm_values(b: Building, p: dict) -> None:
    field = p.get("field")
    if field == "wall_height":
        if p.get("value") is not None:
            update_settings(b, {"wall_height": p["value"]})
        for w in b.walls:
            if w.status.get("height") == "inferred":
                w.status["height"] = "confirmed"
    elif field == "openings":
        for o in b.openings:
            for k in ("height", "sill"):
                if o.status.get(k) == "inferred":
                    o.status[k] = "confirmed"
    elif field == "units":
        b.source.units_status = "confirmed"
    else:
        raise CommandError("field must be wall_height, openings or units")


@command("calibrate_scale")
def calibrate_scale(b: Building, p: dict) -> None:
    """Two points the user clicked + the real distance between them → rescale plan."""
    a, c = _pt(p.get("a")), _pt(p.get("b"))
    real = _num(p, "real_mm", 10, 1_000_000)
    if real is None:
        raise CommandError("real_mm is required")
    measured = vec.dist(a, c)
    if measured < 1:
        raise CommandError("pick two different points")
    k = real / measured
    for w in b.walls:
        w.start, w.end = vec.mul(w.start, k), vec.mul(w.end, k)
        w.thickness *= k
    for o in b.openings:
        o.offset *= k
        o.width *= k
    for r in b.rooms:
        r.polygon = [vec.mul(pt, k) for pt in r.polygon]
    b.source.labels = [(t, vec.mul(pt, k)) for t, pt in b.source.labels]
    for f in b.furniture:  # positions follow the plan; furniture keeps its real size…
        f.position = vec.mul(f.position, k)
        if f.status == "measured":  # …unless its size was measured from the drawing
            f.size = (f.size[0] * k, f.size[1] * k, f.size[2])
    for st in b.stairs:
        st.position = vec.mul(st.position, k)
        st.width *= k
        st.length *= k
    u = b.source.underlay
    if u:  # the scanned drawing behind the plan scales with it
        b.source.underlay = {**u, "mm_per_px": u["mm_per_px"] * k, "ox": u["ox"] * k, "oy": u["oy"] * k}
    b.source.units_status = "confirmed"
    b.source.scale_note = None


# ---- bus -------------------------------------------------------------------


# ---- design: furniture, finishes ---------------------------------------------


@command("auto_furnish")
def auto_furnish(b: Building, p: dict) -> None:
    """Furnish all rooms, or the rooms in room_ids. Replaces earlier auto-placed items,
    keeps anything the user placed or moved."""
    from ..design.furnish import furnish

    ids = p.get("room_ids")
    if ids is not None and (not isinstance(ids, list) or not all(isinstance(i, str) for i in ids)):
        raise CommandError("room_ids must be a list of room ids")
    for i in ids or []:
        if not any(r.id == i for r in b.rooms):
            raise CommandError(f"room {i} not found")
    if not b.rooms:
        raise CommandError("there are no rooms to furnish yet; close the walls into rooms first")
    for lid in LV.level_ids(b):
        with LV.on_level(b, lid) as v:
            mine = [r.id for r in v.rooms if ids is None or r.id in ids]
            if mine:
                furnish(v, mine)


@command("clear_furniture")
def clear_furniture(b: Building, p: dict) -> None:
    ids = p.get("room_ids")
    b.furniture = [f for f in b.furniture if ids is not None and f.room_id not in ids]


def _asset(aid) -> "Asset":
    from ..assets.library import ASSETS

    if aid not in ASSETS:
        raise CommandError(f"unknown asset '{aid}'")
    return ASSETS[aid]


@command("add_furniture")
def add_furniture(b: Building, p: dict) -> None:
    from ..design.furnish import find_spot

    a = _asset(p.get("asset"))
    size = tuple(a.size)
    if p.get("position") is not None:
        pos, rot = _pt(p["position"]), float(p.get("rotation") or 0)
        lid = _level(b, p)
    else:
        room = _get(b, p.get("room_id"))
        if not isinstance(room, Room):
            raise CommandError("give a position or a room_id")
        lid = room.level
        spot = find_spot(LV.level_view(b, lid), room, a.id)
        if spot is None:
            raise CommandError(f"no free space for a {a.name.lower()} in {room.name}")
        pos, rot = spot
    b.furniture.append(Furniture(id=b.new_id("f"), level=lid, asset=a.id, position=pos, rotation=rot % 360, size=size,
                                 status="user", provenance=Provenance(source="user")))


@command("update_furniture")
def update_furniture(b: Building, p: dict) -> None:
    f = _get(b, p.get("id"))
    if not isinstance(f, Furniture):
        raise CommandError("not a furniture item")
    if p.get("position") is not None:
        f.position = _pt(p["position"])
    if p.get("rotation") is not None:
        f.rotation = float(_num(p, "rotation")) % 360
    w = _num(p, "width", 200, 6000)
    if w is not None:
        if not _asset(f.asset).resizable:
            raise CommandError("this item has a fixed size")
        f.size = (w, f.size[1], f.size[2])
    f.status = "user"
    f.provenance = Provenance(source="user", note=f.provenance.note)


@command("add_stair")
def add_stair(b: Building, p: dict) -> None:
    pos = _pt(p.get("position"))
    width = _num(p, "width", 600, 4000) or 1000
    treads = int(_num(p, "treads", 3, 40) or 12)
    going = _num(p, "going", 200, 400) or 250
    kind = p.get("kind") or "straight"
    if kind not in ("straight", "dogleg"):
        raise CommandError("kind must be straight or dogleg")
    if kind == "dogleg" and p.get("width") is None:
        width = 2100
    from .stairs import length_for

    b.stairs.append(Stair(
        id=b.new_id("s"), level=_level(b, p), kind=kind, position=pos, rotation=float(_num(p, "rotation") or 0) % 360,
        width=width, length=length_for(kind, treads, going, width), treads=treads, status={"geometry": "user", "direction": "user"},
        confidence=1.0, provenance=Provenance(source="user"),
    ))


@command("update_stair")
def update_stair(b: Building, p: dict) -> None:
    st = _get(b, p.get("id"))
    if not isinstance(st, Stair):
        raise CommandError("not a stair")
    if p.get("position") is not None:
        st.position = _pt(p["position"])
    if p.get("rotation") is not None:
        st.rotation = float(_num(p, "rotation")) % 360
    if p.get("flip"):  # the way up is the other way
        st.rotation = (st.rotation + 180) % 360
        st.status["direction"] = "user"
    from .stairs import going as stair_going, length_for

    going = stair_going(st)
    if p.get("kind") is not None:
        if p["kind"] not in ("straight", "dogleg"):
            raise CommandError("kind must be straight or dogleg")
        if p["kind"] != st.kind:
            st.width = 2100 if p["kind"] == "dogleg" else max(900, (st.width - 100) / 2)
            st.kind = p["kind"]
    w = _num(p, "width", 600, 4000)
    if w is not None:
        st.width = w
    n = _num(p, "treads", 3, 40)
    if n is not None:
        st.treads = int(n)
    st.length = length_for(st.kind, st.treads, going, st.width)
    st.status["geometry"] = "user"
    st.confidence = 1.0


@command("set_style")
def set_style(b: Building, p: dict) -> None:
    from ..assets.materials import STYLES

    if p.get("style") not in STYLES:
        raise CommandError(f"style must be one of {', '.join(STYLES)}")
    b.finishes.style = p["style"]


@command("set_lighting")
def set_lighting(b: Building, p: dict) -> None:
    from ..assets.materials import LIGHTING

    if p.get("lighting") not in LIGHTING:
        raise CommandError(f"lighting must be one of {', '.join(LIGHTING)}")
    b.finishes.lighting = p["lighting"]


@command("set_facade")
def set_facade(b: Building, p: dict) -> None:
    """facade: a facade preset id or null (plain walls); landscape: true/false."""
    from ..assets.materials import FACADES

    if "facade" in p:
        if p["facade"] is not None and p["facade"] not in FACADES:
            raise CommandError(f"facade must be one of {', '.join(FACADES)}")
        b.finishes.facade = p["facade"]
    if "landscape" in p:
        on = bool(p["landscape"])
        if on and b.site is None:
            raise CommandError("set the plot first (Project tab): landscaping needs the plot size")
        b.finishes.landscape = on


@command("set_room_finish")
def set_room_finish(b: Building, p: dict) -> None:
    """floor / walls: a material id, or null to go back to the style's choice."""
    from ..assets.materials import FLOOR_CHOICES, PAINT_CHOICES

    r = _get(b, p.get("room_id"))
    if not isinstance(r, Room):
        raise CommandError("room_id must be a room")
    fin = b.finishes.rooms.get(r.id) or RoomFinish()
    if "floor" in p:
        if p["floor"] is not None and p["floor"] not in FLOOR_CHOICES:
            raise CommandError("unknown floor material")
        fin.floor = p["floor"]
    if "walls" in p:
        if p["walls"] is not None and p["walls"] not in PAINT_CHOICES:
            raise CommandError("unknown wall finish")
        fin.walls = p["walls"]
    b.finishes.rooms[r.id] = fin


# ---- floors -------------------------------------------------------------------


@command("add_level")
def add_level(b: Building, p: dict) -> None:
    """A new floor on top. copy: "none" | "outline" (outer walls and their windows) | "all"
    (every wall and opening) from the floor copy_from (default: the top floor)."""
    copy = p.get("copy", "outline")
    if copy not in ("none", "outline", "all"):
        raise CommandError("copy must be none, outline or all")
    if len(b.levels) >= 12:
        raise CommandError("a project can have at most 12 floors")
    src = p.get("copy_from") or max(b.levels, key=lambda lv: lv.elevation).id
    if not any(lv.id == src for lv in b.levels):
        raise CommandError(f"level {src} not found")
    elev = _num(p, "elevation", -20000, 200000)
    lid = b.new_id("L")
    name = str(p.get("name") or LV.default_name(len(b.levels))).strip()[:40]
    b.levels.append(Level(id=lid, name=name, elevation=LV.next_elevation(b) if elev is None else elev))
    if copy == "none":
        return
    from shapely.geometry import Point as _SP, Polygon as _Poly
    from shapely.ops import unary_union as _union

    view = LV.level_view(b, src)
    inside = _union([_Poly(r.polygon) for r in view.rooms if len(r.polygon) >= 3] or [_Poly()]).buffer(20)
    for w in view.walls:
        d = vec.unit(vec.sub(w.end, w.start))
        n_samples = max(2, int(vec.dist(w.start, w.end) / 500))
        outer = False  # any stretch of the wall with outside on one side (e.g. beside a sit-out)
        for k in range(1, n_samples):
            p_ = vec.lerp(w.start, w.end, k / n_samples)
            probes = [vec.add(p_, vec.mul(vec.perp(d), s * (w.thickness / 2 + 250))) for s in (1, -1)]
            if not all(inside.contains(_SP(q)) for q in probes):
                outer = True
                break
        if copy == "outline" and not outer:
            continue
        nw = w.model_copy(deep=True, update={"id": b.new_id("w"), "level": lid})
        nw.provenance = Provenance(source="user", note=f"copied from {LV.get_level(b, src).name}")
        b.walls.append(nw)
        for o in view.openings:
            if o.wall_id != w.id:
                continue
            if copy == "outline" and o.kind != "window":
                continue
            b.openings.append(o.model_copy(deep=True, update={"id": b.new_id("o"), "wall_id": nw.id}))
    if copy == "all":  # room names come along (rooms are re-derived from the copied walls)
        for r in view.rooms:
            if r.name_status != "inferred":
                b.rooms.append(r.model_copy(deep=True, update={"id": b.new_id("r"), "level": lid}))


@command("update_level")
def update_level(b: Building, p: dict) -> None:
    try:
        lv = LV.get_level(b, p.get("id"))
    except KeyError as e:
        raise CommandError(str(e))
    if p.get("name") is not None:
        name = str(p["name"]).strip()
        if not name or len(name) > 40:
            raise CommandError("floor name must be 1–40 characters")
        lv.name = name
    e = _num(p, "elevation", -20000, 200000)
    if e is not None:
        lv.elevation = e
    h = _num(p, "height", 1000, 20000)  # storey height: every wall on the floor
    if h is not None:
        for w in b.walls:
            if w.level == lv.id:
                w.height, w.status["height"] = h, "user"


@command("delete_level")
def delete_level(b: Building, p: dict) -> None:
    lid = p.get("id")
    if not any(lv.id == lid for lv in b.levels):
        raise CommandError(f"level {lid} not found")
    if len(b.levels) == 1:
        raise CommandError("a project needs at least one floor")
    gone = {w.id for w in b.walls if w.level == lid}
    b.levels = [lv for lv in b.levels if lv.id != lid]
    b.walls = [w for w in b.walls if w.level != lid]
    b.openings = [o for o in b.openings if o.wall_id not in gone]
    b.rooms = [r for r in b.rooms if r.level != lid]
    b.furniture = [f for f in b.furniture if f.level != lid]
    b.stairs = [s for s in b.stairs if s.level != lid]


@command("add_level_from")
def add_level_from(b: Building, p: dict) -> None:
    """Another building (e.g. the first-floor plan read from the same sheet) as a new floor
    on top, lined up with this one by its outer walls. params: building (CBR dict), name."""
    try:
        other = Building.model_validate(p.get("building"))
    except Exception:
        raise CommandError("building must be a CivilPlan building")
    if not other.walls:
        raise CommandError("that plan has no walls")
    lid = b.new_id("L")
    b.levels.append(Level(id=lid, name=str(p.get("name") or LV.default_name(len(b.levels)))[:40],
                          elevation=LV.next_elevation(b)))

    def ext(walls):
        xs = [q[0] for w in walls for q in (w.start, w.end)]
        ys = [q[1] for w in walls for q in (w.start, w.end)]
        return min(xs), min(ys), max(xs), max(ys)

    base = [w for w in b.walls if w.level == LV.first_level(b)] or b.walls
    shift = (0.0, 0.0)
    if base:
        e0, e1 = ext(base), ext(other.walls)
        # line up bottom-left corners (floors of one house share the outline's corner)
        shift = (e0[0] - e1[0], e0[1] - e1[1])
    S = lambda q: (round(q[0] + shift[0], 1), round(q[1] + shift[1], 1))  # noqa: E731
    ids: dict[str, str] = {}
    first_other = LV.first_level(other)
    for w in other.walls:
        if w.level != first_other:
            continue
        ids[w.id] = b.new_id("w")
        b.walls.append(w.model_copy(deep=True, update={"id": ids[w.id], "level": lid, "start": S(w.start), "end": S(w.end)}))
    for o in other.openings:
        if o.wall_id in ids:
            b.openings.append(o.model_copy(deep=True, update={"id": b.new_id("o"), "wall_id": ids[o.wall_id]}))
    for st in other.stairs:
        b.stairs.append(st.model_copy(deep=True, update={"id": b.new_id("s"), "level": lid, "position": S(st.position)}))
    for f in other.furniture:
        b.furniture.append(f.model_copy(deep=True, update={"id": b.new_id("f"), "level": lid, "position": S(f.position)}))
    # the other plan's room names come along as labels for that floor's rooms
    for r in other.rooms:
        if r.name_status in ("measured", "user", "confirmed") and len(r.polygon) >= 3:
            b.rooms.append(Room(id=b.new_id("r"), level=lid, name=r.name, name_status=r.name_status,
                                polygon=[S(q) for q in r.polygon], confidence=r.confidence))


# ---- site -------------------------------------------------------------------


@command("set_site")
def set_site(b: Building, p: dict) -> None:
    """The plot: width/depth in mm, origin (bottom-left corner, plan mm; default centres the
    building), road_sides, road_width, north_deg. clear: true removes it."""
    if p.get("clear"):
        b.site = None
        return
    cur = b.site
    w = _num(p, "width", 3000, 1_000_000) or (cur.width if cur else None)
    d = _num(p, "depth", 3000, 1_000_000) or (cur.depth if cur else None)
    if w is None or d is None:
        raise CommandError("give the plot width and depth")
    if p.get("origin") is not None:
        origin = _pt(p["origin"])
    elif cur and "width" not in p and "depth" not in p:
        origin = cur.origin
    else:  # centre the building on the plot
        xs = [q[0] for x in b.walls for q in (x.start, x.end)] or [0.0]
        ys = [q[1] for x in b.walls for q in (x.start, x.end)] or [0.0]
        origin = ((min(xs) + max(xs)) / 2 - w / 2, (min(ys) + max(ys)) / 2 - d / 2)
    sides = p.get("road_sides", cur.road_sides if cur else ["bottom"])
    if not isinstance(sides, list) or not all(s in ("top", "bottom", "left", "right") for s in sides):
        raise CommandError("road_sides must be a list of top / bottom / left / right")
    rw = _num(p, "road_width", 1000, 100000)
    nd = _num(p, "north_deg", -360, 360)
    b.site = Site(width=w, depth=d, origin=origin, road_sides=sides,
                  road_width=rw if rw is not None else (cur.road_width if cur else 9000),
                  north_deg=(nd if nd is not None else (cur.north_deg if cur else 0)) % 360)


@command("set_estimate")
def set_estimate(b: Building, p: dict) -> None:
    """Rate pack and per-item rate overrides (null rate = back to the pack's rate)."""
    from ..boq.rates import PACKS

    if p.get("pack") is not None:
        if p["pack"] not in PACKS:
            raise CommandError(f"rate pack must be one of {', '.join(PACKS)}")
        b.estimate.pack = p["pack"]
    for code, rate in (p.get("rates") or {}).items():
        if rate is None:
            b.estimate.overrides.pop(code, None)
            continue
        try:
            r = float(rate)
        except (TypeError, ValueError):
            raise CommandError(f"rate for {code} must be a number")
        if r < 0 or r > 1e7:
            raise CommandError(f"rate for {code} is out of range")
        b.estimate.overrides[str(code)[:40]] = r


@command("set_checks")
def set_checks(b: Building, p: dict) -> None:
    from ..checks.bylaws import PACKS as BYLAW_PACKS

    if p.get("bylaw_pack") is not None:
        if p["bylaw_pack"] not in BYLAW_PACKS:
            raise CommandError(f"rule pack must be one of {', '.join(BYLAW_PACKS)}")
        b.checks.bylaw_pack = p["bylaw_pack"]
    for k, v in (p.get("values") or {}).items():
        if v is None:
            b.checks.bylaw_overrides.pop(k, None)
        else:
            try:
                b.checks.bylaw_overrides[str(k)[:40]] = float(v)
            except (TypeError, ValueError):
                raise CommandError(f"{k} must be a number")
    if p.get("vastu") is not None:
        b.checks.vastu = bool(p["vastu"])


@command("set_title_block")
def set_title_block(b: Building, p: dict) -> None:
    for k in ("client", "site_address", "job_no"):
        if p.get(k) is not None:
            v = str(p[k]).strip()
            if len(v) > 120:
                raise CommandError(f"{k} must be at most 120 characters")
            setattr(b.title_block, k, v)


def apply_command(b: Building, op: str, params: dict | None = None) -> Building:
    """Apply one command to a copy of `b`, re-derive rooms + issues, return the copy."""
    handler = REGISTRY.get(op)
    if handler is None:
        raise CommandError(f"unknown command '{op}'")
    nb = b.model_copy(deep=True)
    handler(nb, dict(params or {}))
    refresh(nb)
    nb.revision = b.revision + 1
    nb.updated_at = now_iso()
    return nb


def refresh(b: Building, labels=None) -> None:
    from ..geometry.layout import infer_door_swings, room_at

    if not b.levels:
        b.levels = [Level()]
    first = LV.first_level(b)
    for lid in LV.level_ids(b):
        with LV.on_level(b, lid) as v:
            recompute_rooms(v, labels if lid == first else None)
            infer_door_swings(v)
            for f in v.furniture:  # furniture belongs to whichever room it now stands in
                r = room_at(v, f.position)
                f.room_id = r.id if r else None
    live = {r.id for r in b.rooms}
    b.finishes.rooms = {k: v for k, v in b.finishes.rooms.items() if k in live}
    validate(b)
