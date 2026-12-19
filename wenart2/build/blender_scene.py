"""Prisms -> Blender meshes (runs inside Blender; the input is recipe.to_json(prisms)).

build_scene (the guide passes): one mesh object, one plain material and one pass index per class.
build_model (the saved model): collections per storey, coloured materials, cameras, a sun and a sky.
Flat polygons are tessellated with mathutils (holes allowed); sides are quads, so a cut-out window is a real hole
in the wall mesh.
"""
import math

import bpy
from mathutils import Vector, geometry

from wenart2.build.classes import CLASSES, PASS_INDEX  # noqa: E402
GREY = {"wall": 0.80, "floor": 0.55, "ceiling": 0.85, "roof": 0.45, "glass": 0.50, "frame": 0.30, "door": 0.50,
        "balcony": 0.70, "railing": 0.35, "stair": 0.65, "ground": 0.35, "furniture": 0.60}


SUN_STRENGTH = 3.5      # Blender sun units (W/m2)
SUN_ANGLE_DEG = 4.0     # soft shadows
SKY = (0.45, 0.60, 0.85)
SKY_STRENGTH = 1.0
COLOURS = {"wall": (0.86, 0.84, 0.80), "floor": (0.62, 0.50, 0.38), "ceiling": (0.92, 0.92, 0.92), "roof": (0.62, 0.30, 0.22),
           "glass": (0.60, 0.75, 0.85), "frame": (0.20, 0.20, 0.22), "door": (0.45, 0.30, 0.18), "balcony": (0.80, 0.80, 0.78),
           "railing": (0.25, 0.25, 0.27), "stair": (0.70, 0.68, 0.65), "ground": (0.42, 0.50, 0.36), "furniture": (0.70, 0.66, 0.60)}
GLASS_ALPHA = 0.35


def _z(spec, v):
    return spec if isinstance(spec, (int, float)) else spec[0] + spec[1] * v.x + spec[2] * v.y


def _prism(p, verts, faces):
    if p.get("mesh"):
        base = len(verts)
        verts += [tuple(v) for v in p["mesh"]["verts"]]
        faces += [[base + i for i in f] for f in p["mesh"]["faces"]]
        return
    rings = [p["ext"]] + p.get("holes", [])
    z0, z1 = p.get("z0_plane") or p["z0"], p.get("z1_plane") or p["z1"]   # a number, or a plane (c0, cx, cy)
    flat = [Vector((x, y, 0.0)) for r in rings for x, y in r]
    base = len(verts)
    n = len(flat)
    verts += [(v.x, v.y, _z(z1, v)) for v in flat] + [(v.x, v.y, _z(z0, v)) for v in flat]  # top copy, bottom copy
    for a, b, c in geometry.tessellate_polygon([[Vector((x, y, 0.0)) for x, y in r] for r in rings]):
        ccw = (flat[b] - flat[a]).cross(flat[c] - flat[a]).z > 0
        t = [base + a, base + b, base + c]
        faces.append(t if ccw else t[::-1])                                  # top faces up
        bt = [base + n + a, base + n + b, base + n + c]
        faces.append(bt[::-1] if ccw else bt)                                # bottom faces down
    off = 0
    for r in rings:                                                          # sides, outward of the solid
        k = len(r)
        for i in range(k):
            j = (i + 1) % k
            faces.append([base + n + off + i, base + n + off + j, base + off + j, base + off + i])
        off += k


def _material(cls):
    mat = bpy.data.materials.new(f"m_{cls}")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    g = GREY[cls]
    diff = nt.nodes.new("ShaderNodeBsdfDiffuse")
    diff.inputs["Color"].default_value = (g, g, g, 1)
    if cls == "glass":  # clear for sun and sky, a faint pane for the camera
        diff.inputs["Color"].default_value = (0.55, 0.65, 0.75, 1)
        tr = nt.nodes.new("ShaderNodeBsdfTransparent")
        mix = nt.nodes.new("ShaderNodeMixShader")
        mix.inputs["Fac"].default_value = 0.15
        nt.links.new(tr.outputs[0], mix.inputs[1])
        nt.links.new(diff.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], out.inputs["Surface"])
    else:
        nt.links.new(diff.outputs[0], out.inputs["Surface"])
    return mat


def build_scene(prisms):
    """Empty the scene and build one object per class. Returns {cls: object}."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    objs = {}
    for cls in CLASSES:
        verts, faces = [], []
        for p in prisms:
            if p["cls"] == cls:
                _prism(p, verts, faces)
        if not faces:
            continue
        me = bpy.data.meshes.new(cls)
        me.from_pydata(verts, [], faces)
        me.update()
        ob = bpy.data.objects.new(cls, me)
        ob.pass_index = PASS_INDEX[cls]
        ob.data.materials.append(_material(cls))
        bpy.context.scene.collection.objects.link(ob)
        objs[cls] = ob
    return objs


# ------------------------------------------------------------------ light and cameras (both builds)

def setup_light(scene, sun_from):
    world = bpy.data.worlds.new("sky")
    world.use_nodes = True
    bg = world.node_tree.nodes["Background"]
    bg.inputs["Color"].default_value = (*SKY, 1)
    bg.inputs["Strength"].default_value = SKY_STRENGTH
    scene.world = world
    sun = bpy.data.lights.new("sun", "SUN")
    sun.energy, sun.angle = SUN_STRENGTH, math.radians(SUN_ANGLE_DEG)
    ob = bpy.data.objects.new("sun", sun)
    scene.collection.objects.link(ob)
    d = Vector((sun_from[0], sun_from[1], 0.0))
    d = d.normalized() * 0.55 + Vector((0, 0, 0.83))   # towards the sun: from the street side, 56 degrees up
    ob.rotation_euler = d.to_track_quat("Z", "Y").to_euler()  # the lamp shines along -Z, so +Z points at the sun
    return ob


def make_camera(scene, rec, collection=None):
    """A camera object from a cameras.json record; it becomes the scene's camera. Linked into `collection` or the scene."""
    cam = bpy.data.cameras.new(rec["id"])
    cam.lens, cam.sensor_width, cam.sensor_fit = rec["lens"], rec["sensor"], "HORIZONTAL"
    cam.clip_start, cam.clip_end = rec["clip"]
    cam.shift_x, cam.shift_y = rec.get("shift_x", 0.0), rec.get("shift_y", 0.0)  # street views: level camera, framing by lens shift
    ob = bpy.data.objects.new(rec["id"], cam)
    (collection or scene.collection).objects.link(ob)
    ob.location = Vector(rec["position"])
    ob.rotation_euler = (Vector(rec["target"]) - ob.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = ob
    return ob


# ------------------------------------------------------------------ the saved model

def _plain_material(cls):
    mat = bpy.data.materials.new(cls)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*COLOURS[cls], 1)
    bsdf.inputs["Roughness"].default_value = 0.8
    mat.diffuse_color = (*COLOURS[cls], 1)               # the colour in the viewport too
    mat.use_fake_user = True                             # a class with no part yet stays in the file
    if cls == "glass":
        bsdf.inputs["Alpha"].default_value = GLASS_ALPHA
        mat.surface_render_method = "BLENDED"            # see-through in Eevee; glTF reads the alpha
    return mat


def _low(p):
    if p.get("mesh"):
        return min(v[2] for v in p["mesh"]["verts"])
    z = p.get("z0_plane") or p["z0"]
    return z if isinstance(z, (int, float)) else p["z0"]


def _collection(scene, name):
    col = bpy.data.collections.new(name)
    scene.collection.children.link(col)
    return col


def build_model(prisms, cameras=None):
    """Empty the scene and build the model for a person to open: a collection per storey (lowest first), then
    "extras" and "site"; objects "<storey> <class>"; one material per class; the cameras; a sun and a sky.
    Returns the scene."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system, scene.unit_settings.scale_length = "METRIC", 1.0
    mats = {cls: _plain_material(cls) for cls in CLASSES}
    low = {}
    for p in prisms:
        low[p["storey"]] = min(low.get(p["storey"], 1e9), _low(p))
    last = ("extras", "site")
    names = sorted((s for s in low if s not in last), key=lambda s: low[s]) + [s for s in last if s in low]
    for name in names:
        col = _collection(scene, name)
        for cls in CLASSES:
            verts, faces = [], []
            for p in prisms:
                if p["storey"] == name and p["cls"] == cls:
                    _prism(p, verts, faces)
            if not faces:
                continue
            me = bpy.data.meshes.new(f"{name} {cls}")
            me.from_pydata(verts, [], faces)
            me.update()
            ob = bpy.data.objects.new(f"{name} {cls}", me)
            ob.pass_index = PASS_INDEX[cls]
            ob.data.materials.append(mats[cls])
            col.objects.link(ob)
    cams = _collection(scene, "cameras")
    for rec in cameras or []:
        make_camera(scene, rec, cams)
    if scene.camera and scene.camera.name != "ext_front":
        scene.camera = bpy.data.objects.get("ext_front") or scene.camera
    setup_light(scene, (0.0, -1.0))
    return scene
