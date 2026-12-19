"""Overlapping solids of one class become one solid before the clay is rendered and the model is saved.

The model is a list of prisms; many overlap (a part in a roof, a porch slab in a wall). Where two solids of a class
share a face in one plane the clay shows a black patch and the saved model has faces inside solids. Blender's exact
boolean union (fuse_bpy.py) makes each class one closed mesh. This half needs no Blender: which prisms go together,
the check of a fused result, and `fused()`, which runs Blender on a build folder. Only the renders and the saved model
read the fused files; the checks and the inspector keep reading prisms.json.
"""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

from wenart2 import tools

NEVER = {"ground"}          # the ground is one big slab under everything: never fused
LIMIT_S = 120               # a class that takes longer is copied unfused
TOL_M = 0.01                # the fused box must equal the inputs' box within this
SLACK = 0.01                # the fused volume may exceed the sum of the inputs' by this share (it should not exceed it at all)
TIMEOUT_S = 1800            # the whole Blender run; past it the renders take prisms.json as it is
APART = ("extras", "site")  # storeys that are not real storeys


def _low(p) -> float:
    if p.get("mesh"):
        return min(v[2] for v in p["mesh"]["verts"])
    return p["z0"]


def bases(prisms) -> dict:
    """Real storey -> its level: the lowest point of its walls (of all its parts when it has no wall)."""
    walls, alls = {}, {}
    for p in prisms:
        s = p["storey"]
        if s in APART:
            continue
        alls[s] = min(alls.get(s, 1e9), _low(p))
        if p["cls"] == "wall":
            walls[s] = min(walls.get(s, 1e9), _low(p))
    return {s: walls.get(s, alls[s]) for s in alls}


def home(p, levels: dict) -> str:
    """The storey a prism belongs to for the saved model: its own, or for an "extras" part the storey whose levels
    hold its z0 (below the lowest: the lowest; above the top storey: the top storey)."""
    if p["storey"] != "extras" or not levels:
        return p["storey"]
    under = [s for s in levels if levels[s] <= p["z0"] + 1e-6]
    return max(under, key=lambda s: levels[s]) if under else min(levels, key=lambda s: levels[s])


def groups(prisms, by_storey=False) -> list[tuple[str, str, list]]:
    """[(storey, cls, prisms)] in the order of first appearance. Without by_storey the storey is "all".
    The ground comes as groups of one, never together."""
    levels = bases(prisms) if by_storey else {}
    out, at = [], {}
    for p in prisms:
        if p["cls"] in NEVER:
            out.append((p["storey"], p["cls"], [p]))
            continue
        key = (home(p, levels) if by_storey else "all", p["cls"])
        if key not in at:
            at[key] = len(out)
            out.append((*key, []))
        out[at[key]][2].append(p)
    return out


# ------------------------------------------------------------------ the check of a fused result (pure geometry)

def volume(verts, faces) -> float:
    """Enclosed volume of a closed mesh (faces may be n-gons; each is cut into a fan of triangles)."""
    v6 = 0.0
    for f in faces:
        a = verts[f[0]]
        for i in range(1, len(f) - 1):
            b, c = verts[f[i]], verts[f[i + 1]]
            v6 += (a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0])
                   + a[2] * (b[0] * c[1] - b[1] * c[0]))
    return abs(v6) / 6.0


def box(vert_lists) -> list:
    """[[xmin, ymin, zmin], [xmax, ymax, zmax]] of several vertex lists."""
    pts = [v for vs in vert_lists for v in vs]
    return [[min(v[k] for v in pts) for k in range(3)], [max(v[k] for v in pts) for k in range(3)]]


def check(inputs, verts, faces) -> str | None:
    """Why a fused mesh is not to be trusted, or None. `inputs` is [(verts, faces)] of the prisms it came from."""
    if not faces:
        return "empty result"
    a, b = box([v for v, _ in inputs]), box([verts])
    off = max(abs(a[i][k] - b[i][k]) for i in range(2) for k in range(3))
    if off > TOL_M:
        return f"box moved {off:.3f} m"
    vols = [volume(v, f) for v, f in inputs]
    got = volume(verts, faces)
    if got > sum(vols) * (1 + SLACK) + 1e-9:
        return f"volume {got:.3f} m3 above the inputs' sum {sum(vols):.3f}"
    if got < max(vols) * (1 - 1e-6) - 1e-9:
        return f"volume {got:.3f} m3 below the largest input's {max(vols):.3f}"
    return None


# ------------------------------------------------------------------ host side

def fused(build_dir, by_storey=False) -> Path:
    """The fused prisms of a build folder: prisms_fused.json (one solid per class, for the renders) or
    prisms_fused_storeys.json (per storey and class, for the saved model). Made again only when prisms.json changed.
    Without Blender, or when the step fails, the path of prisms.json itself (and why is printed)."""
    b = Path(build_dir)
    src = b / "prisms.json"
    dst = b / ("prisms_fused_storeys.json" if by_storey else "prisms_fused.json")
    stamp = dst.with_name(dst.name + ".src")       # the digest of the prisms.json it was made from
    digest = hashlib.sha1(src.read_bytes()).hexdigest()
    if dst.is_file() and stamp.is_file() and stamp.read_text().strip() == digest:
        return dst
    blender = tools.blender()
    if blender is None:
        print("fuse: Blender not found, the solids stay unfused")
        return src
    cmd = [blender, "-b", "--factory-startup", "--python", str(Path(__file__).with_name("fuse_bpy.py")), "--",
           "--prisms", str(src), "--out", str(dst)] + (["--by-storey"] if by_storey else [])
    stamp.unlink(missing_ok=True)
    dst.unlink(missing_ok=True)
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired:
        print(f"fuse: Blender took more than {TIMEOUT_S} s, the solids stay unfused")
        return src
    text = r.stdout + r.stderr
    for line in text.splitlines():
        if line.startswith("FUSE WARNING"):
            print("fuse:", line[len("FUSE WARNING "):])
    if r.returncode != 0 or "FUSED " not in text or not dst.is_file():
        print("fuse: Blender failed, the solids stay unfused:\n" + text[-2000:])
        return src
    stamp.write_text(digest)
    return dst
