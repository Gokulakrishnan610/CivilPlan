# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Vector-PDF adapter (PyMuPDF).

Scanned PDFs (pages that are just images) need the vision pipeline (R4);
we detect them and say so instead of producing an empty model.
"""

from __future__ import annotations

import re
from pathlib import Path

import pymupdf

from .raw import Label, Mark, RawDrawing, Segment

PT_MM = 25.4 / 72.0
SCALE_RE = re.compile(r"(?:scale\s*[:=]?\s*)?1\s*:\s*(\d{1,4})\b", re.I)


class NeedsVision(Exception):
    """The PDF page is a raster image; vector extraction can't read it."""


def read_pdf(path: str | Path) -> tuple[RawDrawing, float]:
    path = Path(path)
    doc = pymupdf.open(path)
    try:
        # Pick the page with the most vector geometry (the floor plan sheet).
        best = None
        for page in doc:
            n = sum(len(p["items"]) for p in page.get_drawings())
            if best is None or n > best[0]:
                best = (n, page.number)
        if best is None or best[0] < 8:
            has_images = any(page.get_images() for page in doc)
            if has_images:
                raise NeedsVision(
                    "This PDF is a scanned image. Scanned-plan reading arrives with the vision importer (R4); "
                    "for now export a vector PDF or DXF from your CAD tool."
                )
            raise ValueError("No drawing geometry found in this PDF.")
        page = doc[best[1]]
        H = page.rect.height
        d = RawDrawing(source="pdf", filename=path.name)
        if len(doc) > 1:
            d.warnings.append(f"Read page {best[1] + 1} of {len(doc)} (the one with the most linework).")

        def P(p) -> tuple[float, float]:
            return (float(p.x), float(H - p.y))  # flip to y-up

        for path_ in page.get_drawings():
            for it in path_["items"]:
                op = it[0]
                if op == "l":
                    d.segments.append(Segment(P(it[1]), P(it[2]), "pdf"))
                elif op == "re":
                    r = it[1]
                    c = [pymupdf.Point(r.x0, r.y0), pymupdf.Point(r.x1, r.y0), pymupdf.Point(r.x1, r.y1),
                         pymupdf.Point(r.x0, r.y1)]
                    for a, b in zip(c, c[1:] + c[:1]):
                        d.segments.append(Segment(P(a), P(b), "pdf"))
                elif op == "qu":
                    q = it[1]
                    c = [q.ul, q.ur, q.lr, q.ll]
                    for a, b in zip(c, c[1:] + c[:1]):
                        d.segments.append(Segment(P(a), P(b), "pdf"))
                elif op == "c":
                    # Bezier curve: in plans these are mostly door swings.
                    d.marks.append(Mark("door", [P(it[1]), P(it[4])], "pdf"))

        text_all = []
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                t = " ".join(s["text"] for s in line["spans"]).strip()
                if not t:
                    continue
                x0, y0, x1, y1 = line["bbox"]
                d.labels.append(Label(t, ((x0 + x1) / 2, H - (y0 + y1) / 2), y1 - y0))
                text_all.append(t)
    finally:
        doc.close()

    m = SCALE_RE.search(" ".join(text_all))
    if m and 10 <= int(m.group(1)) <= 1000:
        ratio = int(m.group(1))
        d.units = f"1:{ratio} (from drawing note)"
        d.units_status = "measured"
    else:
        ratio = 100
        d.units = "1:100 (assumed)"
        d.units_status = "inferred"
        d.scale_note = (
            "No scale note (like 1:100) found on the PDF, so 1:100 was assumed. "
            "Use Calibrate on a dimension you know to fix the scale."
        )
    return d, PT_MM * ratio
