# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""The design assistant: plain-language requests → a previewed list of edits → applied as one undo step.

    "make the kitchen bigger"  "swap bedroom 2 and the study"  "add a pooja room"
    "Kerala look with a garden"  "golden hour"  "show me facade options"

A planner turns the request into a few high-level actions (below). The planner is Claude when an
API key is set, a local model through Ollama when one is running, and otherwise a built-in
phrase reader that needs nothing. Whatever plans, the engine itself turns each action into
ordinary command-bus commands on a working copy, so every result is checked by the same
validation as a click in the editor, the user sees what will change before anything is saved,
and the whole change is one undo step. The planner never edits the building directly and never
runs code.

Actions (JSON objects with "do"):
  resize_room   room, by_m (+ bigger / - smaller), side? (north/south/east/west/front/back/left/right)
  swap_rooms    a, b
  rename_room   room, name
  add_room      name, in? (host room), size_m? (default 1.5)
  add_window    room, side?
  add_door      a, b
  set_style     style        set_lighting  lighting     set_facade  facade?, landscape?
  set_finish    room, floor?, walls?
  furnish       room?
  add_floor     copy? (outline | all | none)
  render_board  vary (facades | lighting | styles)   -- headless Blender, runs after you approve
"""

from __future__ import annotations

import json
import math
import re
from typing import Any

from shapely.geometry import Polygon
from shapely.geometry.polygon import orient

from ..assets.materials import FACADES, FLOOR_CHOICES, LIGHTING, PAINT_CHOICES, STYLES, SURFACES, room_kind
from ..cbr import levels as LV
from ..cbr.commands import CommandError, apply_command
from ..cbr.diff import diff
from ..cbr.models import Building, Wall
from ..geometry import vec
from ..geometry.layout import room_at

ACTIONS = ("resize_room", "swap_rooms", "rename_room", "add_room", "add_window", "add_door", "set_style",
           "set_lighting", "set_facade", "set_finish", "furnish", "add_floor", "render_board")


class Plan:
    def __init__(self, base: Building, level: str | None):
        self.base = base
        self.cur = base
        self.level = level if level in LV.level_ids(base) else LV.first_level(base)
        self.steps: list[dict] = []
        self.done: list[str] = []
        self.problems: list[str] = []
        self.jobs: list[dict] = []

    def run(self, op: str, **params):
        self.cur = apply_command(self.cur, op, params)
        self.steps.append({"op": op, "params": params})


# ---- finding things ---------------------------------------------------------------------------

def _rooms(b: Building, level: str | None):
    here = [r for r in b.rooms if r.level == level and len(r.polygon) >= 3]
    return here + [r for r in b.rooms if r.level != level and len(r.polygon) >= 3]


def find_room(b: Building, ref: str | None, level: str | None):
    if not ref:
        return None
    q = re.sub(r"\b(the|room)\b", "", ref.lower()).strip() or ref.lower().strip()
    rooms = _rooms(b, level)
    for test in (lambda n: n == q, lambda n: n.replace(" ", "") == q.replace(" ", ""),
                 lambda n: n.startswith(q), lambda n: q in n):
        hit = [r for r in rooms if test(r.name.lower())]
        if hit:
            return hit[0]
    if "master" in q:
        hit = [r for r in rooms if "master" in r.name.lower()]
        if hit:
            return hit[0]
    if re.search(r"\d", q):  # "bedroom 2" means that room: never fall back to some other bedroom
        return None
    k = room_kind(q)
    if k != "other":
        hit = [r for r in rooms if room_kind(r.name) == k]
        if hit:
            return hit[0]
    return None


def side_vector(b: Building, side: str | None) -> tuple[float, float] | None:
    if not side:
        return None
    s = side.lower().strip()
    plain = {"front": (0, -1), "back": (0, 1), "rear": (0, 1), "left": (-1, 0), "right": (1, 0),
             "up": (0, 1), "down": (0, -1), "top": (0, 1), "bottom": (0, -1)}
    if s in plain:
        if b.site and b.site.road_sides and s in ("front", "back", "rear"):
            f = {"bottom": (0, -1), "top": (0, 1), "left": (-1, 0), "right": (1, 0)}[b.site.road_sides[0]]
            return f if s == "front" else (-f[0], -f[1])
        return plain[s]
    bearings = {"north": 0, "north-east": 45, "northeast": 45, "east": 90, "south-east": 135, "southeast": 135,
                "south": 180, "south-west": 225, "southwest": 225, "west": 270, "north-west": 315, "northwest": 315}
    if s in bearings:
        north = b.site.north_deg if b.site else 0.0
        a = math.radians(bearings[s] - north)
        return (math.sin(a), math.cos(a))
    return None


def _edges(r) -> list[tuple[tuple, tuple, tuple]]:
    """(a, b, outward normal) of each edge of the room's centreline polygon."""
    poly = orient(Polygon(r.polygon), 1.0)  # counter-clockwise: outward is the right-hand side
    pts = list(poly.exterior.coords)[:-1]
    out = []
    for i, a in enumerate(pts):
        z = pts[(i + 1) % len(pts)]
        if vec.dist(a, z) < 300:
            continue
        d = vec.unit(vec.sub(z, a))
        out.append((a, z, (d[1], -d[0])))
    return out


def _walls_on(v: Building, a, z) -> list[tuple[Wall, float]]:
    """Walls lying along edge a→z, with how much of the edge each covers."""
    d = vec.unit(vec.sub(z, a))
    L = vec.dist(a, z)
    out = []
    for w in v.walls:
        wd = vec.unit(vec.sub(w.end, w.start))
        if vec.angle_between_dirs(d, wd) > 2:
            continue
        # distance of the wall line from the edge line
        off = abs(vec.dot(vec.sub(w.start, a), (d[1], -d[0])))
        if off > 10:
            continue
        s0, s1 = sorted((vec.dot(vec.sub(w.start, a), d), vec.dot(vec.sub(w.end, a), d)))
        cover = max(0.0, min(L, s1) - max(0.0, s0))
        if cover > 50:
            out.append((w, cover / L))
    return out


def _neighbour(v: Building, a, z, n, probe=400):
    m = ((a[0] + z[0]) / 2, (a[1] + z[1]) / 2)
    return room_at(v, vec.add(m, vec.mul(n, probe)))


# ---- turning actions into commands ---------------------------------------------------------

def do_resize(P: Plan, act: dict) -> str:
    v = LV.level_view(P.cur, P.level)
    r = find_room(v, act.get("room"), P.level) or find_room(P.cur, act.get("room"), P.level)
    if r is None:
        raise CommandError(f"I can't find a room called “{act.get('room')}”")
    if r.level != P.level:
        P.level = r.level
        v = LV.level_view(P.cur, P.level)
    by = float(act.get("by_m") or 0.6) * 1000
    want = side_vector(P.cur, act.get("side"))
    cands = []
    for a, z, n in _edges(r):
        ws = [(w, c) for w, c in _walls_on(v, a, z) if c > 0.7]
        if len(ws) != 1:
            continue
        w = ws[0][0]
        other = _neighbour(v, a, z, n)
        if want is not None:
            fit = vec.dot(n, want)
            if fit < 0.6:
                continue
            score = fit * 10
        elif other is None:
            score = -5  # an outside wall: grows the house, only if nothing else works
        else:
            k = room_kind(other.name)
            score = other.area_m2 / 4 - (6 if k in ("toilet", "kitchen", "pooja", "store", "balcony") else 0) \
                - (8 if "stair" in other.name.lower() else 0)
        cands.append((score, w, n, other))
    cands.sort(key=lambda c: -c[0])
    names_before = sorted(x.name for x in P.cur.rooms if x.level == r.level)
    before = {x.id: x.area_m2 for x in P.cur.rooms}
    for _, w, n, other in cands:
        d = vec.unit(vec.sub(w.end, w.start))
        sign = 1 if vec.dot(vec.perp(d), n) > 0 else -1
        keep = (P.cur, len(P.steps))
        try:
            P.run("move_wall", id=w.id, distance=round(sign * by))
        except CommandError:
            continue
        after = {x.id: x.area_m2 for x in P.cur.rooms}
        names_after = sorted(x.name for x in P.cur.rooms if x.level == r.level)
        grew = after.get(r.id, 0) - before.get(r.id, 0)
        if names_after != names_before or r.id not in after or grew * by <= 0:
            P.cur, P.steps = keep[0], P.steps[:keep[1]]  # that move would merge or lose a room: try another wall
            continue
        msg = f"{r.name} {'bigger' if by > 0 else 'smaller'} by {abs(by) / 1000:g} m ({before.get(r.id, 0):.1f} → {after[r.id]:.1f} m²)"
        if other is not None and other.id in after:
            msg += f"; {other.name} {before.get(other.id, 0):.1f} → {after[other.id]:.1f} m²"
        elif other is None:
            msg += "; the outside wall moves, so the house grows"
        return msg
    raise CommandError(f"I couldn't find a wall of {r.name} that can move" + (f" on the {act['side']} side" if act.get("side") else "")
                       + " without spoiling the rooms next to it")


def do_swap(P: Plan, act: dict) -> str:
    a = find_room(P.cur, act.get("a"), P.level)
    b = find_room(P.cur, act.get("b"), P.level)
    if a is None or b is None or a.id == b.id:
        raise CommandError("tell me the two rooms to swap")
    na, nb = a.name, b.name
    P.run("rename_room", id=a.id, name="…swap…")
    P.run("rename_room", id=b.id, name=na)
    P.run("rename_room", id=a.id, name=nb)
    if any(f.room_id in (a.id, b.id) for f in P.cur.furniture):
        P.run("auto_furnish", room_ids=[a.id, b.id])
    return f"swapped {na} and {nb} (names, finishes and furniture follow the use)"


def do_rename(P: Plan, act: dict) -> str:
    r = find_room(P.cur, act.get("room"), P.level)
    if r is None:
        raise CommandError(f"I can't find “{act.get('room')}”")
    name = str(act.get("name") or "").strip()[:60]
    if not name:
        raise CommandError("what should it be called?")
    P.run("rename_room", id=r.id, name=name)
    return f"renamed {r.name} to {name}"


def do_add_room(P: Plan, act: dict) -> str:
    name = str(act.get("name") or "Store").strip().title()[:40]
    s = float(act.get("size_m") or (1.5 if "pooja" in name.lower() else 1.8)) * 1000 + 115
    host = find_room(P.cur, act.get("in"), P.level) if act.get("in") else None
    v = LV.level_view(P.cur, P.level)
    def roomy(r):
        x0, y0, x1, y1 = Polygon(r.polygon).bounds
        a, c = sorted((x1 - x0, y1 - y0))
        return a >= s + 900 and c >= s + 1800

    if host is None:  # a hall on this floor with room to spare, else any roomy room
        halls = [r for r in v.rooms if room_kind(r.name) in ("living", "dining", "foyer") or "lounge" in r.name.lower()]
        fits = [r for r in halls if roomy(r)] or [r for r in v.rooms if roomy(r) and room_kind(r.name) not in ("toilet", "kitchen")]
        host = max(fits or halls or v.rooms, key=lambda r: r.area_m2, default=None)
    if host is None:
        raise CommandError("there's no room to carve it out of")
    if host.level != P.level:
        P.level = host.level
        v = LV.level_view(P.cur, P.level)
    poly = Polygon(host.polygon)
    x0, y0, x1, y1 = poly.bounds
    if not roomy(host):
        raise CommandError(f"{host.name} is too small to give up a {s / 1000:.1f} m corner")
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    c = ((x0 + x1) / 2, (y0 + y1) / 2)
    want = side_vector(P.cur, act.get("side") or ("north-east" if "pooja" in name.lower() else None))
    doors = []
    for o in v.openings:
        if o.kind == "window":
            continue
        w = v.wall(o.wall_id)
        doors.append(vec.add(w.start, vec.mul(vec.unit(vec.sub(w.end, w.start)), o.offset)))

    def rank(k):
        dv = vec.unit(vec.sub(k, c))
        clear = min((vec.dist(k, dp) for dp in doors), default=9e9)
        return (vec.dot(dv, want) * 5000 if want else 0) + min(clear, 4000)

    C = max(corners, key=rank)
    sx = -1 if C[0] == x1 else 1
    sy = -1 if C[1] == y1 else 1
    Pt = (C[0] + sx * s, C[1] + sy * s)
    P.run("add_wall", start=Pt, end=(C[0], Pt[1]), thickness=115, level=P.level)
    w1 = P.cur.walls[-1].id
    P.run("add_wall", start=Pt, end=(Pt[0], C[1]), thickness=115, level=P.level)
    try:
        P.run("add_opening", wall_id=w1, kind="door", width=min(750, s - 300))
    except CommandError:
        pass
    inside = (C[0] + sx * s / 2, C[1] + sy * s / 2)
    nr = room_at(LV.level_view(P.cur, P.level), inside)
    if nr is not None:
        P.run("rename_room", id=nr.id, name=name)
    return f"added {name} ({s / 1000 - 0.1:.1f} × {s / 1000 - 0.1:.1f} m) in a corner of {host.name}"


def _outside_edges(v, r):
    return [(a, z, n) for a, z, n in _edges(r) if _neighbour(v, a, z, n) is None]


def do_add_window(P: Plan, act: dict) -> str:
    r = find_room(P.cur, act.get("room"), P.level)
    if r is None:
        raise CommandError(f"I can't find “{act.get('room')}”")
    v = LV.level_view(P.cur, r.level)
    want = side_vector(P.cur, act.get("side"))
    edges = _outside_edges(v, r)
    if want is not None:
        edges.sort(key=lambda e: -vec.dot(e[2], want))
    else:
        edges.sort(key=lambda e: -vec.dist(e[0], e[1]))
    for a, z, n in edges:
        for w, _ in _walls_on(v, a, z):
            d = vec.unit(vec.sub(w.end, w.start))
            ta, tz = sorted((vec.dot(vec.sub(a, w.start), d), vec.dot(vec.sub(z, w.start), d)))
            for width in (1200, 900, 600):
                try:
                    P.run("add_opening", wall_id=w.id, kind="window", offset=(ta + tz) / 2, width=width)
                    return f"added a {width / 1000:g} m window to {r.name}"
                except CommandError:
                    continue
    raise CommandError(f"{r.name} has no free outside wall for a window" + (f" on the {act.get('side')}" if want else ""))


def do_add_door(P: Plan, act: dict) -> str:
    a = find_room(P.cur, act.get("a"), P.level)
    b = find_room(P.cur, act.get("b"), P.level)
    if a is None or b is None:
        raise CommandError("tell me which two rooms the door joins")
    v = LV.level_view(P.cur, a.level)
    for p, z, n in sorted(_edges(a), key=lambda e: -vec.dist(e[0], e[1])):
        nb = _neighbour(v, p, z, n)
        if nb is None or nb.id != b.id:
            continue
        for w, _ in _walls_on(v, p, z):
            d = vec.unit(vec.sub(w.end, w.start))
            ta, tz = sorted((vec.dot(vec.sub(p, w.start), d), vec.dot(vec.sub(z, w.start), d)))
            try:
                P.run("add_opening", wall_id=w.id, kind="door", offset=(ta + tz) / 2, width=900)
                return f"added a door between {a.name} and {b.name}"
            except CommandError:
                continue
    raise CommandError(f"{a.name} and {b.name} don't share a wall with space for a door")


ALIASES = {"evening": "golden", "sunset": "golden", "dusk": "golden", "golden_hour": "golden", "lights_on": "night",
           "night_time": "night", "daylight": "day", "noon": "day", "morning": "day", "contemporary": "contemporary_indian",
           "traditional": "chettinad", "box": "modern", "sloped": "kerala"}


def _pick(table: dict, val: Any, what: str) -> str:
    if val in table:
        return val
    q = str(val or "").lower().replace(" ", "_")
    if ALIASES.get(q) in table:
        return ALIASES[q]
    for k, t in table.items():
        nm = t.get("name", k).lower() if isinstance(t, dict) else k
        if q in (k, nm.replace(" ", "_")) or q in k or q in nm.replace(" ", "_"):
            return k
    raise CommandError(f"unknown {what} “{val}”; choose from {', '.join(table)}")


def do_finish(P: Plan, act: dict) -> str:
    r = find_room(P.cur, act.get("room"), P.level)
    if r is None:
        raise CommandError(f"I can't find “{act.get('room')}”")
    params: dict = {"room_id": r.id}
    said = []
    for key, choices in (("floor", FLOOR_CHOICES), ("walls", PAINT_CHOICES)):
        if act.get(key):
            pick = _pick({k: SURFACES[k] for k in choices}, act[key], key)
            params[key] = pick
            said.append(f"{key} {SURFACES[pick]['name']}")
    if len(params) == 1:
        raise CommandError("which floor or wall finish?")
    P.run("set_room_finish", **params)
    return f"{r.name}: " + ", ".join(said)


def apply_action(P: Plan, act: dict) -> str:
    kind = act.get("do")
    if kind == "resize_room":
        return do_resize(P, act)
    if kind == "swap_rooms":
        return do_swap(P, act)
    if kind == "rename_room":
        return do_rename(P, act)
    if kind == "add_room":
        return do_add_room(P, act)
    if kind == "add_window":
        return do_add_window(P, act)
    if kind == "add_door":
        return do_add_door(P, act)
    if kind == "set_style":
        k = _pick(STYLES, act.get("style"), "style")
        P.run("set_style", style=k)
        return f"interior style {STYLES[k]['name']}"
    if kind == "set_lighting":
        k = _pick(LIGHTING, act.get("lighting"), "lighting")
        P.run("set_lighting", lighting=k)
        return f"lighting {LIGHTING[k]['name']}"
    if kind == "set_facade":
        params: dict = {}
        if act.get("facade"):
            params["facade"] = _pick(FACADES, act["facade"], "facade")
        if act.get("landscape") is not None:
            if act["landscape"] and P.cur.site is None:
                raise CommandError("set the plot first (Project tab) so I know where the compound wall goes")
            params["landscape"] = bool(act["landscape"])
        if not params:
            raise CommandError("which facade?")
        P.run("set_facade", **params)
        out = []
        if "facade" in params:
            out.append(f"{FACADES[params['facade']]['name']} facade")
        if "landscape" in params:
            out.append("garden, compound wall and gate" if params["landscape"] else "no landscaping")
        return ", ".join(out)
    if kind == "set_finish":
        return do_finish(P, act)
    if kind == "furnish":
        r = find_room(P.cur, act.get("room"), P.level) if act.get("room") else None
        P.run("auto_furnish", **({"room_ids": [r.id]} if r else {}))
        return f"furnished {r.name}" if r else "furnished every room"
    if kind == "add_floor":
        copy = act.get("copy") if act.get("copy") in ("outline", "all", "none") else "outline"
        P.run("add_level", copy=copy)
        return f"added {P.cur.levels[-1].name} ({'outer walls' if copy == 'outline' else copy} copied)"
    if kind == "render_board":
        vary = act.get("vary") if act.get("vary") in ("facades", "lighting", "styles") else "facades"
        P.jobs.append({"kind": "board", "vary": vary})
        return f"render a design board of {vary} in Blender (starts when you apply)"
    raise CommandError(f"I don't know how to “{kind}”")


def compile_actions(base: Building, actions: list[dict], level: str | None) -> Plan:
    P = Plan(base, level)
    for act in actions[:8]:
        if not isinstance(act, dict) or act.get("do") not in ACTIONS:
            continue
        try:
            P.done.append(apply_action(P, act))
        except (CommandError, ValueError, KeyError) as e:
            P.problems.append(str(e).strip("'\""))
    return P


def replay(base: Building, steps: list[dict]) -> Building:
    b = base
    for s in steps:
        b = apply_command(b, s["op"], s["params"])
    return b


# ---- planners ---------------------------------------------------------------------------------

NUM = r"(\d+(?:\.\d+)?)\s*(m|mt|metre|meter|metres|meters|ft|feet|'|cm|mm)?"


def _amount(t: str) -> float | None:
    m = re.search(r"by\s+" + NUM, t) or re.search(NUM + r"\s+(?:wider|bigger|larger|longer|more|smaller|narrower|shorter|less)", t)
    if not m or (m.group(2) is None and float(m.group(1)) > 5):
        return None
    v, u = float(m.group(1)), (m.group(2) or "m")
    return v * {"ft": 0.3048, "feet": 0.3048, "'": 0.3048, "cm": 0.01, "mm": 0.001}.get(u, 1.0)


def _room_refs(b: Building, t: str) -> list[str]:
    """Room names mentioned in the text, in the order they appear."""
    names = sorted({r.name.lower() for r in b.rooms}, key=len, reverse=True)
    found = []
    for n in names:
        i = t.find(n)
        if i >= 0 and not any(s <= i < e for s, e, _ in found):
            found.append((i, i + len(n), n))
    words = {"kitchen": "kitchen", "living": "living", "hall": "living", "dining": "dining", "master": "master",
             "toilet": "toilet", "bathroom": "toilet", "study": "study", "pooja": "pooja", "bedroom": "bedroom",
             "balcony": "balcony", "sit-out": "sit-out", "sitout": "sit-out", "utility": "utility", "store": "store"}
    for wd, canon in words.items():
        for m in re.finditer(r"\b" + re.escape(wd) + r"(?:\s*(\d))?", t):
            if not any(s <= m.start() < e for s, e, _ in found):
                found.append((m.start(), m.end(), canon + (f" {m.group(1)}" if m.group(1) else "")))
    return [n for _, _, n in sorted(found)]


def _clauses(t: str) -> list[str]:
    return [p for p in re.split(r"\.(?!\d)|[;\n]| then | also |,\s*(?:and\s+)?(?=(?:make|add|swap|rename|set|use|change|show|render|give|furnish|put|move|widen|enlarge|shrink|reduce)\b)", t) if p and p.strip()]


def rule_plan(text: str, b: Building) -> tuple[str, list[dict]]:
    acts: list[dict] = []
    t = " " + text.lower().replace("’", "'") + " "
    for part in _clauses(t):
        p = part.strip()
        if not p:
            continue
        refs = _room_refs(b, p)
        side = next((s for s in ("north-east", "north-west", "south-east", "south-west", "north", "south", "east", "west",
                                 "front", "back", "left", "right") if re.search(r"\b" + s + r"\b", p)), None)
        if re.search(r"\b(swap|exchange|interchange)\b", p) and len(refs) >= 2:
            acts.append({"do": "swap_rooms", "a": refs[0], "b": refs[1]})
        elif re.search(r"\b(rename|call)\b", p) and refs:
            m = re.search(r"\b(?:to|as)\s+(.+)$", p)
            if m:
                acts.append({"do": "rename_room", "room": refs[0], "name": m.group(1).strip().title()})
        elif re.search(r"\b(bigger|larger|wider|enlarge|expand|increase|extend|widen|more (?:space|room)|feels? (?:small|cramped|tight)|too (?:small|tight|cramped)|cramped)\b", p) and refs:
            acts.append({"do": "resize_room", "room": refs[0], "by_m": _amount(p) or 0.6, "side": side})
        elif re.search(r"\b(smaller|reduce|shrink|narrower|decrease)\b", p) and refs:
            acts.append({"do": "resize_room", "room": refs[0], "by_m": -(_amount(p) or 0.6), "side": side})
        elif re.search(r"\badd\b.*\bwindow\b", p) and refs:
            acts.append({"do": "add_window", "room": refs[0], "side": side})
        elif re.search(r"\badd\b.*\bdoor\b", p) and len(refs) >= 2:
            acts.append({"do": "add_door", "a": refs[0], "b": refs[1]})
        elif m := re.search(r"\badd\b(?:\s+an?)?\s+(pooja|puja|prayer|store|storage|wardrobe|utility|powder)(?:\s+room)?", p):
            nm = {"puja": "Pooja", "prayer": "Pooja", "storage": "Store", "powder": "Powder room"}.get(m.group(1), m.group(1))
            host = next((r for r in refs if r not in ("pooja", "store", "utility")), None)
            acts.append({"do": "add_room", "name": nm, "in": host, "side": side})
        elif re.search(r"\b(add|another|new)\b.*\b(floor|storey|story|level)\b", p):
            acts.append({"do": "add_floor", "copy": "all" if "same" in p or "copy" in p else "outline"})
        elif re.search(r"\b(options?|board|variations?|compare)\b", p) and re.search(r"facade|elevation|exterior|look|style|light|render|show", p):
            vary = "lighting" if re.search(r"light|time of day|night|golden", p) else "styles" if re.search(r"interior|inside", p) else "facades"
            acts.append({"do": "render_board", "vary": vary})
        elif re.search(r"\b(furnish|furniture)\b", p):
            acts.append({"do": "furnish", **({"room": refs[0]} if refs else {})})
        else:
            fac = next((k for k, f in FACADES.items() if k.replace("_", " ") in p or f["name"].lower().split()[0] in p), None)
            if fac or re.search(r"\b(garden|landscap|compound|gate|lawn)", p):
                act = {"do": "set_facade"}
                if fac:
                    act["facade"] = fac
                if re.search(r"\b(garden|landscap|compound|gate|lawn)", p):
                    act["landscape"] = not re.search(r"\b(no|remove|without)\b", p)
                acts.append(act)
            light = next((k for k, L in LIGHTING.items() if k in p or L["name"].lower().split()[0] in p), None) \
                or ("golden" if re.search(r"evening|sunset|dusk", p) else "night" if re.search(r"lights on", p) else None)
            if light and re.search(r"light|hour|night|day|evening|sunset|golden|dusk", p):
                acts.append({"do": "set_lighting", "lighting": light})
            sty = next((k for k, s in STYLES.items() if s["name"].lower() in p or k.replace("_", " ") in p), None)
            if sty:
                acts.append({"do": "set_style", "style": sty})
            fl = next((k for k in FLOOR_CHOICES if SURFACES[k]["name"].lower().split(",")[0].split(" ")[0] in p and k.split("_")[0] in p), None)
            pt = next((k for k in PAINT_CHOICES if k.startswith("paint_") and k[6:] in p), None)
            if refs and (fl or pt):
                acts.append({"do": "set_finish", "room": refs[0], **({"floor": fl} if fl else {}), **({"walls": pt} if pt else {})})
    reply = "Here's what I'll change." if acts else (
        "I didn't catch an edit in that. Try: “make the kitchen bigger by 0.5 m”, “swap bedroom 2 and study”, "
        "“add a pooja room”, “Kerala facade with a garden”, “golden hour”, or “show me facade options”.")
    return reply, acts


def summary(b: Building, level: str | None) -> dict:
    def size(r):
        x0, y0, x1, y1 = Polygon(r.polygon).bounds
        return f"{(x1 - x0) / 1000:.1f} x {(y1 - y0) / 1000:.1f} m"

    lv = {l.id: l.name for l in b.levels}
    return {
        "project": b.name, "floors": [l.name for l in b.levels], "current_floor": lv.get(level, ""),
        "plot_set": b.site is not None, "north_up_bearing": b.site.north_deg if b.site else 0,
        "style": b.finishes.style, "lighting": b.finishes.lighting, "facade": b.finishes.facade,
        "rooms": [{"name": r.name, "floor": lv.get(r.level, r.level), "area_m2": round(r.area_m2, 1), "size": size(r)}
                  for r in b.rooms if len(r.polygon) >= 3],
    }


SYSTEM = """You are the design assistant inside CivilPlan, a house-design app used by civil engineers in India.
You turn the engineer's request into a short list of edit actions. You never invent rooms that aren't listed.

Reply with ONE JSON object only, no other text:
{"reply": "<one or two short sentences to the engineer>", "actions": [ ... ]}

Actions (use only these; leave out fields you don't need):
{"do":"resize_room","room":"<name>","by_m":0.6,"side":"north|south|east|west|front|back|left|right"}   (negative by_m = smaller)
{"do":"swap_rooms","a":"<name>","b":"<name>"}
{"do":"rename_room","room":"<name>","name":"<new name>"}
{"do":"add_room","name":"Pooja|Store|...","in":"<host room>","size_m":1.5,"side":"<compass side>"}
{"do":"add_window","room":"<name>","side":"<side>"}
{"do":"add_door","a":"<room>","b":"<room>"}
{"do":"set_style","style":"%s"}
{"do":"set_lighting","lighting":"%s"}
{"do":"set_facade","facade":"%s","landscape":true}
{"do":"set_finish","room":"<name>","floor":"<floor id>","walls":"<paint id>"}
{"do":"furnish","room":"<name, optional>"}
{"do":"add_floor","copy":"outline|all|none"}
{"do":"render_board","vary":"facades|lighting|styles"}

Floor ids: %s
Paint ids: %s
If the request is a question or can't be done with these actions, return an empty actions list and answer briefly.
Keep the reply plain and short; say what you will change, not how the app works."""


def _system() -> str:
    return SYSTEM % (" | ".join(STYLES), " | ".join(LIGHTING), " | ".join(FACADES), ", ".join(FLOOR_CHOICES),
                     ", ".join(k for k in PAINT_CHOICES if k.startswith("paint_")))


def _parse_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        raise ValueError("the model didn't return JSON")
    data = json.loads(m.group(0))
    if not isinstance(data, dict):
        raise ValueError("unexpected reply")
    acts = data.get("actions") or []
    data["actions"] = [a for a in acts if isinstance(a, dict) and a.get("do") in ACTIONS]
    data["reply"] = str(data.get("reply") or "")[:600]
    return data


def claude_plan(text: str, b: Building, level: str | None, history: list[dict], cfg: dict) -> dict:
    import anthropic

    client = anthropic.Anthropic(api_key=cfg["anthropic_api_key"]) if cfg.get("anthropic_api_key") else anthropic.Anthropic()
    msgs = []
    for h in history[-6:]:
        role = "assistant" if h.get("role") == "assistant" else "user"
        if h.get("text"):
            msgs.append({"role": role, "content": str(h["text"])[:2000]})
    while msgs and msgs[0]["role"] != "user":
        msgs.pop(0)
    msgs.append({"role": "user", "content": "Building:\n" + json.dumps(summary(b, level)) + "\n\nRequest: " + text})
    resp = client.beta.messages.create(
        model=cfg.get("claude_model") or "claude-opus-5-5",
        max_tokens=4000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "low"},
        system=_system(),
        messages=msgs,
    )
    if resp.stop_reason == "refusal":
        raise ValueError("Claude declined this request")
    out = "".join(bl.text for bl in resp.content if getattr(bl, "type", "") == "text")
    return _parse_json(out)


def ollama_models(host: str = "http://127.0.0.1:11434") -> list[str]:
    import httpx

    try:
        r = httpx.get(f"{host}/api/tags", timeout=1.5)
        return [m["name"] for m in r.json().get("models", [])]
    except Exception:
        return []


PREFERRED_LOCAL = ("qwen3:8b", "qwen3:4b-instruct", "qwen3:4b", "qwen2.5:7b", "llama3.1:8b", "qwen2.5:3b", "qwen2.5-coder:3b")


def pick_local(models: list[str], want: str | None) -> str | None:
    if want and want in models:
        return want
    for m in PREFERRED_LOCAL:
        if m in models:
            return m
    return models[0] if models else None


def ollama_plan(text: str, b: Building, level: str | None, history: list[dict], cfg: dict) -> dict:
    import httpx

    model = pick_local(ollama_models(), cfg.get("ollama_model"))
    if not model:
        raise ValueError("no local model is installed in Ollama")
    msgs = [{"role": "system", "content": _system()}]
    for h in history[-4:]:
        if h.get("text"):
            msgs.append({"role": "assistant" if h.get("role") == "assistant" else "user", "content": str(h["text"])[:1500]})
    msgs.append({"role": "user", "content": "Building:\n" + json.dumps(summary(b, level)) + "\n\nRequest: " + text})
    r = httpx.post("http://127.0.0.1:11434/api/chat", timeout=120,
                   json={"model": model, "messages": msgs, "format": "json", "stream": False,
                         "options": {"temperature": 0.1}})
    r.raise_for_status()
    data = _parse_json(r.json()["message"]["content"])
    data["model"] = model
    return data


def providers(cfg: dict) -> dict:  # noqa: D401
    import os

    local = ollama_models()
    has_key = bool(cfg.get("anthropic_api_key") or os.environ.get("ANTHROPIC_API_KEY"))
    return {
        "claude": {"ready": has_key, "model": cfg.get("claude_model") or "claude-opus-5-5"},
        "ollama": {"ready": bool(local), "models": local, "model": pick_local(local, cfg.get("ollama_model"))},
        "rules": {"ready": True},
    }


def rules_cover(text: str, b: Building) -> list[dict] | None:
    """The phrase reader's actions when it understood every part of the request, else None.
    Clear commands ("swap bedroom 2 and 3", "kitchen bigger by 0.5 m") are exact this way, instant
    and free; only what it can't read goes to a language model."""
    t = " " + text.lower().replace("’", "'") + " "
    parts = [p for p in _clauses(t) if len(p.split()) >= 2]
    if not parts:
        return None
    acts = []
    for p in parts:
        _, a = rule_plan(p, b)
        if not a:
            return None
        acts += a
    return acts


def _sane(acts: list[dict], text: str, b: Building, level: str | None) -> list[dict]:
    """Keep a model's plan honest: resizes without a stated amount use the usual 0.6 m, and a
    room the request names explicitly must be the room the model acts on."""
    t = text.lower()
    amount = _amount(" " + t + " ")
    named = [find_room(b, r, level) for r in _room_refs(b, t)]
    named_ids = {r.id for r in named if r is not None}
    for a in acts:
        if a.get("do") == "resize_room":
            try:
                v = float(a.get("by_m") or 0.6)
            except (TypeError, ValueError):
                v = 0.6
            a["by_m"] = (1 if v >= 0 else -1) * (amount if amount else min(abs(v), 0.6) if abs(v) > 1 else abs(v) or 0.6)
        if named_ids:
            for key in ("room", "a", "b"):
                if a.get(key):
                    r = find_room(b, a[key], level)
                    if r is not None and r.id not in named_ids:
                        raise ValueError(f"the model picked {r.name}, which the request doesn't mention")
    return acts


def plan(text: str, b: Building, level: str | None, history: list[dict], cfg: dict) -> dict:
    """Ask the chosen planner; fall back to the next one if it fails."""
    want = cfg.get("provider") or "auto"
    if want != "rules":
        exact = rules_cover(text, b)
        if exact:
            reply, _ = rule_plan(text, b)
            return {"reply": reply, "actions": exact, "provider": "Built-in (exact match, no AI needed)", "notes": []}
    pv = providers(cfg)
    order = {"claude": ["claude", "rules"], "ollama": ["ollama", "rules"], "rules": ["rules"]}.get(
        want, [p for p in ("claude", "ollama") if pv[p]["ready"]] + ["rules"])
    notes = []
    for name in order:
        try:
            if name == "claude":
                d = claude_plan(text, b, level, history, cfg)
                d["actions"] = _sane(d["actions"], text, b, level)
                d["provider"] = f"Claude ({pv['claude']['model']})"
            elif name == "ollama":
                d = ollama_plan(text, b, level, history, cfg)
                d["actions"] = _sane(d["actions"], text, b, level)
                d["provider"] = f"Local model ({d.pop('model', '')})"
            else:
                reply, acts = rule_plan(text, b)
                d = {"reply": reply, "actions": acts, "provider": "Built-in (offline)"}
            if not d["actions"] and name != "rules":
                # a small local model sometimes answers without actions; the phrase reader may still catch it
                r2, a2 = rule_plan(text, b)
                if a2:
                    d = {"reply": r2, "actions": a2, "provider": d["provider"] + " + built-in"}
            d["notes"] = notes
            return d
        except Exception as e:  # noqa: BLE001 - any planner failure falls through to the next
            notes.append(f"{name} unavailable: {str(e)[:160]}")
    return {"reply": "I couldn't plan that.", "actions": [], "provider": "none", "notes": notes}


def preview(b: Building, text: str, level: str | None, history: list[dict], cfg: dict) -> dict:
    d = plan(text, b, level, history, cfg)
    P = compile_actions(b, d["actions"], level)
    df = diff(b, P.cur) if P.steps else None
    return {
        "reply": d["reply"], "provider": d["provider"], "notes": d.get("notes", []),
        "actions": d["actions"], "done": P.done, "problems": P.problems, "steps": P.steps, "jobs": P.jobs,
        "diff": df, "base_revision": b.revision, "level": P.level,
    }


def warm_local(cfg: dict) -> bool:
    """Load the local model into memory now (first use otherwise waits ~15 s for the load)."""
    import httpx

    model = pick_local(ollama_models(), cfg.get("ollama_model"))
    if not model:
        return False
    try:
        httpx.post("http://127.0.0.1:11434/api/generate", json={"model": model, "prompt": "", "keep_alive": "15m"}, timeout=90)
        return True
    except Exception:
        return False



CLAUDE_MODELS = {
    "claude-opus-5-5": "Opus 5.5 (best)",
    "claude-sonnet-5-5": "Sonnet 5.5 (faster, cheaper)",
    "claude-haiku-5-5": "Haiku 5.5 (fastest, cheapest)",
}

BRIEF_SYSTEM = """You read a house brief written by an Indian civil engineer or a client and fill in a form.
Reply with ONE JSON object only, with any of these keys you can tell from the text (leave out the rest):
{"bhk": 1-4, "floors": 1 or 2, "facing": "north|north-east|east|south-east|south|south-west|west|north-west",
 "vastu": true/false, "parking": true/false, "pooja": true/false, "study": true/false,
 "facade": "modern|contemporary_indian|kerala|chettinad|minimal",
 "style": "warm_modern|classic_indian|minimal_white|dark_contemporary",
 "why": "<one short line on what you inferred that wasn't said outright>"}
Rules:
- Leave out every key the text does not state or clearly imply. Never answer false unless the text says no.
- bhk = the number of bedrooms asked for in total: add them up across floors ("one bedroom downstairs and two
  upstairs" = 3). Parents living with the family is a bedroom, not an extra one on top of a stated count.
- "G+1", "duplex", "two storey", "upstairs" = 2 floors. "home office" / "work from home" = study.
  A car = parking. Temple / prayer / pooja room = pooja.
- facade: "traditional" or "heritage" = chettinad; "sloped roof" = kerala; "modern" = modern; "minimal" = minimal."""


def ai_brief(text: str, cfg: dict) -> tuple[dict, str] | None:
    """A language model's reading of a loosely written brief: (fields, provider) or None."""
    import os

    try:
        if cfg.get("provider") in (None, "auto", "claude") and (cfg.get("anthropic_api_key") or os.environ.get("ANTHROPIC_API_KEY")):
            import anthropic

            client = anthropic.Anthropic(api_key=cfg.get("anthropic_api_key")) if cfg.get("anthropic_api_key") else anthropic.Anthropic()
            model = cfg.get("claude_model") or "claude-opus-5-5"
            resp = client.beta.messages.create(
                model=model, max_tokens=1000, betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                output_config={"effort": "low"}, system=BRIEF_SYSTEM, messages=[{"role": "user", "content": text}])
            if resp.stop_reason == "refusal":
                return None
            out = "".join(bl.text for bl in resp.content if getattr(bl, "type", "") == "text")
            name = f"Claude {CLAUDE_MODELS.get(model, model).split(' (')[0]}"
        elif cfg.get("provider") in (None, "auto", "ollama"):
            import httpx

            model = pick_local(ollama_models(), cfg.get("ollama_model"))
            if not model:
                return None
            r = httpx.post("http://127.0.0.1:11434/api/chat", timeout=90, json={
                "model": model, "format": "json", "stream": False, "options": {"temperature": 0},
                "messages": [{"role": "system", "content": BRIEF_SYSTEM}, {"role": "user", "content": text}]})
            r.raise_for_status()
            out = r.json()["message"]["content"]
            name = f"local {model}"
        else:
            return None
        m = re.search(r"\{.*\}", out or "", re.S)
        data = json.loads(m.group(0)) if m else {}
    except Exception:
        return None
    clean: dict = {}
    if isinstance(data.get("bhk"), (int, float)) and 1 <= int(data["bhk"]) <= 4:
        clean["bhk"] = int(data["bhk"])
    if data.get("floors") in (1, 2):
        clean["floors"] = int(data["floors"])
    if data.get("facing") in ("north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"):
        clean["facing"] = data["facing"]
    for k in ("vastu", "parking", "pooja", "study"):
        if isinstance(data.get(k), bool):
            clean[k] = data[k]
    if data.get("facade") in FACADES:
        clean["facade"] = data["facade"]
    if data.get("style") in STYLES:
        clean["style"] = data["style"]
    if isinstance(data.get("why"), str) and data["why"].strip():
        clean["why"] = data["why"].strip()[:200]
    return clean, name
