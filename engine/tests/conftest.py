# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import pytest

from civilplan_engine.samples import write_sample_dxf, write_sample_pdf


@pytest.fixture(scope="session")
def sample_dxf(tmp_path_factory):
    return write_sample_dxf(tmp_path_factory.mktemp("s") / "sample.dxf")


@pytest.fixture(scope="session")
def sample_pdf(tmp_path_factory):
    return write_sample_pdf(tmp_path_factory.mktemp("s") / "sample.pdf")


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("CIVILPLAN_HOME", str(tmp_path / "home"))
