"""The drawing's own elevation lines put onto the model and seen through the exterior cameras.

Per elevation sheet (one side of the building) the model is drawn square-on (wenart2/inspect/elevation.py) and its depth
along the side's outward normal is kept per pixel. Each segment of the sheet is cut into pieces of PIECE_M. A piece that
lies on the model's silhouette of that side (grown by GROW_M) and above the ground gets the depth under it (the nearest
model pixel, if the piece itself is a little outside), which is where it sits in the world: a line drawn on a balcony
front lands on the balcony front. Then, per exterior camera whose view faces that side, the piece's two 3D points go
through the camera (`cameras.project`) and are drawn as black lines on white, 2 px wide, like views/<id>/lines.png.
Hidden pieces are found with the camera's own depth.png (the Blender Z pass of the same view): a piece whose camera depth
is more than HIDE_M + HIDE_REL * depth behind the picture's depth at its pixel is dropped.
Written per view: drawn.png, lines_drawn.png; per build dir: drawn.json.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from wenart2.inspect import elevation as el
from wenart2.inspect.mapping import SideMap
from wenart2.render import cameras

PPM = 50.0            # px per metre of the square-on depth map
PAD_M = 0.6           # the depth map's frame reaches this far round the model
PIECE_M = 0.25        # a drawing segment is cut into pieces of at most this length
GROW_M = 0.3          # a piece must lie within this distance of the model's silhouette of that side
GROUND_TOL_M = 0.05   # pieces lower than ground level minus this are below ground
MIN_DOT = 0.2         # a side faces the camera when its outward normal . (building -> camera) is at least this
HIDE_M, HIDE_REL = 0.25, 0.005   # hidden when this much (plus a share of the depth) behind the camera's depth picture
NEAR_M = 0.3          # nearer than this to the lens: behind the camera
STROKE_PX = 2
REASONS = ("off_building", "below_ground", "behind_camera", "outside_frame", "hidden")


# ---------------------------------------------------------------- one side, square-on

class Side:
    """One elevation sheet: its SideMap, the model's square-on depth, and the drawing's pieces that lie on the model."""

    def __init__(self, brief, check, prisms, ingest_dir, sheet, origin):
        self.m = m = SideMap(brief, check, sheet, origin)
        mx0, mx1, top = el.model_extent(prisms, m)
        self.fr = fr = el.Frame(mx0 - PAD_M, mx1 + PAD_M, m.ground - PAD_M, top + PAD_M, PPM)
        r = el.render_model(prisms, m, fr)
        self.zbuf = r["depth"]
        mask = r["mask"] & np.isfinite(self.zbuf)
        # distance (px) to the nearest model pixel, and which one it is: the depth of a piece off the model is taken from there
        far = np.where(mask, 0, 1).astype(np.uint8)
        if mask.any():
            self.dist, lab = cv2.distanceTransformWithLabels(far, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
            self.coords = np.argwhere(mask)                  # raster order = the labels 1..N
            self.lab = lab
        else:
            self.dist = np.full(mask.shape, np.inf, np.float32)
            self.coords, self.lab = np.zeros((0, 2), int), np.zeros(mask.shape, np.int32)
        segs = el.sheet_segments(ingest_dir, brief, m)
        self.n_segments = int(len(segs))
        self.dropped = {k: 0 for k in REASONS}
        self.A, self.B = self._pieces(segs)                # (k,3) world points of the pieces that lie on the model

    def _px(self, X, H):
        u, v = self.fr.uv(X, H)
        return np.clip(np.floor(v).astype(int), 0, self.fr.h - 1), np.clip(np.floor(u).astype(int), 0, self.fr.w - 1), u, v

    def _depth(self, X, H):
        """Depth (metres along the side's normal) of the nearest model pixel, and the distance to it in px."""
        iy, ix, u, v = self._px(X, H)
        out_px = np.hypot(np.maximum(0, np.maximum(-u, u - self.fr.w)), np.maximum(0, np.maximum(-v, v - self.fr.h)))
        if not len(self.coords):
            return np.full(len(X), np.nan), np.full(len(X), np.inf)
        c = self.coords[self.lab[iy, ix] - 1]
        return self.zbuf[c[:, 0], c[:, 1]].astype(float), self.dist[iy, ix] + out_px

    def _pieces(self, segs):
        m = self.m
        if not len(segs):
            return np.zeros((0, 3)), np.zeros((0, 3))
        d = segs[:, 2:] - segs[:, :2]
        length = np.hypot(d[:, 0], d[:, 1])
        ok = length > 1e-9
        segs, length = segs[ok], length[ok]
        k = np.maximum(1, np.ceil(length / PIECE_M)).astype(int)
        seg = np.repeat(np.arange(len(segs)), k)
        j = np.arange(len(seg)) - np.repeat(np.cumsum(k) - k, k)
        t0, t1 = (j / k[seg])[:, None], ((j + 1) / k[seg])[:, None]
        p0, dd = segs[seg, :2], (segs[seg, 2:] - segs[seg, :2])
        a, b, plen = p0 + dd * t0, p0 + dd * t1, length[seg] / k[seg]
        mid = (a + b) / 2
        da, _ = self._depth(a[:, 0], a[:, 1])
        db, _ = self._depth(b[:, 0], b[:, 1])
        dm, dist_m = self._depth(mid[:, 0], mid[:, 1])
        below = mid[:, 1] < m.ground - GROUND_TOL_M
        off = ~below & ~(dist_m <= GROW_M * self.fr.ppm)
        self.dropped["below_ground"], self.dropped["off_building"] = int(below.sum()), int(off.sum())
        keep = ~below & ~off
        # a slope (a roof face) has a smooth depth along the piece; a step (balcony against wall) is one depth for the piece
        smooth = np.abs(da - db) <= 2 * plen + 0.05
        depth_a, depth_b = np.where(smooth, da, dm), np.where(smooth, db, dm)
        out = []
        for X, H, dep in ((a[:, 0], a[:, 1], depth_a), (b[:, 0], b[:, 1], depth_b)):
            along = m.s * (X - m.c)
            wx, wy = m.side_to_world_xy(along[keep], dep[keep])
            out.append(np.column_stack([wx, wy, H[keep]]))
        return out[0], out[1]


def side_facing(m: SideMap, cam, centre):
    v = np.array(cam["position"][:2], float) - centre
    v = v / (np.hypot(*v) or 1.0)
    return float(np.dot(m.n, v))


# ---------------------------------------------------------------- through a camera

def project_many(cam, P):
    """cameras.project for many points (k,3): (x, y, depth) arrays, depth <= 1e-6 where the point is behind the lens."""
    f, r, u = (np.array(v) for v in cameras._basis(cam["position"], cam["target"]))
    v = np.asarray(P, float) - np.array(cam["position"], float)
    z = v @ f
    zz = np.where(z > 1e-6, z, np.nan)
    aspect = cam.get("aspect", 1.5)
    th = cameras.SENSOR / 2 / cam["lens"]
    tv = th / aspect
    return (v @ r) / zz / th - 2 * cam.get("shift_x", 0.0), (v @ u) / zz / tv - 2 * aspect * cam.get("shift_y", 0.0), z


def camera_depth(path, cam):
    """Metres along the camera axis from views/<id>/depth.png (16 bit, near bright, 0 = no surface; guide.depth_png), inf = none."""
    near, far = cam["depth_range_m"]
    v = np.asarray(Image.open(path), np.float64) / 65535.0
    z = far - (v - 0.02) / 0.98 * (far - near)
    return np.where(v > 0, z, np.inf)


def pieces_in_view(side: Side, cam, size, depth_img=None):
    """The side's pieces seen through the camera. -> (pixel pairs (k,2,2) float, dropped dict)."""
    W, H = size
    dropped = {k: 0 for k in REASONS}
    dropped["off_building"], dropped["below_ground"] = side.dropped["off_building"], side.dropped["below_ground"]
    if not len(side.A):
        return np.zeros((0, 2, 2)), dropped
    xa, ya, za = project_many(cam, side.A)
    xb, yb, zb = project_many(cam, side.B)
    behind = ~((za > NEAR_M) & (zb > NEAR_M))
    ua, va, ub, vb = (xa + 1) / 2 * W, (1 - ya) / 2 * H, (xb + 1) / 2 * W, (1 - yb) / 2 * H
    um, vm, zm = (ua + ub) / 2, (va + vb) / 2, (za + zb) / 2
    outside = ~behind & ~((um >= 0) & (um < W) & (vm >= 0) & (vm < H))
    seen = ~behind & ~outside
    hidden = np.zeros(len(side.A), bool)
    if depth_img is not None and seen.any():
        iy, ix = np.clip(vm[seen].astype(int), 0, H - 1), np.clip(um[seen].astype(int), 0, W - 1)
        d = depth_img[iy, ix]
        hidden[np.nonzero(seen)[0]] = zm[seen] > d + HIDE_M + HIDE_REL * zm[seen]
    show = seen & ~hidden
    dropped.update(behind_camera=int(behind.sum()), outside_frame=int(outside.sum()), hidden=int(hidden.sum()))
    pts = np.stack([np.column_stack([ua, va]), np.column_stack([ub, vb])], axis=1)
    return pts[show], dropped


def draw_pieces(pts, size) -> np.ndarray:
    """Black lines, STROKE_PX wide, on white (uint8, h x w)."""
    W, H = size
    img = np.full((H, W), 255, np.uint8)
    if len(pts):
        q = np.round(np.clip(pts, -1e5, 1e5) * 16).astype(np.int32)
        cv2.polylines(img, list(q), False, 0, STROKE_PX, cv2.LINE_8, 4)
    return img


def add_to_lines(lines, drawn):
    """lines.png with the drawn lines added, in lines.png's own polarity (black on white, or the reverse)."""
    if (lines > 127).mean() >= 0.5:
        return np.minimum(lines, drawn)
    return np.maximum(lines, 255 - drawn)


# ---------------------------------------------------------------- a build folder

def run(build_dir, check_dir, ingest_dir):
    from wenart2.build import recipe
    build_dir = Path(build_dir)
    prisms = json.loads((build_dir / "prisms.json").read_text(encoding="utf-8"))
    cams = json.loads((build_dir / "cameras.json").read_text(encoding="utf-8"))
    brief = json.loads((Path(check_dir) / "brief.json").read_text(encoding="utf-8"))
    check = json.loads((Path(check_dir) / "check.json").read_text(encoding="utf-8"))
    origin = recipe.build(brief).origin
    xy = np.vstack([np.array(p["mesh"]["verts"], float)[:, :2] if p.get("mesh") else np.array(p["ext"], float)
                    for p in prisms if p["cls"] != "ground"])
    centre = (xy.min(0) + xy.max(0)) / 2
    sheets = [s["id"] for s in brief.get("sheets", []) if s.get("role") == "elevation"
              and s["id"] in (check.get("facade") or {}).get("sides", {}) and s.get("zero_y") is not None]
    sides = {}
    res = {"project": brief.get("project"), "views": {}}
    for cam in cams:
        if cam.get("kind") != "exterior":
            continue
        folder = build_dir / "views" / cam["id"]
        lines_path = folder / "lines.png"
        if not lines_path.is_file():
            continue
        lines = np.asarray(Image.open(lines_path).convert("L"))
        size = (lines.shape[1], lines.shape[0])
        depth_path = folder / "depth.png"
        depth_img = camera_depth(depth_path, cam) if depth_path.is_file() and cam.get("depth_range_m") else None
        info = {"size_px": list(size), "occlusion": "depth.png" if depth_img is not None else "none (no depth.png)", "sheets": {},
                "drawn": 0, "dropped": 0}
        all_pts = []
        for sid in sheets:
            if sid not in sides:
                sides[sid] = Side(brief, check, prisms, ingest_dir, sid, origin)
            side = sides[sid]
            dot = side_facing(side.m, cam, centre)
            row = {"side": side.m.plan_side, "dot": round(dot, 3), "faces_camera": dot >= MIN_DOT}
            if dot >= MIN_DOT:
                pts, dropped = pieces_in_view(side, cam, size, depth_img)
                row.update(drawn=int(len(pts)), dropped=dropped)
                all_pts.append(pts)
                info["drawn"] += len(pts)
                info["dropped"] += sum(dropped.values())
            info["sheets"][sid] = row
        drawn = draw_pieces(np.concatenate(all_pts) if all_pts else np.zeros((0, 2, 2)), size)
        Image.fromarray(drawn).save(folder / "drawn.png")
        Image.fromarray(add_to_lines(lines, drawn)).save(folder / "lines_drawn.png")
        res["views"][cam["id"]] = info
    (build_dir / "drawn.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    return res
