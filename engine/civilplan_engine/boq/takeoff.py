# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Quantity takeoff and cost estimate from the building model.

Measured per floor from the same geometry the 3D model uses:
  masonry     each wall's own part of the wall outline (corners counted once) × height,
              less openings and lintels; 230 mm and thicker → m³, thinner → m² (half-brick)
  plaster     inside: room perimeters × height less openings; outside: the floor outline × height
              less outside openings; ceilings = carpet area
  paint       plaster less tiled dado, plus ceilings
  floors      carpet area per floor material; skirting = room perimeters less doorways
  concrete    a slab over every floor (less stair holes), lintels (opening + 150 mm bearing each
              side, 150 mm deep), stairs (waist slab + steps); PCC under the ground floor
  steel       thumb rule: slab 80, lintel 60, stair 90 kg per m³ of concrete
Foundations, columns and beams depend on the structural design and are not included.
"""

from __future__ import annotations

import math

from shapely.geometry import Polygon
from shapely.ops import unary_union

from ..assets.materials import room_kind
from ..cbr import levels as LV
from ..cbr.models import Building, Opening
from ..geometry import vec
from ..geometry.build3d import floor_surface, stair_hole
from ..geometry.layout import inner_polygon, room_at, wall_poly, walls_union
from .rates import EXTRA, ITEMS, PACKS, rate_for

STEEL_KG_PER_M3 = {"rcc_slab": 80, "rcc_lintel": 60, "rcc_stair": 90}
LINTEL_BEARING = 150
LINTEL_DEPTH = 150
DADO_H = 2100
WET = ("bath", "toilet")


def _sides(v: Building, o: Opening):
    w = v.wall(o.wall_id)
    d = vec.unit(vec.sub(w.end, w.start))
    c = vec.add(w.start, vec.mul(d, o.offset))
    probe = w.thickness / 2 + 250
    return [room_at(v, vec.add(c, vec.mul(vec.perp(d), s * probe))) for s in (1, -1)]


def _open_h(o: Opening, below: float | None = None) -> float:
    """Height of the hole (optionally only the part below `below` mm)."""
    lo = o.sill if o.kind == "window" else 0
    hi = lo + o.height
    if below is not None:
        hi = min(hi, below)
    return max(0.0, hi - lo)


def _level_quantities(v: Building, first: bool, top: bool) -> dict[str, float]:
    q: dict[str, float] = {}

    def put(code, amount):
        if amount > 1e-9:
            q[code] = q.get(code, 0.0) + amount

    walls = walls_union(v)
    # -- masonry: split the wall outline so each wall owns its own part of every corner
    taken = Polygon()
    for w in sorted(v.walls, key=lambda w: -w.thickness):
        L = vec.dist(w.start, w.end)
        if L < 1:
            continue
        own = wall_poly(w, -w.thickness / 2, L + w.thickness / 2).difference(taken)
        taken = taken.union(own)
        holes = sum(o.width * _open_h(o) for o in v.openings if o.wall_id == w.id)
        lintels = sum((o.width + 2 * LINTEL_BEARING) * LINTEL_DEPTH for o in v.openings
                      if o.wall_id == w.id and o.kind != "void")
        face = own.area / max(w.thickness, 1) * w.height - holes - lintels  # mm² of elevation
        if w.thickness >= 150:
            put("brick_230", max(face, 0) * w.thickness / 1e9)
        else:
            put("brick_115", max(face, 0) / 1e6)
        put("rcc_lintel", sum((o.width + 2 * LINTEL_BEARING) * w.thickness * LINTEL_DEPTH
                              for o in v.openings if o.wall_id == w.id and o.kind != "void") / 1e9)

    # -- rooms: plaster, dado, floors, skirting, ceilings
    h_room = LV.level_top(v, v.levels[0].id) if v.levels else v.settings.wall_height
    op_sides = {o.id: _sides(v, o) for o in v.openings}
    room_polys = []
    for r in v.rooms:
        if len(r.polygon) < 3:
            continue
        room_polys.append(Polygon(r.polygon))
        inner = inner_polygon(v, r, walls)
        if inner.is_empty:
            continue
        perim = inner.exterior.length
        mine = [o for o in v.openings if r in op_sides[o.id]]
        holes = sum(o.width * _open_h(o) for o in mine)
        wall_area = perim * h_room - holes
        put("plaster_int", wall_area / 1e6)
        wet = room_kind(r.name) in WET
        fin = v.finishes.rooms.get(r.id)
        if fin and fin.walls == "tile_wall_white":
            tiled = wall_area
        elif wet:
            tiled = perim * DADO_H - sum(o.width * _open_h(o, DADO_H) for o in mine)
        else:
            tiled = 0.0
        put("dado_tiles", tiled / 1e6)
        put("paint_int", (wall_area - tiled + inner.area) / 1e6)
        put("plaster_ceiling", inner.area / 1e6)
        put(f"floor_{floor_surface(v, r)}", inner.area / 1e6)
        if wet:
            put("waterproof_wet", inner.area / 1e6)
        doorways = sum(o.width for o in mine if o.kind != "window")
        if not wet:  # wet rooms have dado tiles to the floor instead
            put("skirting", (perim - doorways) / 1e3)

    # -- outside face
    if room_polys:
        max_t = max((w.thickness for w in v.walls), default=230)
        outline = unary_union(room_polys).buffer(max_t / 2, join_style="mitre")
        ring = sum(g.exterior.length for g in getattr(outline, "geoms", [outline]))
        outside = [o for o in v.openings if None in op_sides[o.id]]
        ext = ring * h_room - sum(o.width * _open_h(o) for o in outside)
        put("plaster_ext", ext / 1e6)
        put("paint_ext", ext / 1e6)
        slab = outline
        # the slab over this floor: open above this floor's stairs
        for st in v.stairs:
            slab = slab.difference(stair_hole(st))
        put("rcc_slab", slab.area * v.settings.slab_thickness / 1e9)
        if top:
            put("waterproof_roof", outline.area / 1e6)
        if first:
            ground = sum(inner_polygon(v, r, walls).area for r in v.rooms)
            put("pcc_floor", ground * 100 / 1e9)

    # -- doors, windows, stairs
    for o in v.openings:
        if o.kind == "door":
            put("door", o.width * o.height / 1e6)
        elif o.kind == "window":
            put("window", o.width * o.height / 1e6)
    for st in v.stairs:
        from ..cbr.stairs import flight_width, going as stair_going, run_length

        n = max(st.treads, 1)
        rise = (h_room + v.settings.slab_thickness) / (n + 1)
        going = stair_going(st)
        fw = flight_width(st)
        slope = run_length(st, rise * (n + 1))
        waist = slope * fw * 150
        steps = n * (rise * going / 2) * fw
        put("rcc_stair", (waist + steps) / 1e9)
        put("stair_railing", slope / 1e3)
    return q


def takeoff(b: Building) -> dict:
    """Quantities per floor and in total, priced with the project's rate pack."""
    ids = LV.level_ids(b)
    per_level = {}
    total: dict[str, float] = {}
    for i, lid in enumerate(ids):
        v = LV.level_view(b, lid)
        q = _level_quantities(v, first=i == 0, top=i == len(ids) - 1)
        per_level[lid] = q
        for k, x in q.items():
            total[k] = total.get(k, 0.0) + x
    steel = sum(total.get(k, 0) * kg for k, kg in STEEL_KG_PER_M3.items())
    if steel:
        total["steel"] = steel

    est = b.estimate
    pack = PACKS.get(est.pack, PACKS["sample"])
    order = list(ITEMS)
    rows = []
    for code in sorted(total, key=lambda c: order.index(c) if c in order else 999):
        desc, unit = ITEMS.get(code, (code, ""))
        qty = round(total[code], 2 if unit != "kg" else 0)
        rate = rate_for(est.pack, est.overrides, code)
        rows.append({
            "code": code, "description": desc, "unit": unit, "qty": qty, "rate": rate,
            "amount": round(qty * rate), "rate_source": "yours" if code in est.overrides else "pack",
            "per_level": {lid: round(per_level[lid].get(code, 0), 2) for lid in ids},
        })
    subtotal = sum(r["amount"] for r in rows)
    cont_pct = est.overrides.get("contingency_pct", EXTRA["contingency_pct"])
    contingency = round(subtotal * cont_pct / 100)
    built_up = sum(_built_up(b, lid) for lid in ids)
    grand = subtotal + contingency
    return {
        "pack": est.pack, "pack_name": pack["name"], "pack_note": pack["note"], "currency": pack["currency"],
        "levels": [{"id": lid, "name": LV.get_level(b, lid).name} for lid in ids],
        "rows": rows, "subtotal": subtotal, "contingency_pct": cont_pct, "contingency": contingency,
        "total": grand, "built_up_m2": round(built_up, 1),
        "per_m2": round(grand / built_up) if built_up else None,
        "excluded": "Foundations, columns, beams, electrical, plumbing, sanitary fittings, kitchen platform "
                    "and site works are not included. Steel is a thumb-rule figure for budgeting only.",
    }


def _built_up(b: Building, lid: str) -> float:
    v = LV.level_view(b, lid)
    polys = [Polygon(r.polygon) for r in v.rooms if len(r.polygon) >= 3]
    if not polys:
        return 0.0
    max_t = max((w.thickness for w in v.walls), default=230)
    return unary_union(polys).buffer(max_t / 2, join_style="mitre").area / 1e6


# ---- files ---------------------------------------------------------------------------------


def to_csv(b: Building, t: dict | None = None) -> bytes:
    import csv
    import io

    t = t or takeoff(b)
    buf = io.StringIO()
    wr = csv.writer(buf)
    lv = t["levels"]
    wr.writerow(["code", "description", "unit"] + [x["name"] for x in lv] + ["quantity", "rate", "amount"])
    for r in t["rows"]:
        wr.writerow([r["code"], r["description"], r["unit"]] + [r["per_level"][x["id"]] for x in lv]
                    + [r["qty"], r["rate"], r["amount"]])
    wr.writerow([])
    wr.writerow(["", "Subtotal"] + [""] * (len(lv) + 3) + [t["subtotal"]])
    wr.writerow(["", f"Contingencies {t['contingency_pct']:g}%"] + [""] * (len(lv) + 3) + [t["contingency"]])
    wr.writerow(["", "Total"] + [""] * (len(lv) + 3) + [t["total"]])
    wr.writerow([])
    wr.writerow(["", f"Rates: {t['pack_name']}. {t['pack_note']}"])
    wr.writerow(["", t["excluded"]])
    return buf.getvalue().encode("utf-8-sig")  # BOM so Excel reads ₹ and m² correctly


def to_xlsx(b: Building, t: dict | None = None) -> bytes:
    import io

    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    t = t or takeoff(b)
    wb = Workbook()
    ws = wb.active
    ws.title = "Estimate"
    lv = t["levels"]
    bold = Font(bold=True)
    ws.append([b.name])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([f"Built-up area {t['built_up_m2']} m² · rates: {t['pack_name']}"])
    ws.append([])
    head = ["Code", "Item", "Unit"] + [x["name"] for x in lv] + ["Quantity", "Rate (₹)", "Amount (₹)"]
    ws.append(head)
    hr = ws.max_row
    for c in range(1, len(head) + 1):
        ws.cell(hr, c).font = bold
        ws.cell(hr, c).fill = PatternFill("solid", fgColor="E8EEF4")
    qcol = 4 + len(lv)
    first = hr + 1
    for r in t["rows"]:
        ws.append([r["code"], r["description"], r["unit"]] + [r["per_level"][x["id"]] for x in lv] + [r["qty"], r["rate"]])
        row = ws.max_row
        q, rt = get_column_letter(qcol), get_column_letter(qcol + 1)
        ws.cell(row, qcol + 2, f"=ROUND({q}{row}*{rt}{row},0)")  # live formula: change a rate in Excel
        if r["rate_source"] == "yours":
            ws.cell(row, qcol + 1).fill = PatternFill("solid", fgColor="FFF4CC")
    last = ws.max_row
    a = get_column_letter(qcol + 2)
    ws.append([])
    ws.append(["", "Subtotal"] + [""] * (len(lv) + 3) + [f"=SUM({a}{first}:{a}{last})"])
    sub = ws.max_row
    ws.append(["", "Contingencies (%)"] + [""] * (len(lv) + 2) + [t["contingency_pct"], f"=ROUND({a}{sub}*{get_column_letter(qcol + 1)}{sub + 1}/100,0)"])
    ws.append(["", "Total"] + [""] * (len(lv) + 3) + [f"={a}{sub}+{a}{sub + 1}"])
    for rr in (sub, sub + 1, sub + 2):
        ws.cell(rr, 2).font = bold
        ws.cell(rr, qcol + 2).font = bold
    ws.append([])
    ws.append(["", t["pack_note"]])
    ws.append(["", t["excluded"]])
    for col, wdt in zip(range(1, len(head) + 1), [18, 52, 7] + [12] * len(lv) + [11, 11, 14]):
        ws.column_dimensions[get_column_letter(col)].width = wdt
    for row in ws.iter_rows(min_row=first, max_row=sub + 2, min_col=4, max_col=len(head)):
        for c in row:
            c.number_format = "#,##0.00" if c.column <= qcol else "#,##,##0"
            c.alignment = Alignment(horizontal="right")
    ws.freeze_panes = ws.cell(first, 3)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
