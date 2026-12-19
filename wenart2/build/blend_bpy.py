"""Runs inside Blender: build the saved model and write it.

    blender -b --factory-startup --python blend_bpy.py -- --prisms P.json [--cameras C.json] --blend OUT.blend [--glb OUT.glb]
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import bpy  # noqa: E402

from wenart2.build import blender_scene  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prisms", required=True)
    ap.add_argument("--cameras")
    ap.add_argument("--blend", required=True)
    ap.add_argument("--glb")
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    cams = json.loads(Path(a.cameras).read_text()) if a.cameras else None
    blender_scene.build_model(json.loads(Path(a.prisms).read_text()), cams)
    bpy.ops.wm.save_as_mainfile(filepath=a.blend, compress=True)
    if a.glb:
        bpy.ops.export_scene.gltf(filepath=a.glb, export_format="GLB", export_cameras=False, export_lights=False)
    print("MODEL", len(bpy.data.objects), "objects", flush=True)


main()
