# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""File detection and adapter selection."""

from __future__ import annotations

from pathlib import Path

from ..cbr.models import Building
from ..understand.build import build_building
from .pdf import NeedsVision  # noqa: F401  (re-exported for the API)

SUPPORTED = {".ifc": "ifc", ".dwg": "dwg", ".dxf": "dxf", ".pdf": "pdf", ".png": "image", ".jpg": "image", ".jpeg": "image", ".webp": "image",
             ".tif": "image", ".tiff": "image", ".bmp": "image", ".heic": "image", ".heif": "image"}
COMING = {
    ".rvt": "Revit files need the Revit plugin (R8). Export IFC or DXF from Revit for now.",
}


class UnsupportedFile(ValueError):
    pass


def sniff(path: Path) -> str:
    """Detect format from content first, extension second."""
    head = path.read_bytes()[:2048]
    if head.startswith(b"%PDF"):
        return "pdf"
    if head[:3] == b"AC1" and head[3:6].isdigit():
        return "dwg"
    if head.startswith(b"ISO-10303-21"):
        return "ifc"
    if (head.startswith(b"\x89PNG") or head.startswith(b"\xff\xd8") or head[:4] in (b"II*\x00", b"MM\x00*")
            or (head.startswith(b"RIFF") and head[8:12] == b"WEBP") or head.startswith(b"BM")
            or head[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1", b"ftypmsf1", b"ftyphevc")):
        return "image"
    text = head.decode("latin-1", errors="ignore")
    if "SECTION" in text and ("HEADER" in text or "ENTITIES" in text or "CLASSES" in text):
        return "dxf"
    ext = path.suffix.lower()
    if ext in COMING:
        raise UnsupportedFile(COMING[ext])
    if ext in SUPPORTED:
        return SUPPORTED[ext]
    raise UnsupportedFile(f"Unsupported file type '{ext or 'unknown'}'. Upload a DXF, DWG, IFC, PDF or an image of the plan.")


def import_files(path: str | Path, name: str | None = None) -> list[Building]:
    """Every plan in the file: a sheet with a ground and first floor plan gives two buildings."""
    path = Path(path)
    kind = sniff(path)
    nm = name or path.stem.replace("_", " ").replace("-", " ").strip().title() or "Untitled"
    if kind == "image" or (kind == "pdf" and _is_scanned_pdf(path)):
        from ..vision.read import read_images

        return read_images(path, nm)
    if kind in ("dxf", "dwg", "pdf"):
        return _vector_plans(path, kind, nm, name)
    return [import_file(path, name)]


def _vector_plans(path: Path, kind: str, nm: str, name: str | None) -> list[Building]:
    """A CAD drawing or vector PDF with several plans side by side: one building each,
    named from the title near it ("GROUND FLOOR PLAN")."""
    from ..vision.read import TITLE, _clusters, _sub_raw

    if kind == "pdf":
        from .pdf import read_pdf

        raw, factor = read_pdf(path)
        src = path
    else:
        from .dxf import read_dxf

        src = path
        if kind == "dwg":
            from .dwg import dwg_to_dxf

            src = dwg_to_dxf(path)
        raw, factor = read_dxf(src)
    b = build_building(raw, factor, nm)
    groups = _clusters(b)
    if len(groups) < 2:
        return [import_file(path, name)]
    k = b.source.unit_factor or 1.0
    ox, oy = b.source.origin_offset
    plans = []
    for (minx, miny, maxx, maxy), _, _ in sorted(groups, key=lambda g: (round(-g[0][3] / 5000), g[0][0])):
        m = 600
        box = ((minx - m + ox) / k, (miny - m + oy) / k, (maxx + m + ox) / k, (maxy + m + oy) / k)  # drawing units
        bw, bh = box[2] - box[0], box[3] - box[1]
        title = None
        for lb in raw.labels:
            if TITLE.search(lb.text) and box[0] - 0.1 * bw <= lb.at[0] <= box[2] + 0.1 * bw \
                    and (box[1] - 0.3 * bh <= lb.at[1] < box[1] or box[3] < lb.at[1] <= box[3] + 0.3 * bh):
                title = " ".join(lb.text.split()).title()
        sub = _sub_raw(raw, box, 0)
        pb = build_building(sub, k, f"{nm} – {title}" if title else f"{nm} – plan {len(plans) + 1}",
                            units_status=b.source.units_status)
        if pb.rooms:
            pb.source.kind = kind
            pb.source.filename = path.name
            pb.source.notes.append(f"This drawing has {len(groups)} plans; each became its own project.")
            plans.append(pb)
    return plans if len(plans) >= 2 else [import_file(path, name)]


def _is_scanned_pdf(path: Path) -> bool:
    from .pdf import read_pdf

    try:
        read_pdf(path)
        return False
    except NeedsVision:
        return True
    except Exception:
        return False


def import_file(path: str | Path, name: str | None = None) -> Building:
    path = Path(path)
    kind = sniff(path)
    name = name or path.stem.replace("_", " ").replace("-", " ").strip().title() or "Untitled"
    if kind == "ifc":
        from .ifc import read_ifc

        return read_ifc(path, name)
    if kind == "dwg":
        from .dwg import dwg_to_dxf

        dxf = dwg_to_dxf(path)
        from .dxf import read_dxf

        raw, factor = read_dxf(dxf)
        b = build_building(raw, factor, name)
        b.source.filename, b.source.kind = path.name, "dwg"
        return b
    if kind == "dxf":
        from .dxf import read_dxf

        raw, factor = read_dxf(path)
        return build_building(raw, factor, name)
    if kind == "image":
        from ..vision.read import read_image

        return read_image(path, name)
    from .pdf import read_pdf

    try:
        raw, factor = read_pdf(path)
    except NeedsVision:  # a scanned PDF: read it like a photo of the plan
        from ..vision.read import read_image

        return read_image(path, name)
    return build_building(raw, factor, name)  # an assumed scale shows up via raw.scale_note
