# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Offline client package: one zip the engineer can send to a client.

  index.html        opens by double-click, no internet: 3D model you can orbit and
                    walk through, room schedule, renders and walkthrough video
  model.glb         the 3D model (opens in Windows 3D Viewer, Blender, SketchUp...)
  renders/*.png     finished stills
  walkthrough.mp4   the newest finished video
  README.txt

The viewer (three.js) is pre-built from apps/desktop/src/client/viewer.ts into
client_viewer.js next to this file (npm run build:client-viewer).
"""

from __future__ import annotations

import base64
import html
import json
import time
import zipfile
from pathlib import Path

from ..assets.materials import STYLES
from ..cbr.models import Building
from ..design.tour import plan_tour
from ..geometry.build3d import Quality, export_glb, floor_surface
from ..assets.materials import SURFACES

VIEWER_JS = Path(__file__).with_name("client_viewer.js")


def build_package(b: Building, q: Quality, renders_dir: Path, jobs, out: Path) -> Path:
    glb = export_glb(b, q)
    done = [j for j in jobs.list(renders_dir) if j["status"] == "done" and j["outputs"]]
    stills = [j for j in done if j["kind"] == "still"]
    videos = [j for j in done if j["kind"] in ("video", "capture")]
    video = videos[0] if videos else None
    tour = plan_tour(b, fps=30)

    rows = "".join(
        f"<tr><td>{html.escape(r.name)}</td><td>{r.area_m2:.1f} m²</td><td>{r.area_m2 * 10.7639:.0f} sq ft</td>"
        f"<td>{html.escape(SURFACES.get(floor_surface(b, r), {}).get('name', ''))}</td></tr>"
        for r in sorted(b.rooms, key=lambda r: -r.area_m2)
    )
    total = sum(r.area_m2 for r in b.rooms)
    gallery = "".join(
        f'<figure><img src="renders/{i + 1:02d}.png" alt="{html.escape(j["title"])}"><figcaption>{html.escape(j["title"])}</figcaption></figure>'
        for i, j in enumerate(stills[:12])
    )
    video_html = (
        '<section><h2>Walkthrough video</h2><video src="walkthrough.mp4" controls playsinline></video></section>'
        if video else ""
    )
    js = VIEWER_JS.read_text() if VIEWER_JS.exists() else "document.getElementById('viewer').textContent='3D viewer not available in this build.'"
    data = {
        "glb": base64.b64encode(glb).decode(),
        "rooms": [{"name": r.name, "center": None} for r in b.rooms],
        "tour": {"fps": tour["fps"], "frames": tour["frames"], "chapters": tour["chapters"]},
        "lighting": b.finishes.lighting,
    }
    style = STYLES.get(b.finishes.style, {}).get("name", "")
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(b.name)} — 3D walkthrough</title>
<style>
:root{{--ink:#22201c;--muted:#6f6a61;--paper:#f6f3ee;--line:#e3ddd2;--accent:#ff5a1f}}
*{{box-sizing:border-box}}body{{margin:0;font:15px/1.5 -apple-system,Segoe UI,Roboto,sans-serif;color:var(--ink);background:var(--paper)}}
header{{padding:28px 32px 8px}}h1{{margin:0;font-size:28px;letter-spacing:-.02em}}.sub{{color:var(--muted)}}
main{{padding:0 32px 48px;max-width:1200px}}section{{margin-top:28px}}h2{{font-size:17px;margin:0 0 10px}}
#viewer{{position:relative;height:min(70vh,640px);border-radius:14px;overflow:hidden;background:#e9e4da;border:1px solid var(--line)}}
#viewer canvas{{display:block;width:100%;height:100%}}
.bar{{position:absolute;left:12px;top:12px;display:flex;gap:6px;flex-wrap:wrap}}
.bar button{{font:inherit;font-size:13px;border:1px solid var(--line);background:#fffdf9;border-radius:999px;padding:5px 12px;cursor:pointer}}
.bar button.on{{background:var(--ink);color:#fff;border-color:var(--ink)}}
.help{{position:absolute;left:12px;bottom:10px;font-size:12px;color:var(--muted);background:#fffdf9cc;padding:3px 10px;border-radius:999px}}
table{{border-collapse:collapse;width:100%;max-width:720px;background:#fffdf9;border:1px solid var(--line);border-radius:10px}}
td,th{{padding:8px 12px;border-bottom:1px solid var(--line);text-align:left}}th{{font-size:12px;color:var(--muted);font-weight:600}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:14px}}
figure{{margin:0;background:#fffdf9;border:1px solid var(--line);border-radius:10px;overflow:hidden}}figure img{{width:100%;display:block}}
figcaption{{padding:8px 12px;font-size:13px;color:var(--muted)}}video{{width:100%;max-width:960px;border-radius:12px;background:#000}}
footer{{padding:24px 32px;color:var(--muted);font-size:12px}}
</style></head><body>
<header><h1>{html.escape(b.name)}</h1>
<div class="sub">{len(b.rooms)} rooms · {total:.1f} m² carpet area{(' · ' + html.escape(style) + ' finishes') if style else ''} · prepared {time.strftime('%d %b %Y')}</div></header>
<main>
<section><h2>Explore the house</h2><div id="viewer"><div class="bar" id="bar"></div><div class="help" id="help"></div></div></section>
{video_html}
{'<section><h2>Renders</h2><div class="grid">' + gallery + '</div></section>' if gallery else ''}
<section><h2>Rooms</h2><table><tr><th>Room</th><th>Carpet area</th><th></th><th>Floor</th></tr>{rows}
<tr><th>Total</th><th>{total:.1f} m²</th><th>{total * 10.7639:.0f} sq ft</th><th></th></tr></table></section>
</main>
<footer>Made with CivilPlan. Furniture and finishes are indicative. Areas are carpet areas measured inside the walls.</footer>
<script id="cp-data" type="application/json">{json.dumps(data).replace("</", "<\\/")}</script>
<script>{js.replace("</script", "<\\/script")}</script>
</body></html>"""

    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("index.html", page)
        z.writestr("model.glb", glb, compress_type=zipfile.ZIP_STORED)
        for i, j in enumerate(stills[:12]):
            z.write(renders_dir / j["id"] / "still.png", f"renders/{i + 1:02d}.png", compress_type=zipfile.ZIP_STORED)
        if video:
            z.write(renders_dir / video["id"] / "walkthrough.mp4", "walkthrough.mp4", compress_type=zipfile.ZIP_STORED)
        z.writestr("README.txt", (
            f"{b.name}\n\n"
            "Open index.html in any web browser (double-click it). Everything works offline.\n"
            "  - Drag to look around the 3D model, scroll to zoom, or press 'Walk' and use W A S D.\n"
            "  - 'Play tour' follows the same route as the video.\n"
            "model.glb opens in Windows 3D Viewer, macOS Preview/Quick Look (via Reality Converter), Blender or SketchUp.\n"
        ))
    return out
