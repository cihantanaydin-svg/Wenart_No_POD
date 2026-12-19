"""Guide passes: clay, depth, normal, mask, lines per camera.

Two halves. The numpy half (this file, no Blender needed) turns raw passes into the five PNGs. `render()` is the
host side: it writes the prisms and cameras, fuses the overlapping solids of each class (build/fuse.py), runs Blender
once (`guide_bpy.py`) and returns the views.
"""
from __future__ import annotations

import json
import subprocess
import sys
import zlib
from pathlib import Path

import numpy as np

from wenart2 import tools
from wenart2.build import fuse
from wenart2.build.classes import CLASSES, MASK_COLOURS, PASS_INDEX

RES = (1536, 1024)
SKY_Z = 1e8  # depth at or beyond this is "no surface"


# ------------------------------------------------------------------ png (stdlib only: Blender has no PIL)

def write_png(path, a: np.ndarray) -> None:
    """uint8 (h,w) or (h,w,3), or uint16 (h,w)."""
    a = np.ascontiguousarray(a)
    h, w = a.shape[:2]
    depth = 16 if a.dtype == np.uint16 else 8
    ctype = 2 if a.ndim == 3 else 0
    raw = a.astype(">u2").tobytes() if depth == 16 else a.tobytes()
    stride = len(raw) // h
    rows = b"".join(b"\x00" + raw[i * stride:(i + 1) * stride] for i in range(h))

    def chunk(tag, data):
        c = tag + data
        return len(data).to_bytes(4, "big") + c + zlib.crc32(c).to_bytes(4, "big")

    ihdr = w.to_bytes(4, "big") + h.to_bytes(4, "big") + bytes([depth, ctype, 0, 0, 0])
    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(rows, 6))
                           + chunk(b"IEND", b""))


# ------------------------------------------------------------------ passes -> pictures

def clay_png(rgb: np.ndarray, sky: np.ndarray) -> np.ndarray:
    """Scene-linear rgb (h,w,3) -> display uint8: exposure from the median of the surfaces, soft shoulder, sRGB."""
    lum = rgb @ np.array([0.2126, 0.7152, 0.0722])
    med = float(np.median(lum[~sky])) if (~sky).any() else 1.0
    x = rgb * (0.6 / max(med, 1e-4))
    x = x / (1.0 + x)
    srgb = np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(np.maximum(x, 1e-9), 1 / 2.4) - 0.055)
    return np.clip(srgb * 255 / 0.85, 0, 255).astype(np.uint8)  # /0.85: x/(1+x) tops out below 1


def depth_png(z: np.ndarray):
    """16 bit, near bright, 0 = no surface. Returns (uint16 image, near_m, far_m)."""
    ok = z < SKY_Z
    if not ok.any():
        return np.zeros(z.shape, np.uint16), 0.0, 0.0
    near, far = float(z[ok].min()), float(z[ok].max())
    t = (far - z) / max(far - near, 1e-6)
    out = np.where(ok, 0.02 + 0.98 * t, 0.0)
    return np.round(out * 65535).astype(np.uint16), near, far


def normal_png(n: np.ndarray, ok: np.ndarray) -> np.ndarray:
    """World normals as rgb; black where there is no surface."""
    return np.where(ok[..., None], np.round((n * 0.5 + 0.5) * 255), 0).astype(np.uint8)


def mask_png(idx: np.ndarray, normal: np.ndarray | None = None, interior: bool = False) -> np.ndarray:
    """One flat colour per class from the (exact, not anti-aliased) object index; background black.
    Indoors, a slab seen from below (the storey above's floor, a terrace slab's underside) is the ceiling."""
    out = np.zeros(idx.shape + (3,), np.uint8)
    i = np.rint(idx).astype(int)
    if interior and normal is not None:
        down = normal[..., 2] < -0.5
        i = np.where(down & np.isin(i, [PASS_INDEX["floor"], PASS_INDEX["roof"]]), PASS_INDEX["ceiling"], i)
    for cls in CLASSES:
        out[i == PASS_INDEX[cls]] = MASK_COLOURS[cls]
    return out


def lines_png(z: np.ndarray, n: np.ndarray, idx: np.ndarray, depth_jump=0.04, normal_dot=0.92) -> np.ndarray:
    """Edges where depth, normal or object class jumps: black on white, 2 px wide (the pixel on each side of the edge).

    A depth jump is a jump in 1/z that is also larger than its neighbours' steps: across a plane 1/z is linear in the
    picture, so a ground plane at a grazing angle (steps of many percent per pixel) is not an edge."""
    ok = z < SKY_Z
    i = np.rint(idx).astype(int)
    inv = np.where(ok, 1.0 / np.where(ok, z, 1.0), 0.0)
    edge = np.zeros(z.shape, bool)
    for ax in (0, 1):
        a = [slice(None)] * 2
        b = [slice(None)] * 2
        a[ax], b[ax] = slice(0, -1), slice(1, None)
        a, b = tuple(a), tuple(b)
        step = np.where(ok[a] & ok[b], np.abs(inv[a] - inv[b]), 0.0)  # step between p and p+1 along the axis
        pad = np.zeros_like(step)
        before, after = pad.copy(), pad.copy()  # the steps either side of each step
        sl = lambda lo, hi: tuple(slice(lo, hi) if k == ax else slice(None) for k in range(2))  # noqa: E731
        before[sl(1, None)] = step[sl(0, -1)]
        after[sl(0, -1)] = step[sl(1, None)]
        e = (i[a] != i[b])
        both = ok[a] & ok[b]
        e |= both & (step > depth_jump * np.maximum(inv[a], inv[b])) & (step > 2 * np.maximum(before, after))
        e |= both & ((n[a] * n[b]).sum(-1) < normal_dot)
        e |= ok[a] != ok[b]
        edge[a] |= e
        edge[b] |= e
    return np.where(edge, 0, 255).astype(np.uint8)


def write_guides(folder, clay_rgb, z, normal, idx, interior=False) -> dict:
    """Write the five PNGs of one view; returns the depth range."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    ok = z < SKY_Z
    d16, near, far = depth_png(z)
    write_png(folder / "clay.png", clay_png(clay_rgb, ~ok))
    write_png(folder / "depth.png", d16)
    write_png(folder / "normal.png", normal_png(normal, ok))
    write_png(folder / "mask.png", mask_png(idx, normal, interior))
    write_png(folder / "lines.png", lines_png(z, normal, idx))
    return {"near_m": near, "far_m": far}


# ------------------------------------------------------------------ host side

def render(prisms: list[dict], cameras: list[dict], out, res=None, samples=48, sun_from=(0.0, -1.0)) -> list[dict]:
    """Run Blender once for every camera; returns the cameras.json records. Each camera brings its own frame
    (`resolution`); `res` forces one frame for all."""
    from wenart2.build.recipe import to_json
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    blender = tools.blender()
    if blender is None:
        raise RuntimeError("Blender not found (bash scripts/cloud-setup.sh, or set WENART2_BLENDER)")
    (out / "prisms.json").write_text(json.dumps(to_json(prisms)))
    solids = fuse.fused(out)                          # overlapping solids of a class as one (no black patch where faces meet)
    views = [{**c, "resolution": list(res or c.get("resolution") or RES)} for c in cameras]
    (out / "cameras_in.json").write_text(json.dumps(views))
    script = Path(__file__).with_name("guide_bpy.py")
    cmd = [blender, "-b", "--factory-startup", "--python", str(script), "--", "--prisms", str(solids),
           "--cameras", str(out / "cameras_in.json"), "--out", str(out), "--samples", str(samples),
           f"--sun={sun_from[0]},{sun_from[1]}"]      # one word: a value that starts with a minus must not read as a flag
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not (out / "cameras.json").exists():
        raise RuntimeError("Blender failed:\n" + (r.stdout + r.stderr)[-3000:])
    return json.loads((out / "cameras.json").read_text())
