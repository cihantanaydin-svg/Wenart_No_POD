"""Runs inside Blender: the prisms of each class become one solid by an exact boolean union.

    blender -b --factory-startup --python fuse_bpy.py -- --prisms P.json --out F.json [--by-storey]

The output is a prisms list in the same format: one mesh prism per class (per storey and class with --by-storey),
`{"cls", "storey", "id": "fused:<storey>:<cls>", "z0", "z1", "inferred": false, "mesh": {"verts", "faces"}}`.
The ground, a class of one prism, and a class that fails, takes too long or fails the check are copied unfused.
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import bpy  # noqa: E402

from wenart2.build import fuse  # noqa: E402
from wenart2.build.blender_scene import _prism  # noqa: E402


def mesh_of(items):
    verts, faces = [], []
    for p in items:
        _prism(p, verts, faces)
    return verts, faces


def obj(name, verts, faces):
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def union(items):
    """(verts, faces) of the union of the prisms: the first as the object, the rest joined as the operand."""
    a, b = obj("a", *mesh_of(items[:1])), obj("b", *mesh_of(items[1:]))
    m = a.modifiers.new("u", "BOOLEAN")
    m.operation, m.object, m.solver, m.use_self = "UNION", b, "EXACT", True
    bpy.context.view_layer.objects.active = a
    bpy.ops.object.modifier_apply(modifier="u")
    verts = [tuple(round(c, 6) for c in v.co) for v in a.data.vertices]
    faces = [list(p.vertices) for p in a.data.polygons]
    for ob in (a, b):
        me = ob.data
        bpy.data.objects.remove(ob)
        bpy.data.meshes.remove(me)
    return verts, faces


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prisms", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--by-storey", action="store_true")
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    prisms = json.loads(Path(a.prisms).read_text())
    bpy.ops.wm.read_factory_settings(use_empty=True)
    out = []
    for storey, cls, items in fuse.groups(prisms, a.by_storey):
        if len(items) == 1:
            out += items
            continue
        t0 = time.time()
        inputs = [mesh_of([p]) for p in items]
        n_in = sum(len(f) for _, f in inputs)
        try:
            verts, faces = union(items)
            why = fuse.check(inputs, verts, faces)
        except Exception as e:  # noqa: BLE001  (any failure: the class stays as it was)
            why = f"{type(e).__name__}: {e}"
        dt = time.time() - t0
        if why is None and dt > fuse.LIMIT_S:
            why = f"took {dt:.0f} s"
        if why:
            print(f"FUSE WARNING {storey} {cls}: {why}; {len(items)} prisms copied unfused", flush=True)
            out += items
            continue
        print(f"FUSE {storey} {cls} {len(items)} prisms {n_in} -> {len(faces)} faces {dt:.1f} s", flush=True)
        zs = [v[2] for v in verts]
        out.append({"cls": cls, "storey": storey, "id": f"fused:{storey}:{cls}", "z0": min(zs), "z1": max(zs),
                    "inferred": False, "mesh": {"verts": verts, "faces": faces}})
    Path(a.out).write_text(json.dumps(out))
    print("FUSED", len(prisms), "prisms ->", len(out), flush=True)


main()
