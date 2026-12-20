# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Building-rule checklist: plot rules (setbacks, coverage, FSI, height) and room rules.

Every value comes from a rule pack the engineer can edit per project. The bundled packs are
starting points, not any authority's official table: the room rules follow the minimums of the
National Building Code of India 2016 (Part 3) as commonly applied to houses, and the plot rules
are sample figures to be replaced with the local authority's rules (e.g. TNCDBR 2019 tables
for the plot's road width and depth). The output is a checklist for the engineer, never an
approval.
"""

from __future__ import annotations

import math

from shapely.geometry import Polygon
from shapely.ops import unary_union

from ..assets.materials import room_kind
from ..cbr import levels as LV
from ..cbr.models import Building
from ..geometry import vec
from ..geometry.layout import inner_polygon, room_at, walls_union

ROOM_RULES = {
    "habitable_min_area_m2": 9.5, "habitable_min_width_m": 2.4, "kitchen_min_area_m2": 5.0,
    "kitchen_min_width_m": 1.8, "bath_min_area_m2": 1.8, "bath_min_width_m": 1.2, "wc_min_area_m2": 1.1,
    "wc_min_width_m": 0.9, "bath_wc_min_area_m2": 2.8, "habitable_min_height_m": 2.75,
    "bath_min_height_m": 2.1, "window_to_floor_ratio": 0.10, "stair_min_width_m": 0.9,
    "stair_max_riser_mm": 190, "stair_min_tread_mm": 250,
}

PACKS: dict[str, dict] = {
    "sample_residential": {
        "name": "Sample residential rules (edit to your authority)",
        "note": "Room rules follow NBC 2016 Part 3 minimums for houses. The plot rules are sample "
                "figures that step with the plot's road-side width, the way most Indian rules do: replace them "
                "with your authority's table (e.g. TNCDBR 2019) in Edit rule values.",
        "values": {"front_setback_m": 3.0, "rear_setback_m": 1.5, "side_setback_m": 1.0,
                   "max_coverage_pct": 70, "max_fsi": 2.0, "max_height_m": 15.0, **ROOM_RULES},
        # setbacks by plot width (road side); the first tier the plot fits applies
        "tiers": [
            {"max_width_m": 9.2, "label": "plots up to 9.2 m (30 ft) wide",
             "front_setback_m": 1.5, "rear_setback_m": 1.0, "side_setback_m": 0.6, "max_coverage_pct": 75},
            {"max_width_m": 12.2, "label": "plots 9.2–12.2 m (30–40 ft) wide",
             "front_setback_m": 3.0, "rear_setback_m": 1.5, "side_setback_m": 1.0},
            {"max_width_m": 1e9, "label": "plots over 12.2 m (40 ft) wide",
             "front_setback_m": 3.0, "rear_setback_m": 2.0, "side_setback_m": 1.5},
        ],
    },
    "nbc_rooms": {
        "name": "Room rules only (NBC 2016 Part 3)",
        "note": "Room sizes, heights, ventilation and stairs only; no plot rules.",
        "values": dict(ROOM_RULES),
    },
}

LABELS = {
    "front_setback_m": "Front setback (m)", "rear_setback_m": "Rear setback (m)", "side_setback_m": "Side setback (m)",
    "max_coverage_pct": "Ground coverage, max (%)", "max_fsi": "FSI / FAR, max", "max_height_m": "Building height, max (m)",
    "habitable_min_area_m2": "Habitable room, min area (m²)", "habitable_min_width_m": "Habitable room, min width (m)",
    "kitchen_min_area_m2": "Kitchen, min area (m²)", "kitchen_min_width_m": "Kitchen, min width (m)",
    "bath_min_area_m2": "Bathroom, min area (m²)", "bath_min_width_m": "Bathroom, min width (m)",
    "wc_min_area_m2": "WC, min area (m²)", "wc_min_width_m": "WC, min width (m)",
    "bath_wc_min_area_m2": "Bath + WC together, min area (m²)", "habitable_min_height_m": "Habitable room, min height (m)",
    "bath_min_height_m": "Bath / WC, min height (m)", "window_to_floor_ratio": "Windows, min share of floor area",
    "stair_min_width_m": "Stair, min width (m)", "stair_max_riser_mm": "Stair, max riser (mm)",
    "stair_min_tread_mm": "Stair, min tread (mm)",
}

HABITABLE = ("bedroom", "living", "dining", "study")


def tier(pack_id: str, plot_width_m: float | None) -> dict | None:
    """The setback tier of a pack that applies to a plot of this road-side width."""
    pack = PACKS.get(pack_id, PACKS["sample_residential"])
    if plot_width_m is None:
        return None
    return next((t for t in pack.get("tiers", []) if plot_width_m <= t["max_width_m"] + 1e-6), None)


def pack_values(pack_id: str, plot_width_m: float | None = None) -> dict[str, float]:
    pack = PACKS.get(pack_id, PACKS["sample_residential"])
    t = tier(pack_id, plot_width_m) or {}
    return {**pack["values"], **{k: v for k, v in t.items() if k in LABELS}}


def road_width_of_plot(b: Building) -> float | None:
    s = b.site
    if s is None:
        return None
    side = s.road_sides[0] if s.road_sides else "bottom"
    return (s.width if side in ("bottom", "top") else s.depth) / 1000


def values(b: Building) -> dict[str, float]:
    base = pack_values(b.checks.bylaw_pack, road_width_of_plot(b))
    return {**base, **{k: v for k, v in b.checks.bylaw_overrides.items() if k in LABELS}}


def _width(poly: Polygon) -> float:
    """Clear width of a room: the diameter of the largest circle that fits, which is what
    you can actually stand in (an L-shaped room's narrow arm counts as narrow)."""
    try:
        import shapely

        line = shapely.maximum_inscribed_circle(poly, tolerance=10)
        return 2 * line.length
    except Exception:
        r = poly.minimum_rotated_rectangle
        xs = list(r.exterior.coords)
        return min(vec.dist(xs[0], xs[1]), vec.dist(xs[1], xs[2]))


def _outline(v: Building):
    polys = [Polygon(r.polygon) for r in v.rooms if len(r.polygon) >= 3]
    if not polys:
        return None
    max_t = max((w.thickness for w in v.walls), default=230)
    return unary_union(polys).buffer(max_t / 2, join_style="mitre")


def check(b: Building) -> dict:
    V = values(b)
    items: list[dict] = []

    def add(group, title, required, actual, ok, note="", ids=(), level=None, key=None):
        status = "na" if ok is None else ("pass" if ok else "fail")
        items.append({"group": group, "title": title, "required": required, "actual": actual, "status": status,
                      "note": note, "element_ids": list(ids), "level": level, "rule": key})

    ids = LV.level_ids(b)
    outlines = {lid: _outline(LV.level_view(b, lid)) for lid in ids}
    any_outline = [g for g in outlines.values() if g is not None]

    # ---- plot rules
    if "front_setback_m" in V:
        s = b.site
        if s is None:
            add("Plot", "Plot details", "plot size and road side", "not set", None,
                "Set the plot in the Project tab to check setbacks, coverage and FSI.")
        elif any_outline:
            foot = unary_union(any_outline)
            minx, miny, maxx, maxy = foot.bounds
            ox, oy = s.origin
            gaps = {"bottom": miny - oy, "top": oy + s.depth - maxy, "left": minx - ox, "right": ox + s.width - maxx}
            opposite = {"bottom": "top", "top": "bottom", "left": "right", "right": "left"}
            fronts = set(s.road_sides)
            rears = {opposite[f] for f in fronts} - fronts
            for side, gap in gaps.items():
                kind = "front" if side in fronts else "rear" if side in rears else "side"
                need = V[f"{kind}_setback_m"]
                add("Plot", f"{kind.title()} setback ({side} edge)", f"≥ {need:g} m", f"{gap / 1000:.2f} m",
                    gap / 1000 >= need - 0.005, "the building crosses the plot line" if gap < 0 else "",
                    key=f"{kind}_setback_m")
            plot = s.width * s.depth
            ground = max(g.area for g in any_outline)
            cov = ground / plot * 100
            add("Plot", "Ground coverage", f"≤ {V['max_coverage_pct']:g} %", f"{cov:.1f} %", cov <= V["max_coverage_pct"] + 1e-6,
                f"largest floor {ground / 1e6:.1f} m² on a {plot / 1e6:.1f} m² plot", key="max_coverage_pct")
            built = sum(g.area for g in any_outline)
            fsi = built / plot
            add("Plot", "FSI / FAR", f"≤ {V['max_fsi']:g}", f"{fsi:.2f}", fsi <= V["max_fsi"] + 1e-6,
                f"built-up {built / 1e6:.1f} m² on all floors", key="max_fsi")
        top = max(b.levels, key=lambda lv: lv.elevation) if b.levels else None
        if top is not None and b.walls:
            h = (top.elevation + LV.level_top(b, top.id) + b.settings.slab_thickness) / 1000
            add("Plot", "Building height", f"≤ {V['max_height_m']:g} m", f"{h:.2f} m", h <= V["max_height_m"] + 1e-6,
                "to the top of the roof slab, without parapet", key="max_height_m")

    # ---- rooms
    for lid in ids:
        v = LV.level_view(b, lid)
        lname = LV.get_level(b, lid).name
        walls = walls_union(v)
        hgt = LV.level_top(v, lid) / 1000
        for r in v.rooms:
            kind = room_kind(r.name)
            inner = inner_polygon(v, r, walls)
            if inner.is_empty:
                continue
            area, width = inner.area / 1e6, _width(inner) / 1000
            nm = r.name.lower()
            if kind in HABITABLE:
                a_min, w_min, h_min, label = V["habitable_min_area_m2"], V["habitable_min_width_m"], V["habitable_min_height_m"], "habitable"
            elif kind == "kitchen":
                a_min, w_min, h_min, label = V["kitchen_min_area_m2"], V["kitchen_min_width_m"], V["habitable_min_height_m"], "kitchen"
            elif kind == "toilet":
                is_wc = "wc" in nm.split() or nm.strip() in ("wc", "w.c.", "powder", "powder room")
                both = "toilet" in nm or ("bath" in nm and ("wc" in nm or "toilet" in nm))
                if is_wc and not both:
                    a_min, w_min, label = V["wc_min_area_m2"], V["wc_min_width_m"], "WC"
                elif both:
                    a_min, w_min, label = V["bath_wc_min_area_m2"], V["bath_min_width_m"], "bath + WC"
                else:
                    a_min, w_min, label = V["bath_min_area_m2"], V["bath_min_width_m"], "bathroom"
                h_min = V["bath_min_height_m"]
            else:
                continue
            add("Rooms", f"{r.name}: area ({label})", f"≥ {a_min:g} m²", f"{area:.2f} m²", area >= a_min - 0.005,
                ids=[r.id], level=lname, key=None)
            add("Rooms", f"{r.name}: width", f"≥ {w_min:g} m", f"{width:.2f} m", width >= w_min - 0.005,
                "clear width inside the walls", ids=[r.id], level=lname)
            add("Rooms", f"{r.name}: height", f"≥ {h_min:g} m", f"{hgt:.2f} m", hgt >= h_min - 0.005,
                "floor to ceiling (walls of this floor)", ids=[r.id], level=lname)
            if kind in HABITABLE or kind == "kitchen":
                win = 0.0
                for o in v.openings:
                    if o.kind != "window":
                        continue
                    w = v.wall(o.wall_id)
                    d = vec.unit(vec.sub(w.end, w.start))
                    c = vec.add(w.start, vec.mul(d, o.offset))
                    probe = w.thickness / 2 + 250
                    if r in (room_at(v, vec.add(c, vec.mul(vec.perp(d), s * probe))) for s in (1, -1)):
                        win += o.width * o.height / 1e6
                need = V["window_to_floor_ratio"] * area
                add("Ventilation", f"{r.name}: windows", f"≥ {need:.2f} m² ({V['window_to_floor_ratio'] * 100:g} % of floor)",
                    f"{win:.2f} m²", win >= need - 0.005, ids=[r.id], level=lname)
        for st in v.stairs:
            up = [x for x in ids if LV.get_level(b, x).elevation > LV.get_level(b, lid).elevation]
            rise_total = (LV.get_level(b, up[0]).elevation - LV.get_level(b, lid).elevation) if up \
                else LV.level_top(v, lid) + b.settings.slab_thickness
            riser = rise_total / (st.treads + 1)
            from ..cbr.stairs import flight_width, going as stair_going

            tread = stair_going(st)
            fw = flight_width(st)
            add("Stairs", f"Stair {st.id}: width", f"≥ {V['stair_min_width_m']:g} m", f"{fw / 1000:.2f} m",
                fw / 1000 >= V["stair_min_width_m"] - 0.005, "each flight" if st.kind == "dogleg" else "",
                ids=[st.id], level=lname)
            add("Stairs", f"Stair {st.id}: riser", f"≤ {V['stair_max_riser_mm']:g} mm", f"{riser:.0f} mm",
                riser <= V["stair_max_riser_mm"] + 0.5,
                f"{st.treads + 1} risers for {rise_total / 1000:.2f} m" + ("" if riser <= V["stair_max_riser_mm"] + 0.5
                                                                          else ": add treads"),
                ids=[st.id], level=lname)
            add("Stairs", f"Stair {st.id}: tread", f"≥ {V['stair_min_tread_mm']:g} mm", f"{tread:.0f} mm",
                tread >= V["stair_min_tread_mm"] - 0.5, ids=[st.id], level=lname)

    pack = PACKS.get(b.checks.bylaw_pack, PACKS["sample_residential"])
    counts = {k: sum(i["status"] == k for i in items) for k in ("pass", "fail", "na")}
    t = tier(b.checks.bylaw_pack, road_width_of_plot(b))
    return {
        "pack": b.checks.bylaw_pack, "pack_name": pack["name"],
        "note": pack["note"] + (f" This plot uses the tier for {t['label']}." if t else ""),
        "values": [{"key": k, "label": LABELS[k], "value": V[k], "yours": k in b.checks.bylaw_overrides} for k in V],
        "items": items, "counts": counts,
        "disclaimer": "A checklist to help the engineer. It is not an approval; the authority's current rules decide.",
    }
