# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Synthetic test sheets for the vision reader, made from a known building.

Each variant exercises a different real-world input:
  cad_scan      CAD print scanned at 150 dpi (thin double-line walls, scale note)
  cad_scan_lo   the same at 100 dpi (thin lines merge, small text)
  hand_solid    hand-drafted look: solid black walls, triple-line windows, feet-inch
                room sizes, no scale note (scale must come from room sizes)
  skewed        hand_solid scanned 3.5° crooked
  photo         hand_solid photographed on a table: perspective, uneven light, noise, JPEG
  scan_pdf      cad_scan wrapped in an image-only PDF (the "scanned PDF" path)
"""

from __future__ import annotations

import io
import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ..cbr.models import Building
from ..geometry import vec
from ..geometry.layout import inner_polygon, walls_union

VARIANTS = ["cad_scan", "cad_scan_lo", "hand_solid", "skewed", "photo", "scan_pdf"]
EXTRA_VARIANTS = ["x_outline", "x_solid", "x_photo", "x_sketch", "s_sketch"]  # extras house + sketches


def _font(px: int):
    for f in ("/System/Library/Fonts/Helvetica.ttc", "/System/Library/Fonts/Supplemental/Arial.ttf",
              "C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(f).exists():
            return ImageFont.truetype(f, px)
    return ImageFont.load_default(size=px)


def _ftin(mm: float) -> str:
    inches = round(mm / 25.4)
    return f"{inches // 12}'{inches % 12}\""


def render_plan(b: Building, style: str = "solid", mm_per_px: float = 10.0, margin_px: int = 160,
                seed: int = 1, title: str | None = None) -> np.ndarray:
    """Draw a building as a sheet. style: 'solid' (hand-drafted, black walls), 'outline' (CAD print,
    thin double lines), 'sketch' (freehand pencil: single wobbly strokes, handwriting)."""
    rng = np.random.default_rng(seed)
    sketch = style == "sketch"
    xs = [p[0] for w in b.walls for p in (w.start, w.end)]
    ys = [p[1] for w in b.walls for p in (w.start, w.end)]
    x0, y0, x1, y1 = min(xs) - 400, min(ys) - 400, max(xs) + 400, max(ys) + 400
    W = int((x1 - x0) / mm_per_px) + 2 * margin_px
    H = int((y1 - y0) / mm_per_px) + 2 * margin_px + (60 if title else 0)
    img = Image.new("L", (W, H), 246 if sketch else 255)
    g = ImageDraw.Draw(img)
    ink = 70 if sketch else 0
    P = lambda p: (margin_px + (p[0] - x0) / mm_per_px, H - margin_px - (p[1] - y0) / mm_per_px)  # noqa: E731

    def stroke(pts, width=2):
        """A line through plan points; wobbly with overshoot when sketching."""
        if not sketch:
            g.line([P(p) for p in pts], fill=ink, width=width)
            return
        dense = []
        for a, c in zip(pts, pts[1:]):
            L = vec.dist(a, c)
            n = max(2, int(L / 150))
            for k in range(n + 1):
                dense.append(vec.lerp(a, c, k / n))
        off = np.cumsum(rng.normal(0, 6, (len(dense), 2)), axis=0)
        off -= np.linspace(off[0], off[-1], len(dense))  # drift returns to the line: a hand, not noise
        q = [P((p[0] + o[0], p[1] + o[1])) for p, o in zip(dense, off)]
        g.line(q, fill=ink, width=3, joint="curve")

    def wall_frame(w):
        d = vec.unit(vec.sub(w.end, w.start))
        n = vec.perp(d)
        return d, n, (lambda s, t: vec.add(vec.add(w.start, vec.mul(d, s)), vec.mul(n, t)))

    for w in b.walls:
        L = vec.dist(w.start, w.end)
        d, n, Q = wall_frame(w)
        ops = sorted((o for o in b.openings if o.wall_id == w.id), key=lambda o: o.offset)
        ext = w.thickness / 2
        cur = -ext if style == "solid" else (-rng.uniform(80, 250) if sketch else 0)
        ranges = []
        for o in ops:
            ranges.append((cur, o.offset - o.width / 2))
            cur = o.offset + o.width / 2
        ranges.append((cur, L + (ext if style == "solid" else (rng.uniform(80, 250) if sketch else 0))))
        t = w.thickness / 2
        for a, z in ranges:
            if z <= a:
                continue
            if style == "solid":
                g.polygon([P(Q(a, -t)), P(Q(z, -t)), P(Q(z, t)), P(Q(a, t))], fill=0)
            elif style == "outline":
                g.line([P(Q(a, -t)), P(Q(z, -t))], fill=0, width=2)
                g.line([P(Q(a, t)), P(Q(z, t))], fill=0, width=2)
            else:
                stroke([Q(a, 0), Q(z, 0)])
        for o in ops:
            a, z = o.offset - o.width / 2, o.offset + o.width / 2
            if o.kind == "window":
                if sketch:
                    for s_ in (a, z):
                        stroke([Q(s_, -t * 1.5), Q(s_, t * 1.5)])
                    stroke([Q(a, 0), Q(z, 0)])
                else:
                    for tt in (-t, 0, t):
                        g.line([P(Q(a, tt)), P(Q(z, tt))], fill=0, width=2)
                    g.line([P(Q(a, -t)), P(Q(a, t))], fill=0, width=2)
                    g.line([P(Q(z, -t)), P(Q(z, t))], fill=0, width=2)
            elif o.kind == "door":
                sg = 1 if o.swing == "left" else -1
                sh = a if o.hinge == "start" else z
                dirn = 1 if o.hinge == "start" else -1
                R = o.width
                face = 0 if sketch else t
                arc = [Q(sh + dirn * math.cos(k / 30 * math.pi / 2) * R, sg * (face + math.sin(k / 30 * math.pi / 2) * R))
                       for k in range(31)]
                if sketch:
                    stroke([Q(sh, sg * face), Q(sh, sg * (face + R))])
                    stroke(arc)
                else:
                    g.line([P(Q(sh, sg * t)), P(Q(sh, sg * (t + R)))], fill=0, width=3)
                    g.line([P(p) for p in arc], fill=0, width=2)
            elif style == "outline":  # jambs of an open doorway
                for s_ in (a, z):
                    g.line([P(Q(s_, -t)), P(Q(s_, t))], fill=0, width=2)

    # stairs: outline, treads, arrow
    for st in b.stairs:
        r = math.radians(st.rotation)
        Lp = lambda x, y: (st.position[0] + x * math.cos(r) - y * math.sin(r), st.position[1] + x * math.sin(r) + y * math.cos(r))  # noqa: E731
        w2, l2 = st.width / 2, st.length / 2
        going = st.length / st.treads
        stroke([Lp(-w2, -l2), Lp(w2, -l2), Lp(w2, l2), Lp(-w2, l2), Lp(-w2, -l2)], 2)
        for i in range(1, st.treads):
            y = -l2 + i * going
            stroke([Lp(-w2, y), Lp(w2, y)], 1)
        stroke([Lp(0, -l2 + going / 2), Lp(0, l2 - going / 2)], 1)
        stroke([Lp(-120, l2 - going / 2 - 160), Lp(0, l2 - going / 2), Lp(120, l2 - going / 2 - 160)], 1)

    # fixtures
    for f in b.furniture:
        r = math.radians(f.rotation)
        Lp = lambda x, y: (f.position[0] + x * math.cos(r) - y * math.sin(r), f.position[1] + x * math.sin(r) + y * math.cos(r))  # noqa: E731
        w2, d2 = f.size[0] / 2, f.size[1] / 2

        def rect(xa, ya, xb, yb):
            stroke([Lp(xa, ya), Lp(xb, ya), Lp(xb, yb), Lp(xa, yb), Lp(xa, ya)], 2)

        def ellipse(cx, cy, rx, ry):
            stroke([Lp(cx + rx * math.cos(k / 24 * 2 * math.pi), cy + ry * math.sin(k / 24 * 2 * math.pi)) for k in range(25)], 2)

        if f.asset == "wc":
            rect(-w2, -d2, w2, -d2 + 180)
            ellipse(0, 60, w2 - 20, d2 - 130)
        elif f.asset == "basin":
            rect(-w2, -d2, w2, d2)
            ellipse(0, 20, w2 - 90, d2 - 110)
        elif f.asset == "shower":
            rect(-w2, -d2, w2, d2)
            stroke([Lp(-w2, -d2), Lp(w2, d2)], 1)
            stroke([Lp(-w2, d2), Lp(w2, -d2)], 1)
        elif f.asset == "counter_sink":
            rect(-w2, -d2, w2, d2)
            rect(-380, -d2 + 110, 380, d2 - 110)
        elif f.asset == "bathtub":
            rect(-w2, -d2, w2, d2)
            rect(-w2 + 80, -d2 + 80, w2 - 80, d2 - 80)

    walls = walls_union(b)
    fpath = "/System/Library/Fonts/Noteworthy.ttc" if sketch and Path("/System/Library/Fonts/Noteworthy.ttc").exists() else None
    f_name = ImageFont.truetype(fpath, max(16, int(280 / mm_per_px))) if fpath else _font(max(14, int(240 / mm_per_px)))
    f_size = ImageFont.truetype(fpath, max(13, int(220 / mm_per_px))) if fpath else _font(max(11, int(190 / mm_per_px)))
    for rm in b.rooms:
        inner = inner_polygon(b, rm, walls)
        if inner.is_empty or rm.name.lower().startswith("stair"):
            continue
        c = inner.centroid if inner.contains(inner.centroid) else inner.representative_point()
        minx, miny, maxx, maxy = inner.bounds
        cx, cy = P((c.x, c.y))
        # keep labels off stairs/fixtures
        g.text((cx, cy - 4), rm.name.upper(), fill=ink, font=f_name, anchor="md")
        if inner.area / ((maxx - minx) * (maxy - miny)) > 0.97:  # sizes only for rectangular rooms
            g.text((cx, cy + 6), f"{_ftin(maxx - minx)} X {_ftin(maxy - miny)}", fill=ink, font=f_size, anchor="ma")
    if title:
        g.text((W / 2, H - margin_px / 2), title, fill=ink, font=_font(max(16, int(300 / mm_per_px))), anchor="mm")
    out = np.asarray(img)
    if sketch:  # paper grain and a slightly crooked scan
        out = np.clip(out.astype(np.float32) + rng.normal(0, 4, out.shape), 0, 255).astype(np.uint8)
        from .image import rotate

        out = rotate(out, 1.2, border=246)
    return out


def hand_drawn(b: Building, mm_per_px: float = 10.0, margin_px: int = 160) -> np.ndarray:
    return render_plan(b, "solid", mm_per_px, margin_px)


def two_plans(a: Building, b: Building, mm_per_px: float = 12.0) -> np.ndarray:
    """One sheet, two plans side by side, each with its title underneath."""
    left = render_plan(a, "solid", mm_per_px, 120, title="GROUND FLOOR PLAN")
    right = render_plan(b, "solid", mm_per_px, 120, title="FIRST FLOOR PLAN")
    H = max(left.shape[0], right.shape[0])
    pad = lambda im: np.vstack([im, np.full((H - im.shape[0], im.shape[1]), 255, np.uint8)])  # noqa: E731
    return np.hstack([pad(left), np.full((H, 80), 255, np.uint8), pad(right)])


def cad_scan(dxf_pdf: Path, dpi: int) -> np.ndarray:
    import pymupdf

    page = pymupdf.open(dxf_pdf)[0]
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width).copy()


def skew(img: np.ndarray, deg: float) -> np.ndarray:
    from .image import rotate

    return rotate(img, deg)


def photograph(img: np.ndarray, seed: int = 3) -> np.ndarray:
    """Put the sheet on a table, shoot it at an angle with uneven light and a phone sensor."""
    rng = np.random.default_rng(seed)
    h, w = img.shape[:2]
    pad = int(max(h, w) * 0.12)
    canvas = np.zeros((h + 2 * pad, w + 2 * pad, 3), np.uint8)
    canvas[:] = (62, 82, 104)  # wooden table (BGR)
    sheet = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR) if img.ndim == 2 else img
    canvas[pad:pad + h, pad:pad + w] = sheet
    H, W = canvas.shape[:2]
    src = np.float32([[0, 0], [W, 0], [W, H], [0, H]])
    j = lambda: rng.uniform(-0.05, 0.05)  # noqa: E731
    dst = np.float32([[W * (0.03 + j()), H * (0.02 + j())], [W * (0.97 + j()), H * (0.05 + j())],
                      [W * (0.95 + j()), H * (0.98 + j())], [W * (0.02 + j()), H * (0.95 + j())]])
    M = cv2.getPerspectiveTransform(src, dst)
    shot = cv2.warpPerspective(canvas, M, (W, H), borderValue=(40, 55, 70))
    yy, xx = np.mgrid[0:H, 0:W]
    light = 0.72 + 0.33 * (xx / W) * (1 - 0.4 * yy / H)
    shot = np.clip(shot.astype(np.float32) * light[..., None] + rng.normal(0, 5, shot.shape), 0, 255).astype(np.uint8)
    shot = cv2.GaussianBlur(shot, (0, 0), 0.9)
    ok, jpg = cv2.imencode(".jpg", shot, [cv2.IMWRITE_JPEG_QUALITY, 72])
    return cv2.imdecode(jpg, cv2.IMREAD_COLOR)


def make_extra_variants(out: Path, extras: Building, sample: Building) -> dict[str, Path]:
    """Sheets for angled/curved walls, stairs, fixtures, freehand sketches and two-plan sheets."""
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    solid = render_plan(extras, "solid", 10.0)
    for name, img in (("x_outline", render_plan(extras, "outline", 10.0)), ("x_solid", solid),
                      ("x_sketch", render_plan(extras, "sketch", 10.0, seed=5)),
                      ("s_sketch", render_plan(sample, "sketch", 10.0, seed=9)),
                      ("two_plans", two_plans(sample, extras))):
        p = out / f"{name}.png"
        cv2.imwrite(str(p), img)
        files[name] = p
    p = out / "x_photo.jpg"
    cv2.imwrite(str(p), photograph(solid, seed=11))
    files["x_photo"] = p
    return files


def make_variants(out: Path, b: Building, sample_pdf: Path, which: list[str] | None = None) -> dict[str, Path]:
    out.mkdir(parents=True, exist_ok=True)
    files: dict[str, Path] = {}
    hand = None
    for v in which or VARIANTS:
        if v == "cad_scan":
            p = out / "cad_scan.png"
            cv2.imwrite(str(p), cad_scan(sample_pdf, 150))
        elif v == "cad_scan_lo":
            p = out / "cad_scan_lo.png"
            cv2.imwrite(str(p), cad_scan(sample_pdf, 100))
        elif v in ("hand_solid", "skewed", "photo"):
            hand = hand if hand is not None else hand_drawn(b)
            if v == "hand_solid":
                p = out / "hand_solid.png"
                cv2.imwrite(str(p), hand)
            elif v == "skewed":
                p = out / "skewed.png"
                cv2.imwrite(str(p), skew(hand, 3.5))
            else:
                p = out / "photo.jpg"
                cv2.imwrite(str(p), photograph(hand))
        elif v == "scan_pdf":
            import pymupdf

            png = cv2.imencode(".png", cad_scan(sample_pdf, 150))[1].tobytes()
            doc = pymupdf.open()
            page = doc.new_page(width=1191, height=842)
            page.insert_image(page.rect, stream=io.BytesIO(png).getvalue())
            p = out / "scan.pdf"
            doc.save(p)
        else:
            continue
        files[v] = p
    return files
