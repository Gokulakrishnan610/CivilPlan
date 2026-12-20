# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Materials, style presets and lighting presets.

Floors get small procedural PBR textures (tiles, planks, granite, Kota stone) so the
house reads as a real home without shipping texture files. Texture size follows the
hardware profile (512 px on Lite, 1K Standard, 2K Pro+). ambientCG / Poly Haven
textures can replace any of these later by id.
"""

from __future__ import annotations

import io
import re
import zlib
from functools import lru_cache

import numpy as np
from PIL import Image

# ---- room kinds ------------------------------------------------------------------

ROOM_KINDS: list[tuple[str, re.Pattern]] = [
    ("toilet", re.compile(r"bath|toilet|\bwc\b|powder|wash ?room", re.I)),
    ("kitchen", re.compile(r"kitchen|pantry", re.I)),
    ("dining", re.compile(r"dining", re.I)),
    ("pooja", re.compile(r"pooja|puja|prayer|mandir", re.I)),
    ("study", re.compile(r"study|office|library", re.I)),
    ("utility", re.compile(r"utility|laundry|wash(?! ?room)", re.I)),
    ("balcony", re.compile(r"balcony|sit[- ]?out|verandah|terrace|deck|porch", re.I)),
    ("foyer", re.compile(r"foyer|lobby|entrance|passage|corridor", re.I)),
    ("store", re.compile(r"store|storage|wardrobe|dress", re.I)),
    ("bedroom", re.compile(r"bed|master|guest|kids|children", re.I)),
    ("living", re.compile(r"living|hall|drawing|family|lounge", re.I)),
]


def room_kind(name: str) -> str:
    for kind, rx in ROOM_KINDS:
        if rx.search(name or ""):
            return kind
    return "other"


# ---- surface materials -------------------------------------------------------------
# rgb 0-1, roughness, metallic, optional texture recipe

SURFACES: dict[str, dict] = {
    # floors
    "vitrified_ivory": {"name": "Vitrified tile, ivory 600×600", "rgb": (0.90, 0.87, 0.81), "rough": 0.35, "tex": ("tiles", 600)},
    "vitrified_grey": {"name": "Vitrified tile, grey 800×800", "rgb": (0.74, 0.74, 0.72), "rough": 0.35, "tex": ("tiles", 800)},
    "marble_white": {"name": "White marble", "rgb": (0.93, 0.92, 0.90), "rough": 0.22, "tex": ("marble", 1200)},
    "granite_black": {"name": "Black granite", "rgb": (0.16, 0.16, 0.17), "rough": 0.25, "tex": ("speckle", 600)},
    "kota_stone": {"name": "Kota stone", "rgb": (0.55, 0.60, 0.57), "rough": 0.55, "tex": ("kota", 600)},
    "red_oxide": {"name": "Red oxide floor", "rgb": (0.56, 0.22, 0.17), "rough": 0.45, "tex": ("cement", 2000)},
    "athangudi": {"name": "Athangudi tile", "rgb": (0.72, 0.55, 0.38), "rough": 0.4, "tex": ("athangudi", 300)},
    "wood_oak": {"name": "Oak laminate", "rgb": (0.66, 0.50, 0.34), "rough": 0.5, "tex": ("planks", 1200)},
    "wood_walnut": {"name": "Walnut laminate", "rgb": (0.40, 0.27, 0.18), "rough": 0.5, "tex": ("planks", 1200)},
    "antiskid_grey": {"name": "Anti-skid tile 300×300", "rgb": (0.70, 0.72, 0.73), "rough": 0.8, "tex": ("tiles", 300)},
    "antiskid_beige": {"name": "Anti-skid tile beige 300×300", "rgb": (0.80, 0.74, 0.64), "rough": 0.8, "tex": ("tiles", 300)},
    "cement": {"name": "Polished cement", "rgb": (0.66, 0.65, 0.62), "rough": 0.6, "tex": ("cement", 2000)},
    # paints
    "paint_white": {"name": "Paint, brilliant white", "rgb": (0.95, 0.95, 0.93), "rough": 0.9},
    "paint_ivory": {"name": "Paint, ivory", "rgb": (0.94, 0.91, 0.84), "rough": 0.9},
    "paint_sand": {"name": "Paint, sand", "rgb": (0.88, 0.81, 0.70), "rough": 0.9},
    "paint_sage": {"name": "Paint, sage green", "rgb": (0.74, 0.79, 0.70), "rough": 0.9},
    "paint_blue": {"name": "Paint, powder blue", "rgb": (0.76, 0.83, 0.88), "rough": 0.9},
    "paint_terracotta": {"name": "Paint, terracotta", "rgb": (0.80, 0.55, 0.42), "rough": 0.9},
    "paint_charcoal": {"name": "Paint, charcoal", "rgb": (0.30, 0.30, 0.31), "rough": 0.9},
    "paint_greige": {"name": "Paint, greige", "rgb": (0.80, 0.77, 0.72), "rough": 0.9},
    "tile_wall_white": {"name": "Wall tile, white glossy", "rgb": (0.93, 0.94, 0.95), "rough": 0.15, "tex": ("tiles", 300)},
}

FLOOR_CHOICES = [k for k, v in SURFACES.items() if not k.startswith("paint") and not k.startswith("tile_wall")]
PAINT_CHOICES = [k for k in SURFACES if k.startswith("paint") or k.startswith("tile_wall")]

# Furniture materials per style. Keys are what the asset builders use.
_BASE_OBJ = {
    "linen": ((0.94, 0.93, 0.90), 0.9, 0.0),
    "lampshade": ((0.96, 0.93, 0.85), 0.9, 0.0),
    "metal": ((0.55, 0.55, 0.56), 0.35, 1.0),
    "steel": ((0.80, 0.80, 0.82), 0.2, 1.0),
    "screen": ((0.03, 0.03, 0.04), 0.15, 0.0),
    "granite": ((0.13, 0.13, 0.14), 0.25, 0.0),
    "tile_wall": ((0.93, 0.94, 0.95), 0.15, 0.0),
    "appliance": ((0.86, 0.87, 0.88), 0.3, 0.3),
    "ceramic": ((0.97, 0.97, 0.97), 0.1, 0.0),
    "mirror": ((0.85, 0.88, 0.90), 0.03, 1.0),
    "glass": ((0.75, 0.86, 0.92), 0.05, 0.0),
    "brass": ((0.78, 0.60, 0.28), 0.3, 1.0),
    "pot": ((0.62, 0.36, 0.24), 0.8, 0.0),
    "leaf": ((0.22, 0.42, 0.20), 0.7, 0.0),
}

STYLES: dict[str, dict] = {
    "warm_modern": {
        "name": "Warm modern",
        "blurb": "Ivory walls, oak floors in bedrooms, vitrified tiles, walnut and oatmeal fabrics.",
        "floors": {"bedroom": "wood_oak", "living": "vitrified_ivory", "dining": "vitrified_ivory", "kitchen": "vitrified_ivory",
                   "toilet": "antiskid_beige", "utility": "antiskid_beige", "balcony": "antiskid_beige", "pooja": "marble_white",
                   "study": "wood_oak", "foyer": "vitrified_ivory", "store": "cement", "other": "vitrified_ivory"},
        "walls": {"default": "paint_ivory", "bedroom": "paint_sand", "toilet": "tile_wall_white", "kitchen": "paint_ivory"},
        "obj": {"wood": (0.42, 0.28, 0.18), "wood_dark": (0.25, 0.17, 0.11), "wood_light": (0.80, 0.68, 0.52),
                "fabric": (0.72, 0.66, 0.58), "cushion": (0.84, 0.79, 0.70)},
    },
    "classic_indian": {
        "name": "Classic Indian",
        "blurb": "Kota stone and Athangudi tiles, terracotta accents, teak furniture.",
        "floors": {"bedroom": "red_oxide", "living": "athangudi", "dining": "kota_stone", "kitchen": "kota_stone",
                   "toilet": "antiskid_grey", "utility": "kota_stone", "balcony": "kota_stone", "pooja": "marble_white",
                   "study": "red_oxide", "foyer": "athangudi", "store": "kota_stone", "other": "kota_stone"},
        "walls": {"default": "paint_ivory", "living": "paint_terracotta", "toilet": "tile_wall_white"},
        "obj": {"wood": (0.38, 0.22, 0.11), "wood_dark": (0.22, 0.12, 0.06), "wood_light": (0.55, 0.36, 0.20),
                "fabric": (0.62, 0.20, 0.18), "cushion": (0.86, 0.66, 0.30)},
    },
    "minimal_white": {
        "name": "Minimal white",
        "blurb": "White walls, white marble and pale grey, light ash furniture.",
        "floors": {"bedroom": "vitrified_grey", "living": "marble_white", "dining": "marble_white", "kitchen": "vitrified_grey",
                   "toilet": "antiskid_grey", "utility": "antiskid_grey", "balcony": "cement", "pooja": "marble_white",
                   "study": "vitrified_grey", "foyer": "marble_white", "store": "cement", "other": "marble_white"},
        "walls": {"default": "paint_white", "toilet": "tile_wall_white"},
        "obj": {"wood": (0.82, 0.75, 0.64), "wood_dark": (0.55, 0.50, 0.44), "wood_light": (0.92, 0.90, 0.86),
                "fabric": (0.86, 0.86, 0.84), "cushion": (0.93, 0.93, 0.91)},
    },
    "dark_contemporary": {
        "name": "Dark contemporary",
        "blurb": "Charcoal feature walls, black granite, walnut and deep green velvet.",
        "floors": {"bedroom": "wood_walnut", "living": "vitrified_grey", "dining": "vitrified_grey", "kitchen": "granite_black",
                   "toilet": "antiskid_grey", "utility": "antiskid_grey", "balcony": "cement", "pooja": "marble_white",
                   "study": "wood_walnut", "foyer": "vitrified_grey", "store": "cement", "other": "vitrified_grey"},
        "walls": {"default": "paint_greige", "living": "paint_charcoal", "bedroom": "paint_sage", "toilet": "tile_wall_white"},
        "obj": {"wood": (0.30, 0.20, 0.13), "wood_dark": (0.12, 0.09, 0.07), "wood_light": (0.45, 0.33, 0.24),
                "fabric": (0.16, 0.30, 0.25), "cushion": (0.70, 0.62, 0.48)},
    },
}

# Outside looks. colours are (rgb, roughness); roof: "flat" (slab + parapet) or "hip" (sloped tiles).
FACADES: dict[str, dict] = {
    "modern": {"name": "Modern box", "blurb": "White and grey render, tall parapet, black window frames, no sunshades.",
               "wall": ((0.95, 0.95, 0.94), 0.85), "accent": ((0.30, 0.31, 0.33), 0.8), "frame": ((0.08, 0.08, 0.09), 0.4),
               "roof": "flat", "parapet": 1000, "chajja": False, "pillars": False},
    "contemporary_indian": {"name": "Contemporary Indian", "blurb": "Cream walls, terracotta band, concrete sunshades over every window.",
                            "wall": ((0.93, 0.80, 0.60), 0.85), "accent": ((0.66, 0.30, 0.18), 0.8),
                            "frame": ((0.42, 0.27, 0.16), 0.55), "roof": "flat", "parapet": 900, "chajja": True,
                            "pillars": False},
    "kerala": {"name": "Kerala sloped roof", "blurb": "White lime walls under a deep hipped roof of clay tiles, timber frames, pillared sit-out.",
               "wall": ((0.95, 0.94, 0.90), 0.9), "accent": ((0.30, 0.22, 0.16), 0.7), "frame": ((0.33, 0.20, 0.11), 0.6),
               "roof": "hip", "roof_color": ((0.62, 0.27, 0.17), 0.75), "pitch": 32, "overhang": 900, "parapet": 0,
               "chajja": False, "pillars": True},
    "chettinad": {"name": "Chettinad", "blurb": "Ivory lime walls, red-oxide plinth, round pillars at the sit-out, heavy parapet.",
                  "wall": ((0.96, 0.88, 0.62), 0.85), "accent": ((0.55, 0.18, 0.13), 0.6), "frame": ((0.25, 0.30, 0.22), 0.5),
                  "roof": "flat", "parapet": 1100, "chajja": True, "pillars": True},
    "minimal": {"name": "Minimal", "blurb": "Pale grey and white, slim parapet, frameless look.",
                "wall": ((0.70, 0.72, 0.74), 0.8), "accent": ((0.92, 0.92, 0.92), 0.8), "frame": ((0.72, 0.73, 0.74), 0.3),
                "roof": "flat", "parapet": 600, "chajja": False, "pillars": False},
}


LIGHTING: dict[str, dict] = {
    "day": {"name": "Day", "sun_elev": 50, "sun_azim": 135, "sun_color": (1.0, 0.97, 0.92), "sun_strength": 4.0,
            "sky": (0.62, 0.75, 0.92), "sky_strength": 0.55, "interior": 0.0, "lamp_color": (1.0, 0.85, 0.65)},
    "golden": {"name": "Golden hour", "sun_elev": 12, "sun_azim": 250, "sun_color": (1.0, 0.70, 0.42), "sun_strength": 3.5,
               "sky": (0.85, 0.62, 0.48), "sky_strength": 0.6, "interior": 0.35, "lamp_color": (1.0, 0.80, 0.55)},
    "night": {"name": "Night (lights on)", "sun_elev": -10, "sun_azim": 0, "sun_color": (0.5, 0.6, 1.0), "sun_strength": 0.0,
              "sky": (0.05, 0.07, 0.12), "sky_strength": 0.15, "interior": 1.0, "lamp_color": (1.0, 0.82, 0.60)},
}


def style(style_id: str) -> dict:
    return STYLES.get(style_id) or STYLES["warm_modern"]


def object_material(style_id: str, key: str) -> tuple[tuple[float, float, float], float, float]:
    """(rgb, roughness, metallic) for a furniture material key."""
    st = style(style_id)
    if key in st["obj"]:
        rough = 0.85 if key in ("fabric", "cushion") else 0.55
        return st["obj"][key], rough, 0.0
    return _BASE_OBJ.get(key, ((0.7, 0.7, 0.7), 0.7, 0.0))


def floor_for(style_id: str, kind: str) -> str:
    st = style(style_id)
    return st["floors"].get(kind) or st["floors"]["other"]


def walls_for(style_id: str, kind: str) -> str:
    st = style(style_id)
    return st["walls"].get(kind) or st["walls"]["default"]


# ---- procedural textures ------------------------------------------------------------


def _noise(px: int, scale: int, rng) -> np.ndarray:
    """Smooth value noise in [0, 1]."""
    g = rng.random((scale + 1, scale + 1))
    img = Image.fromarray((g * 255).astype(np.uint8)).resize((px, px), Image.BICUBIC)
    return np.asarray(img, dtype=np.float32) / 255.0


@lru_cache(maxsize=64)
def texture_png(surface_id: str, px: int) -> tuple[bytes, float] | None:
    """(PNG bytes, metres covered by one texture repeat) or None for flat colours."""
    spec = SURFACES.get(surface_id)
    if not spec or "tex" not in spec:
        return None
    kind, unit_mm = spec["tex"]
    rng = np.random.default_rng(zlib.crc32(surface_id.encode()))  # same texture every run
    base = np.array(spec["rgb"], dtype=np.float32)
    img = np.ones((px, px, 3), dtype=np.float32) * base
    yy, xx = np.mgrid[0:px, 0:px]

    if kind in ("tiles", "athangudi"):
        n = 2  # tiles per repeat side
        cell = px // n
        grout = max(1, px // 300)
        for i in range(n):
            for j in range(n):
                img[i * cell:(i + 1) * cell, j * cell:(j + 1) * cell] *= 1 + rng.uniform(-0.035, 0.035)
        img *= (0.97 + 0.06 * _noise(px, 24, rng))[..., None]
        if kind == "athangudi":
            # simple four-petal motif per tile
            for i in range(n):
                for j in range(n):
                    cy, cx = (i + 0.5) * cell, (j + 0.5) * cell
                    r = np.hypot(yy - cy, xx - cx) / cell
                    a = np.arctan2(yy - cy, xx - cx)
                    petal = (r < 0.32 + 0.1 * np.cos(4 * a)) & (r > 0.08)
                    img[petal] = img[petal] * 0.55 + np.array([0.55, 0.12, 0.10]) * 0.45
                    ring = (r > 0.44) & (r < 0.47)
                    img[ring] = np.array([0.25, 0.32, 0.28])
        line = ((xx % cell) < grout) | ((yy % cell) < grout)
        img[line] = base * 0.72
        n_rep = n
        unit_m = unit_mm * n_rep / 1000
    elif kind == "planks":
        rows = 6
        ph = px // rows
        for r in range(rows):
            shift = int(rng.uniform(0, px))
            tone = 1 + rng.uniform(-0.08, 0.08)
            band = img[r * ph:(r + 1) * ph]
            grain = 0.9 + 0.2 * _noise(px, 6, rng)[: band.shape[0], :]
            streak = 0.96 + 0.08 * np.sin((xx[: band.shape[0]] / px) * 40 + _noise(px, 4, rng)[: band.shape[0], :] * 6)
            band *= (tone * grain * streak)[..., None]
            band[:, (shift % px):(shift % px) + max(1, px // 400)] *= 0.7
            band[: max(1, px // 400)] *= 0.7
        unit_m = unit_mm / 1000 * 1.5
    elif kind == "speckle":
        img *= (0.85 + 0.3 * rng.random((px, px)))[..., None]
        flecks = rng.random((px, px)) > 0.985
        img[flecks] = np.array([0.75, 0.73, 0.70])
        unit_m = unit_mm / 1000
    elif kind == "kota":
        n = 2
        cell = px // n
        tex = 0.9 + 0.2 * _noise(px, 10, rng)
        img *= tex[..., None]
        for i in range(n):
            for j in range(n):
                img[i * cell:(i + 1) * cell, j * cell:(j + 1) * cell] *= 1 + rng.uniform(-0.07, 0.07)
        line = ((xx % cell) < 1) | ((yy % cell) < 1)
        img[line] *= 0.8
        unit_m = unit_mm * n / 1000
    elif kind == "marble":
        v = _noise(px, 5, rng) * 6 + xx / px * 3
        vein = np.abs(np.sin(v * np.pi)) ** 18
        img = img * (1 - 0.35 * vein[..., None]) + np.array([0.55, 0.55, 0.58]) * 0.35 * vein[..., None]
        unit_m = unit_mm / 1000
    else:  # cement
        img *= (0.92 + 0.12 * _noise(px, 16, rng) + 0.04 * rng.random((px, px)))[..., None]
        unit_m = unit_mm / 1000

    out = Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8))
    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=True)
    return buf.getvalue(), unit_m


def catalogue() -> dict:
    return {
        "styles": [{"id": k, "name": v["name"], "blurb": v["blurb"]} for k, v in STYLES.items()],
        "lighting": [{"id": k, "name": v["name"]} for k, v in LIGHTING.items()],
        "floors": [{"id": k, "name": SURFACES[k]["name"], "rgb": SURFACES[k]["rgb"]} for k in FLOOR_CHOICES],
        "paints": [{"id": k, "name": SURFACES[k]["name"], "rgb": SURFACES[k]["rgb"]} for k in PAINT_CHOICES],
    }
