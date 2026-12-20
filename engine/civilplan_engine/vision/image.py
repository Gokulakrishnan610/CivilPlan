# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Load images and scanned PDFs, then clean them up for reading.

Steps: load → (photo) find the sheet and undo the perspective → deskew to the plan's
own axes → binarise into an ink mask. Everything is classical OpenCV: fast, runs on
any laptop, no model download.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp", ".heic", ".heif"}
MAX_SIDE = 4200  # px; bigger images are scaled down (memory on 8 GB machines)
PDF_DPI = 200


@dataclass
class Page:
    gray: np.ndarray  # cleaned, deskewed, uint8 (white paper, dark ink)
    ink: np.ndarray  # uint8 mask, 255 = ink
    dpi: float | None  # known for scanned PDFs / images with metadata, None for photos
    notes: list[str] = field(default_factory=list)
    photo: bool = False


def load(path: Path) -> tuple[np.ndarray, float | None, list[str]]:
    """BGR image, its DPI if known, notes."""
    notes: list[str] = []
    ext = path.suffix.lower()
    head = path.read_bytes()[:8]
    if head.startswith(b"%PDF"):
        import pymupdf

        doc = pymupdf.open(path)
        # the page with the most pixels of embedded images is the plan
        best = max(range(len(doc)), key=lambda i: sum(
            (im[2] or 0) * (im[3] or 0) for im in doc[i].get_images(full=True)))
        if len(doc) > 1:
            notes.append(f"Read page {best + 1} of {len(doc)} (the largest scanned image).")
        pix = doc[best].get_pixmap(dpi=PDF_DPI, colorspace=pymupdf.csRGB)
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        img = cv2.cvtColor(img[:, :, :3], cv2.COLOR_RGB2BGR)
        dpi: float | None = PDF_DPI
    elif ext in (".heic", ".heif"):
        import pillow_heif
        from PIL import Image

        pillow_heif.register_heif_opener()
        im = Image.open(path).convert("RGB")
        img = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)
        dpi = None
    else:
        from PIL import Image, ImageOps

        im = Image.open(path)
        im = ImageOps.exif_transpose(im)  # phone photos carry their rotation in EXIF
        d = im.info.get("dpi")
        dpi = float(d[0]) if d and d[0] and d[0] > 30 else None
        img = cv2.cvtColor(np.asarray(im.convert("RGB")), cv2.COLOR_RGB2BGR)
    h, w = img.shape[:2]
    if max(h, w) > MAX_SIDE:
        k = MAX_SIDE / max(h, w)
        img = cv2.resize(img, (int(w * k), int(h * k)), interpolation=cv2.INTER_AREA)
        if dpi:
            dpi *= k
        notes.append(f"Large image scaled down to {img.shape[1]}×{img.shape[0]} px.")
    return img, dpi, notes


def _order_quad(pts: np.ndarray) -> np.ndarray:
    pts = pts.reshape(4, 2).astype(np.float32)
    s = pts.sum(1)
    d = np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]], dtype=np.float32)


def _refine_quad(gray: np.ndarray, quad: np.ndarray) -> np.ndarray:
    """Exact sheet corners: fit a straight line to each paper edge at full resolution and
    intersect them (a rough corner leaves the plan slightly keystoned)."""
    _, th = cv2.threshold(cv2.GaussianBlur(gray, (5, 5), 0), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    cnts, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cnts:
        return quad
    c = max(cnts, key=cv2.contourArea).reshape(-1, 2).astype(np.float32)
    lines = []
    for i in range(4):
        a, b = quad[i], quad[(i + 1) % 4]
        ab = b - a
        L = float(np.linalg.norm(ab))
        if L < 10:
            return quad
        u = ab / L
        rel = c - a
        t = rel @ u
        dist = np.abs(rel[:, 0] * u[1] - rel[:, 1] * u[0])
        pts = c[(t > 0.1 * L) & (t < 0.9 * L) & (dist < 0.02 * L)]  # middle of the edge, away from corners
        if len(pts) < 20:
            return quad
        vx, vy, x0, y0 = cv2.fitLine(pts, cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
        lines.append((np.array([x0, y0]), np.array([vx, vy])))
    out = []
    for i in range(4):
        (p1, d1), (p2, d2) = lines[i - 1], lines[i]
        A = np.array([d1, -d2]).T
        if abs(np.linalg.det(A)) < 1e-6:
            return quad
        t = np.linalg.solve(A, p2 - p1)
        out.append(p1 + d1 * t[0])
    return np.array(out, dtype=np.float32)


def find_sheet(gray: np.ndarray) -> np.ndarray | None:
    """Corners of a sheet of paper photographed on a darker background, or None."""
    h, w = gray.shape
    small_k = 1000 / max(h, w)
    small = cv2.resize(gray, (int(w * small_k), int(h * small_k)))
    blur = cv2.GaussianBlur(small, (5, 5), 0)
    _, th = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    th = cv2.morphologyEx(th, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    cnts, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    area = small.shape[0] * small.shape[1]
    for c in sorted(cnts, key=cv2.contourArea, reverse=True)[:3]:
        a = cv2.contourArea(c)
        if not 0.25 * area < a < 0.97 * area:
            continue
        approx = cv2.approxPolyDP(c, 0.02 * cv2.arcLength(c, True), True)
        if len(approx) == 4 and cv2.isContourConvex(approx):
            # a real photo: the background around the sheet is clearly darker than the paper
            m = np.zeros_like(small)
            cv2.fillConvexPoly(m, approx.reshape(4, 2), 255)
            inside = float(cv2.mean(small, mask=m)[0])
            outside = float(cv2.mean(small, mask=255 - m)[0])
            if inside - outside > 35:
                return _refine_quad(gray, _order_quad(approx / small_k))
    return None


def unwarp(img: np.ndarray, quad: np.ndarray) -> np.ndarray:
    tl, tr, br, bl = quad
    W = int(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl)))
    H = int(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr)))
    M = cv2.getPerspectiveTransform(quad, np.array([[0, 0], [W - 1, 0], [W - 1, H - 1], [0, H - 1]], dtype=np.float32))
    return cv2.warpPerspective(img, M, (W, H), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))


def skew_angle(ink: np.ndarray) -> float:
    """Dominant line angle modulo 90°, in degrees (−45..45)."""
    lines = cv2.HoughLinesP(ink, 1, np.pi / 720, threshold=120, minLineLength=max(60, ink.shape[1] // 25), maxLineGap=4)
    if lines is None:
        return 0.0
    angs, wts = [], []
    for x1, y1, x2, y2 in np.asarray(lines).reshape(-1, 4):
        L = np.hypot(x2 - x1, y2 - y1)
        a = np.degrees(np.arctan2(y2 - y1, x2 - x1))
        a = ((a + 45) % 90) - 45
        angs.append(a)
        wts.append(L)
    hist, edges = np.histogram(angs, bins=180, range=(-45, 45), weights=wts)
    i = int(np.argmax(hist))
    sel = [(a, w) for a, w in zip(angs, wts) if edges[max(i - 1, 0)] <= a <= edges[min(i + 2, 180)]]
    return float(sum(a * w for a, w in sel) / max(sum(w for _, w in sel), 1e-9))


def rotate(img: np.ndarray, deg: float, border=255) -> np.ndarray:
    h, w = img.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), deg, 1.0)
    cos, sin = abs(M[0, 0]), abs(M[0, 1])
    nw, nh = int(h * sin + w * cos), int(h * cos + w * sin)
    M[0, 2] += nw / 2 - w / 2
    M[1, 2] += nh / 2 - h / 2
    return cv2.warpAffine(img, M, (nw, nh), flags=cv2.INTER_CUBIC, borderValue=border)


def binarise(gray: np.ndarray) -> np.ndarray:
    """Ink mask that survives uneven lighting (photos) and paper texture (scans)."""
    h, w = gray.shape
    block = max(31, (min(h, w) // 40) | 1)
    # no median filter: it erases the 1-px lines of crisp CAD prints; specks are removed below
    ink = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, block, 15)
    # adaptive thresholding hollows out solid fills (a pixel is only "ink" if darker than its
    # neighbours); lighting is already flattened, so clearly dark pixels are always ink
    ink[gray < 90] = 255
    # drop isolated specks (noise, paper grain)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(ink, 8)
    small = stats[:, cv2.CC_STAT_AREA] < 6
    small[0] = False
    ink[small[lab]] = 0
    return ink


def prepare(path: Path) -> Page:
    img, dpi, notes = load(path)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    photo = False
    quad = find_sheet(gray)
    if quad is not None:
        gray = unwarp(gray, quad)
        notes.append("Found the sheet in the photo and straightened its perspective.")
        dpi = None  # a photo has no real DPI
        photo = True
    # flatten uneven lighting: divide by a heavily blurred background
    bgd = cv2.GaussianBlur(gray, (0, 0), sigmaX=max(gray.shape) / 60)
    gray = cv2.divide(gray, np.maximum(bgd, 1), scale=255)
    ink = binarise(gray)
    ang = skew_angle(ink)
    if abs(ang) > 0.15:
        gray = rotate(gray, ang)
        ink = binarise(gray)
        notes.append(f"Straightened the drawing by {ang:.1f}°.")
    return Page(gray=gray, ink=ink, dpi=dpi, notes=notes, photo=photo)
