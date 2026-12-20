# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Score the vision reader against a known building.

    uv run python -m civilplan_engine.vision.evaluate [out_dir]

Metrics per variant
  walls    length-weighted recall/precision: a wall matches if parallel (<3°), centreline
           within 150 mm and overlapping ≥ 80 %
  openings recall of truth openings (same kind, centre within 300 mm); door swing accuracy
  rooms    rooms found / named correctly
  scale    error of the overall width in %
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

from ..cbr.models import Building
from ..geometry import vec


def _norm(b: Building) -> tuple[float, float]:
    xs = [p[0] for w in b.walls for p in (w.start, w.end)]
    ys = [p[1] for w in b.walls for p in (w.start, w.end)]
    return (min(xs), min(ys)) if xs else (0.0, 0.0)


def _coverage(a: Building, oa, b: Building, ob, tol: float = 120.0) -> float:
    """Share of a's wall centrelines (sampled every 100 mm) lying within tol of b's.
    Works for straight, angled and curved walls alike."""
    from shapely.geometry import LineString, MultiLineString, Point as SPoint

    lines = [LineString([vec.sub(w.start, ob), vec.sub(w.end, ob)]) for w in b.walls if vec.dist(w.start, w.end) > 1]
    if not lines:
        return 0.0
    other = MultiLineString(lines)
    hit = total = 0
    for w in a.walls:
        A0, A1 = vec.sub(w.start, oa), vec.sub(w.end, oa)
        n = max(1, int(vec.dist(A0, A1) / 100))
        for k in range(n + 1):
            total += 1
            hit += other.distance(SPoint(vec.lerp(A0, A1, k / n))) <= tol
    return hit / max(total, 1)


def _align(truth: Building, got: Building):
    """Origins that line the two up: try each corner of the wall extents, keep the best fit
    (one stray piece must not shift the whole comparison)."""
    def ext(b):
        xs = [p[0] for w in b.walls for p in (w.start, w.end)]
        ys = [p[1] for w in b.walls for p in (w.start, w.end)]
        return min(xs), min(ys), max(xs), max(ys)

    if not got.walls:
        return _norm(truth), (0.0, 0.0)
    t, g = ext(truth), ext(got)
    best = None
    for ix, iy in ((0, 1), (2, 3), (0, 3), (2, 1)):
        ot, og = (t[ix], t[iy]), (g[ix], g[iy])
        r = _coverage(truth, ot, got, og)
        if best is None or r > best[0]:
            best = (r, ot, og)
    return best[1], best[2]


def score(truth: Building, got: Building) -> dict:
    ot, og = _align(truth, got)
    rec = _coverage(truth, ot, got, og)
    prec = _coverage(got, og, truth, ot)

    def centre(b, o, origin):
        w = next(x for x in b.walls if x.id == o.wall_id)
        d = vec.unit(vec.sub(w.end, w.start))
        return vec.sub(vec.add(w.start, vec.mul(d, o.offset)), origin), d

    hit = swing_ok = doors = 0
    for o in truth.openings:
        c, d = centre(truth, o, ot)
        best = None
        for q in got.openings:
            cq, dq = centre(got, q, og)
            dist = vec.dist(c, cq)
            if dist < 300 and (best is None or dist < best[0]):
                best = (dist, q, dq)
        if best and best[1].kind == o.kind:
            hit += 1
            if o.kind == "door":
                doors += 1
                q, dq = best[1], best[2]
                # compare swing in world terms (wall directions may be reversed)
                same_dir = vec.dot(d, dq) > 0
                sw = q.swing if same_dir else ("right" if q.swing == "left" else "left")
                swing_ok += sw == o.swing and q.status.get("swing") == "measured"
    names_t = sorted(r.name.lower() for r in truth.rooms)
    names_g = sorted(r.name.lower() for r in got.rooms)
    xs_t = [p[0] for w in truth.walls for p in (w.start, w.end)]
    xs_g = [p[0] for w in got.walls for p in (w.start, w.end)] or [0.0]
    width_t, width_g = max(xs_t) - min(xs_t), max(xs_g) - min(xs_g)
    return {
        "wall_recall": round(rec, 3),
        "wall_precision": round(prec, 3),
        "openings_found": f"{hit}/{len(truth.openings)}",
        "opening_recall": round(hit / max(len(truth.openings), 1), 3),
        "door_swing_ok": f"{swing_ok}/{sum(o.kind == 'door' for o in truth.openings)}",
        "rooms": f"{len(got.rooms)}/{len(truth.rooms)}",
        "rooms_named": sum(n in names_g for n in names_t),
        "scale_error_pct": round(abs(width_g - width_t) / width_t * 100, 2) if width_t else None,
        "scale_status": got.source.units_status,
        "stairs": f"{_stairs_found(truth, ot, got, og)}/{len(truth.stairs)}",
        "fixtures": f"{_fixtures_found(truth, ot, got, og)}/{sum(f.status != 'inferred' for f in truth.furniture)}",
    }


def _stairs_found(t: Building, ot, g: Building, og) -> int:
    n = 0
    for s in t.stairs:
        c = vec.sub(s.position, ot)
        n += any(vec.dist(c, vec.sub(q.position, og)) < 400 and abs(q.width - s.width) < 250 and abs(q.treads - s.treads) <= 1
                 for q in g.stairs)
    return n


def _fixtures_found(t: Building, ot, g: Building, og) -> int:
    n = 0
    for f in t.furniture:
        if f.status == "inferred":
            continue
        c = vec.sub(f.position, ot)
        n += any(q.asset == f.asset and vec.dist(c, vec.sub(q.position, og)) < 350 for q in g.furniture)
    return n


def run(out: Path, which: list[str] | None = None) -> dict:
    from ..ingest import import_file, import_files
    from ..samples import extras_building, write_sample_dxf, write_sample_pdf
    from .synth import make_extra_variants, make_variants

    out.mkdir(parents=True, exist_ok=True)
    truth = import_file(write_sample_dxf(out / "truth.dxf"))
    extras = extras_building()
    pdf = write_sample_pdf(out / "truth.pdf")
    files = {k: (v, truth) for k, v in make_variants(out / "sheets", truth, pdf, which).items()}
    if which is None:
        for k, v in make_extra_variants(out / "sheets", extras, truth).items():
            files[k] = (v, truth if k.startswith("s_") or k == "two_plans" else extras)
    report = {}
    for name, (path, tr) in files.items():
        t = time.time()
        try:
            if name == "two_plans":
                got_all = import_files(path)
                r = {"plans": f"{len(got_all)}/2", "names": [g.name.split("– ")[-1] for g in got_all]}
                r.update({f"plan{i + 1}_rooms": len(g.rooms) for i, g in enumerate(got_all)})
            else:
                got = import_file(path)
                r = score(tr, got)
                r["reader"] = got.source.reader
            r["seconds"] = round(time.time() - t, 2)
        except Exception as e:  # report, don't crash the whole evaluation
            r = {"error": f"{type(e).__name__}: {e}"}
        report[name] = r
    return report


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="cp-vision-eval-"))
    rep = run(out)
    cols = ["wall_recall", "wall_precision", "openings_found", "door_swing_ok", "rooms", "rooms_named", "scale_error_pct",
            "stairs", "fixtures", "seconds"]
    print(f"{'variant':<13}" + "".join(f"{c:>16}" for c in cols))
    for k, r in rep.items():
        if "error" in r:
            print(f"{k:<13} ERROR {r['error']}")
        elif "plans" in r:
            print(f"{k:<13} plans {r['plans']} {r['names']} rooms {[r[x] for x in r if x.endswith('_rooms')]} · {r['seconds']} s")
        else:
            print(f"{k:<13}" + "".join(f"{str(r.get(c)):>16}" for c in cols))
    (out / "report.json").write_text(json.dumps(rep, indent=1))
    print(f"\nSheets and report: {out}")


if __name__ == "__main__":
    main()
