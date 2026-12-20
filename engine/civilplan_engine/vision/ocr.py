# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Text on the plan: room names, room sizes, dimensions, the scale note.

Engine order: Apple Vision on macOS (built into the OS, on-device, no download),
then RapidOCR if it is installed (Windows/Linux), else no OCR (the user names rooms
and calibrates the scale; everything else still works).
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass

import numpy as np


@dataclass
class Text:
    text: str
    x: int  # top-left, image pixels (y down)
    y: int
    w: int
    h: int
    conf: float

    @property
    def center(self) -> tuple[float, float]:
        return (self.x + self.w / 2, self.y + self.h / 2)


def engine_name() -> str | None:
    if sys.platform == "darwin":
        try:
            import Vision  # noqa: F401

            return "apple-vision"
        except Exception:
            pass
    try:
        import rapidocr_onnxruntime  # noqa: F401

        return "rapidocr"
    except Exception:
        return None


def _apple(gray: np.ndarray) -> list[Text]:
    import Quartz
    import Vision
    from Foundation import NSData

    h, w = gray.shape
    import cv2

    ok, png = cv2.imencode(".png", gray)
    data = NSData.dataWithBytes_length_(png.tobytes(), len(png))
    src = Quartz.CGImageSourceCreateWithData(data, None)
    cg = Quartz.CGImageSourceCreateImageAtIndex(src, 0, None)
    # Vision can refuse a request when the machine is short of memory or the Neural Engine is busy
    # (another app doing ML). Retry, then fall back to the CPU, instead of silently reading nothing.
    import logging
    import time

    req = None
    for attempt in range(4):
        req = Vision.VNRecognizeTextRequest.alloc().init()
        # "accurate" needs an on-device model that can fail to load when memory is short (an e5rt
        # error); "fast" still works then, and reads plan labels and dimensions well enough.
        req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate if attempt < 2
                                 else Vision.VNRequestTextRecognitionLevelFast)
        req.setUsesLanguageCorrection_(False)  # plans are labels and numbers, not prose
        handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cg, None)
        ok, err = handler.performRequests_error_([req], None)
        if ok and (req.results() or attempt == 3):
            break
        logging.getLogger("civilplan.ocr").warning("Apple Vision attempt %d failed: %s", attempt + 1, err)
        time.sleep(0.4 * (attempt + 1))
    else:
        return []
    if req is None:
        return []
    out = []
    for r in req.results() or []:
        cand = r.topCandidates_(1)
        if not cand:
            continue
        c = cand[0]
        bb = r.boundingBox()  # normalised, origin bottom-left
        x = int(bb.origin.x * w)
        y = int((1 - bb.origin.y - bb.size.height) * h)
        out.append(Text(str(c.string()), x, y, int(bb.size.width * w), int(bb.size.height * h), float(c.confidence())))
    return out


def _rapid(gray: np.ndarray) -> list[Text]:
    from rapidocr_onnxruntime import RapidOCR

    res, _ = RapidOCR()(gray)
    out = []
    for box, txt, conf in res or []:
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        out.append(Text(txt, int(min(xs)), int(min(ys)), int(max(xs) - min(xs)), int(max(ys) - min(ys)), float(conf)))
    return out


def read_text(gray: np.ndarray) -> tuple[list[Text], str | None]:
    """OCR the whole sheet. Small images are upscaled first: plan labels are tiny."""
    import cv2

    eng = engine_name()
    k = 2.0 if max(gray.shape) < 2000 else 1.0
    img = cv2.resize(gray, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC) if k != 1 else gray
    try:
        if eng == "apple-vision":
            out = _apple(img)
        elif eng == "rapidocr":
            out = _rapid(img)
        else:
            return [], None
    except Exception:
        return [], None
    for t in out:
        t.x, t.y, t.w, t.h = int(t.x / k), int(t.y / k), int(t.w / k), int(t.h / k)
    if eng == "apple-vision":
        _fix_upside_down(gray, out)
    return out, eng


def _fix_upside_down(gray: np.ndarray, texts: list[Text]) -> None:
    """OCR sometimes reads a label rotated 180° ('SIT-OUT' → 'LNO-1IS'). Re-read words that
    aren't room words or sizes upside down, and keep the reading that is."""
    import cv2

    from ..cbr.derive import ROOM_WORDS

    for t in texts:
        if not is_label(t.text) or ROOM_WORDS.search(t.text) or parse_size(t.text):
            continue
        pad = max(4, t.h // 2)
        crop = gray[max(0, t.y - pad):t.y + t.h + pad, max(0, t.x - pad):t.x + t.w + pad]
        if crop.size == 0:
            continue
        crop = cv2.resize(cv2.rotate(crop, cv2.ROTATE_180), None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        try:
            alt = _apple(crop)
        except Exception:
            continue
        if alt and ROOM_WORDS.search(alt[0].text):
            t.text = alt[0].text


# ---- reading numbers on plans ----------------------------------------------------------

_FT_IN = re.compile(r"(\d{1,3})\s*['’′]\s*[-–\s]?\s*(\d{1,2}(?:\.\d+)?)?\s*(?:\"|”|″|'')?")
_NUM = re.compile(r"\d+(?:[.,]\d+)?")
SCALE_RE = re.compile(r"1\s*[:/]\s*(\d{2,4})")


_FT_IN_LOOSE = re.compile(r"(\d{1,3})\s*['’′\"”″]\s*[-–]?\s*(\d{1,2})\s*['’′\"”″]*")


def parse_length(s: str) -> float | None:
    """'3000' → 3000 mm, '3.00' → 3000 mm, "10'6\"" / 10'-6 → 3200.4 mm, '3.0m' → 3000 mm.
    Handwriting OCR often mixes up ' and \", so 12"7" is read as 12 ft 7 in too."""
    t = s.strip().lower().replace(",", ".")
    loose = _FT_IN_LOOSE.fullmatch(t)
    if loose and ("'" in t or "’" in t or "′" in t or t.count('"') + t.count("”") >= 2):
        ft, inch = float(loose.group(1)), float(loose.group(2))
        if inch < 12:
            return (ft * 12 + inch) * 25.4
    m = _FT_IN.fullmatch(t) or (_FT_IN.match(t) if "'" in t or "’" in t or "′" in t else None)
    if m and ("'" in t or "’" in t or "′" in t):
        ft = float(m.group(1))
        inch = float(m.group(2) or 0)
        if inch >= 12:
            return None
        return (ft * 12 + inch) * 25.4
    t = t.replace(" ", "")
    unit = 1.0
    if t.endswith("mm"):
        t = t[:-2]
    elif t.endswith("cm"):
        t, unit = t[:-2], 10.0
    elif t.endswith("m"):
        t, unit = t[:-1], 1000.0
    if not re.fullmatch(r"\d+(?:\.\d+)?", t):
        return None
    v = float(t)
    if unit != 1.0:
        return v * unit
    if "." in t:  # 3.50 → metres
        return v * 1000 if v < 60 else None
    return v if 300 <= v <= 60000 else None  # plain integers are millimetres on Indian plans


_SIZE = re.compile(r"(.+?)\s*[x×X\*\u0425\u0445]\s*(.+)")  # OCR sometimes returns Cyrillic Х for X


def parse_size(s: str) -> tuple[float, float] | None:
    """Room size notes: '4.00 X 3.50', "12'0\" x 10'6\"", '3000x3500'."""
    m = _SIZE.fullmatch(s.strip())
    if not m:
        return None
    a, b = parse_length(m.group(1)), parse_length(m.group(2))
    if a and b and 900 <= a <= 20000 and 900 <= b <= 20000:
        return a, b
    return None


def is_label(s: str) -> bool:
    """Words (room names), not numbers."""
    letters = sum(ch.isalpha() for ch in s)
    return letters >= 2 and letters >= len(s.replace(" ", "")) * 0.5
