# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Walkthrough path: the route a visitor takes through the house.

1. Room graph: rooms are nodes, doors and open doorways are edges.
2. Start outside the main entrance (a door with a room on one side only), with a
   short drone shot that comes down to the door; otherwise start in the largest room.
3. Visit every room depth-first, larger rooms first. In each room the camera stops
   near the middle and looks around; between rooms it walks straight through the
   doorway (approach point -> door -> exit point), never through a wall.
4. Corners are rounded (Chaikin), the walk is resampled at constant speed, and the
   view direction is smoothed so the video never jerks.

Output is in glTF metres (x, y up, z = -plan y): one [px, py, pz, tx, ty, tz] per frame.
"""

from __future__ import annotations

import math

from shapely.geometry import Point as SPoint

from ..cbr.models import Building, Room
from ..geometry import vec
from ..geometry.layout import inner_polygon, opening_frame, rooms_beside, walls_union

EYE = 1600.0  # mm
PACE = {"short": (1300.0, 1.2), "standard": (900.0, 2.2), "slow": (650.0, 3.2)}  # mm/s, look-around seconds


def _room_center(b: Building, r: Room, walls) -> vec.Point:
    inner = inner_polygon(b, r, walls)
    if inner.is_empty:
        p = SPoint(*vec.lerp(r.polygon[0], r.polygon[len(r.polygon) // 2], 0.5))
    else:
        c = inner.centroid
        p = c if inner.contains(c) else inner.representative_point()
    return (p.x, p.y)


def _graph(b: Building):
    """{room id: [(other room id or None, opening, side of the opening this room is on)]}"""
    g: dict[str, list] = {r.id: [] for r in b.rooms}
    for o in b.openings:
        if o.kind not in ("door", "void"):
            continue
        left, right = rooms_beside(b, o)
        if left is right:
            continue
        if left:
            g[left.id].append((right.id if right else None, o, 1))
        if right:
            g[right.id].append((left.id if left else None, o, -1))
    return g


def _chaikin(pts: list[vec.Point], n: int = 3) -> list[vec.Point]:
    for _ in range(n):
        if len(pts) < 3:
            return pts
        out = [pts[0]]
        for a, z in zip(pts, pts[1:]):
            out += [vec.lerp(a, z, 0.25), vec.lerp(a, z, 0.75)]
        out.append(pts[-1])
        pts = out
    return pts


def _resample(pts: list[vec.Point], step: float) -> list[vec.Point]:
    if len(pts) < 2:
        return pts
    out = [pts[0]]
    carry = 0.0
    for a, z in zip(pts, pts[1:]):
        L = vec.dist(a, z)
        if L < 1e-6:
            continue
        t = step - carry
        while t <= L:
            out.append(vec.lerp(a, z, t / L))
            t += step
        carry = L - (t - step)
    if vec.dist(out[-1], pts[-1]) > step * 0.3:
        out.append(pts[-1])
    return out


def plan_tour(b: Building, fps: int = 30, pace: str = "standard", intro: bool = True) -> dict:
    """The walkthrough: drone intro, then every room through its doors. With several floors,
    each floor is walked in turn (bottom up), each starting with a chapter named after it."""
    if len(b.levels) > 1:
        from ..cbr.levels import get_level, level_ids, level_view

        frames: list = []
        chapters: list = []
        first = True
        for lid in level_ids(b):
            v = level_view(b, lid)
            if not v.rooms:
                continue
            t = _floor_tour(v, fps, pace, intro and first)
            if not t["frames"]:
                continue
            lv = get_level(b, lid)
            z = lv.elevation / 1000
            base = len(frames)
            for f in t["frames"]:
                frames.append([f[0], round(f[1] + z, 4), f[2], f[3], round(f[4] + z, 4), f[5]])
            if not first or lv.elevation:
                chapters.append({"frame": base, "title": lv.name})
            chapters += [{"frame": c["frame"] + base, "title": c["title"] if first else f"{lv.name}: {c['title']}"}
                         for c in t["chapters"]]
            first = False
        return {"fps": fps, "frames": frames, "chapters": chapters, "duration": round(len(frames) / fps, 1)}
    return _floor_tour(b, fps, pace, intro)


def _floor_tour(b: Building, fps: int = 30, pace: str = "standard", intro: bool = True) -> dict:
    speed, look = PACE.get(pace, PACE["standard"])
    if not b.rooms:
        return {"fps": fps, "frames": [], "chapters": [], "duration": 0}
    walls = walls_union(b)
    g = _graph(b)
    rooms = {r.id: r for r in b.rooms}
    centers = {r.id: _room_center(b, r, walls) for r in b.rooms}

    def through(o, side_from) -> list[vec.Point]:
        f = opening_frame(b, o)
        w, d, n, c = f
        off = w.thickness / 2 + 650
        return [vec.add(c, vec.mul(n, side_from * off)), c, vec.add(c, vec.mul(n, -side_from * off))]

    # entrance
    entrance = None
    for rid, edges in g.items():
        for other, o, side in edges:
            if other is None and o.kind == "door":
                if entrance is None or rooms[rid].area_m2 > rooms[entrance[0]].area_m2:
                    entrance = (rid, o, side)
    start = entrance[0] if entrance else max(b.rooms, key=lambda r: r.area_m2).id

    # depth-first visit, bigger rooms first; segments are (kind, data)
    segs: list[tuple[str, object]] = []
    seen = {start}

    def visit(rid: str):
        segs.append(("room", rid))
        nxt = sorted([(oth, o, s) for oth, o, s in g[rid] if oth and oth not in seen],
                     key=lambda e: -rooms[e[0]].area_m2)
        for oth, o, s in nxt:
            if oth in seen:
                continue
            seen.add(oth)
            segs.append(("move", (rid, o, s, oth)))
            visit(oth)
            segs.append(("move", (oth, o, -s, rid)))
            segs.append(("room_pass", rid))

    visit(start)
    # don't walk back after the last new room
    last_room = max(i for i, (k, _) in enumerate(segs) if k == "room")
    segs = segs[: last_room + 1]

    frames: list[list[float]] = []
    chapters: list[dict] = []
    step = speed / fps

    def m(p, h=EYE):
        return [p[0] / 1000, h / 1000, -p[1] / 1000]

    def emit_walk(pts: list[vec.Point]):
        pts = _resample(_chaikin(pts), step)
        for i, p in enumerate(pts):
            # look ~1.4 m ahead along the path
            j = min(len(pts) - 1, i + max(1, int(1400 / step)))
            ahead = pts[j] if vec.dist(pts[j], p) > 50 else vec.add(p, last_dir[0])
            dirv = vec.unit(vec.sub(ahead, p)) if vec.dist(ahead, p) > 1 else last_dir[0]
            last_dir[0] = dirv
            frames.append(m(p) + m(vec.add(p, vec.mul(dirv, 2000)), EYE - 80))

    def emit_look(p: vec.Point, seconds: float):
        n = max(1, int(seconds * fps))
        base = math.atan2(last_dir[0][1], last_dir[0][0])
        for i in range(n):
            t = i / max(n - 1, 1)
            a = base + math.radians(55) * math.sin(t * 2 * math.pi)  # look left, right, back to centre
            dirv = (math.cos(a), math.sin(a))
            frames.append(m(p) + m(vec.add(p, vec.mul(dirv, 2000)), EYE - 80))
        last_dir[0] = (math.cos(base), math.sin(base))

    last_dir = [(0.0, 1.0)]
    pos: vec.Point | None = None

    # drone intro down to the entrance
    if intro and entrance:
        rid, o, side = entrance
        w, d, n, c = opening_frame(b, o)
        out_n = vec.mul(n, -side)  # pointing outside
        door_out = vec.add(c, vec.mul(out_n, w.thickness / 2 + 2600))
        xs = [p[0] for w_ in b.walls for p in (w_.start, w_.end)]
        ys = [p[1] for w_ in b.walls for p in (w_.start, w_.end)]
        size = max(max(xs) - min(xs), max(ys) - min(ys))
        mid = ((max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2)
        n_intro = int(4.5 * fps)
        start_ang = math.atan2(out_n[1], out_n[0]) + math.radians(70)
        end_ang = math.atan2(door_out[1] - mid[1], door_out[0] - mid[0])
        r0, r1 = size * 1.15, vec.dist(door_out, mid)
        chapters.append({"frame": 0, "title": "Outside"})
        for i in range(n_intro):
            t = i / (n_intro - 1)
            e = t * t * (3 - 2 * t)  # ease in-out
            ang = start_ang + (end_ang - start_ang) * e
            r = r0 + (r1 - r0) * e
            h = size * 0.95 * (1 - e) + EYE * e
            p = (mid[0] + r * math.cos(ang), mid[1] + r * math.sin(ang))
            tgt = vec.lerp(mid, c, e)
            frames.append(m(p, h) + m(tgt, 1000 * (1 - e) + (EYE - 80) * e))
        last_dir[0] = vec.unit(vec.sub(c, door_out))
        emit_walk([door_out] + through(o, -side) + [centers[rid]])
        pos = centers[rid]
    for kind, data in segs:
        if kind == "room":
            rid = data
            if pos is None:
                pos = centers[rid]
            chapters.append({"frame": len(frames), "title": rooms[rid].name})
            emit_look(centers[rid], look)
            pos = centers[rid]
        elif kind == "room_pass":
            pos = centers[data]
        else:
            rid, o, s, oth = data
            emit_walk([pos] + through(o, s) + [centers[oth]])
            pos = centers[oth]

    # smooth the look target (exponential) so turns feel like a person, not a robot
    if frames:
        sm = frames[0][3:]
        for f in frames:
            sm = [sm[i] + (f[3 + i] - sm[i]) * 0.18 for i in range(3)]
            f[3:] = [round(x, 4) for x in sm]
            f[:3] = [round(x, 4) for x in f[:3]]
    return {"fps": fps, "frames": frames, "chapters": chapters, "duration": round(len(frames) / fps, 1)}
