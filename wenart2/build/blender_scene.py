"""Prisms -> Blender meshes (runs inside Blender; the input is recipe.to_json(prisms)).

One mesh object, one plain material and one pass index per class. Flat polygons are tessellated with mathutils
(holes allowed); sides are quads, so a cut-out window is a real hole in the wall mesh.
"""
import bpy
from mathutils import Vector, geometry

from wenart2.build.classes import CLASSES, PASS_INDEX  # noqa: E402
GREY = {"wall": 0.80, "floor": 0.55, "ceiling": 0.85, "roof": 0.45, "glass": 0.50, "frame": 0.30, "door": 0.50,
        "balcony": 0.70, "railing": 0.35, "stair": 0.65, "ground": 0.35, "furniture": 0.60}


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
