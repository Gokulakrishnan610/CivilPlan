# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Prompt-to-plan: a brief (plot, facing, BHK, floors, Vastu, parking…) → several house layouts.

A constraint search, not a neural net. The room programme is packed into bands running across
the plot (front = public rooms, middle = services, back = private rooms), with columns inside
each band and attached toilets stacked inside their bedroom's column. Thousands of arrangements
are scored on: rooms too narrow or too long, access (every room opens onto a hall), kitchen next
to dining, daylight (habitable rooms on an outside wall) and Vastu placement when asked. The best
few that differ from each other become the options. Every option is an ordinary CivilPlan
building made through the command bus, so it can be edited, checked, estimated and rendered like
an imported plan.
"""

from __future__ import annotations

import math
import random
import re
import uuid
from dataclasses import asdict, dataclass, field

from ..cbr import levels as LV
from ..cbr.commands import REGISTRY, CommandError, refresh
from ..cbr.models import Building, Level, Site, SourceInfo
from ..checks import vastu as VA

FT = 304.8
GRID = 50.0
EXT, INT = 230.0, 115.0

FACING = {"north": 0, "north-east": 45, "east": 90, "south-east": 135, "south": 180, "south-west": 225,
          "west": 270, "north-west": 315}


@dataclass
class Brief:
    plot_w: float = 30 * FT  # frontage, mm
    plot_d: float = 40 * FT
    facing: str = "east"  # the road side
    bhk: int = 2
    floors: int = 1
    vastu: bool = True
    parking: bool = True
    pooja: bool = True
    study: bool = False
    style: str = "warm_modern"
    facade: str = "contemporary_indian"
    name: str = ""
    porch: bool = False  # set by footprint(): the car goes in a porch inside the house front
    bylaw_pack: str = "sample_residential"
    # metres; None = from the bylaw pack's tier for this plot width. Keys: front, rear, side
    setbacks: dict | None = None

    @property
    def north_deg(self) -> float:
        # the road is drawn at the bottom of the plan, so plan-down points the way the house faces
        return (FACING.get(self.facing, 90) - 180) % 360


# ---- understanding a typed brief ---------------------------------------------------------

def parse_brief(text: str, base: Brief | None = None) -> tuple[Brief, list[str]]:
    """Read the usual way people describe a house: "30x40 east facing 2BHK, G+1, pooja, car parking"."""
    b = Brief(**asdict(base)) if base else Brief()
    t = (text or "").lower().replace("×", "x")
    got: list[str] = []
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:'|ft|feet)?\s*(?:x|\*|by)\s*(\d+(?:\.\d+)?)\s*(ft|feet|'|m\b|mt|mtr|meters?|metres?)?", t)
    if m:
        a, c, unit = float(m.group(1)), float(m.group(2)), m.group(3) or ""
        metric = unit.startswith("m") or (not unit and max(a, c) <= 25)
        k = 1000 if metric else FT
        b.plot_w, b.plot_d = a * k, c * k
        got.append(f"plot {a:g} × {c:g} {'m' if metric else 'ft'}")
    m = re.search(r"(\d)\s*-?\s*bhk", t) or re.search(r"(\d)\s*bed(?:room)?s?\b", t)
    if m:
        b.bhk = max(1, min(4, int(m.group(1))))
        got.append(f"{b.bhk} BHK")
    m = re.search(r"g\s*\+\s*(\d)", t)
    if m:
        b.floors = max(1, min(2, 1 + int(m.group(1))))
    elif "duplex" in t or re.search(r"\b(two|2)\s*(floors?|storey|storeys|stories|levels)", t):
        b.floors = 2
    elif re.search(r"single (floor|storey)|ground floor only|\b(one|1)\s*(floor|storey)", t):
        b.floors = 1
    if b.floors != (base.floors if base else 1) or re.search(r"g\s*\+|duplex|floor|storey", t):
        got.append("ground + first floor" if b.floors == 2 else "ground floor only")
    m = re.search(r"(north|south)?[- ]?(east|west)?[- ]?facing", t) or re.search(r"facing[- ](north|south|east|west)(?:[- ](east|west))?", t)
    if m:
        parts = [g for g in m.groups() if g]
        if parts:
            f = "-".join(parts) if len(parts) == 2 and parts[0] in ("north", "south") else parts[0]
            if f in FACING:
                b.facing = f
                got.append(f"{f} facing")
    if re.search(r"(no|without|skip)\s+vastu|vastu\s*(not|no)", t):
        b.vastu = False
        got.append("no Vastu")
    elif "vastu" in t:
        b.vastu = True
        got.append("Vastu")
    if re.search(r"(no|without)\s+(car\s*)?(parking|porch)", t):
        b.parking = False
        got.append("no parking")
    elif re.search(r"car|parking|porch|garage", t):
        b.parking = True
        got.append("car parking")
    if re.search(r"(no|without)\s+(pooja|puja|prayer)", t):
        b.pooja = False
        got.append("no pooja room")
    elif re.search(r"pooja|puja|prayer|mandir", t):
        b.pooja = True
        got.append("pooja room")
    if re.search(r"study|office|work from home|wfh|home office", t):
        b.study = True
        got.append("study")
    for word, fid in (("kerala", "kerala"), ("chettinad", "chettinad"), ("minimal", "minimal"),
                      ("modern", "modern"), ("contemporary", "contemporary_indian"), ("traditional", "chettinad")):
        if word in t:
            b.facade = fid
            got.append(f"{word} look")
            break
    return b, got


# ---- programme -----------------------------------------------------------------------------

@dataclass
class Rm:
    name: str
    kind: str  # living dining kitchen bedroom master toilet pooja utility sitout study stair lounge balcony passage
    area: float  # target m²
    min_w: float  # mm, short side


@dataclass
class Unit:
    rooms: list[Rm]  # stacked front → back inside one column
    zones: tuple[int, ...]  # bands this unit may go in (0 front, 1 middle, 2 back)
    fixed_w: float | None = None  # mm (the stair column)

    @property
    def area(self) -> float:
        return sum(r.area for r in self.rooms)

    @property
    def key(self) -> str:
        return "+".join(r.name for r in self.rooms)


HUBS = {"living", "dining", "lounge", "passage", "landing"}  # landing: the stair hall on an upper floor
MIN_W = {"living": 3000, "dining": 2400, "kitchen": 2100, "bedroom": 2800, "master": 3000, "toilet": 1350,
         "pooja": 1100, "utility": 1200, "sitout": 1500, "study": 2400, "stair": 1200, "lounge": 2800,
         "balcony": 1200, "passage": 1100, "porch": 2700, "dress": 1000, "annex": 500, "landing": 1200}
LONG_OK = {"sitout": 4.0, "balcony": 4.0, "passage": 8.0, "utility": 2.6, "toilet": 2.4, "stair": 5.0, "pooja": 2.0, "porch": 2.3, "dress": 3.0, "annex": 20.0, "landing": 5.0}
NBC_MIN = {"bedroom": 9.5, "master": 9.5, "living": 9.5, "study": 9.5, "lounge": 9.5, "dining": 7.5, "kitchen": 5.0,
           "toilet": 1.8}
STAIR_W = 2350.0  # a dog-leg: two 1 m flights and the well, plus wall clearance


def _rm(name, kind, area):
    return Rm(name, kind, area, MIN_W[kind])


def stair_len(floor_to_floor: float) -> tuple[int, float]:
    """Treads and footprint length of the generated dog-leg stair (175 mm risers, 250 mm going)."""
    from ..cbr.stairs import length_for

    risers = math.ceil(floor_to_floor / 175)
    return risers - 1, length_for("dogleg", risers - 1, 250, 2100)


def _straight_len(floor_to_floor: float) -> tuple[int, float]:
    risers = math.ceil(floor_to_floor / 175)
    treads = risers - 1
    return treads, treads * 250.0


def programme(br: Brief, level: int, scale: float = 1.0, all_up: bool = False) -> list[Unit]:
    """Units for one floor. scale shrinks optional rooms on small plots."""
    big = br.bhk >= 3
    U: list[Unit] = []
    two = br.floors == 2
    if not two:
        beds_here = br.bhk
    elif all_up:  # a tight G+1: the ground floor is all living, the bedrooms go upstairs
        beds_here = 0 if level == 0 else br.bhk
    else:
        beds_here = 1 if level == 0 else max(br.bhk - 1, 0)
    if level == 0:
        U.append(Unit([_rm("Sit-out", "sitout", 4.5), _rm("Living", "living", min(13 + 2.5 * br.bhk, 24))], (0,)))
        if br.porch:
            U.append(Unit([_rm("Car porch", "porch", 15.0)], (0,)))
        U.append(Unit([_rm("Dining", "dining", 9 + 2 * big)], (1, 0)))
        U.append(Unit([_rm("Kitchen", "kitchen", 8 + 1.5 * big)], (1, 2)))
        if scale > 0.8:
            U.append(Unit([_rm("Utility", "utility", 3.2)], (1, 2)))
        if br.pooja:
            U.append(Unit([_rm("Pooja", "pooja", 2.6)], (1, 0)))
        if br.bhk >= 2 or two:
            U.append(Unit([_rm("Common toilet", "toilet", 3.6)], (1, 2)))
        if br.study and (two or scale > 0.9):  # in a G+1 the study (home office / guest room) sits downstairs
            U.append(Unit([_rm("Study", "study", 8)], (0, 2)))
    else:
        U.append(Unit([_rm("Balcony", "balcony", 4.0), _rm("Family lounge", "lounge", 12 + 2 * big)], (0,)))
        U.append(Unit([_rm("Common toilet", "toilet", 3.6)], (1, 2)))
        if beds_here == 0:
            U.append(Unit([_rm("Bedroom", "bedroom", 11.5), _rm("Toilet", "toilet", 3.6)], (2, 1)))
    for i in range(beds_here):
        first_master = (i == 0 and (not two or level == 1)) or (two and level == 0 and br.bhk == 1)
        if first_master:
            name, kind, a = ("Master bedroom", "master", 14.0)
        else:
            n = i + 1  # the master takes i = 0 upstairs; the ground floor's bedroom is Bedroom 1
            name, kind, a = (f"Bedroom {n}", "bedroom", 11.5)
        attached = first_master or big or (two and level == 1 and not all_up)
        rooms = [_rm(name, kind, a)] + ([_rm(f"Toilet {'M' if kind == 'master' else i + 1}", "toilet", 3.6)] if attached else [])
        if two and level == 1:
            U.append(Unit(rooms, (2, 0)))  # upstairs: front or back band, where the outside walls are
        else:
            U.append(Unit(rooms, (2, 1) if i < 2 else (2, 1, 0)))
    if two:
        kind = "stair" if level == 0 else "landing"
        U.append(Unit([_rm("Staircase", kind, 8.0)], (1,), fixed_w=STAIR_W))
    return U


# ---- one candidate layout -------------------------------------------------------------------

@dataclass
class Box:
    name: str
    kind: str
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def w(self):
        return self.x1 - self.x0

    @property
    def d(self):
        return self.y1 - self.y0

    @property
    def c(self):
        return ((self.x0 + self.x1) / 2, (self.y0 + self.y1) / 2)


@dataclass
class Plan:
    W: float
    D: float
    bands: list[list[Unit]]
    cuts: list[float]  # y of band boundaries, len = bands + 1
    stair_side: str = "left"
    boxes: list[Box] = field(default_factory=list)
    score: float = 0.0
    valid: bool = True
    notes: list[str] = field(default_factory=list)

    @property
    def signature(self) -> tuple:
        return tuple(tuple(u.key for u in band) for band in self.bands)


def _snap(v: float) -> float:
    return round(v / GRID) * GRID


def _min_depth(u: Unit, stair_len_mm: float) -> float:
    if u.fixed_w:
        return stair_len_mm + 400
    d = 0.0
    kinds = [r.kind for r in u.rooms]
    for r in u.rooms:
        if r.kind in FIXED_D:
            d += FIXED_D[r.kind]
        elif r.kind == "toilet" and len(u.rooms) > 1 and any(k in ("bedroom", "master") for k in kinds):
            d += 1500
        else:
            d += 0.9 * r.min_w
    return d


def layout(W: float, D: float, bands: list[list[Unit]], cuts: list[float] | None = None,
           stair_side: str = "left", stair_len_mm: float = 0) -> Plan:
    if cuts is None:
        areas = [sum(u.area for u in band) for band in bands]
        tot = sum(areas)
        depths = [D * a / tot for a in areas]
        mins = [max(_min_depth(u, stair_len_mm) for u in band) for band in bands]
        for _ in range(3):  # deepen bands that are too shallow for their rooms, from the others' spare depth
            short = [i for i in range(len(bands)) if depths[i] < mins[i]]
            if not short:
                break
            need = sum(mins[i] - depths[i] for i in short)
            spare = {j: depths[j] - mins[j] for j in range(len(bands)) if j not in short and depths[j] > mins[j]}
            if not spare:
                break
            tot_sp = sum(spare.values())
            take = min(need, tot_sp)
            for i in short:
                depths[i] += (mins[i] - depths[i]) * take / need
            for j, sp in spare.items():
                depths[j] -= take * sp / tot_sp
        cuts = [0.0]
        for dd in depths:
            cuts.append(cuts[-1] + dd)
        cuts = [_snap(c) for c in cuts]
        cuts[-1] = D
    p = Plan(W, D, bands, cuts, stair_side)
    for bi, band in enumerate(bands):
        y0, y1 = cuts[bi], cuts[bi + 1]
        units = list(band)
        fixed = [u for u in units if u.fixed_w]
        free = [u for u in units if not u.fixed_w]
        if fixed:  # the stair column sits at one end so it lines up on every floor
            units = (fixed + free) if stair_side == "left" else (free + fixed)
        free_w = W - sum(u.fixed_w for u in fixed)
        free_a = sum(u.area for u in free) or 1
        x = 0.0
        for k, u in enumerate(units):
            wu = u.fixed_w if u.fixed_w else free_w * u.area / free_a
            x1 = W if k == len(units) - 1 else _snap(x + wu)
            # stacked rooms share the column front to back
            col: list[Box] = []
            yy = y0
            fixed_d = sum(min(FIXED_D[r.kind], 0.4 * (y1 - y0)) for r in u.rooms if r.kind in FIXED_D)
            rest_a = sum(r.area for r in u.rooms if r.kind not in FIXED_D) or 1
            for j, r in enumerate(u.rooms):
                h = min(FIXED_D[r.kind], 0.4 * (y1 - y0)) if r.kind in FIXED_D else (y1 - y0 - fixed_d) * r.area / rest_a
                yy1 = y1 if j == len(u.rooms) - 1 else _snap(yy + h)
                col.append(Box(r.name, r.kind, x, yy, x1, yy1))
                yy = yy1
            p.boxes += _toilet_corner(col, k)
            x = x1
    return p


def _toilet_corner(col: list[Box], k: int) -> list[Box]:
    """An attached toilet stacked behind its bedroom becomes a 2.4 × 1.5 m corner toilet, and the
    bedroom wraps round it into an L (an "annex" box of the same room), so the bedroom keeps the
    outside wall and its window instead of losing it to a toilet strip across the whole room."""
    out = list(col)
    for i, t in enumerate(col):
        if t.kind != "toilet" or not t.name.startswith("Toilet"):
            continue
        j = i - 1 if i > 0 and col[i - 1].kind in ("bedroom", "master") else (i + 1 if i + 1 < len(col) and col[i + 1].kind in ("bedroom", "master") else None)
        if j is None or t.d >= 1500 or t.w < 2600:
            continue
        bed = col[j]
        grow = 1500 - t.d
        if bed.d - grow < 0.85 * MIN_W[bed.kind]:
            continue
        if j < i:  # bedroom in front: toilet strip grows forward
            bed.y1 -= grow
            t.y0 -= grow
        else:
            bed.y0 += grow
            t.y1 += grow
        tw = 2400.0
        if t.w - tw >= 1000:
            left = k % 2 == 0
            dress = Box(bed.name, "annex", t.x0 + tw if left else t.x0, t.y0, t.x1 if left else t.x1 - tw, t.y1)
            if left:
                t.x1 = t.x0 + tw
            else:
                t.x0 = t.x1 - tw
            out.append(dress)
    return out


def _shared(a: Box, b: Box) -> tuple[str, float, float, float] | None:
    """('h'|'v', line coordinate, from, to) of the common edge, if any."""
    for la, lb in ((a.y1, b.y0), (a.y0, b.y1)):
        if abs(la - lb) < 1:
            s, e = max(a.x0, b.x0), min(a.x1, b.x1)
            if e - s > 1:
                return ("h", la, s, e)
    for la, lb in ((a.x1, b.x0), (a.x0, b.x1)):
        if abs(la - lb) < 1:
            s, e = max(a.y0, b.y0), min(a.y1, b.y1)
            if e - s > 1:
                return ("v", la, s, e)
    return None


def _outside_sides(p: Plan, bx: Box) -> list[str]:
    out = []
    if bx.y0 < 1:
        out.append("front")
    if bx.y1 > p.D - 1:
        out.append("back")
    if bx.x0 < 1:
        out.append("left")
    if bx.x1 > p.W - 1:
        out.append("right")
    return out


def _zone(p: Plan, pt, north: float) -> str:
    dx, dy = pt[0] - p.W / 2, pt[1] - p.D / 2
    if math.hypot(dx, dy) < 0.12 * max(p.W, p.D):
        return "C"
    return VA._zone(north + math.degrees(math.atan2(dx, dy)))


def _vkind(bx: Box) -> str | None:
    return {"master": "master", "bedroom": "bedroom", "kitchen": "kitchen", "pooja": "pooja", "living": "living",
            "dining": "dining", "toilet": "toilet", "stair": "stair", "study": "study"}.get(bx.kind)


def access(p: Plan) -> tuple[dict[str, str], float]:
    """For each room, the neighbour it gets its door from, and a penalty for rooms with no way in."""
    by = {b.name: b for b in p.boxes if b.kind != "annex"}
    door: dict[str, str] = {}
    pen = 0.0
    edges = {}
    for i, a in enumerate(p.boxes):
        for b in p.boxes[i + 1:]:
            s = _shared(a, b)
            if s and s[3] - s[2] >= 1000:
                edges.setdefault(a.name, []).append((b.name, s[3] - s[2]))
                edges.setdefault(b.name, []).append((a.name, s[3] - s[2]))
    nb = lambda n: sorted(edges.get(n, []), key=lambda t: -t[1])  # noqa: E731
    hubs = [b.name for b in p.boxes if b.kind in HUBS]
    # hubs must form one connected hall
    if hubs:
        seen, todo = {hubs[0]}, [hubs[0]]
        while todo:
            n = todo.pop()
            for m, _ in nb(n):
                if m in hubs and m not in seen:
                    seen.add(m)
                    todo.append(m)
                    door[m] = door.get(m) or n
        pen += 120 * (len(hubs) - len(seen))
    for bx in p.boxes:
        if bx.kind in HUBS or bx.kind in ("porch", "annex"):
            continue
        cands = [n for n, _ in nb(bx.name)]
        if bx.kind == "sitout" or bx.kind == "balcony":
            pick = next((n for n in cands if by[n].kind in ("living", "lounge")), None) or next((n for n in cands if n in hubs), None)
            pen += 0 if pick and by[pick].kind in ("living", "lounge") else 40
        elif bx.kind == "toilet" and bx.name.startswith("Toilet"):
            # attached toilet: from its bedroom (the box stacked in front of it)
            pick = next((n for n in cands if by[n].kind in ("bedroom", "master")), None)
            pen += 0 if pick else 150
        elif bx.kind == "dress":
            pick = next((n for n in cands if by[n].kind in ("bedroom", "master")), None)
            pen += 0 if pick else 150
        elif bx.kind == "kitchen":
            pick = next((n for n in cands if by[n].kind == "dining" or "dining" in n.lower()), None)
            if not pick:
                pick = next((n for n in cands if n in hubs), None)
                pen += 30 if pick else 150
        elif bx.kind == "utility":
            pick = next((n for n in cands if by[n].kind == "kitchen"), None)
            if not pick:
                pick = next((n for n in cands if n in hubs), None)
                pen += 12 if pick else 150
        else:
            pick = next((n for n in cands if n in hubs), None)
            pen += 0 if pick else 150
        if pick:
            door[bx.name] = pick
    return door, pen


def score(p: Plan, br: Brief, units_area: dict[str, float]) -> float:
    pen = 0.0
    notes = []
    p.valid = True
    for bx in p.boxes:
        if bx.kind == "annex":
            continue
        w, l = min(bx.w, bx.d), max(bx.w, bx.d)
        mw = MIN_W[bx.kind]
        if bx.kind in ("sitout", "balcony"):
            w = bx.d  # depth is what matters
        if w < 0.85 * mw or min(bx.w, bx.d) < 900:
            p.valid = False
        need = NBC_MIN.get(bx.kind)
        if need:
            carpet = max(bx.w - 170, 0) * max(bx.d - 170, 0) / 1e6 + sum(
                b2.w * b2.d / 1e6 for b2 in p.boxes if b2.kind == "annex" and b2.name == bx.name)
            if bx.kind == "toilet" and bx.name.startswith("Toilet"):
                need = 2.8  # bath + WC together
            if carpet < need:
                pen += 12 * (need - carpet)
                if carpet < 0.8 * need and bx.kind in ("bedroom", "master", "living", "kitchen"):
                    p.valid = False
        if bx.kind == "porch" and "front" not in _outside_sides(p, bx):
            pen += 200  # a car has to drive in
        if w < mw:
            pen += 25 + 60 * (mw - w) / 1000
        ratio = l / max(w, 1)
        lim = LONG_OK.get(bx.kind, 1.9)
        if ratio > lim:
            pen += 14 * (ratio - lim)
        tgt = units_area.get(bx.name)
        if tgt:
            a = sum(b2.w * b2.d for b2 in p.boxes if b2.name == bx.name) / 1e6
            pen += 6 * abs(a - tgt) / tgt
        if bx.kind in ("living", "bedroom", "master", "kitchen", "study", "lounge") and \
                not any(_outside_sides(p, b2) for b2 in p.boxes if b2.name == bx.name):
            pen += 30
            p.valid = False  # a habitable room needs a window (NBC)
            notes.append(f"{bx.name} has no outside wall")
        if bx.kind == "toilet" and not _outside_sides(p, bx):
            pen += 8
        if bx.kind == "dining" and not _outside_sides(p, bx):
            pen += 3
    _, apen = access(p)
    pen += apen
    if apen >= 100:
        p.valid = False
    if br.vastu:
        sc = []
        for bx in p.boxes:
            k = _vkind(bx)
            if k:
                sc.append(VA._score(k, _zone(p, bx.c, br.north_deg)))
        if sc:
            pen += (100 - sum(sc) / len(sc)) * 0.8
    p.notes = notes
    return -pen


def _candidate(rng: random.Random, units: list[Unit], nb: int) -> list[list[Unit]]:
    bands: list[list[Unit]] = [[] for _ in range(nb)]
    for u in units:
        zs = [min(z, nb - 1) if nb == 3 else (0 if z == 0 else 1) for z in u.zones]
        z = zs[0] if rng.random() < 0.6 else rng.choice(zs)
        bands[z].append(u)
    return [_merge_small(rng, band) for band in bands]


FIXED_D = {"sitout": 1650.0, "balcony": 1500.0}


def _merge_small(rng: random.Random, band: list[Unit]) -> list[Unit]:
    """Small rooms (pooja, toilet, utility) share a column with a neighbour instead of becoming
    full-depth slivers."""
    small = [u for u in band if u.area < 5.5 and not u.fixed_w and len(u.rooms) == 1]
    out = [u for u in band if u not in small]
    rng.shuffle(small)
    while small:
        u = small.pop()
        if small and rng.random() < 0.45:
            v = small.pop()
            out.append(Unit(u.rooms + v.rooms if rng.random() < 0.5 else v.rooms + u.rooms, u.zones))
            continue
        hosts = [x for x in out if not x.fixed_w and len(x.rooms) < 3]
        if hosts and rng.random() < 0.85:
            h = rng.choice(hosts)
            front_open = h.rooms[0].kind in FIXED_D
            rooms = h.rooms + u.rooms if front_open or rng.random() < 0.6 else u.rooms + h.rooms
            out[out.index(h)] = Unit(rooms, h.zones)
        else:
            out.append(u)
    rng.shuffle(out)
    return out


def search(units: list[Unit], W: float, D: float, br: Brief, n_try: int = 2500, seed: int = 7,
           cuts: list[float] | None = None, stair_side: str | None = None, slen: float = 0,
           nbands: int | None = None) -> list[Plan]:
    rng = random.Random(seed)
    areas = {r.name: r.area for u in units for r in u.rooms}
    out: dict[tuple, Plan] = {}
    nb_opts = [nbands] if nbands else ([3, 2] if D >= 8500 else [2])
    for _ in range(n_try):
        nb = rng.choice(nb_opts)
        bands = _candidate(rng, units, nb)
        if any(not b for b in bands):
            continue
        side = stair_side or rng.choice(("left", "right"))
        p = layout(W, D, bands, cuts if cuts and len(cuts) == nb + 1 else None, side, slen)
        p.score = score(p, br, areas)
        k = p.signature + (side,)
        if k not in out or out[k].score < p.score:
            out[k] = p
    return sorted(out.values(), key=lambda p: -p.score)


def refine(plans: list[Plan], br: Brief, areas: dict[str, float], W: float, D: float, slen: float,
           top: int = 24, iters: int = 50, keep_cuts: bool = False, seed: int = 3) -> list[Plan]:
    """Fine-tune the best layouts: nudge one room's share of its band (or a whole band's depth) and
    keep the change when the score improves. Random search finds the arrangement; this finds the sizes."""
    rng = random.Random(seed)
    out = list(plans)
    for i, p in enumerate(plans[:top]):
        best = p
        for _ in range(iters):
            bands = [[Unit([Rm(r.name, r.kind, r.area, r.min_w) for r in u.rooms], u.zones, u.fixed_w) for u in band]
                     for band in best.bands]
            flat = [u for band in bands for u in band if not u.fixed_w]
            if not flat:
                break
            u = rng.choice(flat)
            f = rng.uniform(0.82, 1.22)
            if len(u.rooms) > 1 and rng.random() < 0.5:
                r = rng.choice(u.rooms)
                r.area *= f
            else:
                for r in u.rooms:
                    r.area *= f
            q = layout(W, D, bands, best.cuts if keep_cuts else None, best.stair_side, slen)
            q.score = score(q, br, areas)
            if (q.valid, q.score) > (best.valid, best.score):
                best = q
        out[i] = best
    return sorted(out, key=lambda p: (-int(p.valid), -p.score))


def upper_variants(br: Brief, scale: float, all_up: bool):
    """The first-floor programme, then leaner versions of it for a tight floor plate:
    (units, note or None). Each step keeps the earlier ones."""
    units = programme(br, 1, scale, all_up=all_up)
    yield units, None
    steps = []
    steps.append((lambda us: [u for u in us if not any(r.name == "Family lounge" for r in u.rooms)],
                  "no family lounge upstairs: the bedrooms open off the stair landing"))
    steps.append((lambda us: [Unit([r for r in u.rooms if not (r.name.startswith("Toilet ") and r.name != "Toilet M")],
                                   u.zones, u.fixed_w) for u in us],
                  "upstairs only the master bedroom has its own toilet; the others share the common toilet"))
    for fn, note in steps:
        units = [u for u in fn(units) if u.rooms]
        yield units, note


def next_fit(units: list[Unit]) -> tuple[list[Unit], str] | None:
    """The next, smaller version of the programme for a tight plot: shrink before leaving rooms out."""
    names = {r.name for u in units for r in u.rooms}

    def shrink(name, area):
        return [Unit([Rm(r.name, r.kind, area if r.name == name else r.area, r.min_w) for r in u.rooms], u.zones, u.fixed_w)
                for u in units]

    for nm, why in (("Utility", "no room for a utility (washing goes in the kitchen yard)"), ("Study", "no room for a study")):
        if nm in names:
            out = [Unit([r for r in u.rooms if r.name != nm], u.zones, u.fixed_w) for u in units]
            return [u for u in out if u.rooms], why
    pooja = next((r for u in units for r in u.rooms if r.name == "Pooja"), None)
    if pooja and pooja.area > 1.7:
        return shrink("Pooja", 1.6), "a compact pooja room (about 1.2 × 1.3 m)"
    porch = next((r for u in units for r in u.rooms if r.name == "Car porch"), None)
    if porch and porch.area > 13:
        return shrink("Car porch", 12.5), "a snug car porch (2.7 × 4.6 m)"
    if "Dining" in names and "Living" in names:
        din = next(r for u in units for r in u.rooms if r.name == "Dining")
        out = []
        for u in units:
            if u.rooms[0].name == "Dining" and len(u.rooms) == 1:
                continue
            out.append(Unit([Rm("Living / Dining", "living", r.area + din.area * 0.8, r.min_w) if r.name == "Living" else r
                             for r in u.rooms if r.name != "Dining"], u.zones, u.fixed_w))
        return [u for u in out if u.rooms], "living and dining share one hall"
    drops = [("Common toilet", "no common toilet (the bedroom toilet serves the house)"),
             ("Pooja", "no room for a pooja room: a pooja niche in the living fits instead")]
    attached = any(r.name.startswith("Toilet") for u in units for r in u.rooms)
    for nm, why in drops:
        if nm in names and not (nm == "Common toilet" and not attached):
            out = [Unit([r for r in u.rooms if r.name != nm], u.zones, u.fixed_w) for u in units]
            return [u for u in out if u.rooms], why
    return None


def _quadrants(p: Plan) -> tuple:
    def q(kind):
        bx = next((b for b in p.boxes if b.kind == kind), None)
        if not bx:
            return None
        return (bx.c[0] > p.W / 2, bx.c[1] > p.D / 2)
    return (q("kitchen"), q("master"), q("living"))


def pick_diverse(plans: list[Plan], n: int) -> list[Plan]:
    chosen: list[Plan] = []
    for p in plans:
        if len(chosen) >= n:
            break
        if all(_quadrants(p) != _quadrants(c) for c in chosen):
            chosen.append(p)
    for p in plans:  # top up if the layouts are too alike to fill n
        if len(chosen) >= n:
            break
        if p not in chosen and all(p.signature != c.signature for c in chosen):
            chosen.append(p)
    return chosen


# ---- the footprint -------------------------------------------------------------------------

def rule_setbacks(br: Brief) -> dict[str, float]:
    """Setbacks in metres: the engineer's own, else the bylaw pack's tier for this plot width."""
    from ..checks.bylaws import pack_values

    v = pack_values(br.bylaw_pack, br.plot_w / 1000)
    out = {"front": v.get("front_setback_m", 0.0), "rear": v.get("rear_setback_m", 0.0), "side": v.get("side_setback_m", 0.0)}
    for k, val in (br.setbacks or {}).items():
        if k in out and val is not None:
            out[k] = max(0.0, float(val))
    return out


def setbacks(br: Brief) -> dict[str, float]:
    m = rule_setbacks(br)
    front = m["front"] * 1000
    if br.parking:
        front = max(front, 5500)  # a car parks in the front open space
    return {"front": front, "rear": m["rear"] * 1000, "side": m["side"] * 1000}


def footprint(br: Brief) -> tuple[float, float, float, float, list[str]]:
    """(x0, y0, W, D) of the house on the plot, wall centrelines, plus notes."""
    sb = setbacks(br)
    notes = []
    W = br.plot_w - 2 * sb["side"] - EXT
    D = br.plot_d - sb["front"] - sb["rear"] - EXT
    br.porch = False
    if br.parking and D < 8000:  # not deep enough to park in front: a car porch inside the house
        sb["front"] = rule_setbacks(br)["front"] * 1000
        D = br.plot_d - sb["front"] - sb["rear"] - EXT
        br.porch = True
        notes.append("the car goes in a porch at the front of the house (the plot is too shallow to park in front)")
    if W < 5000 or D < 5000:
        raise CommandError("the plot is too small for a house after the setbacks (needs at least about 6 × 11 m)")
    need = sum(u.area for u in programme(br, 0)) * 1e6 * 1.1
    if W * D > need * 1.35:  # don't fill a big plot with a stretched small house
        D2 = max(need * 1.25 / W, 7000)
        if D2 < D:
            notes.append(f"house kept to {D2 / 1000:.1f} m deep; the rest of the plot stays open")
            D = D2
    W, D = _snap(W), _snap(D)
    x0 = (br.plot_w - W) / 2
    y0 = sb["front"] + EXT / 2
    return x0, y0, W, D, notes


# ---- turning a plan into a building -------------------------------------------------------

def _lines(boxes: list[Box], W: float, D: float):
    """Wall runs: horizontal and vertical lines, split where another line meets them."""
    segs = {"h": {}, "v": {}}
    for bx in boxes:
        for o, c, s, e in (("h", bx.y0, bx.x0, bx.x1), ("h", bx.y1, bx.x0, bx.x1),
                           ("v", bx.x0, bx.y0, bx.y1), ("v", bx.x1, bx.y0, bx.y1)):
            segs[o].setdefault(round(c), []).append((s, e))
    merged = {"h": {}, "v": {}}
    for o in ("h", "v"):
        for c, iv in segs[o].items():
            iv.sort()
            runs = []
            for s, e in iv:
                if runs and s <= runs[-1][1] + 1:
                    runs[-1][1] = max(runs[-1][1], e)
                else:
                    runs.append([s, e])
            merged[o][c] = runs
    out = []
    for o in ("h", "v"):
        other = "v" if o == "h" else "h"
        for c, runs in merged[o].items():
            outer = c in (0, round(D)) if o == "h" else c in (0, round(W))
            for s, e in runs:
                if outer:
                    out.append((o, c, s, e, True))
                    continue
                stops = sorted({s, e} | {oc for oc, oruns in merged[other].items() if s + 1 < oc < e - 1
                                         and any(os_ - 1 <= c <= oe + 1 for os_, oe in oruns)})
                keep = [stops[0]]
                for x in stops[1:-1]:  # junctions closer than 200 mm make walls too short to build
                    if x - keep[-1] >= 200 and stops[-1] - x >= 200:
                        keep.append(x)
                keep.append(stops[-1])
                for a, z in zip(keep, keep[1:]):
                    if z - a >= 100 and not _same_room(boxes, o, c, a, z):
                        out.append((o, c, a, z, False))
    return out


def _box_at(boxes: list[Box], x: float, y: float) -> Box | None:
    return next((bx for bx in boxes if bx.x0 <= x <= bx.x1 and bx.y0 <= y <= bx.y1), None)


def _same_room(boxes: list[Box], o: str, c: float, a: float, z: float) -> bool:
    """True when both sides of this line belong to one room (the two arms of an L)."""
    m = (a + z) / 2
    p1, p2 = ((m, c - 60), (m, c + 60)) if o == "h" else ((c - 60, m), (c + 60, m))
    b1, b2 = _box_at(boxes, *p1), _box_at(boxes, *p2)
    return b1 is not None and b2 is not None and b1 is not b2 and b1.name == b2.name


def _run(b: Building, op: str, **p):
    REGISTRY[op](b, p)


def _place_level(b: Building, p: Plan, lid: str, x0: float, y0: float, main_entry: bool) -> None:
    walls = []  # (o, c, s, e, wall id)
    for o, c, s, e, outer in _lines(p.boxes, p.W, p.D):
        if o == "h":
            a, z = (x0 + s, y0 + c), (x0 + e, y0 + c)
        else:
            a, z = (x0 + c, y0 + s), (x0 + c, y0 + e)
        _run(b, "add_wall", start=a, end=z, thickness=EXT if outer else INT, height=b.settings.wall_height, level=lid)
        walls.append((o, c, s, e, b.walls[-1].id))

    def wall_on(o, c, s, e):
        for wo, wc, ws, we, wid in walls:
            if wo == o and abs(wc - c) < 1 and ws - 1 <= s and e <= we + 1:
                return wid, ws
        return None, 0

    def put(o, c, s, e, kind, width, at="near", **kw):
        wid, ws = wall_on(o, c, s, e)
        if not wid:
            return False
        L = e - s
        width = min(width, L - 200)
        if width < 500:
            return False
        if at == "mid":
            cen = (s + e) / 2
        else:
            cen = s + 150 + INT / 2 + width / 2 if at == "near" else e - 150 - INT / 2 - width / 2
            if L < width + 450:
                cen = (s + e) / 2
        for c2 in (cen, (s + e) / 2, e - 150 - width / 2, s + 150 + width / 2):
            try:
                _run(b, "add_opening", wall_id=wid, kind=kind, offset=c2 - ws, width=width, **kw)
                return True
            except CommandError:
                continue
        return False

    by = {bx.name: bx for bx in p.boxes if bx.kind != "annex"}
    door, _ = access(p)
    # doors between rooms
    for name, frm in door.items():
        a, h = by[name], by[frm]
        s = _shared(a, h)
        if not s:
            continue
        o, c, s0, s1 = s
        if {a.kind, h.kind} == {"living", "dining"} or {a.kind, h.kind} <= {"lounge", "passage", "living", "dining", "landing"}:
            put(o, c, s0, s1, "void", min(1800, s1 - s0 - 400), at="mid")
        elif a.kind in ("sitout", "balcony"):
            put(o, c, s0, s1, "door", 1050 if a.kind == "sitout" else 900, at="mid")
        elif a.kind == "stair":
            put(o, c, s0, s1, "void", 1000)
        else:
            put(o, c, s0, s1, "void" if a.kind == "dress" else "door", 750 if a.kind in ("toilet", "pooja", "dress") else 900)
    # outside: windows, the sit-out's open front, the main entrance
    for bx in p.boxes:
        for side in _outside_sides(p, bx):
            o = "h" if side in ("front", "back") else "v"
            c = {"front": 0, "back": p.D, "left": 0, "right": p.W}[side]
            s, e = (bx.x0, bx.x1) if o == "h" else (bx.y0, bx.y1)
            if bx.kind in ("sitout", "balcony", "porch"):
                if bx.kind != "porch" or side == "front":
                    put(o, round(c), s, e, "void", min(e - s - 500, 5000), at="mid")
                continue
            if bx.kind == "toilet":
                put(o, round(c), s, e, "window", 600, at="mid", height=600, sill=1500)
            elif bx.kind in ("pooja", "utility", "stair", "dress", "landing"):
                put(o, round(c), s, e, "window", 900, at="mid")
            else:
                put(o, round(c), s, e, "window", max(900, min(1800, _snap((e - s) * 0.4))), at="mid")
    if main_entry and not any(bx.kind == "sitout" for bx in p.boxes):
        liv = next((bx for bx in p.boxes if bx.kind == "living"), None)
        if liv and "front" in _outside_sides(p, liv):
            put("h", 0, liv.x0, liv.x1, "door", 1050, at="near")


def to_building(br: Brief, plans: list[Plan], x0: float, y0: float, title: str) -> Building:
    b = Building(id=uuid.uuid4().hex[:12], name=title, source=SourceInfo(kind="generated", filename=None))
    b.site = Site(width=br.plot_w, depth=br.plot_d, origin=(0.0, 0.0), road_sides=["bottom"], north_deg=br.north_deg)
    b.finishes.style = br.style
    if hasattr(b.finishes, "facade"):
        b.finishes.facade = br.facade
        b.finishes.landscape = True
    b.checks.vastu = br.vastu
    b.checks.bylaw_pack = br.bylaw_pack
    if br.setbacks:  # the engineer's own setbacks travel with the project so Checks agrees
        b.checks.bylaw_overrides = {f"{k}_setback_m": float(v) for k, v in br.setbacks.items()
                                    if k in ("front", "rear", "side") and v is not None}
    ftf = b.settings.wall_height + b.settings.slab_thickness
    b.levels = [Level(id="L0", name="Ground floor", elevation=0)]
    if len(plans) > 1:
        b.levels.append(Level(id="L1", name="First floor", elevation=ftf))
    for i, p in enumerate(plans):
        _place_level(b, p, b.levels[i].id, x0, y0, main_entry=(i == 0))
    if len(plans) > 1:
        st = next(bx for bx in plans[0].boxes if bx.kind == "stair")
        treads, length = stair_len(ftf)
        from ..cbr.stairs import length_for

        sw = min(2100.0, st.w - INT - 60)
        length = length_for("dogleg", treads, 250, sw)
        _run(b, "add_stair", position=(x0 + st.c[0], y0 + st.y0 + INT / 2 + 60 + length / 2), rotation=0, kind="dogleg",
             width=sw, treads=treads, level="L0")
    refresh(b)
    # name each room after the box it sits in
    for i, p in enumerate(plans):
        lid = b.levels[i].id
        for r in b.rooms:
            if r.level != lid or len(r.polygon) < 3:
                continue
            from shapely.geometry import Point as SP, Polygon

            rep = Polygon(r.polygon).representative_point()
            bx = next((bx for bx in p.boxes if bx.x0 + x0 - 1 <= rep.x <= bx.x1 + x0 + 1
                       and bx.y0 + y0 - 1 <= rep.y <= bx.y1 + y0 + 1), None)
            if bx:
                r.name, r.name_status, r.confidence = bx.name, "user", 1.0
    try:
        _run(b, "auto_furnish")
    except Exception:
        pass
    refresh(b)
    b.revision = 0
    return b


# ---- the whole thing -------------------------------------------------------------------

def generate(br: Brief, n: int = 4) -> list[dict]:
    x0, y0, W, D, notes = footprint(br)
    ftf = 3000 + 150
    _, slen = stair_len(ftf)
    area_m2 = W * D / 1e6
    need = sum(u.area for u in programme(br, 0)) * 1.1
    scale = area_m2 / need
    all_up = False
    units0 = programme(br, 0, scale)
    areas0 = {r.name: r.area for u in units0 for r in u.rooms}
    sl = slen if br.floors == 2 else 0
    while True:
        plans0 = search(units0, W, D, br, slen=sl)
        plans0 = refine(plans0, br, areas0, W, D, sl)
        good = [p for p in plans0 if p.valid]
        if good:
            plans0 = good + [p for p in plans0 if not p.valid][: n * 3]
            break
        if br.floors == 2 and not all_up and br.bhk == 2:
            all_up = True
            units0 = programme(br, 0, scale, all_up=True)
            areas0 = {r.name: r.area for u in units0 for r in u.rooms}
            notes.append("all bedrooms on the first floor (the ground floor is tight)")
            continue
        step = next_fit(units0)
        if step is None:
            plans0 = good or plans0
            if not good:
                notes.append("this brief is tight for the plot: some rooms are below the usual sizes"
                             + ("; a ground + first floor house would fit it better" if br.floors == 1 else ""))
            break
        units0, why = step
        areas0 = {r.name: r.area for u in units0 for r in u.rooms}
        if why.startswith("no room for a pooja"):  # the compact pooja didn't fit either
            notes[:] = [x for x in notes if not x.startswith("a compact pooja")]
        notes.append(why)
    chosen = pick_diverse(plans0, n)
    out = []
    letters = "ABCDEFGH"
    pool = pick_diverse(plans0, n * 3) if br.floors == 2 else chosen
    picked: list[list[Plan]] = []
    spare: list[list[Plan]] = []
    up_from = 0  # how lean the first floor has to be, found on the first ground layout and kept
    up_notes: list[str] = []
    for k, p0 in enumerate(pool):
        if len(picked) >= n:
            break
        plans = [p0]
        if br.floors == 2:
            sb = next(i for i, band in enumerate(p0.bands) if any(u.fixed_w for u in band))
            best = None
            for j, (units1, note) in enumerate(upper_variants(br, scale, all_up)):
                if j < up_from:
                    continue
                first = k == 0
                ups = search(units1, W, D, br, n_try=2000 if first else 900, seed=11 + k, cuts=p0.cuts,
                             stair_side=p0.stair_side, nbands=len(p0.bands), slen=slen)
                ups = [u for u in ups if any(x.fixed_w for x in u.bands[sb])]  # stair in the same band on both floors
                ups = refine(ups, br, {r.name: r.area for u in units1 for r in u.rooms}, W, D, slen, keep_cuts=True,
                             top=16 if first else 8, iters=40 if first else 25)
                if ups and (best is None or (ups[0].valid, ups[0].score) > (best.valid, best.score)):
                    best = ups[0]
                if note and best is ups[0] and best.valid:
                    up_notes = [n2 for _, n2 in list(upper_variants(br, scale, all_up))[1:j + 1] if n2]
                    up_from = j
                if best is not None and best.valid:
                    break
                if k > 0:  # the lean level was settled on the first ground layout: one full retry, then move on
                    ups = search(units1, W, D, br, n_try=2000, seed=101 + k, cuts=p0.cuts, stair_side=p0.stair_side,
                                 nbands=len(p0.bands), slen=slen)
                    ups = [u for u in ups if any(x.fixed_w for x in u.bands[sb])]
                    ups = refine(ups, br, {r.name: r.area for u in units1 for r in u.rooms}, W, D, slen, keep_cuts=True)
                    if ups and (ups[0].valid, ups[0].score) > (best.valid, best.score):
                        best = ups[0]
                    break
            if best is None:
                continue
            plans.append(best)
            if not best.valid:  # every room upstairs needs a window and a way in; keep looking
                spare.append(plans)
                continue
        picked.append(plans)
    picked += spare[: max(0, n - len(picked))]
    notes += up_notes
    for k, plans in enumerate(picked):
        p0 = plans[0]
        title = (br.name or f"{br.bhk}BHK {br.facing} facing") + f" · option {letters[k]}"
        b = to_building(br, plans, x0, y0, title)
        rooms = [{"name": r.name, "level": LV.get_level(b, r.level).name, "area_m2": round(r.area_m2, 1)}
                 for r in b.rooms]
        vs = VA.check(b)["score"] if br.vastu else None
        why = _why(plans[0], br)
        out.append({
            "key": letters[k], "title": title, "building": b,
            "summary": {
                "carpet_m2": round(sum(r.area_m2 for r in b.rooms), 1),
                "built_up_m2": round(W * D / 1e6 * len(plans), 1),
                "footprint": f"{W / 1000:.2f} × {D / 1000:.2f} m",
                "floors": len(plans), "rooms": rooms, "vastu": vs, "score": round(sum(p.score for p in plans), 1),
                "why": why, "notes": notes + sorted(set(sum((p.notes for p in plans), []))),
            },
        })
    return out


def _why(p: Plan, br: Brief) -> list[str]:
    out = []
    names = {"front": "front", "back": "back"}
    for kind, label in (("kitchen", "Kitchen"), ("master", "Master bedroom"), ("pooja", "Pooja")):
        bx = next((b for b in p.boxes if b.kind == kind), None)
        if not bx:
            continue
        z = _zone(p, bx.c, br.north_deg)
        out.append(f"{label} in the {VA.NAMES[z]}")
    liv = next((b for b in p.boxes if b.kind == "living"), None)
    if liv:
        out.append("Living opens off the sit-out at the " + names["front"])
    return out
