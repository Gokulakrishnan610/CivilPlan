# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""What changed between two states of a building (a saved version, or an option).

Element ids survive versions and options, so walls, openings, furniture and stairs are matched
by id; rooms are matched by floor + name. The result drives the compare overlay in the plan
(added / removed / changed walls) and the summary list.
"""

from __future__ import annotations

from ..geometry import vec
from .models import Building


def _wall_changed(a, b) -> bool:
    return (vec.dist(a.start, b.start) > 5 or vec.dist(a.end, b.end) > 5 or abs(a.thickness - b.thickness) > 1
            or abs(a.height - b.height) > 1)


def _open_changed(a, b) -> bool:
    return (a.kind != b.kind or abs(a.offset - b.offset) > 5 or abs(a.width - b.width) > 5 or a.swing != b.swing
            or a.hinge != b.hinge or a.wall_id != b.wall_id)


def diff(old: Building, new: Building) -> dict:
    def by_id(xs):
        return {x.id: x for x in xs}

    out: dict = {}
    for name, coll, changed in (("walls", "walls", _wall_changed), ("openings", "openings", _open_changed)):
        A, B = by_id(getattr(old, coll)), by_id(getattr(new, coll))
        out[name] = {
            "added": sorted(B.keys() - A.keys()),
            "removed": sorted(A.keys() - B.keys()),
            "changed": sorted(k for k in A.keys() & B.keys() if changed(A[k], B[k])),
        }
    A, B = by_id(old.furniture), by_id(new.furniture)
    out["furniture"] = {"added": len(B.keys() - A.keys()), "removed": len(A.keys() - B.keys()),
                        "moved": sum(1 for k in A.keys() & B.keys() if vec.dist(A[k].position, B[k].position) > 5
                                     or A[k].rotation != B[k].rotation)}
    lv_old = {lv.id: lv.name for lv in old.levels}
    lv_new = {lv.id: lv.name for lv in new.levels}
    ra = {(lv_old.get(r.level, r.level), r.name): r for r in old.rooms}
    rb = {(lv_new.get(r.level, r.level), r.name): r for r in new.rooms}
    rooms = []
    for k in sorted(ra.keys() | rb.keys()):
        a, b = ra.get(k), rb.get(k)
        if a and b and abs(a.area_m2 - b.area_m2) < 0.05:
            continue
        rooms.append({"floor": k[0], "name": k[1], "before": a.area_m2 if a else None, "after": b.area_m2 if b else None})
    out["rooms"] = rooms
    out["floors"] = {"added": [lv_new[k] for k in lv_new.keys() - lv_old.keys()],
                     "removed": [lv_old[k] for k in lv_old.keys() - lv_new.keys()]}
    area_a = sum(r.area_m2 for r in old.rooms)
    area_b = sum(r.area_m2 for r in new.rooms)
    out["carpet_m2"] = {"before": round(area_a, 1), "after": round(area_b, 1)}
    try:
        from ..boq.takeoff import takeoff

        ca, cb = takeoff(old)["total"], takeoff(new)["total"]
        out["cost"] = {"before": ca, "after": cb}
    except Exception:
        out["cost"] = None
    # geometry for the plan overlay: the other state's walls that differ
    W = by_id(old.walls)
    out["overlay"] = [{"id": k, "level": W[k].level, "start": W[k].start, "end": W[k].end, "thickness": W[k].thickness,
                       "kind": "removed" if k in out["walls"]["removed"] else "before"}
                      for k in out["walls"]["removed"] + out["walls"]["changed"]]
    n = (sum(len(v) for v in out["walls"].values()) + sum(len(v) for v in out["openings"].values())
         + out["furniture"]["added"] + out["furniture"]["removed"] + out["furniture"]["moved"]
         + len(out["floors"]["added"]) + len(out["floors"]["removed"]))
    out["changes"] = n
    return out
