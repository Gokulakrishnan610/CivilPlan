# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import ezdxf
import pytest

from civilplan_engine.ingest import UnsupportedFile, import_file
from civilplan_engine.samples import OPENINGS

EXPECTED_ROOMS = {"Living", "Kitchen", "Bedroom 1", "Toilet", "Bedroom 2"}


def _check_sample(b):
    assert len(b.walls) == 7
    assert {r.name for r in b.rooms} == EXPECTED_ROOMS
    kinds = sorted(o.kind for o in b.openings)
    assert kinds == sorted(k for *_, k in OPENINGS)
    assert sorted(round(o.width) for o in b.openings) == sorted(int(w) for _, _, w, _ in OPENINGS)
    ext = [w for w in b.walls if w.thickness == 230]
    assert len(ext) == 4
    areas = {r.name: r.area_m2 for r in b.rooms}
    # carpet area of a 6.0 x 4.5 m (centreline) living room is ~25 m²
    assert 24 < areas["Living"] < 27
    assert not [i for i in b.issues if i.severity == "error"]


def test_dxf_sample(sample_dxf):
    b = import_file(sample_dxf)
    _check_sample(b)
    assert b.source.units == "mm" and b.source.units_status == "measured"
    assert all(o.confidence >= 0.9 for o in b.openings)


def test_pdf_sample_same_model(sample_pdf):
    b = import_file(sample_pdf)
    _check_sample(b)
    assert b.source.units.startswith("1:50")
    assert b.source.origin_offset != (0.0, 0.0)  # drawing was placed on a sheet


def test_unitless_dxf_in_metres_is_inferred(tmp_path):
    doc = ezdxf.new()
    doc.header["$INSUNITS"] = 0  # unitless, as many real files are
    msp = doc.modelspace()
    for (a, b) in [((0, 0), (5, 0)), ((0, 0.23), (5, 0.23)), ((0, 0), (0, 4)), ((0.23, 0.23), (0.23, 4)),
                   ((0, 4), (5, 4)), ((0.23, 3.77), (4.77, 3.77)), ((5, 0), (5, 4)), ((4.77, 0.23), (4.77, 3.77))]:
        msp.add_line(a, b, dxfattribs={"layer": "WALLS"})
    p = tmp_path / "metres.dxf"
    doc.saveas(p)
    b = import_file(p)
    assert b.source.units == "m" and b.source.units_status == "inferred"
    assert all(abs(w.thickness - 230) < 1 for w in b.walls)
    assert len(b.rooms) == 1
    assert any(i.code == "units_inferred" for i in b.issues)


def test_dwg_and_images_explain_what_to_do(tmp_path):
    dwg = tmp_path / "plan.dwg"
    dwg.write_bytes(b"AC1032" + b"\0" * 100)
    from civilplan_engine.ingest.dwg import ConverterMissing, converter

    if not converter()["read"]:  # no DWG converter on this computer: say how to get one, or use DXF
        with pytest.raises(ConverterMissing, match="ODA File Converter.*DXF"):
            import_file(dwg)
    png = tmp_path / "plan.png"
    png.write_bytes(b"\x89PNG\r\n" + b"\0" * 100)  # a broken image
    with pytest.raises(ValueError, match="couldn't open"):
        import_file(png)
