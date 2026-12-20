# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Runs INSIDE Blender (bpy), started by the job runner:

    Blender -b --factory-startup --python blender_scene.py -- spec.json

Imports the project GLB, adds sun/sky and room lights from the lighting preset, sets
the camera (one view for a still, one keyframe per frame for a video) and renders
PNGs into spec["out_dir"]. Prints "CP_PROGRESS <done> <total>" lines for the runner.
Works with Blender 4.2+ and 5.x.
"""

import json
import math
import os
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import blender_look as look  # noqa: E402

spec = json.load(open(sys.argv[sys.argv.index("--") + 1]))


def say(*a):
    print(*a, flush=True)


def _settings(scene):
    r = scene.render
    r.resolution_x, r.resolution_y = spec["width"], spec["height"]
    r.resolution_percentage = 100
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGB"
    try:
        scene.view_settings.view_transform = "AgX"
        for look in ("AgX - Medium High Contrast", "Medium High Contrast"):
            try:
                scene.view_settings.look = look
                break
            except TypeError:
                continue
        if spec.get("white") and spec["engine"] == "cycles" and hasattr(scene.view_settings, "use_white_balance"):
            scene.view_settings.use_white_balance = True
            scene.view_settings.white_balance_temperature = spec["white"]
        scene.view_settings.exposure = spec.get("exposure", 0.0)
    except Exception:
        pass

    if spec["engine"] == "cycles":
        r.engine = "CYCLES"
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for dev_type in ("METAL", "OPTIX", "CUDA", "HIP", "ONEAPI"):
            try:
                prefs.compute_device_type = dev_type
                prefs.get_devices()
                if any(d.type == dev_type for d in prefs.devices):
                    for d in prefs.devices:
                        d.use = True
                    scene.cycles.device = "GPU"
                    break
            except Exception:
                continue
        c = scene.cycles
        c.samples = spec["samples"]
        c.use_adaptive_sampling = True
        c.adaptive_threshold = 0.02
        c.use_denoising = True
        c.denoiser = "OPENIMAGEDENOISE"
        c.max_bounces, c.diffuse_bounces, c.glossy_bounces, c.transparent_max_bounces = 8, 5, 4, 12
        c.sample_clamp_indirect = 8.0
        c.caustics_reflective = c.caustics_refractive = False
    else:
        for eng in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
            try:
                r.engine = eng
                break
            except TypeError:
                continue
        ev = scene.eevee
        ev.taa_render_samples = spec["samples"]
        for attr, val in (("use_raytracing", True), ("use_shadows", True), ("use_gtao", True)):
            if hasattr(ev, attr):
                try:
                    setattr(ev, attr, val)
                except Exception:
                    pass
    return r


BOARD = spec["kind"] == "board"
VARIANTS = spec.get("variants") or [{"glb": spec.get("glb"), "lighting": spec.get("lighting"), "mood": spec.get("mood", "day")}]


def _setup(glb, L, mood="day"):
    """Fresh scene: the model, sky, sun, room lights, camera. Returns (scene, camera)."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=glb)
    scene = bpy.context.scene
    _settings(scene)
    look.apply(scene, spec, L, mood)
    cam = _camera(scene)
    return scene, cam


def _camera(scene):
    cam_data = bpy.data.cameras.new("Camera")
    cam_data.lens_unit = "FOV"
    cam_data.angle = math.radians(spec.get("fov", 75))
    cam_data.clip_start = 0.05
    cam_data.clip_end = 500
    cam = bpy.data.objects.new("Camera", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    return cam


def gl2bl(p):  # glTF (x, y-up, z) → Blender (x, -z, y)
    return Vector((p[0], -p[2], p[1]))


def aim(cam, frame):
    pos, tgt = gl2bl(frame[:3]), gl2bl(frame[3:6])
    cam.location = pos
    d = tgt - pos
    if spec.get("upright") and Vector((d.x, d.y)).length > 0.5:
        # an architect's camera: level, with the lens shifted, so walls stay vertical
        slope = d.z / Vector((d.x, d.y)).length
        cam.data.shift_y = max(-0.35, min(0.35, slope / (2 * math.tan(cam.data.angle / 2))))
        d.z = 0
    cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()


frames = spec["frames"]
scene, cam = _setup(VARIANTS[0]["glb"], VARIANTS[0]["lighting"], VARIANTS[0].get("mood", "day"))
if spec["kind"] in ("still", "board"):
    aim(cam, frames[0])
    scene.frame_start = scene.frame_end = 1
else:
    prev = None
    for i, f in enumerate(frames, start=1):
        aim(cam, f)
        if prev is not None:  # keep euler continuous so interpolation never spins the long way
            cam.rotation_euler.make_compatible(prev)
        prev = cam.rotation_euler.copy()
        cam.keyframe_insert("location", frame=i)
        cam.keyframe_insert("rotation_euler", frame=i)
    scene.frame_start, scene.frame_end = 1, len(frames)
    scene.render.fps = spec["fps"]

r = _settings(scene)
out = spec["out_dir"]
total = len(VARIANTS) if BOARD else scene.frame_end - scene.frame_start + 1
done = [0]


def _post(_scene, *_):
    done[0] += 1
    say(f"CP_PROGRESS {done[0]} {total}")


if not BOARD:
    bpy.app.handlers.render_post.append(_post)
say(f"CP_START {total}")
if BOARD:
    # the same camera, one render per variant (a facade style, a lighting mood…)
    for k, var in enumerate(VARIANTS):
        if k:
            scene, cam = _setup(var["glb"], var["lighting"], var.get("mood", "day"))
            aim(cam, frames[0])
            r = _settings(scene)
        r.filepath = os.path.join(out, f"v{k}.png")
        bpy.ops.render.render(write_still=True)
        _post(None)
elif spec["kind"] == "still":
    r.filepath = os.path.join(out, "still.png")
    bpy.ops.render.render(write_still=True)
else:
    os.makedirs(os.path.join(out, "frames"), exist_ok=True)
    r.filepath = os.path.join(out, "frames", "f_")
    bpy.ops.render.render(animation=True)
say("CP_DONE")
