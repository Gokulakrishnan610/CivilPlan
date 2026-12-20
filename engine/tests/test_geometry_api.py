# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import io

import trimesh
from fastapi.testclient import TestClient

from civilplan_engine.geometry.build3d import export_glb
from civilplan_engine.ingest import import_file


def test_glb_has_named_parts(sample_dxf):
    b = import_file(sample_dxf)
    scene = trimesh.load(io.BytesIO(export_glb(b)), file_type="glb")
    names = set(scene.graph.nodes_geometry)
    assert any(n.startswith("wall__") for n in names)
    assert sum(n.endswith("__leaf") for n in names) == sum(o.kind == "door" for o in b.openings)
    assert sum(n.endswith("__glass") for n in names) == sum(o.kind == "window" for o in b.openings)
    assert len([n for n in names if n.startswith("floor__")]) == len(b.rooms)
    lo, hi = scene.bounds
    assert abs(hi[1] - 3.0) < 1e-6  # Y-up, 3 m walls
    assert 10.0 < hi[0] - lo[0] < 10.5  # 10 m plan + wall thickness


def test_api_flow(sample_pdf):
    from civilplan_engine.api import server
    from civilplan_engine.store.projects import ProjectStore

    server.store = ProjectStore()  # use the per-test CIVILPLAN_HOME
    c = TestClient(server.app)
    assert c.get("/health").json()["ok"]

    with open(sample_pdf, "rb") as f:
        r = c.post("/projects/import", files={"file": ("plan.pdf", f, "application/pdf")})
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    assert c.get("/projects").json()["projects"][0]["id"] == pid

    room = r.json()["rooms"][0]
    r = c.post(f"/projects/{pid}/commands", json={"op": "rename_room", "params": {"id": room["id"], "name": "Hall"}})
    assert r.status_code == 200
    assert any(x["name"] == "Hall" for x in r.json()["rooms"])
    r = c.post(f"/projects/{pid}/commands", json={"op": "rename_room", "params": {"id": room["id"], "name": ""}})
    assert r.status_code == 422

    assert c.post(f"/projects/{pid}/undo").json()["rooms"][0]["name"] == room["name"]
    h = c.get(f"/projects/{pid}/history").json()
    assert h["can_redo"] and not h["can_undo"]
    assert any(x["name"] == "Hall" for x in c.post(f"/projects/{pid}/redo").json()["rooms"])

    glb = c.get(f"/projects/{pid}/model.glb")
    assert glb.status_code == 200 and glb.content[:4] == b"glTF"

    bad = c.post("/projects/import", files={"file": ("x.dwg", b"AC1032" + b"\0" * 50)})
    assert bad.status_code == 422 and "DXF" in bad.json()["detail"]
    assert c.get("/projects/doesnotexist").status_code == 404
    assert c.put("/system/profile", json={"tier": "pro"}).json()["tier"] == "pro"
