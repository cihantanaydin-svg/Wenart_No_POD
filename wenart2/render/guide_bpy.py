"""Runs inside Blender: build the scene, render every camera, write the guide PNGs.

    blender -b --python guide_bpy.py -- --prisms p.json --cameras c.json --out dir [--samples 48] [--sun x,y]
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import bpy  # noqa: E402
import numpy as np  # noqa: E402
import OpenImageIO as oiio  # noqa: E402

from wenart2.build import blender_scene  # noqa: E402
from wenart2.build.blender_scene import make_camera, setup_light  # noqa: E402
from wenart2.render import guide  # noqa: E402


def setup_render(scene, w, h, samples):
    scene.render.engine = "CYCLES"
    scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = w, h, 100
    c = scene.cycles
    c.device = "CPU"
    c.samples = samples
    c.use_adaptive_sampling = False
    c.max_bounces = 4
    c.use_denoising = True
    c.denoiser = "OPENIMAGEDENOISE"
    scene.render.threads_mode = "AUTO"
    scene.view_settings.view_transform = "Standard"  # tone mapping is done in guide.clay_png


def read_exr(path):
    """{channel name: float array (h,w)} of an EXR; a multilayer file has one subimage per pass."""
    ch, sub = {}, 0
    while True:
        buf = oiio.ImageBuf(str(path), sub, 0)
        if buf.has_error:
            break
        px = buf.get_pixels(oiio.FLOAT)
        for i, n in enumerate(buf.spec().channelnames):
            ch[n] = px[:, :, i]
        sub += 1
    return ch


def pick(ch, *keys):
    for n in ch:
        if all(k in n for k in keys):
            return ch[n]
    raise KeyError(f"no channel with {keys} in {list(ch)}")


def render_exr(scene, path, multilayer):
    scene.render.image_settings.media_type = "MULTI_LAYER_IMAGE" if multilayer else "IMAGE"
    scene.render.image_settings.file_format = "OPEN_EXR_MULTILAYER" if multilayer else "OPEN_EXR"
    scene.render.image_settings.color_depth = "32" if multilayer else "16"
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prisms")
    ap.add_argument("--cameras")
    ap.add_argument("--out")
    ap.add_argument("--samples", type=int, default=48)
    ap.add_argument("--sun", default="0,-1")
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    out = Path(a.out)
    blender_scene.build_scene(json.loads(Path(a.prisms).read_text()))
    scene = bpy.context.scene
    setup_light(scene, [float(v) for v in a.sun.split(",")])
    diffuse = bpy.data.materials.new("override")
    diffuse.use_nodes = True
    diffuse.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.7, 0.7, 0.7, 1)
    vl = scene.view_layers[0]
    records = []
    for rec in json.loads(Path(a.cameras).read_text()):
        t0 = time.time()
        w, h = rec["resolution"]
        folder = out / "views" / rec["id"]
        folder.mkdir(parents=True, exist_ok=True)
        make_camera(scene, rec)
        # 1. clay: soft sun and sky, denoised
        setup_render(scene, w, h, a.samples)
        vl.material_override = None
        vl.use_pass_z = vl.use_pass_normal = vl.use_pass_object_index = False
        render_exr(scene, folder / "_clay.exr", False)
        t1 = time.time()
        # 2. passes: one sample at the pixel centre (filter width ~0), plain material, so ids and edges are exact
        setup_render(scene, w, h, 1)
        scene.cycles.use_denoising = False
        scene.cycles.filter_width = 0.01
        vl.material_override = diffuse
        vl.use_pass_z = vl.use_pass_normal = vl.use_pass_object_index = True
        vl.update_render_passes()
        render_exr(scene, folder / "_passes.exr", True)
        scene.cycles.filter_width = 1.5
        c = read_exr(folder / "_clay.exr")
        rgb = np.stack([c[k] for k in ("R", "G", "B")], -1)
        p = read_exr(folder / "_passes.exr")
        z = pick(p, "Depth.Z")
        z = np.where(z > 1e8, 1e10, z)
        normal = np.stack([pick(p, "Normal.X"), pick(p, "Normal.Y"), pick(p, "Normal.Z")], -1)
        idx = pick(p, "Object Index")
        rng = guide.write_guides(folder, rgb, z, normal, idx, interior=rec["kind"] == "interior")
        for f in ("_clay.exr", "_passes.exr"):
            (folder / f).unlink()
        rec = {**rec, "depth_range_m": [rng["near_m"], rng["far_m"]], "seconds": round(time.time() - t0, 1),
               "seconds_clay": round(t1 - t0, 1), "folder": str(folder)}
        print("VIEW", rec["id"], rec["seconds"], "s", flush=True)
        records.append(rec)
    (out / "cameras.json").write_text(json.dumps(records, indent=1))


main()
