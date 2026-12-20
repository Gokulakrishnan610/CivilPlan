# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Turn raw drawing primitives into a CBR building.

Pipeline:
  1. choose units (from the file, or infer by trying common scales)
  2. pick wall candidate lines (wall layers, else all lines at lower confidence)
  3. pair parallel face lines → wall pieces (centreline + thickness)
  4. merge collinear pieces across gaps; a gap with a door/window symbol becomes an opening
  5. snap wall ends to the centreline of the wall they run into (corners, T-junctions)
  6. rooms from closed wall loops, named from text labels; then validate
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field

from ..cbr.commands import refresh
from ..cbr.models import Building, Furniture, Opening, Provenance, SourceInfo, Stair, Wall
from ..geometry import vec
from ..ingest.raw import Mark, RawDrawing, Segment, classify, scale_drawing

T_MIN, T_MAX = 60.0, 600.0  # plausible wall thickness, mm
ANGLE_TOL = 1.5  # degrees
MIN_PIECE = 80.0  # shortest wall piece we keep, mm
JOIN_GAP = 300.0  # collinear gaps shorter than this are just joined (T-junction slits)
MAX_OPENING = 3600.0
VOID_MIN, VOID_MAX = 500.0, 2500.0  # unlabelled gap treated as a doorway

UNIT_CANDIDATES = [(1.0, "mm"), (10.0, "cm"), (1000.0, "m"), (25.4, "inches"), (304.8, "feet")]


@dataclass
class Piece:
    a: vec.Point
    b: vec.Point
    thickness: float
    confidence: float
    layer: str
    handles: list[str] = field(default_factory=list)


@dataclass
class ProtoOpening:
    kind: str
    center: vec.Point
    width: float
    confidence: float
    handles: list[str] = field(default_factory=list)
    points: list[vec.Point] = field(default_factory=list)  # door symbol points (arc ends, leaf)


@dataclass
class ProtoWall:
    a: vec.Point
    b: vec.Point
    thickness: float
    confidence: float
    layer: str
    handles: list[str]
    openings: list[ProtoOpening] = field(default_factory=list)


# ---------------------------------------------------------------------------
# 1. units


def build_building(raw: RawDrawing, unit_factor: float | None, name: str, units_status: str | None = None) -> Building:
    notes: list[str] = []
    if unit_factor is not None:
        d = scale_drawing(raw, unit_factor)
        units, status, k = raw.units, units_status or "measured", unit_factor
    else:
        best = None
        for k, label in UNIT_CANDIDATES:
            cand = scale_drawing(raw, k)
            walls = _detect_walls(cand)[0]
            score = sum(vec.dist(w.a, w.b) for w in walls if 75 <= w.thickness <= 450)
            if best is None or score > best[0]:
                best = (score, k, label, cand)
        _, k, units, _ = best
        d = scale_drawing(raw, k)  # fresh copy: detection appends window marks
        status = "inferred"
    stairs = _extract_stairs(d)
    walls, openings_unplaced = _detect_walls(d)
    origin = _normalise_origin(walls, d)
    for st in stairs:
        st["center"] = vec.sub(st["center"], origin)
    fixtures = [m for m in d.marks if m.kind == "fixture"]
    for m in fixtures:
        m.points = [vec.sub(p, origin) for p in m.points]
    if openings_unplaced:
        notes.append(
            f"{openings_unplaced} door/window symbols didn't line up with a wall gap and were skipped. "
            "Add them with the Door or Window tool."
        )
    notes += [w for w in d.warnings[:5]]
    if len(d.warnings) > 5:
        notes.append(f"…and {len(d.warnings) - 5} more entities were skipped.")

    b = Building(
        id=uuid.uuid4().hex[:12],
        name=name,
        source=SourceInfo(
            filename=raw.filename, kind=raw.source, units=units, units_status=status,
            scale_note=d.scale_note, notes=notes, origin_offset=origin, unit_factor=k,
        ),
    )
    _to_cbr(b, walls)
    for st in stairs:
        b.stairs.append(Stair(
            id=b.new_id("s"), position=_r(st["center"]), rotation=round(st["rotation"], 2),
            width=round(st["width"]), length=round(st["length"]), treads=st["treads"],
            provenance=Provenance(source=b.source.kind or "dxf", note=f"{st['treads']} treads at {st['going']:.0f} mm"),
        ))
    from ..assets.library import ASSETS
    from ..geometry.layout import back_to_wall, walls_union

    wall_union = walls_union(b) if fixtures else None
    for m in fixtures:
        if m.asset not in ASSETS:
            continue
        a = ASSETS[m.asset]
        rot, (w_, d_) = back_to_wall(b, m.points[0], m.size or a.size[:2], m.rotation, wall_union)
        b.furniture.append(Furniture(
            id=b.new_id("f"), asset=m.asset, position=_r(m.points[0]), rotation=round(rot % 360, 2),
            size=(round(w_), round(d_), a.size[2]), status="measured",
            provenance=Provenance(source=b.source.kind or "dxf", layer=m.layer or None, handles=[m.handle] if m.handle else [],
                                  note="symbol in the drawing"),
        ))
    b.source.labels = [(lab.text, (round(lab.at[0], 1), round(lab.at[1], 1))) for lab in d.labels][:200]
    refresh(b, labels=[(lab.text, lab.at) for lab in d.labels])
    return b


def _normalise_origin(walls: list[ProtoWall], d: RawDrawing) -> tuple[float, float]:
    """Move the building's lower-left corner to (0, 0); return the offset to restore it."""
    if not walls:
        return (0.0, 0.0)
    ox = min(min(w.a[0], w.b[0]) for w in walls)
    oy = min(min(w.a[1], w.b[1]) for w in walls)
    ox, oy = round(ox, 1), round(oy, 1)
    sh = (-ox, -oy)
    for w in walls:
        w.a, w.b = vec.add(w.a, sh), vec.add(w.b, sh)
        for o in w.openings:
            o.center = vec.add(o.center, sh)
            o.points = [vec.add(p, sh) for p in o.points]
    for lab in d.labels:
        lab.at = vec.add(lab.at, sh)
    return (ox, oy)


# ---------------------------------------------------------------------------
# 2–5. walls


def _detect_walls(d: RawDrawing) -> tuple[list[ProtoWall], int]:
    wall_segs = [s for s in d.segments if classify(s.layer) == "wall"]
    if len(wall_segs) >= 4:
        pieces = _pair_faces(wall_segs, 0.95)
    else:
        # No wall layers (vector PDFs, messy DXFs): every line is a candidate, so
        # first remove things that look like walls but aren't.
        segs = [s for s in d.segments if classify(s.layer) is None]
        if d.source != "image":  # the vision reader removes sheet borders itself, in image space
            segs = _drop_sheet_frame(segs)
        segs = _extract_window_triples(segs, d)
        if d.pair_kinds is not None:  # solid-wall sheet: thin lines are symbols, never walls
            segs = [s for s in segs if s.handle in d.pair_kinds]
        pieces = _pair_faces(segs, 0.75, dominant_only=True)
    pieces += [Piece(a, b, t, 0.7, "", []) for a, b, t in d.walls]
    walls, unplaced = _merge_pieces(pieces, d)
    _snap_ends(walls)
    return walls, unplaced


def _extract_stairs(d: RawDrawing) -> list[dict]:
    """A stair flight = five or more parallel lines of equal length, evenly spaced 180–350 mm
    (the treads). They are removed so they don't pair up as walls; the side lines of the
    flight go too."""
    segs = [s for s in d.segments if classify(s.layer) is None or "stair" in (s.layer or "").lower()]
    info = []
    for i, s in enumerate(segs):
        L = vec.dist(s.a, s.b)
        if 600 <= L <= 2200:
            dv = vec.unit(vec.sub(s.b, s.a))
            if dv[0] < -1e-9 or (abs(dv[0]) <= 1e-9 and dv[1] < 0):
                dv = (-dv[0], -dv[1])
            info.append((i, L, dv))
    used: set[int] = set()
    found = []
    for i, L, dv in info:
        if i in used:
            continue
        s = segs[i]
        mid = vec.lerp(s.a, s.b, 0.5)
        n = vec.perp(dv)
        row = []
        for j, Lj, dj in info:
            if j in used or abs(Lj - L) > 0.12 * L or vec.angle_between_dirs(dv, dj) > 2:
                continue
            mj = vec.lerp(segs[j].a, segs[j].b, 0.5)
            if abs(vec.dot(vec.sub(mj, mid), dv)) > 0.1 * L:  # must line up, not just be parallel
                continue
            row.append((vec.dot(vec.sub(mj, mid), n), j))
        row.sort()
        # longest evenly spaced run containing this line
        best: list[tuple[float, int]] = []
        for k in range(len(row)):
            run = [row[k]]
            for m in range(k + 1, len(row)):
                gap = row[m][0] - run[-1][0]
                if gap < 1:
                    continue
                if len(run) == 1 and 180 <= gap <= 350:
                    run.append(row[m])
                elif len(run) > 1:
                    step = (run[-1][0] - run[0][0]) / (len(run) - 1)
                    if abs(gap - step) <= 0.15 * step:
                        run.append(row[m])
                    elif gap > step * 1.15:
                        break
            if len(run) > len(best):
                best = run
        if len(best) < 5:
            continue
        step = (best[-1][0] - best[0][0]) / (len(best) - 1)
        if not 180 <= step <= 350:
            continue
        ids = [j for _, j in best]
        used.update(ids)
        o0, o1 = best[0][0], best[-1][0]  # lines are tread edges: n lines = n − 1 treads
        center = vec.add(mid, vec.mul(n, (o0 + o1) / 2))
        # side lines of the flight (parallel to the run, at ±L/2)
        for t, s2 in enumerate(segs):
            if t in used:
                continue
            d2 = vec.unit(vec.sub(s2.b, s2.a)) if vec.dist(s2.a, s2.b) > 0 else (1.0, 0.0)
            if vec.angle_between_dirs(d2, n) > 2:
                continue
            side = abs(vec.dot(vec.sub(vec.lerp(s2.a, s2.b, 0.5), center), dv))
            along = [vec.dot(vec.sub(p, center), n) for p in (s2.a, s2.b)]
            if abs(side - L / 2) < 60 and min(along) > o0 - step and max(along) < o1 + step:
                used.add(t)
        rot = math.degrees(math.atan2(n[1], n[0])) - 90  # local +y = across the treads (the way up)
        found.append({"center": center, "rotation": rot % 360, "width": L, "length": o1 - o0,
                      "treads": len(best) - 1, "going": step})
    if found:
        drop = {id(segs[i]) for i in used}
        d.segments = [s for s in d.segments if id(s) not in drop]
    return found


def _drop_sheet_frame(segs: list[Segment]) -> list[Segment]:
    """Remove drawing-sheet border lines (outermost long lines hugging the extents)."""
    for _ in range(2):  # outer and inner frame
        if len(segs) < 8:
            return segs
        xs = [c for s in segs for c in (s.a[0], s.b[0])]
        ys = [c for s in segs for c in (s.a[1], s.b[1])]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        W, H = x1 - x0, y1 - y0
        tol = 0.004 * max(W, H)
        frame = []
        for s in segs:
            horiz = abs(s.a[1] - s.b[1]) < tol and abs(s.a[0] - s.b[0]) > 0.5 * W
            vert = abs(s.a[0] - s.b[0]) < tol and abs(s.a[1] - s.b[1]) > 0.5 * H
            on_edge = (horiz and (abs(s.a[1] - y0) < tol or abs(s.a[1] - y1) < tol)) or (
                vert and (abs(s.a[0] - x0) < tol or abs(s.a[0] - x1) < tol))
            if on_edge:
                frame.append(s)
        if len(frame) < 3:  # a frame has (at least) most of its four sides
            return segs
        ids = {id(s) for s in frame}
        segs = [s for s in segs if id(s) not in ids]
    return segs


def _extract_window_triples(segs: list[Segment], d: RawDrawing) -> list[Segment]:
    """Three equally spaced parallel lines of the same length = a window symbol."""
    remove: set[int] = set()
    info = []
    for s in segs:
        L = vec.dist(s.a, s.b)
        info.append((L, vec.unit(vec.sub(s.b, s.a)) if L > 0 else (1.0, 0.0)))
    for i, m in enumerate(segs):
        Lm, dm = info[i]
        if Lm < 300 or Lm > MAX_OPENING:
            continue
        mid = vec.lerp(m.a, m.b, 0.5)
        sides: dict[int, list[tuple[float, int]]] = {1: [], -1: []}
        for j, s in enumerate(segs):
            if j == i:
                continue
            Ls, ds = info[j]
            if abs(Ls - Lm) > 0.05 * Lm or vec.angle_between_dirs(dm, ds) > ANGLE_TOL:
                continue
            off = vec.cross(dm, vec.sub(vec.lerp(s.a, s.b, 0.5), m.a))
            along = abs(vec.project_param(vec.lerp(s.a, s.b, 0.5), mid, dm))
            if along > 0.05 * Lm or not (T_MIN / 2 <= abs(off) <= T_MAX / 2):
                continue
            sides[1 if off > 0 else -1].append((abs(off), j))
        pair = None
        for o1, j1 in sides[1]:
            for o2, j2 in sides[-1]:
                if abs(o1 - o2) < max(5.0, 0.15 * max(o1, o2)):  # images: 1 px may be 10 mm
                    pair = (j1, j2)
        if pair:
            remove.update((i, *pair))
            d.marks.append(Mark("window", [mid, m.a, m.b], m.layer, m.handle))
    return [s for k, s in enumerate(segs) if k not in remove]


def _pair_faces(segs: list[Segment], conf: float, dominant_only: bool = False) -> list[Piece]:
    items = []
    for s in segs:
        L = vec.dist(s.a, s.b)
        if L < MIN_PIECE:
            continue
        dvec = vec.unit(vec.sub(s.b, s.a))
        ang = math.degrees(math.atan2(dvec[1], dvec[0])) % 180.0
        items.append({"s": s, "d": dvec, "L": L, "ang": ang, "free": [(0.0, L)]})
    # Bucket by angle so we only compare roughly parallel lines.
    buckets: dict[int, list[int]] = {}
    for idx, it in enumerate(items):
        buckets.setdefault(int(it["ang"] // 2) % 90, []).append(idx)

    cands = []
    for idx, it in enumerate(items):
        key = int(it["ang"] // 2) % 90
        for k in (key - 1, key, key + 1):
            for jdx in buckets.get(k % 90, []):
                if jdx <= idx:
                    continue
                jt = items[jdx]
                if vec.angle_between_dirs(it["d"], jt["d"]) > ANGLE_TOL:
                    continue
                a, dv = it["s"].a, it["d"]
                d1 = vec.cross(dv, vec.sub(jt["s"].a, a))
                d2 = vec.cross(dv, vec.sub(jt["s"].b, a))
                if abs(d1 - d2) > max(5.0, 0.05 * abs(d1)):
                    continue
                dist = abs(d1 + d2) / 2
                if not (T_MIN <= dist <= T_MAX):
                    continue
                t0 = vec.project_param(jt["s"].a, a, dv)
                t1 = vec.project_param(jt["s"].b, a, dv)
                lo, hi = max(0.0, min(t0, t1)), min(it["L"], max(t0, t1))
                if hi - lo < MIN_PIECE:
                    continue
                cands.append((round(dist, 1), -(hi - lo), idx, jdx))
    if dominant_only and cands:
        # Real walls come in a few standard thicknesses that dominate the drawing;
        # furniture/fixture edges next to a wall form rare, odd spacings.
        weight: dict[int, float] = {}
        for dist, neg, *_ in cands:
            weight[int(dist // 10)] = weight.get(int(dist // 10), 0) + (-neg)
        total = sum(weight.values())
        modes = {k for k, v in weight.items() if v + weight.get(k - 1, 0) + weight.get(k + 1, 0) >= 0.12 * total}
        cands = [c for c in cands if int(c[0] // 10) in modes or int(c[0] // 10) - 1 in modes
                 or int(c[0] // 10) + 1 in modes]
    cands.sort()

    pieces: list[Piece] = []
    for dist, _neg, idx, jdx in cands:
        it, jt = items[idx], items[jdx]
        a, dv = it["s"].a, it["d"]
        side = 1.0 if vec.cross(dv, vec.sub(jt["s"].a, a)) > 0 else -1.0
        while True:
            # j's free intervals expressed on i's axis
            jfree = []
            for u0, u1 in jt["free"]:
                p0 = vec.add(jt["s"].a, vec.mul(jt["d"], u0))
                p1 = vec.add(jt["s"].a, vec.mul(jt["d"], u1))
                v0, v1 = vec.project_param(p0, a, dv), vec.project_param(p1, a, dv)
                jfree.append((min(v0, v1), max(v0, v1)))
            best = None
            for f0, f1 in it["free"]:
                for g0, g1 in jfree:
                    lo, hi = max(f0, g0), min(f1, g1)
                    if hi - lo >= MIN_PIECE and (best is None or hi - lo > best[1] - best[0]):
                        best = (lo, hi)
            if best is None:
                break
            lo, hi = best
            shift = vec.mul(vec.perp(dv), side * dist / 2)
            pa = vec.add(vec.add(a, vec.mul(dv, lo)), shift)
            pb = vec.add(vec.add(a, vec.mul(dv, hi)), shift)
            pieces.append(Piece(pa, pb, dist, conf, it["s"].layer, [h for h in (it["s"].handle, jt["s"].handle) if h]))
            it["free"] = _subtract(it["free"], lo, hi)
            # back to j's own parameter
            q0 = vec.project_param(vec.add(a, vec.mul(dv, lo)), jt["s"].a, jt["d"])
            q1 = vec.project_param(vec.add(a, vec.mul(dv, hi)), jt["s"].a, jt["d"])
            jt["free"] = _subtract(jt["free"], min(q0, q1), max(q0, q1))
    return pieces


def _subtract(intervals, lo, hi):
    out = []
    for a, b in intervals:
        if hi <= a or lo >= b:
            out.append((a, b))
            continue
        if a < lo:
            out.append((a, lo))
        if hi < b:
            out.append((hi, b))
    return [(a, b) for a, b in out if b - a > 1e-6]


def _merge_pieces(pieces: list[Piece], d: RawDrawing) -> tuple[list[ProtoWall], int]:
    # Group pieces lying on the same line with the same thickness.
    groups: list[dict] = []
    for p in pieces:
        dv = vec.unit(vec.sub(p.b, p.a))
        if dv[0] < -1e-9 or (abs(dv[0]) <= 1e-9 and dv[1] < 0):  # canonical direction
            p.a, p.b, dv = p.b, p.a, (-dv[0], -dv[1])
        c = vec.cross(dv, p.a)
        for g in groups:
            if (vec.angle_between_dirs(dv, g["d"]) <= ANGLE_TOL and abs(vec.cross(g["d"], p.a) - g["c"]) < 30
                    and abs(p.thickness - g["t"]) < 30):
                g["pieces"].append(p)
                break
        else:
            groups.append({"d": dv, "c": c, "t": p.thickness, "pieces": [p]})

    used_marks: set[int] = set()
    walls: list[ProtoWall] = []
    for g in groups:
        dv = g["d"]
        origin = g["pieces"][0].a
        ps = sorted(g["pieces"], key=lambda p: vec.project_param(p.a, origin, dv))
        cur = None
        for p in ps:
            pa, pb = vec.project_param(p.a, origin, dv), vec.project_param(p.b, origin, dv)
            if cur is None:
                cur = {"lo": pa, "hi": pb, "p": p, "handles": list(p.handles), "openings": [], "conf": p.confidence}
                continue
            gap = pa - cur["hi"]
            merged = False
            if gap <= JOIN_GAP:
                merged = True
            elif gap <= MAX_OPENING:
                found = _marks_in_gap(d, origin, dv, cur["hi"], pa, p.thickness, used_marks)
                mid = vec.add(origin, vec.mul(dv, (cur["hi"] + pa) / 2))
                mid = vec.add(mid, vec.mul(vec.perp(dv), vec.cross(dv, vec.sub(p.a, origin))))
                if found:
                    kinds = [d.marks[i].kind for i in found]
                    kind = "door" if "door" in kinds else "window"
                    used_marks.update(found)
                    pts = [p for i in found if d.marks[i].kind == "door" for p in d.marks[i].points]
                    cur["openings"].append(ProtoOpening(kind, mid, gap, 0.95, [d.marks[i].handle for i in found], pts))
                    merged = True
                elif VOID_MIN <= gap <= VOID_MAX:
                    cur["openings"].append(ProtoOpening("void", mid, gap, 0.6))
                    merged = True
            if merged:
                cur["hi"] = max(cur["hi"], pb)
                cur["handles"] += p.handles
                cur["conf"] = min(cur["conf"], p.confidence)
            else:
                walls.append(_close(cur, origin, dv, g["t"]))
                cur = {"lo": pa, "hi": pb, "p": p, "handles": list(p.handles), "openings": [], "conf": p.confidence}
        if cur:
            walls.append(_close(cur, origin, dv, g["t"]))
    return walls, _count_symbols(d, used_marks)


def _close(cur, origin, dv, t) -> ProtoWall:
    off = vec.mul(vec.perp(dv), vec.cross(dv, vec.sub(cur["p"].a, origin)))
    a = vec.add(vec.add(origin, vec.mul(dv, cur["lo"])), off)
    b = vec.add(vec.add(origin, vec.mul(dv, cur["hi"])), off)
    return ProtoWall(a, b, round(t, 1), cur["conf"], cur["p"].layer, cur["handles"], cur["openings"])


def _marks_in_gap(d: RawDrawing, origin, dv, lo, hi, t, used) -> list[int]:
    """Indices of unused door/window marks with a point inside the gap region."""
    return [
        i for i, m in enumerate(d.marks)
        if i not in used and any(
            lo - 150 <= vec.project_param(pt, origin, dv) <= hi + 150 and _near_line(pt, origin, dv, t)
            for pt in m.points
        )
    ]


def _near_line(pt, origin, dv, t) -> bool:
    # origin is a point on the wall *centreline* group; t = wall thickness
    return vec.line_distance(pt, origin, dv) <= t / 2 + 250


def _count_symbols(d: RawDrawing, used: set[int]) -> int:
    """Unplaced symbols, counting each block/arc/line group once (by handle)."""
    unused_handles = {m.handle or f"#{i}" for i, m in enumerate(d.marks) if i not in used}
    used_handles = {d.marks[i].handle for i in used if d.marks[i].handle}
    # Exploded symbols produce several marks; ignore marks that sit next to a placed one.
    return len([h for h in unused_handles if h not in used_handles and not _near_used(d, h, used)])


def _near_used(d: RawDrawing, handle: str, used: set[int]) -> bool:
    ms = [m for i, m in enumerate(d.marks) if (m.handle or f"#{i}") == handle]
    for m in ms:
        for i in used:
            for p in m.points:
                if any(vec.dist(p, q) < 1500 for q in d.marks[i].points):
                    return True
    return False


def _snap_ends(walls: list[ProtoWall]) -> None:
    """Extend/trim wall ends onto the centreline of the wall they run into."""
    for _ in range(2):
        for w in walls:
            dw = vec.unit(vec.sub(w.b, w.a))
            for end in ("a", "b"):
                E = getattr(w, end)
                best = None
                for o in walls:
                    if o is w:
                        continue
                    do = vec.unit(vec.sub(o.b, o.a))
                    if vec.angle_between_dirs(dw, do) < 30:
                        continue
                    X = vec.line_intersection(w.a, dw, o.a, do)
                    if X is None:
                        continue
                    Lo = vec.dist(o.a, o.b)
                    s = vec.project_param(X, o.a, do)
                    tol = o.thickness / 2 + w.thickness
                    if not (-tol <= s <= Lo + tol):
                        continue
                    reach = vec.dist(E, X)
                    if reach > max(o.thickness, w.thickness) * 1.2 + 50:
                        continue
                    # don't let the snap flip the wall or shorten it a lot
                    other = w.b if end == "a" else w.a
                    if vec.dist(other, X) < vec.dist(other, E) - o.thickness:
                        continue
                    if best is None or reach < best[0]:
                        best = (reach, X)
                if best:
                    setattr(w, end, best[1])


# ---------------------------------------------------------------------------


def _to_cbr(b: Building, walls: list[ProtoWall]) -> None:
    s = b.settings
    for pw in walls:
        if vec.dist(pw.a, pw.b) < MIN_PIECE:
            continue
        w = Wall(
            id=b.new_id("w"),
            start=_r(pw.a),
            end=_r(pw.b),
            thickness=pw.thickness,
            height=s.wall_height,
            confidence=pw.confidence,
            provenance=Provenance(source=b.source.kind or "dxf", layer=pw.layer, handles=pw.handles[:8]),
        )
        b.walls.append(w)
        dv = vec.unit(vec.sub(w.end, w.start))
        for po in pw.openings:
            off = vec.project_param(po.center, w.start, dv)
            if po.kind == "window":
                h, sill = s.window_height, s.window_sill
            else:
                h, sill = s.door_height, 0.0
            o = Opening(
                id=b.new_id("o"),
                wall_id=w.id,
                kind=po.kind,
                offset=round(off, 1),
                width=round(po.width, 1),
                height=h,
                sill=sill,
                confidence=po.confidence,
                provenance=Provenance(source=b.source.kind or "dxf", handles=po.handles[:4]),
            )
            if po.kind == "door" and po.points:
                _swing_from_symbol(o, w, po.points)
            b.openings.append(o)


def _swing_from_symbol(o: Opening, w: Wall, pts: list[vec.Point]) -> None:
    """The point of the door symbol farthest from the wall is the open leaf's tip: its side of
    the wall is the swing side, and the jamb it stands over carries the hinges."""
    dv = vec.unit(vec.sub(w.end, w.start))
    tip = max(pts, key=lambda p: abs(vec.cross(dv, vec.sub(p, w.start))))
    off = vec.cross(dv, vec.sub(tip, w.start))
    if abs(off) < w.thickness / 2 + 0.3 * o.width:
        return  # symbol too flat to tell (or only a gap marker)
    along = vec.project_param(tip, w.start, dv)
    o.swing = "left" if off > 0 else "right"
    o.hinge = "start" if along < o.offset else "end"
    o.status["swing"] = "measured"


def _r(p):
    return (round(p[0], 1), round(p[1], 1))
