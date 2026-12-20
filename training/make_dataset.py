# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Build the plan-reading dataset (runs on the Mac; needs the CivilPlan engine).

    cd training && ../engine/.venv/bin/python make_dataset.py --houses 500 --workers 4

Houses come from CivilPlan's plan generator, so every wall, door, window and stair is known exactly.
Each floor is drawn in random drafting styles; the image and its label mask share one mapping, so they
can't drift apart. Photo effects (angle, shadow, blur, JPEG) are added later, during training.

Output: data/{train,val}/images/*.webp and data/{train,val}/masks/*.png.
Mask values: 0 background, 1 wall, 2 door, 3 window, 4 stair.
"""

from __future__ import annotations

import argparse
import math
import random
import sys
from multiprocessing import Pool
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "engine"))

FACINGS = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"]
WALL, DOOR, WINDOW, STAIR = 1, 2, 3, 4
SS = 2  # draw at twice the size, then shrink: smooth lines
_F = "/System/Library/Fonts/"
PRINT_FONTS = [_F + "Helvetica.ttc"] + [f"{_F}Supplemental/{n}" for n in (
    "Arial.ttf", "Arial Narrow.ttf", "Courier New.ttf", "DIN Condensed Bold.ttf", "Georgia.ttf", "Arial Bold.ttf")]
HAND_FONTS = [_F + "Noteworthy.ttc"] + [f"{_F}Supplemental/{n}" for n in (
    "Bradley Hand Bold.ttf", "ChalkboardSE.ttc", "Comic Sans MS.ttf")]


def random_brief(rng: random.Random):
    from civilplan_engine.design.generate import FT, Brief

    w = rng.choice([25, 30, 30, 35, 40, 40, 45, 50, 60])
    d = rng.choice([40, 45, 50, 60, 60, 70, 80])
    if d < w:
        w, d = d, w
    return Brief(plot_w=w * FT, plot_d=d * FT, facing=rng.choice(FACINGS), bhk=rng.choice([1, 2, 2, 3, 3, 4]),
                 floors=rng.choice([1, 2, 2]), vastu=rng.random() < 0.6, parking=rng.random() < 0.6,
                 pooja=rng.random() < 0.6, study=rng.random() < 0.3)


def ftin(mm):
    i = round(mm / 25.4)
    return f"{i // 12}'{i % 12}\""


class Sheet:
    """One drawing of one floor, with its label mask."""

    def __init__(self, v, rng: random.Random):
        self.v, self.rng = v, rng
        self.hand = rng.random() < 0.3
        r = rng.random()
        if self.hand:
            self.wall_look = rng.choice(["single", "single", "outline", "solid"])
        else:
            self.wall_look = "outline" if r < 0.35 else "solid" if r < 0.65 else "grey" if r < 0.8 else "hatch"
        self.wobble = rng.uniform(0.6, 1.8) if self.hand else 0.0
        # colours
        c = rng.random()
        if c < 0.06:  # blueprint
            self.paper, self.ink = (28, rng.randint(50, 80), rng.randint(100, 150)), (235, 240, 250)
        else:
            p = rng.randint(238, 255)
            self.paper = (p, p, max(215, p - rng.choice([0, 0, 0, 8, 20])))
            k = rng.randint(30, 100) if self.hand else rng.randint(0, 50)
            self.ink = (k, k, k) if rng.random() < 0.85 else (20, 30, rng.randint(100, 170))
        coloured = c > 0.75 and not self.hand
        mix = lambda t: tuple(int(a + (b - a) * t) for a, b in zip(self.ink, self.paper))  # noqa: E731
        self.light = mix(rng.uniform(0.3, 0.7))
        self.grey = mix(rng.uniform(0.25, 0.75))
        bright = lambda: tuple(rng.randint(0, 210) for _ in range(3))  # noqa: E731
        self.col = {k: (bright() if coloured else self.ink) for k in ("wall", "door", "window", "stair", "text", "dim")}
        self.col["furn"] = bright() if coloured else (self.ink if rng.random() < 0.6 else self.light)
        # plan (mm) → pixels: quarter turn, mirror, sometimes a slant, then fit to the sheet
        a = rng.randrange(4) * math.pi / 2
        A = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
        if rng.random() < 0.5:
            A = A @ np.diag([-1.0, 1.0])
        if rng.random() < 0.12:
            A = np.array([[1, rng.uniform(-0.3, 0.3)], [0, 1.0]]) @ A
        A = np.diag([1.0, -1.0]) @ A
        ends = np.array([p for w in v.walls for p in (w.start, w.end)]) @ A.T
        lo, hi = ends.min(0) - 400, ends.max(0) + 400
        self.long = rng.randint(1200, 1900)
        m = [rng.uniform(0.05, 0.16) * self.long for _ in range(4)]
        self.k = (self.long - max(m[0] + m[2], m[1] + m[3])) / max(hi - lo)  # px per mm
        self.A, self.t = A * self.k, np.array([m[0], m[1]]) - lo * self.k
        self.W = int((hi - lo)[0] * self.k + m[0] + m[2])
        self.H = int((hi - lo)[1] * self.k + m[1] + m[3])
        self.box = (m[0], m[1], self.W - m[2], self.H - m[3])
        self.img = Image.new("RGB", (self.W * SS, self.H * SS), self.paper)
        self.g = ImageDraw.Draw(self.img)
        self.mask = Image.new("L", (self.W, self.H), 0)
        self.m = ImageDraw.Draw(self.mask)
        self.thin = rng.uniform(1.0, 2.0) * (1.5 if self.hand else 1)
        self.thick = self.thin * rng.uniform(1.0, 2.0)
        self.fpath = next((f for f in rng.sample(HAND_FONTS if self.hand else PRINT_FONTS, 4) if Path(f).exists()), None)

    # -- primitives --
    def P(self, p):
        q = self.A @ np.asarray(p, float) + self.t
        return float(q[0]), float(q[1])

    def line_px(self, pts, col, w):
        if self.wobble and len(pts) > 1:
            out = []
            for a, b in zip(pts, pts[1:]):
                L = math.dist(a, b)
                n = max(2, int(L / 18))
                off = np.cumsum(np.random.default_rng(self.rng.getrandbits(32)).normal(0, self.wobble * 0.5, (n + 1, 2)), 0)
                off -= off[0] + np.linspace(0, 1, n + 1)[:, None] * (off[-1] - off[0])
                out += [(a[0] + (b[0] - a[0]) * i / n + off[i, 0], a[1] + (b[1] - a[1]) * i / n + off[i, 1]) for i in range(n + 1)]
            pts = out
        self.g.line([(x * SS, y * SS) for x, y in pts], fill=col, width=max(1, round(w * SS)), joint="curve")

    def line(self, pts, col, w=None):
        self.line_px([self.P(p) for p in pts], col, w or self.thin)

    def poly(self, pts, fill):
        self.g.polygon([(x * SS, y * SS) for x, y in map(self.P, pts)], fill=fill)

    def label(self, pts, value):
        self.m.polygon([self.P(p) for p in pts], fill=value)

    def font(self, px):
        s = max(8, int(px)) * SS
        return ImageFont.truetype(self.fpath, s) if self.fpath else ImageFont.load_default(size=s)

    def text(self, x, y, s, px, col, rot=False):
        f = self.font(px)
        if not rot:
            self.g.text((x * SS, y * SS), s, fill=col, font=f, anchor="mm")
            return
        w = int(f.getlength(s)) + 8
        t = Image.new("L", (w, int(px * SS * 1.5)), 0)
        ImageDraw.Draw(t).text((w / 2, t.height / 2), s, fill=255, font=f, anchor="mm")
        t = t.rotate(90, expand=True)
        self.img.paste(col, (int(x * SS - t.width / 2), int(y * SS - t.height / 2)), t)

    # -- plan pieces --
    def frame(self, w):
        s, e = np.array(w.start, float), np.array(w.end, float)
        L = np.linalg.norm(e - s)
        d = (e - s) / L
        n = np.array([-d[1], d[0]])
        return L, (lambda a, t: s + d * a + n * t)

    def stairs(self):
        col, up = self.col["stair"], self.rng.random() < 0.8
        for st in self.v.stairs:
            r = math.radians(st.rotation)
            Q = lambda x, y: (st.position[0] + x * math.cos(r) - y * math.sin(r), st.position[1] + x * math.sin(r) + y * math.cos(r))  # noqa: B023, E731
            w, l = st.width / 2, st.length / 2
            corners = [Q(-w, -l), Q(w, -l), Q(w, l), Q(-w, l)]
            self.label(corners, STAIR)
            self.line(corners + corners[:1], col)
            dog = st.kind == "dogleg"
            land = min(st.length * 0.4, st.width / 2) if dog else 0
            n = max(4, st.treads // 2 if dog else st.treads)
            for i in range(1, n + (1 if dog else 0)):
                y = -l + i * (st.length - land) / n
                self.line([Q(-w, y), Q(w, y)], col)
            if dog:
                for x in ((0,) if self.rng.random() < 0.4 else (-50, 50)):
                    self.line([Q(x, -l), Q(x, l - land)], col)
            x = -w / 2 if dog else 0
            if up:
                y = l - land - 100
                self.line([Q(x, -l + 100), Q(x, y)], col)
                self.line([Q(x - 100, y - 180), Q(x, y), Q(x + 100, y - 180)], col)
                px = self.P(Q(x, -l + 250))
                self.text(*px, "UP", 170 * self.k, self.col["text"])

    def furniture(self):
        show = self.rng.random()
        col = self.col["furn"]
        for f in self.v.furniture:
            fixture = f.asset in ("wc", "basin", "shower", "counter_sink", "counter_hob", "bathtub")
            if show < 0.25 or (not fixture and show < 0.5):
                continue
            r = math.radians(f.rotation)
            Q = lambda x, y: (f.position[0] + x * math.cos(r) - y * math.sin(r), f.position[1] + x * math.sin(r) + y * math.cos(r))  # noqa: B023, E731
            w, d = f.size[0] / 2, f.size[1] / 2

            def rect(a, b, c, e):
                self.line([Q(a, b), Q(c, b), Q(c, e), Q(a, e), Q(a, b)], col)  # noqa: B023

            def oval(x, y, rx, ry):
                self.line([Q(x + rx * math.cos(t / 12 * math.pi), y + ry * math.sin(t / 12 * math.pi)) for t in range(25)], col)  # noqa: B023

            a = f.asset
            if a == "wc":
                rect(-w, -d, w, -d + 180)
                oval(0, 60, w - 20, max(60, d - 130))
            elif a == "basin":
                rect(-w, -d, w, d)
                oval(0, 20, w * 0.7, d * 0.6)
            elif a == "shower":
                rect(-w, -d, w, d)
                self.line([Q(-w, -d), Q(w, d)], col)
                self.line([Q(-w, d), Q(w, -d)], col)
            elif a == "plant":
                for s in (1, 0.6):
                    oval(0, 0, w * s, d * s)
            elif a.startswith("bed"):
                rect(-w, -d, w, d)
                for x in ((-w / 2, w / 2) if "double" in a else (0,)):
                    rect(x - w * 0.35, d - 450, x + w * 0.35, d - 100)
                self.line([Q(-w, d - 600), Q(w, d - 600)], col)
            elif a.startswith("dining"):
                rect(-w * 0.6, -d * 0.6, w * 0.6, d * 0.6)
                for x in (-0.3, 0.3):
                    for y in (-0.8, 0.8):
                        rect(w * x - 200, d * y - 180, w * x + 200, d * y + 180)
            elif a.startswith(("sofa", "armchair")):
                rect(-w, -d, w, d)
                rect(-w + 150, -d + 200, w - 150, d)
            elif a == "counter_hob":
                rect(-w, -d, w, d)
                for x in (-150, 150):
                    oval(x, 0, 90, 90)
            elif a == "wardrobe":
                rect(-w, -d, w, d)
                self.line([Q(-w, 0), Q(w, 0)], col)
            else:
                rect(-w, -d, w, d)
                rect(-w * 0.6, -d * 0.6, w * 0.6, d * 0.6)

    def walls(self):
        rng, v = self.rng, self.v
        single = self.wall_look == "single"
        col = self.col["wall"]
        half = (lambda w: min(w.thickness / 2, 70)) if single else (lambda w: w.thickness / 2)
        frames, cuts = {}, []
        bodies = []
        for w in v.walls:
            if math.dist(w.start, w.end) < 50:
                continue
            frames[w.id] = (w, *self.frame(w))
            bodies.append(LineString([w.start, w.end]).buffer(half(w), cap_style="square"))
        ops = [o for o in v.openings if o.wall_id in frames]
        for o in ops:
            w, L, Q = frames[o.wall_id]
            a, z = max(0, o.offset - o.width / 2), min(L, o.offset + o.width / 2)
            cuts.append(Polygon([Q(a, -half(w) - 8), Q(z, -half(w) - 8), Q(z, half(w) + 8), Q(a, half(w) + 8)]))
        solid = unary_union(bodies).difference(unary_union(cuts)) if cuts else unary_union(bodies)
        pieces = [p for p in getattr(solid, "geoms", [solid]) if p.area > 2000]

        def region(p, draw, scale, on, off):
            draw.polygon([(x * scale, y * scale) for x, y in map(self.P, p.exterior.coords)], fill=on)
            for h in p.interiors:
                draw.polygon([(x * scale, y * scale) for x, y in map(self.P, h.coords)], fill=off)

        # shape of the walls alone, so rooms (holes) keep whatever is drawn under them
        small, big = Image.new("L", self.mask.size, 0), Image.new("L", self.img.size, 0)
        for p in sorted(pieces, key=lambda p: -Polygon(p.exterior).area):
            a, b = Image.new("L", self.mask.size, 0), Image.new("L", self.img.size, 0)
            region(p, ImageDraw.Draw(a), 1, 255, 0)
            region(p, ImageDraw.Draw(b), SS, 255, 0)
            small.paste(255, (0, 0), a)
            big.paste(255, (0, 0), b)
        self.mask.paste(WALL, (0, 0), small)
        if single:
            for w, L, Q in frames.values():
                cur, spans = -rng.uniform(0, 200), []
                for o in sorted((o for o in ops if o.wall_id == w.id), key=lambda o: o.offset):
                    spans.append((cur, o.offset - o.width / 2))
                    cur = o.offset + o.width / 2
                spans.append((cur, L + rng.uniform(0, 200)))
                for a, z in spans:
                    if z > a:
                        self.line([Q(a, 0), Q(z, 0)], col, self.thick * 1.3)
        else:
            if self.wall_look == "solid":
                self.img.paste(col, (0, 0), big)
            elif self.wall_look == "grey":
                self.img.paste(self.grey, (0, 0), big)
            elif self.wall_look == "hatch":
                h = Image.new("RGB", self.img.size, self.paper)
                hd = ImageDraw.Draw(h)
                step = int(rng.uniform(4, 10) * SS)
                for x in range(-h.height, h.width, step):
                    hd.line([(x, 0), (x + h.height, h.height)], fill=col, width=max(1, SS // 2))
                self.img.paste(h, (0, 0), big)
            for p in pieces:
                for ring in (p.exterior, *p.interiors):
                    self.line(list(ring.coords), col, self.thick)

        win = rng.choice(["three", "two", "four", "box"])
        door = rng.choices(["arc", "leaf", "double", "plain"], [6, 1.5, 2, 0.7])[0]
        sill = rng.random() < 0.3
        for o in ops:
            w, L, Q = frames[o.wall_id]
            t = half(w)
            a, z = max(0, o.offset - o.width / 2), min(L, o.offset + o.width / 2)
            quad = [Q(a, -t), Q(z, -t), Q(z, t), Q(a, t)]
            if o.kind == "window":
                self.label(quad, WINDOW)
                c = self.col["window"]
                if single:
                    for s in (a, z):
                        self.line([Q(s, -t * 1.8), Q(s, t * 1.8)], c)
                    self.line([Q(a, 0), Q(z, 0)], c)
                    if rng.random() < 0.4:
                        self.line([Q(a, t), Q(z, t)], c)
                else:
                    self.line(quad + quad[:1], c)
                    for y in {"three": (0,), "two": (), "four": (-t / 3, t / 3), "box": (-t / 4, t / 4)}[win]:
                        self.line([Q(a, y), Q(z, y)], c)
            elif o.kind == "door":
                self.label(quad, DOOR)
                c = self.col["door"]
                sg = 1 if o.swing == "left" else -1
                f0 = 0 if single else t

                def leaf(h, way, R):
                    if door == "plain":
                        return
                    self.line([Q(h, sg * f0), Q(h, sg * (f0 + R))], c, self.thick)  # noqa: B023
                    if door == "double":
                        e = h + way * 45
                        self.line([Q(h, sg * (f0 + R)), Q(e, sg * (f0 + R)), Q(e, sg * f0)], c)  # noqa: B023
                    if door != "leaf":
                        self.line([Q(h + way * R * math.cos(i / 40 * math.pi), sg * (f0 + R * math.sin(i / 40 * math.pi)))  # noqa: B023
                                   for i in range(21)], c)

                if o.width > 1150 and rng.random() < 0.6:
                    leaf(a, 1, o.width / 2)
                    leaf(z, -1, o.width / 2)
                elif o.hinge == "start":
                    leaf(a, 1, o.width)
                else:
                    leaf(z, -1, o.width)
                if sill and not single:
                    for y in (-t, t):
                        self.line([Q(a, y), Q(z, y)], c, 1)

    def rooms(self):
        rng = self.rng
        sizes, scale = rng.choice(["ft", "mm", "none"]), rng.uniform(0.8, 1.3)
        for rm in self.v.rooms:
            if len(rm.polygon) < 3:
                continue
            p = Polygon(rm.polygon).buffer(0)
            if p.is_empty:
                continue
            pts = np.array([self.P(q) for q in rm.polygon])
            w, h = np.ptp(pts, axis=0)
            c = p.centroid if p.contains(p.centroid) else p.representative_point()
            x, y = self.P((c.x, c.y))
            px = max(9, min(250 * self.k * scale, w / max(4, len(rm.name)) * 1.5))
            self.text(x, y - px * 0.6, rm.name.upper() if rng.random() < 0.8 else rm.name, px, self.col["text"])
            if sizes != "none":
                a, b = w / self.k, h / self.k
                s = f"{ftin(a)} X {ftin(b)}" if sizes == "ft" else f"{a / 1000:.2f} X {b / 1000:.2f}"
                self.text(x, y + px * 0.6, s, px * 0.8, self.col["text"])

    def tiles(self):
        """Light floor grids in wet rooms: lines that are not walls."""
        if self.rng.random() > 0.25:
            return
        for rm in self.v.rooms:
            if not any(k in rm.name.lower() for k in ("toilet", "bath", "utility", "kitchen", "sit", "balcony")):
                continue
            xs, ys = [q[0] for q in rm.polygon], [q[1] for q in rm.polygon]
            room = Polygon(rm.polygon).buffer(0)
            for lo, hi, vert in ((min(xs), max(xs), True), (min(ys), max(ys), False)):
                for q in np.arange(lo + 300, hi, 300):
                    ln = LineString([(q, min(ys)), (q, max(ys))] if vert else [(min(xs), q), (max(xs), q)]).intersection(room)
                    for part in getattr(ln, "geoms", [ln]):
                        if part.geom_type == "LineString" and not part.is_empty:
                            self.line(list(part.coords), self.light, 1)

    def surroundings(self):
        """Dimension lines, grid lines, plot line, border and title block: all background to the model."""
        rng, col = self.rng, self.col["dim"]
        x0, y0, x1, y1 = self.box
        pts = np.array([self.P(p) for w in self.v.walls for p in (w.start, w.end)])
        for axis in (0, 1):
            if rng.random() > 0.55:
                continue
            vals = sorted({round(q) for q in pts[:, axis]})
            vals = [q for i, q in enumerate(vals) if i == 0 or q - vals[i - 1] > 40]
            at = rng.uniform(0.35, 0.75) * (y0 if axis == 0 else x0)
            mk = (lambda a, b: (a, b)) if axis == 0 else (lambda a, b: (b, a))
            self.line_px([mk(vals[0], at), mk(vals[-1], at)], col, 1)
            for q in vals:
                self.line_px([mk(q - 5, at + 5), mk(q + 5, at - 5)], col, self.thin)
                self.line_px([mk(q, at - 6), mk(q, at + 12)], col, 1)
            for a, b in zip(vals, vals[1:]):
                mm = (b - a) / self.k
                self.text(*mk((a + b) / 2, at - 10), ftin(mm) if rng.random() < 0.5 else f"{mm:.0f}", 11, col, rot=axis == 1)
        if rng.random() < 0.12:  # column grid with bubbles
            for q in sorted({round(p) for p in pts[:, 0]})[::2]:
                y = 14
                while y < self.H:
                    self.line_px([(q, y), (q, y + 22)], self.light, 1)
                    y += 32
                self.g.ellipse([(q - 12) * SS, 4 * SS, (q + 12) * SS, 28 * SS], outline=col, fill=self.paper, width=SS)
                self.text(q, 16, rng.choice("ABCDEF"), 13, col)
        if rng.random() < 0.3:  # plot boundary
            m = rng.uniform(10, 40)
            a = [(x0 - m, y0 - m), (x1 + m, y0 - m), (x1 + m, y1 + m), (x0 - m, y1 + m), (x0 - m, y0 - m)]
            self.line_px(a, col, rng.choice([1, 2, 3]))
        if rng.random() < 0.35:
            b = rng.uniform(6, 16)
            self.line_px([(b, b), (self.W - b, b), (self.W - b, self.H - b), (b, self.H - b), (b, b)], col, rng.choice([1, 2, 4]))
        if rng.random() < 0.5:
            s = rng.choice(["GROUND FLOOR PLAN", "FIRST FLOOR PLAN", "FLOOR PLAN", "PROPOSED RESIDENCE", "SCALE 1:100", "ALL DIMENSIONS IN MM"])
            self.text(self.W / 2, (y1 + self.H) / 2, s, rng.uniform(16, 30), self.col["text"])
        if rng.random() < 0.3:  # north arrow
            cx, cy = self.W - 40, 45
            self.g.ellipse([(cx - 20) * SS, (cy - 20) * SS, (cx + 20) * SS, (cy + 20) * SS], outline=col, width=SS)
            self.line_px([(cx, cy + 20), (cx, cy - 26), (cx - 7, cy - 10)], col, 2)
            self.text(cx, cy - 35, "N", 14, col)

    def draw(self):
        self.tiles()
        self.surroundings()
        self.stairs()
        self.furniture()
        self.walls()
        self.rooms()
        img = np.asarray(self.img.resize((self.W, self.H), Image.BOX))
        if self.ink == self.paper or np.ptp(img) < 60:
            raise ValueError("empty sheet")
        return img[..., ::-1], np.asarray(self.mask)


def one_house(job):
    idx, out, split, seed, looks = job
    cv2.setNumThreads(1)
    rng = random.Random(seed)
    from civilplan_engine.cbr import levels as LV
    from civilplan_engine.design.generate import generate

    try:
        options = generate(random_brief(rng), 2)
    except Exception as e:
        return 0, [f"house {idx}: {e!r}"]
    n, errors = 0, []
    for oi, opt in enumerate(options):
        for lid in LV.level_ids(opt["building"]):
            v = LV.level_view(opt["building"], lid)
            if len(v.walls) < 4:
                continue
            for look in range(looks):
                try:
                    img, mask = Sheet(v, rng).draw()
                except Exception as e:
                    errors.append(f"house {idx}: {e!r}")
                    continue
                name = f"h{idx:05d}_{oi}{lid}_{look}"
                cv2.imwrite(str(out / split / "images" / f"{name}.webp"), img, [cv2.IMWRITE_WEBP_QUALITY, 90])
                cv2.imwrite(str(out / split / "masks" / f"{name}.png"), mask, [cv2.IMWRITE_PNG_COMPRESSION, 9])
                n += 1
    return n, errors


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(HERE / "data"))
    ap.add_argument("--houses", type=int, default=500)
    ap.add_argument("--looks", type=int, default=2, help="drawings per floor")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--seed", type=int, default=2026)
    a = ap.parse_args()
    out = Path(a.out).resolve()
    for split in ("train", "val"):
        for kind in ("images", "masks"):
            (out / split / kind).mkdir(parents=True, exist_ok=True)
    # whole houses go to one side or the other, so validation never sees a training house
    jobs = [(i, out, "val" if i % 12 == 0 else "train", a.seed * 100000 + i, a.looks) for i in range(a.houses)]
    total, bad = 0, []
    with Pool(a.workers) as pool:
        for k, (n, errs) in enumerate(pool.imap_unordered(one_house, jobs), 1):
            total += n
            bad += errs
            if k % 25 == 0 or k == len(jobs):
                print(f"{k}/{len(jobs)} houses, {total} sheets, {len(bad)} errors", flush=True)
    for e in sorted(set(x.split(': ', 1)[1] for x in bad))[:5]:
        print("error:", e)
    print(f"done: {total} sheets in {out}")


if __name__ == "__main__":
    main()
