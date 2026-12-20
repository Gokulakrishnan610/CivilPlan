# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""R4: scanned plans, hand-drafted sheets and phone photos read like a CAD file."""

import pytest

from civilplan_engine.ingest import import_file
from civilplan_engine.samples import write_sample_dxf, write_sample_pdf
from civilplan_engine.vision import ocr
from civilplan_engine.vision.evaluate import score
from civilplan_engine.vision.synth import make_variants

HAS_OCR = ocr.engine_name() is not None


@pytest.fixture(scope="module")
def sheets(tmp_path_factory):
    d = tmp_path_factory.mktemp("vision")
    truth = import_file(write_sample_dxf(d / "truth.dxf"))
    pdf = write_sample_pdf(d / "truth.pdf")
    return truth, make_variants(d / "sheets", truth, pdf)


@pytest.mark.parametrize("variant", ["cad_scan", "cad_scan_lo", "hand_solid", "skewed", "photo", "scan_pdf"])
def test_variant_reads_like_the_cad_file(sheets, variant):
    truth, files = sheets
    got = import_file(files[variant])
    s = score(truth, got)
    assert s["wall_recall"] >= 0.95 and s["wall_precision"] >= 0.95, s
    assert s["opening_recall"] >= 0.9, s
    assert got.source.underlay and got.source.underlay["mm_per_px"] > 0
    if HAS_OCR:  # names and scale come from the text on the sheet
        assert s["rooms"] == "5/5" and s["rooms_named"] >= 4, s
        assert s["scale_error_pct"] < 1.0 and s["scale_status"] == "measured", s
        assert s["door_swing_ok"] == "5/5", s


def test_without_ocr_the_scale_is_guessed_and_flagged(sheets, monkeypatch):
    truth, files = sheets
    monkeypatch.setattr(ocr, "engine_name", lambda: None)
    got = import_file(files["hand_solid"])
    assert got.source.units_status == "inferred"
    assert any(i.code == "scale_assumed" for i in got.issues)
    assert any("OCR" in n for n in got.source.notes)


def test_parse_lengths_and_sizes():
    assert ocr.parse_length("3000") == 3000
    assert ocr.parse_length("3.50") == 3500
    assert abs(ocr.parse_length("10'6\"") - 3200.4) < 0.1
    assert abs(ocr.parse_length("12'0\"") - 3657.6) < 0.1
    assert ocr.parse_length("3.0m") == 3000
    assert ocr.parse_length("BEDROOM") is None
    assert ocr.parse_size("4.00 X 3.50") == (4000, 3500)
    assert ocr.parse_size("12'7\" Х 10'11\"") is not None  # Cyrillic Х from OCR
    assert ocr.parse_size("3000x3500") == (3000, 3500)
    assert ocr.parse_size("1:50") is None


@pytest.mark.parametrize("variant", ["hand_solid", "cad_scan"])  # solid walls, double-line walls
def test_underlay_and_click_to_trace(sheets, variant, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from civilplan_engine.api import server
    from civilplan_engine.store.projects import ProjectStore

    truth, files = sheets
    server.store = ProjectStore()
    c = TestClient(server.app)
    f = files[variant]
    b = c.post("/projects/import", files={"file": (f.name, f.read_bytes())}).json()
    pid = b["id"]
    png = c.get(f"/projects/{pid}/underlay.png")
    assert png.status_code == 200 and png.content[:4] == b"\x89PNG"
    # click on the top outer wall, left of the window → a horizontal ~230 mm wall
    top = max(w["start"][1] for w in b["walls"])
    r = c.post(f"/projects/{pid}/trace", json={"point": [700, top]}).json()
    assert abs(r["start"][1] - r["end"][1]) < 1, r  # horizontal
    assert abs(r["start"][1] - top) < 60, r
    assert 180 <= r["thickness"] <= 280, r
    assert abs(r["end"][0] - r["start"][0]) > 900, r
    # nothing to trace in the middle of a room
    assert c.post(f"/projects/{pid}/trace", json={"point": [2000, 2000]}).status_code == 422


@pytest.fixture(scope="module")
def extra_sheets(tmp_path_factory):
    from civilplan_engine.samples import extras_building
    from civilplan_engine.vision.synth import make_extra_variants

    d = tmp_path_factory.mktemp("extras")
    sample = import_file(write_sample_dxf(d / "s.dxf"))
    extras = extras_building()
    return sample, extras, make_extra_variants(d, extras, sample)


@pytest.mark.parametrize("variant", ["x_outline", "x_solid", "x_photo"])
def test_angled_curved_walls_stairs_fixtures(extra_sheets, variant):
    _, extras, files = extra_sheets
    got = import_file(files[variant])
    s = score(extras, got)
    assert s["wall_recall"] >= 0.95 and s["wall_precision"] >= 0.95, s  # 45° wall and curved sit-out
    assert s["stairs"] == "1/1", s
    assert int(s["fixtures"].split("/")[0]) >= 3, s
    if HAS_OCR:
        assert s["rooms"] == "6/6" and s["rooms_named"] >= 5, s


@pytest.mark.skipif(not HAS_OCR, reason="sketch scale comes from handwritten room sizes")
def test_freehand_sketch(extra_sheets):
    sample, _, files = extra_sheets
    got = import_file(files["s_sketch"])
    s = score(sample, got)
    assert "sketch" in got.source.reader
    assert s["wall_recall"] >= 0.95 and s["rooms"] == "5/5", s
    assert s["scale_error_pct"] < 1.0, s
    assert all(w.status["thickness"] == "inferred" for w in got.walls)


def test_two_plans_on_one_sheet_become_two_projects(extra_sheets):
    from fastapi.testclient import TestClient

    from civilplan_engine.api import server
    from civilplan_engine.store.projects import ProjectStore

    _, _, files = extra_sheets
    server.store = ProjectStore()
    c = TestClient(server.app)
    f = files["two_plans"]
    r = c.post("/projects/import", files={"file": (f.name, f.read_bytes())}).json()
    assert len(r["siblings"]) == 1
    names = {p["name"] for p in c.get("/projects").json()["projects"]}
    if HAS_OCR:
        assert any("Ground Floor" in n for n in names) and any("First Floor" in n for n in names)


def test_dxf_round_trip_keeps_stairs_fixtures_and_curves(tmp_path):
    from civilplan_engine.export.dxf import to_dxf
    from civilplan_engine.samples import extras_building

    extras = extras_building()
    p = tmp_path / "extras.dxf"
    p.write_bytes(to_dxf(extras))
    got = import_file(p)
    s = score(extras, got)
    assert s["wall_recall"] >= 0.98 and s["openings_found"] == "11/11" and s["rooms"] == "6/6", s
    assert s["stairs"] == "1/1" and s["fixtures"] == "4/4", s
