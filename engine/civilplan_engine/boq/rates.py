# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Rate packs: one rate per BOQ item code, in rupees per unit.

The bundled "sample" pack is illustrative only: rough 2026 market figures to try the estimate.
They are NOT CPWD DSR or any state SoR rates. Engineers replace them with their own rates
(per item in the app, or by loading a CSV of code,rate) before an estimate goes to a client.
"""

from __future__ import annotations

# code: (description, unit)
ITEMS: dict[str, tuple[str, str]] = {
    "pcc_floor": ("PCC 1:4:8 bed under ground floor, 100 mm", "m³"),
    "brick_230": ("Brickwork 230 mm in cement mortar 1:6", "m³"),
    "brick_115": ("Half-brick masonry 115 mm in cement mortar 1:4", "m²"),
    "rcc_slab": ("RCC M20 slab (concrete only)", "m³"),
    "rcc_lintel": ("RCC M20 lintels over openings (concrete only)", "m³"),
    "rcc_stair": ("RCC M20 stair waist slab and steps (concrete only)", "m³"),
    "steel": ("Reinforcement steel Fe500 (thumb-rule quantity)", "kg"),
    "plaster_int": ("12 mm cement plaster 1:6, inside walls", "m²"),
    "plaster_ext": ("18 mm cement plaster 1:4, outside walls", "m²"),
    "plaster_ceiling": ("6 mm cement plaster 1:3, ceilings", "m²"),
    "paint_int": ("Wall putty + acrylic emulsion, 2 coats, inside", "m²"),
    "paint_ext": ("Exterior emulsion, 2 coats", "m²"),
    "dado_tiles": ("Glazed wall tiles in toilets (to 2.1 m)", "m²"),
    "skirting": ("Skirting 100 mm, matching floor", "m"),
    "waterproof_roof": ("Roof waterproofing with brick-bat coba / membrane", "m²"),
    "waterproof_wet": ("Waterproofing of toilet floors", "m²"),
    "door": ("Doors: flush shutter with hardwood frame and fittings", "m²"),
    "window": ("Windows: UPVC sliding with glass and grill", "m²"),
    "stair_railing": ("MS stair railing", "m"),
    # floors, one per material in the app
    "floor_vitrified_ivory": ("Vitrified tile flooring 600×600", "m²"),
    "floor_vitrified_grey": ("Vitrified tile flooring 800×800", "m²"),
    "floor_marble_white": ("White marble flooring", "m²"),
    "floor_granite_black": ("Black granite flooring", "m²"),
    "floor_kota_stone": ("Kota stone flooring", "m²"),
    "floor_red_oxide": ("Red oxide flooring", "m²"),
    "floor_athangudi": ("Athangudi tile flooring", "m²"),
    "floor_wood_oak": ("Laminate flooring, oak", "m²"),
    "floor_wood_walnut": ("Laminate flooring, walnut", "m²"),
    "floor_antiskid_grey": ("Anti-skid ceramic tile flooring 300×300", "m²"),
    "floor_antiskid_beige": ("Anti-skid ceramic tile flooring 300×300, beige", "m²"),
    "floor_cement": ("Polished cement flooring", "m²"),
}

SAMPLE = {
    "pcc_floor": 6500, "brick_230": 7800, "brick_115": 1050, "rcc_slab": 9500, "rcc_lintel": 10500,
    "rcc_stair": 11000, "steel": 82, "plaster_int": 340, "plaster_ext": 460, "plaster_ceiling": 300,
    "paint_int": 190, "paint_ext": 165, "dado_tiles": 1250, "skirting": 320, "waterproof_roof": 950,
    "waterproof_wet": 650, "door": 7200, "window": 6800, "stair_railing": 2400,
    "floor_vitrified_ivory": 1350, "floor_vitrified_grey": 1550, "floor_marble_white": 2900,
    "floor_granite_black": 3100, "floor_kota_stone": 1150, "floor_red_oxide": 900, "floor_athangudi": 2400,
    "floor_wood_oak": 1600, "floor_wood_walnut": 1800, "floor_antiskid_grey": 1050, "floor_antiskid_beige": 1050,
    "floor_cement": 850,
}

PACKS: dict[str, dict] = {
    "sample": {
        "name": "Sample rates (illustrative)",
        "note": "Rough 2026 figures to try the estimate. Not CPWD DSR or a state SoR: replace them with your rates.",
        "currency": "₹",
        "rates": SAMPLE,
    },
    "blank": {
        "name": "My rates (start empty)",
        "note": "Every rate starts at 0. Type your rates, or load a CSV of code,rate.",
        "currency": "₹",
        "rates": {k: 0 for k in ITEMS},
    },
}

# Settings that live with the rates (overrides use the same keys)
EXTRA = {"contingency_pct": 3.0}


def rate_for(pack: str, overrides: dict[str, float], code: str) -> float:
    if code in overrides:
        return float(overrides[code])
    return float(PACKS.get(pack, PACKS["sample"])["rates"].get(code, 0))


def parse_csv(text: str) -> dict[str, float]:
    """code,rate lines (a header row and extra columns are fine)."""
    import csv
    import io

    out: dict[str, float] = {}
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 2:
            continue
        code = row[0].strip()
        try:
            rate = float(row[-1].replace(",", "").replace("₹", "").strip())
        except ValueError:
            continue  # header or notes
        if code in ITEMS or code in EXTRA:
            out[code] = rate
    return out
