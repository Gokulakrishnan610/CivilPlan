# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""DWG in and out through a converter installed on this computer.

DWG is a closed format. We don't link a DWG library into the app; we call a converter the
user installs, as a separate program:
  1. ODA File Converter (free download from the Open Design Alliance), preferred
  2. LibreDWG's dwg2dxf / dxf2dwg (GPL, run as a separate program only)
If neither is installed, the error says how to get one, or to save the drawing as DXF.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path

HELP = ("To open DWG files, install the free ODA File Converter (opendesign.com → Guest Files → ODA File Converter), "
        "then try again. Or save the drawing as DXF in your CAD program (File → Save As → DXF) and upload that.")


class ConverterMissing(ValueError):
    pass


def _oda() -> str | None:
    env = os.environ.get("CIVILPLAN_ODA")
    if env and Path(env).is_file():
        return env
    cands = []
    sysname = platform.system()
    if sysname == "Darwin":
        cands += [p / "Contents/MacOS/ODAFileConverter" for p in Path("/Applications").glob("ODAFileConverter*.app")]
    elif sysname == "Windows":
        for root in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", "")):
            if root:
                cands += list(Path(root, "ODA").glob("ODAFileConverter*/ODAFileConverter.exe"))
    else:
        cands += [Path("/usr/bin/ODAFileConverter"), Path("/usr/local/bin/ODAFileConverter")]
    found = shutil.which("ODAFileConverter")
    if found:
        cands.insert(0, Path(found))
    return next((str(c) for c in cands if c.is_file()), None)


def converter() -> dict:
    """What this computer can do with DWG files (shown in the app)."""
    oda = _oda()
    if oda:
        return {"name": "ODA File Converter", "path": oda, "read": True, "write": True}
    d2x, x2d = shutil.which("dwg2dxf"), shutil.which("dxf2dwg")
    if d2x:
        return {"name": "LibreDWG", "path": d2x, "read": True, "write": bool(x2d)}
    return {"name": None, "path": None, "read": False, "write": False, "help": HELP}


def _run_oda(oda: str, src_dir: Path, out_dir: Path, out_fmt: str, version: str) -> None:
    # ODAFileConverter <in dir> <out dir> <version> <DWG|DXF> <recurse 0/1> <audit 0/1> [filter]
    cmd = [oda, str(src_dir), str(out_dir), version, out_fmt, "0", "1"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        raise ValueError(f"The DWG converter failed: {(r.stderr or r.stdout)[-300:]}")


def dwg_to_dxf(path: Path) -> Path:
    """Convert to a DXF next to a temp copy and return its path."""
    c = converter()
    if not c["read"]:
        raise ConverterMissing(HELP)
    out = Path(tempfile.mkdtemp(prefix="cp-dwg-"))
    if c["name"] == "ODA File Converter":
        src = out / "in"
        src.mkdir()
        shutil.copy2(path, src / path.name)
        _run_oda(c["path"], src, out, "DXF", "ACAD2018")
    else:
        r = subprocess.run([c["path"], "-y", "-o", str(out / (path.stem + ".dxf")), str(path)],
                           capture_output=True, text=True, timeout=180)
        if r.returncode != 0 and not (out / (path.stem + ".dxf")).exists():
            raise ValueError(f"The DWG converter failed: {(r.stderr or r.stdout)[-300:]}")
    dxf = out / (path.stem + ".dxf")
    if not dxf.exists():
        found = list(out.glob("*.dxf"))
        if not found:
            raise ValueError("The DWG converter didn't produce a drawing. The file may be damaged or a newer DWG version.")
        dxf = found[0]
    return dxf


def dxf_to_dwg(dxf_bytes: bytes, stem: str) -> bytes:
    c = converter()
    if not c["write"]:
        raise ConverterMissing("Saving DWG needs the free ODA File Converter (opendesign.com → Guest Files → "
                               "ODA File Converter). Meanwhile, the DXF export opens in every CAD program.")
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "in"
        src.mkdir()
        (src / f"{stem}.dxf").write_bytes(dxf_bytes)
        outd = Path(td) / "out"
        outd.mkdir()
        if c["name"] == "ODA File Converter":
            _run_oda(c["path"], src, outd, "DWG", "ACAD2018")
        else:
            subprocess.run([shutil.which("dxf2dwg"), "-y", "-o", str(outd / f"{stem}.dwg"), str(src / f"{stem}.dxf")],
                           capture_output=True, timeout=180)
        out = outd / f"{stem}.dwg"
        if not out.exists():
            raise ValueError("The DWG converter didn't write a file.")
        return out.read_bytes()
