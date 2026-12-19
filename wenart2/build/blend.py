"""Host side of the saved model: run Blender once on a build folder's prisms.json (and cameras.json when it is there)."""
from __future__ import annotations

import subprocess
import time
from pathlib import Path

from wenart2 import tools
from wenart2.build import fuse


def save_model(out_dir) -> dict:
    """Write model.blend and model.glb into `out_dir` from its prisms.json (each storey's overlapping solids of a
    class fused into one: build/fuse.py). Returns {blend, glb, objects, seconds}."""
    out = Path(out_dir)
    blender = tools.blender()
    if blender is None:
        raise RuntimeError("Blender not found (bash scripts/cloud-setup.sh, or set WENART2_BLENDER)")
    blend, glb, cams = out / "model.blend", out / "model.glb", out / "cameras.json"
    t0 = time.time()
    cmd = [blender, "-b", "--factory-startup", "--python", str(Path(__file__).with_name("blend_bpy.py")), "--",
           "--prisms", str(fuse.fused(out, by_storey=True)), "--blend", str(blend), "--glb", str(glb)]
    if cams.is_file():
        cmd += ["--cameras", str(cams)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    text = r.stdout + r.stderr
    if r.returncode != 0 or not blend.is_file() or not glb.is_file():
        raise RuntimeError("Blender failed:\n" + text[-3000:])
    n = next((int(line.split()[1]) for line in text.splitlines() if line.startswith("MODEL ")), 0)
    return {"blend": str(blend), "glb": str(glb), "objects": n, "seconds": round(time.time() - t0, 1)}
