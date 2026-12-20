# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Runs INSIDE Blender, imported by blender_scene.py: makes the imported model look like a photograph.

Materials are matched by the names geometry/build3d.py gives them. Textures are projected from three sides
(box mapping in metres), so nothing needs UVs. Every step works without the downloaded assets too.
"""

import math
import os
import random

import bpy
import numpy as np
from mathutils import Matrix, Vector


def base(name):
    """Material/object name without Blender's .001 suffix."""
    return name[:-4] if len(name) > 4 and name[-4] == "." and name[-3:].isdigit() else name


# ---- materials -------------------------------------------------------------------------------

_images = {}


def image(path, color):
    if path not in _images or _images[path][0] not in bpy.data.images:
        img = bpy.data.images.load(path, check_existing=True)
        img.colorspace_settings.name = "sRGB" if color else "Non-Color"
        px = np.empty(img.size[0] * img.size[1] * 4, np.float32)
        img.pixels.foreach_get(px)
        px = px.reshape(-1, 4)[::97, :3]
        mean = float((px ** 2.2 if color else px).mean())  # 8-bit pixels come back sRGB-encoded; nodes see linear
        _images[path] = (img.name, max(mean, 0.02))
    name, mean = _images[path]
    return bpy.data.images[name], mean


def bsdf_of(mat):
    if not mat.node_tree:
        return None
    return next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)


def put(bsdf, **kw):
    for k, v in kw.items():
        k = k.replace("_", " ")
        if k in bsdf.inputs:
            bsdf.inputs[k].default_value = v


def _tex(nt, path, vec, color):
    n = nt.nodes.new("ShaderNodeTexImage")
    n.image, mean = image(path, color)
    n.projection = "BOX"
    n.projection_blend = 0.25
    nt.links.new(vec, n.inputs["Vector"])
    return n.outputs["Color"], mean


def _coords(nt, size, rot=0.0):
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (1 / size,) * 3
    mp.inputs["Rotation"].default_value = (0, 0, rot)
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
    return mp.outputs["Vector"]


def _math(nt, op, a, b):
    n = nt.nodes.new("ShaderNodeMath")
    n.operation = op
    for i, v in enumerate((a, b)):
        if isinstance(v, (int, float)):
            n.inputs[i].default_value = v
        else:
            nt.links.new(v, n.inputs[i])
    return n.outputs[0]


def _multiply(nt, color, fac):
    n = nt.nodes.new("ShaderNodeVectorMath")
    n.operation = "SCALE"
    if isinstance(color, (tuple, list)):
        n.inputs[0].default_value = color[:3]
    else:
        nt.links.new(color, n.inputs[0])
    nt.links.new(fac, n.inputs["Scale"])
    return n.outputs[0]


def _bump(nt, height, strength, distance):
    n = nt.nodes.new("ShaderNodeBump")
    n.inputs["Strength"].default_value = strength
    n.inputs["Distance"].default_value = distance
    nt.links.new(height, n.inputs["Height"])
    return n.outputs["Normal"]


def dress(mat, tex, size, keep=True, amount=1.0, bump=0.3, depth=0.004, rough=None, bright=1.0, stain=0.0):
    """Give a material a real surface. keep: keep its own colour and take only the texture's light and
    dark; otherwise use the texture's colours."""
    b = bsdf_of(mat)
    if not b:
        return
    nt = mat.node_tree
    own = tuple(b.inputs["Base Color"].default_value)[:3]
    vec = _coords(nt, size)
    if tex and "diff" in tex:
        col, mean = _tex(nt, tex["diff"], vec, True)
        if keep:
            bw = nt.nodes.new("ShaderNodeRGBToBW")
            nt.links.new(col, bw.inputs[0])
            f = _math(nt, "ADD", _math(nt, "MULTIPLY", bw.outputs[0], amount / mean), 1 - amount)
            out = _multiply(nt, own, f)
        else:
            hs = nt.nodes.new("ShaderNodeBrightContrast")
            hs.inputs["Bright"].default_value = 0
            nt.links.new(col, hs.inputs[0])
            one = nt.nodes.new("ShaderNodeValue")
            one.outputs[0].default_value = bright
            out = _multiply(nt, hs.outputs[0], one.outputs[0])
        if stain:  # large soft blotches: no real wall is one colour
            nz = nt.nodes.new("ShaderNodeTexNoise")
            nz.inputs["Scale"].default_value = 0.6
            nz.inputs["Detail"].default_value = 6
            nt.links.new(nt.nodes.new("ShaderNodeTexCoord").outputs["Object"], nz.inputs["Vector"])
            fac = nz.outputs["Fac"] if "Fac" in nz.outputs else nz.outputs[0]
            out = _multiply(nt, out, _math(nt, "ADD", _math(nt, "MULTIPLY", fac, stain), 1 - stain / 2))
        for l in list(b.inputs["Base Color"].links):
            nt.links.remove(l)
        nt.links.new(out, b.inputs["Base Color"])
    if rough is not None:
        for l in list(b.inputs["Roughness"].links):
            nt.links.remove(l)
        b.inputs["Roughness"].default_value = rough
    if tex and "rough" in tex:
        r0 = b.inputs["Roughness"].default_value
        rc, mean = _tex(nt, tex["rough"], vec, False)
        for l in list(b.inputs["Roughness"].links):
            nt.links.remove(l)
        nt.links.new(_math(nt, "MINIMUM", _math(nt, "MULTIPLY", rc, r0 / mean), 1.0), b.inputs["Roughness"])
    if bump and tex and "disp" in tex:
        hc, _ = _tex(nt, tex["disp"], vec, False)
        nt.links.new(_bump(nt, hc, bump, depth), b.inputs["Normal"])


def glass(mat, tint=(0.9, 0.96, 0.97)):
    """Window glass that lets light straight through and reflects at an angle (fast and noise-free)."""
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix = nt.nodes.new("ShaderNodeMixShader")
    tr = nt.nodes.new("ShaderNodeBsdfTransparent")
    tr.inputs[0].default_value = (*tint, 1)
    gl = nt.nodes.new("ShaderNodeBsdfGlossy") if hasattr(bpy.types, "ShaderNodeBsdfGlossy") else nt.nodes.new("ShaderNodeBsdfAnisotropic")
    gl.inputs["Roughness"].default_value = 0.0
    fr = nt.nodes.new("ShaderNodeFresnel")
    fr.inputs["IOR"].default_value = 1.52
    nt.links.new(_math(nt, "MINIMUM", fr.outputs[0], 0.75), mix.inputs[0])
    nt.links.new(tr.outputs[0], mix.inputs[1])
    nt.links.new(gl.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs[0])
    if hasattr(mat, "surface_render_method"):
        mat.surface_render_method = "BLENDED"


def sheer(mat):
    b = bsdf_of(mat)
    nt = mat.node_tree
    col = tuple(b.inputs["Base Color"].default_value)
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix, mix2 = nt.nodes.new("ShaderNodeMixShader"), nt.nodes.new("ShaderNodeMixShader")
    tr, tl, df = (nt.nodes.new(f"ShaderNodeBsdf{k}") for k in ("Transparent", "Translucent", "Diffuse"))
    for n in (tl, df):
        n.inputs[0].default_value = col
    mix.inputs[0].default_value = 0.5
    mix2.inputs[0].default_value = 0.5
    nt.links.new(tl.outputs[0], mix.inputs[1])
    nt.links.new(df.outputs[0], mix.inputs[2])
    nt.links.new(tr.outputs[0], mix2.inputs[1])
    nt.links.new(mix.outputs[0], mix2.inputs[2])
    nt.links.new(mix2.outputs[0], out.inputs[0])
    if hasattr(mat, "surface_render_method"):
        mat.surface_render_method = "BLENDED"


def glow(mat, strength):
    b = bsdf_of(mat)
    col = tuple(b.inputs["Base Color"].default_value)
    put(b, Emission_Color=col, Emission_Strength=strength)


def art(mat, seed):
    """An abstract print: soft bands of colour around the material's own."""
    b = bsdf_of(mat)
    nt = mat.node_tree
    col = Vector(b.inputs["Base Color"].default_value[:3])
    nz = nt.nodes.new("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = 1.6
    nz.inputs["Distortion"].default_value = 1.5
    vec = _coords(nt, 1.0)
    nt.links.new(vec, nz.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "B_SPLINE" if seed % 2 else "CONSTANT"
    el = ramp.color_ramp.elements
    el[0].position, el[0].color = 0.36, (0.85, 0.80, 0.70, 1)
    el[1].position, el[1].color = 0.62, (*(col * 0.35), 1)
    for p, c in ((0.46, col), (0.54, Vector((0.80, 0.68, 0.48)))):
        e = el.new(p)
        e.color = (*c, 1)
    nt.links.new(nz.outputs[0], ramp.inputs[0])
    nt.links.new(ramp.outputs[0], b.inputs["Base Color"])


def leaf_material(name, rgb):
    mat = bpy.data.materials.new(name)
    if not mat.node_tree:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    oi = nt.nodes.new("ShaderNodeObjectInfo")
    k = _math(nt, "ADD", _math(nt, "MULTIPLY", geo.outputs["Random Per Island"], 0.7), 0.5)
    k = _math(nt, "MULTIPLY", k, _math(nt, "ADD", _math(nt, "MULTIPLY", oi.outputs["Random"], 0.4), 0.8))
    col = _multiply(nt, rgb, k)
    df = nt.nodes.new("ShaderNodeBsdfPrincipled")
    df.inputs["Roughness"].default_value = 0.55
    tl = nt.nodes.new("ShaderNodeBsdfTranslucent")
    warm = nt.nodes.new("ShaderNodeVectorMath")
    warm.operation = "MULTIPLY"
    warm.inputs[1].default_value = (1.5, 1.35, 0.6)
    nt.links.new(col, warm.inputs[0])
    nt.links.new(col, df.inputs["Base Color"])
    nt.links.new(warm.outputs[0], tl.inputs[0])
    mix = nt.nodes.new("ShaderNodeMixShader")
    mix.inputs[0].default_value = 0.35
    nt.links.new(df.outputs[0], mix.inputs[1])
    nt.links.new(tl.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs[0])
    return mat


def materials(tex, interior):
    t = tex.get
    for mat in list(bpy.data.materials):
        n = base(mat.name)
        b = bsdf_of(mat)
        if b is None:
            continue
        key = n.split(":")[-1]
        if key == "glass":
            glass(mat)
        elif n in ("facade_wall", "facade_accent") or n.startswith("ctx_wall"):
            dress(mat, t("stucco"), 2.0, amount=0.5, bump=0.35, depth=0.006, rough=0.85, stain=0.22)
        elif n == "site_compound":
            dress(mat, t("concrete"), 2.5, amount=0.5, bump=0.3, rough=0.9, stain=0.3)
        elif n in ("slab", "ctx_kerb") or n.startswith("ctx_trim"):
            dress(mat, t("concrete"), 2.5, amount=0.6, bump=0.25, rough=0.85)
        elif n == "tile_wall_white" or key == "tile_wall":
            dress(mat, t("walltile"), 1.2, keep=False, bump=0.35, depth=0.002, rough=0.18)
        elif n.startswith("paint_"):
            # inside or out: a roller-painted wall, slightly uneven
            dress(mat, t("plaster"), 2.2, amount=0.12, bump=0.08, depth=0.003, rough=0.75, stain=0.06)
        elif n in ("ceiling", "decor_falseceiling"):
            put(b, Roughness=0.9)
        elif n == "roof_tiles":
            dress(mat, t("roof"), 2.0, keep=False, bump=0.9, depth=0.03, rough=0.8)
        elif n == "site_road":
            dress(mat, t("asphalt"), 3.0, keep=False, bump=0.5, depth=0.008, rough=0.85)
        elif n == "site_paving":
            dress(mat, t("pavers"), 2.2, keep=False, bump=0.6, depth=0.01, rough=0.8, bright=1.15)
        elif n in ("site_lawn", "ctx_ground", "site_soil"):
            dress(mat, t("grass"), 2.4, keep=False, bump=0.6, depth=0.03, rough=0.95, stain=0.35)
        elif key in ("wood", "wood_dark", "wood_light", "door", "door_frame") or (n == "facade_frame" and False):
            dress(mat, t("wood"), 1.5, amount=0.55, bump=0.12, depth=0.001, rough=0.42)
            put(b, Coat_Weight=0.15, Coat_Roughness=0.25)
        elif n in ("wood_oak", "wood_walnut"):
            dress(mat, t("planks"), 2.0, keep=False, bump=0.2, depth=0.002, rough=0.38, bright=1.0 if n == "wood_oak" else 0.55)
        elif n == "marble_white":
            dress(mat, t("marble"), 2.4, keep=False, bump=0, rough=0.12, bright=1.2)
        elif n.startswith(("vitrified", "granite", "kota", "athangudi", "red_oxide")):
            put(b, Roughness=0.16 if n.startswith("vitrified") else 0.28)
        elif key in ("fabric", "cushion", "linen") or n in ("decor_curtain", "decor_rug", "decor_pillow"):
            dress(mat, t("fabric"), 0.35 if n != "decor_rug" else 0.6, amount=0.45, bump=0.4, depth=0.002, rough=0.95)
            put(b, Sheen_Weight=0.08, Sheen_Roughness=0.5)
        if n == "decor_curtain":
            mat.use_backface_culling = False
        if n == "decor_sheer":
            sheer(mat)
            mat.use_backface_culling = False
        elif n.startswith("decor_art"):
            art(mat, int(n[-1]) if n[-1].isdigit() else 0)
        elif n == "emit_cove":
            glow(mat, 4.0 + 10 * interior)
        elif n == "emit_spot":
            glow(mat, 8.0 + 22 * interior)
        elif key == "lampshade" and interior > 0:
            glow(mat, 3.0 * interior)
        elif n == "ctx_window":
            put(b, Roughness=0.05, Specular_IOR_Level=0.8)
            if interior >= 1:
                put(b, Emission_Color=(1.0, 0.72, 0.40, 1), Emission_Strength=0.8)


# ---- shapes ----------------------------------------------------------------------------------


def soften(scene):
    """Rounded edges: nothing in a real house ends in a perfectly sharp line."""
    plump = {"cushion": 0.055, "linen": 0.05, "fabric": 0.04}
    for ob in scene.objects:
        if ob.type != "MESH":
            continue
        parts = ob.name.split("__")
        if parts[0] == "furn":
            width = plump.get(base(parts[-1]), 0.006)
        elif ob.name.startswith("decor__pillow"):
            width = 0.06
        elif parts[0] in ("door", "window", "chajja") or ob.name.startswith(("site__gatepost", "site__compound", "decor__rug")):
            width = 0.005
        elif ob.name.startswith("decor__curtain") or ob.name.startswith("decor__sheer"):
            for p in ob.data.polygons:
                p.use_smooth = True
            continue
        else:
            continue
        if "glass" in parts[-1] or len(ob.data.polygons) > 6000:
            continue
        m = ob.modifiers.new("soft", "BEVEL")
        m.width, m.limit_method, m.angle_limit = width, "ANGLE", math.radians(50)
        m.segments = 4 if width > 0.02 else 2
        m.use_clamp_overlap = True
        if hasattr(m, "harden_normals"):
            m.harden_normals = width <= 0.02
        for p in ob.data.polygons:
            p.use_smooth = width > 0.02


def unfight(scene):
    """Walls and slabs overlap at corners with faces in exactly the same plane, which renders black.
    Grow each one by its own fraction of a millimetre so one face is always in front."""
    k = 0
    for ob in scene.objects:
        if ob.type != "MESH" or ob.name.startswith(("ctx__", "decor__curtain", "decor__sheer")):
            continue
        k += 1
        eps = 0.0002 + (k * 0.61803 % 1) * 0.0012
        for v in ob.data.vertices:
            v.co += v.normal * eps


def _mesh(name, V, F, mats, idx=None):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(v) for v in V], [], F)
    for m in mats:
        me.materials.append(m)
    if idx is not None:
        me.polygons.foreach_set("material_index", idx)
    me.update()
    return me


def _leaf(V, F, p, size, rng):
    d = Vector((rng.gauss(0, 1), rng.gauss(0, 1), rng.gauss(0.1, 0.7))).normalized()
    s = d.cross(Vector((rng.gauss(0, 1), rng.gauss(0, 1), 1.0))).normalized()
    up = d.cross(s)
    k = len(V)
    V += [p, p + d * size * 0.5 + s * size * 0.26 + up * size * 0.06, p + d * size, p + d * size * 0.5 - s * size * 0.26 + up * size * 0.06]
    F.append((k, k + 1, k + 2, k + 3))


def tree_mesh(name, seed, bark, leaf, leaves=9000):
    """A broad garden tree, one unit tall: forked branches with leaf clusters."""
    rng = random.Random(seed)
    V, F, idx, tips = [], [], [], []

    def limb(p, d, length, r, depth):
        steps, sides = 4, 7 if depth < 2 else 4
        prev = None
        for i in range(steps + 1):
            rr = r * (1 - 0.45 * i / steps) * (1.35 if depth == 0 and i == 0 else 1)
            a = d.orthogonal().normalized()
            b = d.cross(a)
            ring = list(range(len(V), len(V) + sides))
            V.extend(p + (a * math.cos(2 * math.pi * k / sides) + b * math.sin(2 * math.pi * k / sides)) * rr for k in range(sides))
            if prev:
                for k in range(sides):
                    F.append((prev[k], prev[(k + 1) % sides], ring[(k + 1) % sides], ring[k]))
                    idx.append(0)
            prev = ring
            if i < steps:
                d = (d + Vector((rng.gauss(0, .11), rng.gauss(0, .11), rng.gauss(0.03, .06)))).normalized()
                p = p + d * (length / steps)
                if depth >= 2:
                    tips.append((p.copy(), length * 0.6))
        if depth < 4:
            n = 4 if depth == 0 else rng.choice((2, 3))
            turn = rng.uniform(0, 6.28)
            for k in range(n):
                a = turn + 2 * math.pi * k / n + rng.uniform(-.4, .4)
                tilt = rng.uniform(0.5, 0.9) if depth == 0 else rng.uniform(0.35, 0.75)
                side = d.orthogonal().normalized()
                side.rotate(Matrix.Rotation(a, 3, d))
                limb(p, (d * math.cos(tilt) + side * math.sin(tilt)).normalized(), length * rng.uniform(0.66, 0.85), r * 0.55, depth + 1)

    limb(Vector((0, 0, -0.02)), Vector((0, 0, 1)), 0.30, 0.028, 0)
    LV, LF = [], []
    for _ in range(leaves):
        p, s = rng.choice(tips)
        q = p + Vector((rng.gauss(0, 1), rng.gauss(0, 1), rng.gauss(0, 0.8))) * 0.042
        _leaf(LV, LF, q, rng.uniform(0.022, 0.042), rng)
    k = len(V)
    top = max(v.z for v in LV)
    V += LV
    F += [tuple(i + k for i in f) for f in LF]
    idx += [1] * len(LF)
    return _mesh(name, [v / top for v in V], F, [bark, leaf], idx)


def bush_mesh(name, seed, leaf, leaves=2600):
    """A clipped shrub, one unit tall."""
    rng = random.Random(seed)
    V, F = [], []
    for _ in range(leaves):
        d = Vector((rng.gauss(0, 1), rng.gauss(0, 1), rng.gauss(0, 1))).normalized()
        r = 0.47 * rng.uniform(0.72, 1.0) * (1 + 0.1 * math.sin(d.x * 6 + seed) * math.cos(d.y * 5))
        _leaf(V, F, Vector((d.x * r * 1.1, d.y * r * 1.1, 0.48 + d.z * r)), rng.uniform(0.07, 0.13), rng)
    return _mesh(name, V, F, [leaf])


def grass_mesh(name, seed, mat, blades=420, radius=0.3):
    rng = random.Random(seed)
    V, F = [], []
    for _ in range(blades):
        a, q = rng.uniform(0, 6.283), radius * math.sqrt(rng.random())
        p = Vector((q * math.cos(a), q * math.sin(a), 0))
        h, w = rng.uniform(0.025, 0.06), rng.uniform(0.002, 0.004)
        f = rng.uniform(0, 6.283)
        side, lean = Vector((math.cos(f), math.sin(f), 0)), Vector((-math.sin(f), math.cos(f), 0)) * rng.uniform(0, 0.03)
        k = len(V)
        V += [p - side * w, p + side * w, p + side * w * 0.6 + lean * 0.4 + Vector((0, 0, h * 0.6)),
              p - side * w * 0.6 + lean * 0.4 + Vector((0, 0, h * 0.6)), p + lean + Vector((0, 0, h))]
        F += [(k, k + 1, k + 2, k + 3), (k + 3, k + 2, k + 4)]
    return _mesh(name, V, F, [mat])


def bounds(ob):
    pts = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
    return Vector(map(min, *pts)), Vector(map(max, *pts))


def drop(ob):
    bpy.data.objects.remove(ob, do_unlink=True)


def place(scene, me, name, loc, scale, rot):
    ob = bpy.data.objects.new(name, me)
    ob.location, ob.scale, ob.rotation_euler = loc, (scale,) * 3, (0, 0, rot)
    scene.collection.objects.link(ob)
    return ob


def plants(scene, spec, video):
    rng = random.Random(11)
    bark = bpy.data.materials.new("bark")
    if not bark.node_tree:
        bark.use_nodes = True
    put(bsdf_of(bark), Base_Color=(0.12, 0.085, 0.06, 1), Roughness=0.9)
    leaf = leaf_material("tree_leaf", (0.055, 0.115, 0.028))
    shrub = leaf_material("shrub_leaf", (0.05, 0.13, 0.03))
    blade = leaf_material("grass_blade", (0.075, 0.15, 0.03))
    trees = [tree_mesh(f"tree{i}", 5 + i * 7, bark, leaf) for i in range(3)]
    bushes = [bush_mesh(f"bush{i}", i, shrub) for i in range(2)]
    spread = {t.name: max(math.hypot(v.co.x, v.co.y) for v in t.vertices) for t in trees}
    houses = [bounds(o) for o in scene.objects if o.type == "MESH" and o.name.startswith("wall__")]

    def plant(x, y, z, h):
        """A tree no bigger than the space it has: branches never grow into a house."""
        room = min((math.hypot(max(lo.x - x, 0, x - hi.x), max(lo.y - y, 0, y - hi.y)) for lo, hi in houses), default=99)
        t = rng.choice(trees)
        h = min(h, (room - 0.25) / spread[t.name])
        if h > 2.0:
            place(scene, t, "veg_tree", (x, y, z), h, rng.uniform(0, 6.28))

    for ob in list(scene.objects):
        if ob.name.startswith("site__tree") and "trunk" in ob.name:
            lo, hi = bounds(ob)
            plant((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z, rng.uniform(4.0, 5.2))
            drop(ob)
        elif ob.name.startswith("site__tree"):
            drop(ob)
        elif ob.name.startswith("site__shrub"):
            lo, hi = bounds(ob)
            place(scene, rng.choice(bushes), "veg_bush", ((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z), rng.uniform(0.75, 1.0), rng.uniform(0, 6.28))
            drop(ob)
    if not spec.get("hide"):
        for x, y, z, h in spec.get("trees", []):
            plant(x, y, z, h)
    if video:
        return
    # real blades on the lawn
    clumps = [grass_mesh(f"grass{i}", i, blade) for i in range(3)]
    spots = []
    for ob in scene.objects:
        if not ob.name.startswith("site__lawn"):
            continue
        ob.data.calc_loop_triangles()
        for t in ob.data.loop_triangles:
            a, b, c = (ob.matrix_world @ ob.data.vertices[i].co for i in t.vertices)
            n = (b - a).cross(c - a)
            if abs(n.z) < 0.9 * n.length or n.z <= 0:
                continue
            for _ in range(int(n.length / 2 / 0.045 + rng.random())):
                u, v = rng.random(), rng.random()
                if u + v > 1:
                    u, v = 1 - u, 1 - v
                spots.append(a + (b - a) * u + (c - a) * v)
    rng.shuffle(spots)
    for p in spots[:6000]:
        place(scene, rng.choice(clumps), "veg_grass", p, rng.uniform(0.8, 1.2), rng.uniform(0, 6.28))


def _import(path):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=path)
    return [o for o in bpy.data.objects if o not in before]


def _instances(scene, path, spots):
    """Import a model once and copy it to each spot (location, height or width, 'z' | 'xy' fit, hang)."""
    if not spots:
        return
    new = _import(path)
    bpy.context.view_layer.update()
    meshes = [o for o in new if o.type == "MESH"]
    if not meshes:
        return
    los, his = zip(*(bounds(o) for o in meshes))
    lo = Vector(map(min, *los)) if len(los) > 1 else los[0]
    hi = Vector(map(max, *his)) if len(his) > 1 else his[0]
    mid = (lo + hi) / 2
    for loc, target, fit, hang, rot in spots:
        k = target / ((hi.z - lo.z) if fit == "z" else max(hi.x - lo.x, hi.y - lo.y))
        anchor = Vector((mid.x, mid.y, hi.z if hang else lo.z))
        T = Matrix.Translation(loc) @ Matrix.Rotation(rot, 4, "Z") @ Matrix.Scale(k, 4) @ Matrix.Translation(-anchor)
        for o in meshes:
            c = bpy.data.objects.new(("ceiling__fan" if hang else "furn__model"), o.data)
            c.matrix_world = T @ o.matrix_world
            scene.collection.objects.link(c)
    for o in new:
        drop(o)


def models(scene, spec, found):
    rng = random.Random(3)
    pots = {}
    for ob in scene.objects:
        p = ob.name.split("__")
        if p[0] == "furn" and len(p) >= 3 and base(p[2]) in ("pot", "leaf"):
            pots.setdefault(p[1], []).append(ob)
    names = [k for k in ("plant_a", "plant_b") if k in found]
    if names:
        spots = {k: [] for k in names}
        for i, obs in enumerate(pots.values()):
            los, his = zip(*(bounds(o) for o in obs))
            lo = Vector((min(v.x for v in los), min(v.y for v in los), min(v.z for v in los)))
            hi = Vector((max(v.x for v in his), max(v.y for v in his), max(v.z for v in his)))
            spots[names[i % len(names)]].append(
                (Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z)), (hi.z - lo.z) * (0.95 if names[i % len(names)] == "plant_a" else 0.7),
                 "z", False, rng.uniform(0, 6.28)))
            for o in obs:
                drop(o)
        for k, s in spots.items():
            _instances(scene, found[k], s)
    if "fan" in found and not spec.get("hide"):
        _instances(scene, found["fan"], [(Vector(p), 1.25, "xy", True, rng.uniform(0, 6.28)) for p in spec.get("fans", [])])


# ---- light -----------------------------------------------------------------------------------


def sky(scene, L, mood, path, inside_fast):
    world = bpy.data.worlds.new("CivilPlanWorld")
    scene.world = world
    if not world.node_tree:
        world.use_nodes = True
    nt = world.node_tree
    bg = next(n for n in nt.nodes if n.type == "BACKGROUND")
    if not path or not os.path.exists(path):
        bg.inputs["Color"].default_value = (*L["sky"], 1)
        bg.inputs["Strength"].default_value = L["sky_strength"] * 1.6
        return
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    env = nt.nodes.new("ShaderNodeTexEnvironment")
    env.image = bpy.data.images.load(path, check_existing=True)
    nt.links.new(tc.outputs["Generated"], mp.inputs["Vector"])
    nt.links.new(mp.outputs["Vector"], env.inputs["Vector"])
    # the photographed sun is capped: our own sun lamp gives the shadows
    cap = nt.nodes.new("ShaderNodeVectorMath")
    cap.operation = "MINIMUM"
    cap.inputs[1].default_value = (6, 6, 6)
    nt.links.new(env.outputs["Color"], cap.inputs[0])
    nt.links.new(cap.outputs[0], bg.inputs["Color"])
    bg.inputs["Strength"].default_value = {"day": 0.9, "golden": 0.6, "night": 0.07}.get(mood, 0.9)
    if inside_fast:
        # Eevee doesn't know walls stop the sky: what you see is the photo, what lights the rooms is soft and neutral
        fill = nt.nodes.new("ShaderNodeBackground")
        fill.inputs["Color"].default_value = (1.0, 0.97, 0.93, 1)
        fill.inputs["Strength"].default_value = {"day": 0.32, "golden": 0.2, "night": 0.05}.get(mood, 0.3)
        mix, lp = nt.nodes.new("ShaderNodeMixShader"), nt.nodes.new("ShaderNodeLightPath")
        out = next(n for n in nt.nodes if n.type == "OUTPUT_WORLD")
        nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs[0])
        nt.links.new(fill.outputs[0], mix.inputs[1])
        nt.links.new(bg.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], out.inputs["Surface"])


def sun(scene, L, azimuth=None, elev=None):
    if L["sun_strength"] <= 0:
        return
    d = bpy.data.lights.new("Sun", type="SUN")
    d.energy, d.color, d.angle = L["sun_strength"], L["sun_color"], math.radians(0.8)
    ob = bpy.data.objects.new("Sun", d)
    scene.collection.objects.link(ob)
    e, a = math.radians(min(L["sun_elev"], elev or 90)), math.radians(L["sun_azim"] if azimuth is None else azimuth)
    v = Vector((math.cos(e) * math.sin(a), math.cos(e) * math.cos(a), math.sin(e)))
    ob.rotation_euler = v.to_track_quat("Z", "Y").to_euler()


def room_lights(scene, L, rooms, cycles):
    """Soft ceiling light in every room: the lamps at night, a gentle fill by day."""
    for i, r in enumerate(rooms):
        per_m2 = (2.4 if cycles else 5.0) + (14 if cycles else 30) * L["interior"]
        ld = bpy.data.lights.new(f"Room{i}", type="AREA")
        ld.shape = "RECTANGLE"
        ld.size, ld.size_y = max(0.3, r["w"] * 0.55), max(0.3, r["d"] * 0.55)
        ld.energy = r["area_m2"] * per_m2
        ld.color = L["lamp_color"] if L["interior"] > 0 else (1.0, 0.96, 0.92)
        ob = bpy.data.objects.new(f"Room{i}", ld)
        ob.location = (r["x"], r["y"], r["z"] - 0.12)
        if cycles:  # Eevee would switch the light off altogether
            ob.visible_camera = False
            ob.visible_glossy = False
        else:
            ld.use_shadow = False  # 20 shadowed lamps overflow Eevee's shadow memory and rooms go black
            ld.use_custom_distance, ld.cutoff_distance = True, max(4.0, max(r["w"], r["d"]))
        scene.collection.objects.link(ob)


def apply(scene, spec, L, mood):
    """Everything above, in order."""
    look = spec.get("look") or {}
    outside = bool(spec.get("outside"))
    for ob in list(scene.objects):
        if any(ob.name.startswith(p) for p in spec.get("hide", [])):
            drop(ob)
        elif outside and ob.name.startswith("ctx__across"):
            drop(ob)
        elif not outside and ob.name.startswith(("ctx__next", "ctx__behind", "ctx__across")):
            ob.visible_shadow = False  # seen from inside, the neighbours don't take the sun away
        elif spec.get("hide") and ob.name.startswith("ctx__") and any(k in ob.name for k in ("next", "behind", "across")):
            drop(ob)
    materials(look.get("tex") or {}, L["interior"])
    unfight(scene)
    soften(scene)
    bpy.context.view_layer.update()
    models(scene, spec, look.get("model") or {})
    plants(scene, spec, spec["kind"] == "video")
    sky(scene, L, mood, (look.get("hdri") or {}).get(mood),
        spec["engine"] != "cycles" and not outside)
    sun(scene, L, spec.get("sun_azim"), spec.get("sun_elev"))
    room_lights(scene, L, spec.get("rooms", []), spec["engine"] == "cycles")
