# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""CivilPlan core asset pack: parametric furniture built from simple solids.

Why procedural first: it ships with the app (our own CC0 work, no download, no
licence risk), every item can be resized exactly to the plan, and it stays
light enough for the Lite/Standard profiles. Higher-quality models from Poly
Haven / Kenney / Quaternius (CC0) or the user's own GLBs can replace any asset
by id: drop `<asset id>.glb` into the user asset folder (see `override_path`).

Local frame of every asset: millimetres, x = width, y = depth, z = up, origin at
the footprint centre on the floor. The FRONT faces +y (the back sits at -depth/2).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np
import trimesh

Part = tuple[str, trimesh.Trimesh, str]  # (part name, mesh in mm, material key)


@dataclass(frozen=True)
class Asset:
    id: str
    name: str
    category: str
    room_types: tuple[str, ...]
    size: tuple[float, float, float]  # default w, d, h in mm
    build: Callable[[float, float, float, int], list[Part]]
    resizable: bool = False  # width can be changed freely (counters, wardrobes)
    tall: bool = False  # blocks windows
    tags: tuple[str, ...] = field(default_factory=tuple)

    def manifest(self) -> dict:
        """§11.7 manifest record."""
        return {
            "id": self.id,
            "name": self.name,
            "source": "civilplan-core",
            "licence": "CC0-1.0",
            "attribution": None,
            "category": self.category,
            "room_types": list(self.room_types),
            "real_size_mm": list(self.size),
            "resizable": self.resizable,
            "lods": {"low": {"segments": 8}, "mid": {"segments": 16}, "high": {"segments": 24}},
            "tags": list(self.tags),
        }


# ---- solid helpers (mm, z-up) --------------------------------------------------


def B(x0, x1, y0, y1, z0, z1) -> trimesh.Trimesh:
    m = trimesh.creation.box(extents=[max(x1 - x0, 1), max(y1 - y0, 1), max(z1 - z0, 1)])
    m.apply_translation([(x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2])
    return m


def C(cx, cy, r, z0, z1, seg) -> trimesh.Trimesh:
    m = trimesh.creation.cylinder(radius=r, height=max(z1 - z0, 1), sections=seg)
    m.apply_translation([cx, cy, (z0 + z1) / 2])
    return m


def S(cx, cy, cz, r, seg) -> trimesh.Trimesh:
    m = trimesh.creation.icosphere(subdivisions=1 if seg <= 8 else 2, radius=r)
    m.apply_translation([cx, cy, cz])
    return m


def legs(W, D, h, inset, t, mat, seg, round_=False):
    out = []
    for i, (sx, sy) in enumerate([(-1, -1), (1, -1), (1, 1), (-1, 1)]):
        x, y = sx * (W / 2 - inset), sy * (D / 2 - inset)
        m = C(x, y, t / 2, 0, h, seg) if round_ else B(x - t / 2, x + t / 2, y - t / 2, y + t / 2, 0, h)
        out.append((f"leg{i}", m, mat))
    return out


# ---- builders -----------------------------------------------------------------


def bed(W, D, H, seg):
    base_h, mat_h = 300, 220
    parts = [
        ("base", B(-W / 2, W / 2, -D / 2 + 60, D / 2, 80, base_h), "wood"),
        ("mattress", B(-W / 2 + 30, W / 2 - 30, -D / 2 + 90, D / 2 - 30, base_h, base_h + mat_h), "linen"),
        ("headboard", B(-W / 2, W / 2, -D / 2, -D / 2 + 60, 80, H), "wood"),
        ("throw", B(-W / 2 + 20, W / 2 - 20, D / 2 - 650, D / 2 - 20, base_h + mat_h, base_h + mat_h + 25), "fabric"),
    ]
    n = 2 if W >= 1400 else 1
    pw = (W - 120 - (n - 1) * 60) / n
    for i in range(n):
        x0 = -W / 2 + 60 + i * (pw + 60)
        parts.append((f"pillow{i}", B(x0, x0 + pw, -D / 2 + 110, -D / 2 + 470, base_h + mat_h, base_h + mat_h + 130), "linen"))
    parts += [(n_, m, "wood") for n_, m, _ in legs(W, D, 80, 60, 60, "wood", seg)]
    return parts


def side_table(W, D, H, seg):
    return [
        ("body", B(-W / 2, W / 2, -D / 2, D / 2, 120, H), "wood"),
        ("drawer", B(-W / 2 + 30, W / 2 - 30, D / 2 - 2, D / 2 + 8, H - 180, H - 40), "wood_dark"),
        ("lamp_base", C(0, -D / 8, 60, H, H + 260, seg), "metal"),
        ("lamp_shade", C(0, -D / 8, 120, H + 260, H + 420, seg), "lampshade"),
    ] + legs(W, D, 120, 30, 30, "wood_dark", seg)


def wardrobe(W, D, H, seg):
    parts = [("body", B(-W / 2, W / 2, -D / 2, D / 2 - 20, 0, H), "wood")]
    doors = max(2, round(W / 500))
    dw = W / doors
    for i in range(doors):
        x0 = -W / 2 + i * dw
        parts.append((f"door{i}", B(x0 + 4, x0 + dw - 4, D / 2 - 20, D / 2, 40, H - 20), "wood_light"))
        hx = x0 + dw - 60 if i % 2 == 0 else x0 + 60
        parts.append((f"handle{i}", B(hx - 8, hx + 8, D / 2, D / 2 + 25, H / 2 - 150, H / 2 + 150), "metal"))
    return parts


def desk(W, D, H, seg):
    return [
        ("top", B(-W / 2, W / 2, -D / 2, D / 2, H - 30, H), "wood_light"),
        ("drawers", B(W / 2 - 420, W / 2 - 20, -D / 2 + 20, D / 2 - 20, 0, H - 30), "wood"),
        ("leg", B(-W / 2 + 20, -W / 2 + 60, -D / 2 + 20, D / 2 - 20, 0, H - 30), "wood"),
        ("laptop", B(-120, 180, -40, 180, H, H + 18), "metal"),
        # chair in front
        ("chair_seat", B(-230, 230, D / 2 + 150, D / 2 + 600, 430, 480), "fabric"),
        ("chair_back", B(-220, 220, D / 2 + 560, D / 2 + 600, 480, 900), "fabric"),
        ("chair_post", C(0, D / 2 + 375, 30, 60, 430, seg), "metal"),
        ("chair_base", C(0, D / 2 + 375, 260, 0, 60, seg), "metal"),
    ]


def sofa(W, D, H, seg):
    arm = 180
    seat_h = 430
    parts = [
        ("base", B(-W / 2, W / 2, -D / 2, D / 2, 80, seat_h - 120), "fabric"),
        ("back", B(-W / 2, W / 2, -D / 2, -D / 2 + 220, seat_h - 120, H), "fabric"),
        ("arm_l", B(-W / 2, -W / 2 + arm, -D / 2, D / 2, seat_h - 120, 640), "fabric"),
        ("arm_r", B(W / 2 - arm, W / 2, -D / 2, D / 2, seat_h - 120, 640), "fabric"),
    ]
    n = max(1, round((W - 2 * arm) / 650))
    cw = (W - 2 * arm) / n
    for i in range(n):
        x0 = -W / 2 + arm + i * cw
        parts.append((f"cushion{i}", B(x0 + 8, x0 + cw - 8, -D / 2 + 230, D / 2 - 20, seat_h - 120, seat_h), "cushion"))
        parts.append((f"back_cushion{i}", B(x0 + 20, x0 + cw - 20, -D / 2 + 200, -D / 2 + 360, seat_h, H - 60), "cushion"))
    parts += [(n_, m, "wood_dark") for n_, m, _ in legs(W, D, 80, 60, 50, "wood_dark", seg)]
    return parts


def coffee_table(W, D, H, seg):
    return [
        ("top", B(-W / 2, W / 2, -D / 2, D / 2, H - 40, H), "wood_light"),
        ("shelf", B(-W / 2 + 40, W / 2 - 40, -D / 2 + 40, D / 2 - 40, 120, 140), "wood"),
        ("bowl", C(W / 5, 0, 110, H, H + 60, seg), "ceramic"),
    ] + legs(W, D, H - 40, 40, 40, "wood", seg)


def tv_unit(W, D, H, seg):
    tv_w = min(W - 200, 1450)
    tv_h = tv_w * 9 / 16
    return [
        ("cabinet", B(-W / 2, W / 2, -D / 2, D / 2, 100, H), "wood"),
        ("fronts", B(-W / 2 + 20, W / 2 - 20, D / 2 - 2, D / 2 + 6, 130, H - 30), "wood_light"),
        ("tv_stand", B(-150, 150, -60, 60, H, H + 30), "metal"),
        ("tv_neck", B(-30, 30, -40, -10, H + 30, H + 120), "metal"),
        ("tv", B(-tv_w / 2, tv_w / 2, -50, -20, H + 100, H + 100 + tv_h), "screen"),
    ]


def dining_set(W, D, H, seg):
    """Table with chairs around it. W×D is the whole set footprint."""
    tw, td = W - 500, D - 900
    parts = [("top", B(-tw / 2, tw / 2, -td / 2, td / 2, 720, 750), "wood")]
    parts += legs(tw, td, 720, 60, 60, "wood_dark", seg)
    per_side = max(1, round(tw / 650))
    k = 0

    def chair(cx, cy, facing):  # facing +1 = towards +y
        nonlocal k
        y_back = cy - facing * 210
        parts.extend([
            (f"chair{k}_seat", B(cx - 210, cx + 210, cy - 210, cy + 210, 430, 470), "fabric"),
            (f"chair{k}_back", B(cx - 200, cx + 200, min(y_back, y_back - facing * 40), max(y_back, y_back - facing * 40), 470, 900), "wood"),
            *[(f"chair{k}_{n_}", m, "wood_dark") for n_, m, _ in legs(400, 400, 430, 10, 35, "wood_dark", seg)],
        ])
        # move the legs we just added under this chair
        for j in range(4):
            parts[-4 + j][1].apply_translation([cx, cy, 0])
        k += 1

    for i in range(per_side):
        cx = -tw / 2 + (i + 0.5) * tw / per_side
        chair(cx, -td / 2 - 200, +1)
        chair(cx, td / 2 + 200, -1)
    if W >= 1700:
        for sx in (-1, 1):
            cx, cy = sx * (tw / 2 + 200), 0
            parts.extend([
                (f"chair{k}_seat", B(cx - 210, cx + 210, cy - 210, cy + 210, 430, 470), "fabric"),
                (f"chair{k}_back", B(cx + sx * 170, cx + sx * 210, cy - 200, cy + 200, 470, 900), "wood"),
            ])
            k += 1
    return parts


def counter(W, D, H, seg, feature: str = ""):
    parts = [
        ("cabinets", B(-W / 2, W / 2, -D / 2, D / 2 - 30, 100, H - 40), "wood_light"),
        ("plinth", B(-W / 2, W / 2, -D / 2, D / 2 - 80, 0, 100), "wood_dark"),
        ("top", B(-W / 2, W / 2, -D / 2, D / 2 + 10, H - 40, H), "granite"),
        ("backsplash", B(-W / 2, W / 2, -D / 2, -D / 2 + 15, H, H + 600), "tile_wall"),
        ("wall_cabinets", B(-W / 2, W / 2, -D / 2, -D / 2 + 350, H + 650, H + 1350), "wood_light"),
    ]
    nd = max(1, round(W / 600))
    for i in range(nd):
        x = -W / 2 + (i + 0.5) * W / nd
        parts.append((f"handle{i}", B(x - 80, x + 80, D / 2 - 30, D / 2 - 10, H - 120, H - 105), "metal"))
    if feature == "sink":
        parts += [
            ("sink", B(-380, 380, -D / 2 + 120, D / 2 - 90, H - 4, H + 2), "steel"),
            ("tap", C(0, -D / 2 + 70, 18, H, H + 320, seg), "steel"),
        ]
    if feature == "hob":
        parts.append(("hob", B(-350, 350, -D / 2 + 80, D / 2 - 60, H, H + 15), "screen"))
        for i, (bx, by) in enumerate([(-170, -80), (170, -80), (-170, 120), (170, 120)]):
            parts.append((f"burner{i}", C(bx, by, 70, H + 15, H + 30, seg), "metal"))
        parts.append(("chimney", B(-380, 380, -D / 2, -D / 2 + 450, H + 650, H + 800), "steel"))
        parts.append(("chimney_duct", B(-130, 130, -D / 2, -D / 2 + 250, H + 800, H + 1500), "steel"))
    return parts


def fridge(W, D, H, seg):
    return [
        ("body", B(-W / 2, W / 2, -D / 2, D / 2, 0, H), "appliance"),
        ("split", B(-W / 2 + 10, W / 2 - 10, D / 2, D / 2 + 4, H * 0.62, H * 0.62 + 10), "metal"),
        ("handle", B(W / 2 - 80, W / 2 - 60, D / 2, D / 2 + 40, H * 0.35, H * 0.58), "metal"),
    ]


def wc(W, D, H, seg):
    return [
        ("cistern", B(-W / 2, W / 2, -D / 2, -D / 2 + 180, 380, H), "ceramic"),
        ("bowl", C(0, 40, W / 2 - 10, 0, 380, seg), "ceramic"),
        ("seat", C(0, 40, W / 2, 380, 400, seg), "ceramic"),
    ]


def basin(W, D, H, seg):
    return [
        ("vanity", B(-W / 2, W / 2, -D / 2, D / 2, 150, H - 50), "wood_light"),
        ("top", B(-W / 2, W / 2, -D / 2, D / 2, H - 50, H), "ceramic"),
        ("bowl", C(0, 20, min(W, D) / 2 - 60, H - 10, H + 5, seg), "steel"),
        ("tap", C(0, -D / 2 + 50, 15, H, H + 220, seg), "steel"),
        ("mirror", B(-W / 2 + 20, W / 2 - 20, -D / 2, -D / 2 + 10, H + 350, H + 1100), "mirror"),
    ]


def shower(W, D, H, seg):
    return [
        ("tray", B(-W / 2, W / 2, -D / 2, D / 2, 0, 40), "ceramic"),
        ("glass_front", B(-W / 2, W / 2, D / 2 - 10, D / 2, 40, H), "glass"),
        ("rail", C(W / 2 - 120, -D / 2 + 40, 15, 900, H - 100, seg), "steel"),
        ("head", C(W / 2 - 120, -D / 2 + 140, 90, H - 120, H - 100, seg), "steel"),
    ]


def bathtub(W, D, H, seg):
    return [
        ("shell", B(-W / 2, W / 2, -D / 2, D / 2, 0, H), "ceramic"),
        ("water", B(-W / 2 + 70, W / 2 - 70, -D / 2 + 70, D / 2 - 70, H - 160, H - 150), "glass"),
        ("tap", C(-W / 2 + 120, 0, 18, H, H + 180, seg), "steel"),
    ]


def washer(W, D, H, seg):
    return [
        ("body", B(-W / 2, W / 2, -D / 2, D / 2, 0, H), "appliance"),
        ("door", C(0, D / 2, 200, H / 2 - 220, H / 2 + 180, seg), "screen"),
    ]


def pooja(W, D, H, seg):
    return [
        ("base", B(-W / 2, W / 2, -D / 2, D / 2, 0, 750), "wood"),
        ("back", B(-W / 2, W / 2, -D / 2, -D / 2 + 40, 750, H), "wood"),
        ("side_l", B(-W / 2, -W / 2 + 50, -D / 2, D / 2, 750, H), "wood"),
        ("side_r", B(W / 2 - 50, W / 2, -D / 2, D / 2, 750, H), "wood"),
        ("top", B(-W / 2 - 40, W / 2 + 40, -D / 2, D / 2 + 40, H, H + 120), "brass"),
        ("shelf", B(-W / 2 + 50, W / 2 - 50, -D / 2 + 40, D / 2, 1150, 1180), "wood"),
        ("lamp", C(0, D / 4, 50, 750, 830, seg), "brass"),
    ]


def bookshelf(W, D, H, seg):
    parts = [("frame_l", B(-W / 2, -W / 2 + 25, -D / 2, D / 2, 0, H), "wood"),
             ("frame_r", B(W / 2 - 25, W / 2, -D / 2, D / 2, 0, H), "wood"),
             ("back", B(-W / 2, W / 2, -D / 2, -D / 2 + 10, 0, H), "wood_dark")]
    shelves = 5
    rng = np.random.default_rng(7)
    for i in range(shelves + 1):
        z = i * (H - 25) / shelves
        parts.append((f"shelf{i}", B(-W / 2, W / 2, -D / 2, D / 2, z, z + 25), "wood"))
        if i < shelves:
            x = -W / 2 + 40
            j = 0
            while x < W / 2 - 80:
                bw = float(rng.uniform(25, 55))
                bh = float(rng.uniform(180, 280))
                parts.append((f"book{i}_{j}", B(x, x + bw, -D / 2 + 30, D / 2 - 40, z + 25, z + 25 + bh),
                              ["fabric", "cushion", "wood_light", "linen"][j % 4]))
                x += bw + 6
                j += 1
    return parts


def plant(W, D, H, seg):
    r = min(W, D) / 2
    return [
        ("pot", C(0, 0, r * 0.55, 0, H * 0.3, seg), "pot"),
        ("stem", C(0, 0, 18, H * 0.3, H * 0.75, seg), "leaf"),
        ("leaves_a", S(0, 0, H * 0.72, r * 0.85, seg), "leaf"),
        ("leaves_b", S(r * 0.3, -r * 0.2, H * 0.88, r * 0.6, seg), "leaf"),
    ]


def shoe_rack(W, D, H, seg):
    return [("body", B(-W / 2, W / 2, -D / 2, D / 2, 0, H), "wood"),
            ("top", B(-W / 2 - 10, W / 2 + 10, -D / 2 - 10, D / 2 + 10, H, H + 25), "wood_light")]


def armchair(W, D, H, seg):
    return sofa(W, D, H, seg)


def _f(builder, feature):
    return lambda W, D, H, seg: builder(W, D, H, seg, feature)


ASSETS: dict[str, Asset] = {a.id: a for a in [
    Asset("bed_double", "Double bed (queen)", "bed", ("bedroom",), (1650, 2150, 1050), bed, tags=("sleep",)),
    Asset("bed_single", "Single bed", "bed", ("bedroom",), (1000, 2100, 950), bed, tags=("sleep",)),
    Asset("side_table", "Bedside table with lamp", "table", ("bedroom",), (450, 400, 500), side_table),
    Asset("wardrobe", "Wardrobe", "storage", ("bedroom",), (1800, 600, 2100), wardrobe, resizable=True, tall=True),
    Asset("study_desk", "Study desk with chair", "table", ("bedroom", "study"), (1200, 600, 750), desk),
    Asset("sofa_3", "Three-seater sofa", "seating", ("living",), (2100, 900, 850), sofa),
    Asset("sofa_2", "Two-seater sofa", "seating", ("living",), (1500, 880, 850), sofa),
    Asset("armchair", "Armchair", "seating", ("living", "bedroom"), (850, 850, 850), armchair),
    Asset("coffee_table", "Coffee table", "table", ("living",), (1100, 550, 420), coffee_table),
    Asset("tv_unit", "TV unit with TV", "storage", ("living", "bedroom"), (1800, 420, 500), tv_unit, resizable=True),
    Asset("dining_6", "Dining set, 6 seats", "dining", ("dining", "living", "kitchen"), (2300, 1800, 900), dining_set),
    Asset("dining_4", "Dining set, 4 seats", "dining", ("dining", "living", "kitchen"), (1700, 1700, 900), dining_set),
    Asset("counter_sink", "Kitchen counter with sink", "kitchen", ("kitchen",), (1200, 600, 850), _f(counter, "sink"), resizable=True, tall=True),
    Asset("counter_hob", "Kitchen counter with hob and chimney", "kitchen", ("kitchen",), (1200, 600, 850), _f(counter, "hob"), resizable=True, tall=True),
    Asset("counter", "Kitchen counter", "kitchen", ("kitchen",), (1200, 600, 850), _f(counter, ""), resizable=True, tall=True),
    Asset("fridge", "Refrigerator", "appliance", ("kitchen", "dining"), (700, 700, 1800), fridge, tall=True),
    Asset("wc", "WC (European)", "sanitary", ("toilet",), (400, 680, 780), wc),
    Asset("basin", "Wash basin with vanity and mirror", "sanitary", ("toilet", "utility"), (600, 450, 850), basin),
    Asset("shower", "Shower tray with glass", "sanitary", ("toilet",), (900, 900, 2000), shower, tall=True),
    Asset("bathtub", "Bathtub", "sanitary", ("toilet",), (1700, 750, 550), bathtub),
    Asset("washing_machine", "Washing machine", "appliance", ("utility", "toilet", "balcony"), (600, 600, 850), washer),
    Asset("pooja_unit", "Pooja unit", "storage", ("pooja", "living", "dining"), (900, 450, 1800), pooja, tall=True),
    Asset("bookshelf", "Bookshelf", "storage", ("study", "living"), (900, 350, 1800), bookshelf, resizable=True, tall=True),
    Asset("plant", "Indoor plant", "decor", ("living", "balcony", "dining", "bedroom"), (450, 450, 1200), plant),
    Asset("shoe_rack", "Shoe rack", "storage", ("living", "foyer"), (900, 350, 900), shoe_rack, resizable=True),
]}


def catalogue() -> list[dict]:
    return [a.manifest() for a in ASSETS.values()]


def build_parts(asset_id: str, size: tuple[float, float, float], segments: int = 16) -> list[Part]:
    a = ASSETS[asset_id]
    W, D, H = size
    return a.build(W, D, H, segments)
