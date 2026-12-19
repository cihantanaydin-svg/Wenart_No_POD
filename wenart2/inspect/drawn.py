"""The drawing's own elevation lines put onto the model and seen through the exterior cameras.

Per elevation sheet (one side of the building) the model is drawn square-on (wenart2/inspect/elevation.py) and its depth
along the side's outward normal is kept per pixel. Each segment of the sheet is cut into pieces of PIECE_M. A piece that
lies on the model's silhouette of that side (grown by GROW_M) and above the ground gets the depth under it (the nearest
model pixel, if the piece itself is a little outside), which is where it sits in the world: a line drawn on a balcony
front lands on the balcony front. Then, per exterior camera whose view faces that side, the piece's two 3D points go
through the camera (`cameras.project`) and are drawn as black lines on white, 2 px wide, like views/<id>/lines.png.
Hidden pieces are found with the camera's own depth.png (the Blender Z pass of the same view): a piece whose camera depth
is more than HIDE_M + HIDE_REL * depth behind the picture's depth at its pixel is dropped.
Three clean-ups: (1) the elevations hatch roofs with tiles; a piece whose nearest model face is a roof face, or that lies above
the eaves line (the top of the non-roof faces, per column, of that side) is dropped, the roof's own outline stays in lines.png;
(2) where the drawn layer is more than INK_MAX of a CELL_PX square, the pieces of that cell are thinned (every k-th by their
rank in the cell, k growing) until it is not; (3) a piece that runs within DOUBLE_PX of a model line (lines.png) for most of its
length is not drawn again.
Written per view: drawn.png, lines_drawn.png, drawn_on_clay.png (the drawn layer in red over clay.png); per build dir: drawn.json.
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
EAVES_TOL_M = 0.04    # a piece must be this much above the eaves line to count as roof
SLOPE = (0.1, 12.0)   # a face is a slope when its depth changes this much with height (metres a metre); more is a step between faces
CELL_PX, INK_MAX = 32, 0.6    # a cell of the drawn layer with more ink than this share is thinned
RAIL_GAP_M = 0.3      # gaps this wide between a railing's bars are closed in the square-on depth
RICH = 0.2            # a cell where the drawing has this share of ink is drawn in detail (balusters, glazing bars): there the
                      # drawing's lines all stay and the model's own lines go, so plain model bars do not cut up drawn balusters
THIN_ROUNDS = 40
DOUBLE_PX, DOUBLE_SHARE = 3.0, 0.6   # a piece within DOUBLE_PX of a model line along this share of its length is a double
MARK_TAN, MARK_MIN_M = 0.05, 0.2   # on glass: a line within 3 degrees of upright or level and this long is a bar, the rest are symbols
REASONS = ("off_building", "below_ground", "roof", "mark", "behind_camera", "outside_frame", "hidden", "double")


# ---------------------------------------------------------------- one side, square-on

def close_railings(zbuf, cls, classes):
    """A railing of bars is see-through, and a line drawn on it must not fall between the bars onto the wall behind: the gaps
    between railing pixels (up to RAIL_GAP_M) take the depth of the nearest railing pixel when that is nearer to the viewer,
    and the railing's class. -> (depth, class)"""
    if "railing" not in classes:
        return zbuf, cls
    rail = (cls == classes.index("railing")).astype(np.uint8)
    if not rail.any():
        return zbuf, cls
    k = max(3, int(RAIL_GAP_M * PPM) | 1)
    new = cv2.morphologyEx(rail, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8)).astype(bool) & ~rail.astype(bool)
    _, lab = cv2.distanceTransformWithLabels(1 - rail, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    near = np.argwhere(rail)[lab[new] - 1]
    out, kind = zbuf.copy(), cls.copy()
    d = zbuf[near[:, 0], near[:, 1]]
    nearer = d > out[new]
    out[new] = np.where(nearer, d, out[new])
    kind[new] = np.where(nearer, classes.index("railing"), kind[new])    # what a line there lies on is the railing, not the glass behind
    return out, kind


class Side:
    """One elevation sheet: its SideMap, the model's square-on depth, and the drawing's pieces that lie on the model."""

    def __init__(self, brief, check, prisms, ingest_dir, sheet, origin):
        self.m = m = SideMap(brief, check, sheet, origin)
        mx0, mx1, top = el.model_extent(prisms, m)
        self.fr = fr = el.Frame(mx0 - PAD_M, mx1 + PAD_M, m.ground - PAD_M, top + PAD_M, PPM)
        r = el.render_model(prisms, m, fr)
        self.zbuf, self.cls = close_railings(r["depth"], r["cls"], r["classes"])
        self.roof = r["classes"].index("roof") if "roof" in r["classes"] else -1
        # an extra (a cross gable, a porch roof, a chimney) is there because the elevation draws it: its upright faces keep
        # the drawing's lines even when they are roof-like, so for the hatch rule they count as wall. Its slopes stay roof:
        # the tiles drawn on a wing's roof are hatch like the tiles on the main roof (painted, they came out as fins)
        extra = [i for i, q in enumerate(prisms) if str(q.get("id", "")).startswith("extra:")]
        if extra and "wall" in r["classes"]:
            d = self.zbuf.astype(float)
            with np.errstate(invalid="ignore"):
                up, down = np.abs(np.diff(d, axis=0, prepend=d[:1])) * PPM, np.abs(np.diff(d, axis=0, append=d[-1:])) * PPM
                slope = ((up > SLOPE[0]) & (up < SLOPE[1])) | ((down > SLOPE[0]) & (down < SLOPE[1]))
            self.cls = np.where(np.isin(r["ids"], extra) & (self.cls == self.roof) & ~slope, r["classes"].index("wall"), self.cls)
        self.panes = [r["classes"].index(c) for c in ("glass", "door") if c in r["classes"]]
        self.eaves_row = self._eaves(self.cls)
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
        segs = el.sheet_segments(ingest_dir, brief, m, tags=False)     # the sheet's tags (a ring round a flat number) are not the building
        self.n_segments = int(len(segs))
        self.dropped = {k: 0 for k in REASONS}
        self.A, self.B = self._pieces(segs)                # (k,3) world points of the pieces that lie on the model

    def _eaves(self, cls):
        """Per column the row of the top of the non-roof faces (the eaves line); columns without any take it from the nearest ones."""
        solid = (cls >= 0) & (cls != self.roof)
        has = solid.any(0)
        if not has.any():
            return np.full(cls.shape[1], -1e9)
        top = np.where(has, solid.argmax(0), 0).astype(float)
        cols = np.arange(cls.shape[1])
        return np.interp(cols, cols[has], top[has])

    def _px(self, X, H):
        u, v = self.fr.uv(X, H)
        return np.clip(np.floor(v).astype(int), 0, self.fr.h - 1), np.clip(np.floor(u).astype(int), 0, self.fr.w - 1), u, v

    def _depth(self, X, H):
        """Depth (metres along the side's normal) of the nearest model pixel, and the distance to it in px."""
        d, dist, _ = self._nearest(X, H)
        return d, dist

    def _nearest(self, X, H):
        """(depth of the nearest model pixel, distance to it in px, its class index)."""
        iy, ix, u, v = self._px(X, H)
        out_px = np.hypot(np.maximum(0, np.maximum(-u, u - self.fr.w)), np.maximum(0, np.maximum(-v, v - self.fr.h)))
        if not len(self.coords):
            return np.full(len(X), np.nan), np.full(len(X), np.inf), np.full(len(X), -1)
        c = self.coords[self.lab[iy, ix] - 1]
        return self.zbuf[c[:, 0], c[:, 1]].astype(float), self.dist[iy, ix] + out_px, self.cls[c[:, 0], c[:, 1]]

    def _is_roof(self, X, H, cls_near):
        """Roof hatching: the nearest model face is a roof face, or the point is above the eaves line of its column."""
        _, ix, _, v = self._px(X, H)
        above = v < self.eaves_row[ix] - EAVES_TOL_M * self.fr.ppm
        return (cls_near == self.roof) | above

    def _pieces(self, segs):
        m = self.m
        self.seg = np.zeros(0, int)                        # the drawing segment each piece comes from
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
        dm, dist_m, cls_m = self._nearest(mid[:, 0], mid[:, 1])
        below = mid[:, 1] < m.ground - GROUND_TOL_M
        off = ~below & ~(dist_m <= GROW_M * self.fr.ppm)
        roof = ~below & ~off & self._is_roof(mid[:, 0], mid[:, 1], cls_m)
        # on glass and door leaves the drawing also carries its symbols (opening triangles, reflection strokes, circles): only
        # the straight upright and level lines of some length are glazing bars and panels
        ad = np.abs(dd)
        bar = (np.minimum(ad[:, 0], ad[:, 1]) <= MARK_TAN * np.maximum(ad[:, 0], ad[:, 1])) & (length[seg] >= MARK_MIN_M)
        mark = ~below & ~off & ~roof & np.isin(cls_m, self.panes) & (dist_m <= 0) & ~bar
        self.dropped["below_ground"], self.dropped["off_building"], self.dropped["roof"] = int(below.sum()), int(off.sum()), int(roof.sum())
        self.dropped["mark"] = int(mark.sum())
        keep = ~below & ~off & ~roof & ~mark
        self.seg = seg[keep]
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


def model_line_distance(lines):
    """Per pixel the distance (px) to the nearest model line of lines.png (black on white, or the reverse)."""
    ink = lines < 128 if (lines > 127).mean() >= 0.5 else lines > 127
    if not ink.any():
        return np.full(lines.shape, np.inf, np.float32)
    return cv2.distanceTransform(np.where(ink, 0, 1).astype(np.uint8), cv2.DIST_L2, 5)


def doubles(pts, dist, n=9):
    """Which pieces (k,2,2) run within DOUBLE_PX of a model line (distance picture `dist`) along DOUBLE_SHARE of their length."""
    if not len(pts):
        return np.zeros(0, bool)
    t = np.linspace(0, 1, n)[None, :, None]
    q = pts[:, :1] + (pts[:, 1:] - pts[:, :1]) * t                      # (k, n, 2) samples along each piece
    H, W = dist.shape
    ix, iy = np.clip(np.round(q[..., 0]).astype(int), 0, W - 1), np.clip(np.round(q[..., 1]).astype(int), 0, H - 1)
    return (dist[iy, ix] <= DOUBLE_PX).mean(1) >= DOUBLE_SHARE


def pieces_in_view(side: Side, cam, size, depth_img=None, line_dist=None):
    """The side's pieces seen through the camera. -> (pixel pairs (k,2,2) float, dropped dict, segment id of each piece).
    line_dist: model_line_distance(lines.png); a piece that only repeats a model line is dropped as a double."""
    W, H = size
    dropped = {k: 0 for k in REASONS}
    dropped.update({k: side.dropped[k] for k in ("off_building", "below_ground", "roof", "mark")})
    if not len(side.A):
        return np.zeros((0, 2, 2)), dropped, np.zeros(0, int)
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
    pts, seg = np.stack([np.column_stack([ua, va]), np.column_stack([ub, vb])], axis=1)[show], side.seg[show]
    if line_dist is not None:
        twice = doubles(pts, line_dist)
        dropped["double"] = int(twice.sum())
        pts, seg = pts[~twice], seg[~twice]
    return pts, dropped, seg


def thin(pts, seg, size):
    """Thin the pieces (k,2,2) where the drawn layer holds more than INK_MAX ink in a CELL_PX cell: in an over-full cell keep the
    pieces of every k-th drawing segment (by the segment's rank among the cell's segments, k = 2, 3, ...; whole segments, so that the
    lines that stay are not dashed) until the cell is under the share. -> (keep mask, pieces thinned)."""
    W, H = size
    keep = np.ones(len(pts), bool)
    if not len(pts):
        return keep, 0
    gw, gh = math.ceil(W / CELL_PX), math.ceil(H / CELL_PX)
    mid = pts.mean(1)
    cell = np.clip(mid[:, 1] // CELL_PX, 0, gh - 1).astype(int) * gw + np.clip(mid[:, 0] // CELL_PX, 0, gw - 1).astype(int)
    order = np.lexsort((seg, cell))                                      # rank of each piece's segment among the segments of its cell
    c, g = cell[order], seg[order]
    new = np.r_[True, (c[1:] != c[:-1]) | (g[1:] != g[:-1])]
    dense = np.cumsum(new) - 1
    first = np.searchsorted(c, c)                                        # dense rank of the cell's first piece
    rank = np.empty(len(pts), int)
    rank[order] = dense - dense[first]
    k = np.ones(gw * gh, int)
    pad = np.zeros((gh * CELL_PX, gw * CELL_PX))
    for _ in range(THIN_ROUNDS + 1):
        keep = rank % k[cell] == 0
        ink = draw_pieces(pts[keep], size) < 128
        pad[:] = 0
        pad[:H, :W] = ink
        share = pad.reshape(gh, CELL_PX, gw, CELL_PX).mean((1, 3)).ravel()
        over = share > INK_MAX
        over &= np.bincount(cell[keep], minlength=gw * gh) > 0          # nothing of its own left to thin
        if not over.any():
            break
        k[over] += 1
    return keep, int((~keep).sum())


def cells(pts, size):
    """The CELL_PX cell (row, column) under each piece's middle, and the grid's (rows, columns)."""
    W, H = size
    gw, gh = math.ceil(W / CELL_PX), math.ceil(H / CELL_PX)
    mid = pts.mean(1) if len(pts) else np.zeros((0, 2))
    return (np.clip(mid[:, 1] // CELL_PX, 0, gh - 1).astype(int), np.clip(mid[:, 0] // CELL_PX, 0, gw - 1).astype(int)), (gh, gw)


def rich_cells(pts, size) -> np.ndarray:
    """(rows, columns) bool: the cells where the pieces, drawn, cover more than RICH of the cell."""
    W, H = size
    _, (gh, gw) = cells(pts, size)
    pad = np.zeros((gh * CELL_PX, gw * CELL_PX))
    pad[:H, :W] = draw_pieces(pts, size) < 128
    return pad.reshape(gh, CELL_PX, gw, CELL_PX).mean((1, 3)) > RICH


def without_cells(lines, rich) -> np.ndarray:
    """lines.png with the model's lines taken out of the `rich` cells (filled with the picture's background)."""
    out = lines.copy()
    back = 255 if (lines > 127).mean() >= 0.5 else 0
    big = np.kron(rich, np.ones((CELL_PX, CELL_PX), bool))[:lines.shape[0], :lines.shape[1]]
    out[big] = back
    return out


def draw_pieces(pts, size) -> np.ndarray:
    """Black lines, STROKE_PX wide, on white (uint8, h x w)."""
    W, H = size
    img = np.full((H, W), 255, np.uint8)
    if len(pts):
        q = np.round(np.clip(pts, -1e5, 1e5) * 16).astype(np.int32)
        cv2.polylines(img, list(q), False, 0, STROKE_PX, cv2.LINE_8, 4)
    return img


def on_clay(clay, drawn):
    """clay.png (RGB) with the drawn layer in red, for people."""
    out = np.asarray(Image.fromarray(clay).convert("RGB")).copy()
    out[drawn < 128] = (255, 0, 0)
    return out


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
                "drawn": 0, "dropped": 0, "thinned": 0}
        line_dist = model_line_distance(lines)
        all_pts, all_seg, owner = [], [], []
        for sid in sheets:
            if sid not in sides:
                sides[sid] = Side(brief, check, prisms, ingest_dir, sid, origin)
            side = sides[sid]
            dot = side_facing(side.m, cam, centre)
            row = {"side": side.m.plan_side, "dot": round(dot, 3), "faces_camera": dot >= MIN_DOT}
            if dot >= MIN_DOT:
                pts, dropped, seg = pieces_in_view(side, cam, size, depth_img)          # doubles: below, once the rich cells are known
                row.update(drawn=int(len(pts)), dropped=dropped, thinned=0)
                all_pts.append(pts)
                all_seg.append(seg + len(all_seg) * 10**7)
                owner += [sid] * len(pts)
                info["dropped"] += sum(dropped.values())
            info["sheets"][sid] = row
        pts = np.concatenate(all_pts) if all_pts else np.zeros((0, 2, 2))
        seg = np.concatenate(all_seg) if all_seg else np.zeros(0, int)
        owner = np.array(owner, dtype=object)
        rich = rich_cells(pts, size)
        (cy, cx), _ = cells(pts, size)
        twice = doubles(pts, line_dist) & ~rich[cy, cx]                  # a double only where the drawing is not in detail
        for sid, row in info["sheets"].items():
            if "drawn" in row:
                row["dropped"]["double"] = int(((owner == sid) & twice).sum())
                row["drawn"] -= row["dropped"]["double"]
        info["dropped"] += int(twice.sum())
        info["rich_cells"] = int(rich.sum())
        pts, seg, owner = pts[~twice], seg[~twice], owner[~twice]
        keep, info["thinned"] = thin(pts, seg, size)
        for sid, row in info["sheets"].items():
            if "drawn" in row:
                row["thinned"] = int(((owner == sid) & ~keep).sum())
                row["drawn"] -= row["thinned"]
        info["drawn"] = int(keep.sum())
        drawn = draw_pieces(pts[keep], size)
        Image.fromarray(drawn).save(folder / "drawn.png")
        if (folder / "clay.png").is_file():
            Image.fromarray(on_clay(np.asarray(Image.open(folder / "clay.png").convert("RGB")), drawn)).save(folder / "drawn_on_clay.png")
        Image.fromarray(add_to_lines(without_cells(lines, rich), drawn)).save(folder / "lines_drawn.png")
        res["views"][cam["id"]] = info
    (build_dir / "drawn.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    return res
