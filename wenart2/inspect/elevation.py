"""The model seen square-on from the side of each elevation sheet, laid over that sheet's own drawing.

Per elevation sheet four pictures at one scale and one frame (PPM pixels per metre; frame = the drawing's building plus PAD_M):
  <sheet>_drawing.png  the sheet's linework, dark grey
  <sheet>_model.png    the built model, hidden surfaces removed (z-buffer), flat class colours, dark outlines
  <sheet>_overlay.png  the model faded, its outlines orange, the drawing's linework blue on top
  <sheet>_diff.png     red: drawn, not in the model; orange: in the model, not drawn; grey: both; the drawing's lines dark on top
and one elevations.json: the mapping numbers, how far the model's openings sit from the elevation's, and two silhouette shares.
Pixel (u, v): u = (X - X0) * PPM with X the elevation's x in metres (sheet x * unit_m), v = (H1 - height) * PPM.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from wenart2.check import facade as fac
from wenart2.check import merge as mrg
from wenart2.check.sheetfiles import sheet_files
from wenart2.inspect.mapping import SideMap, opening_parts

PPM = 100.0
PAD_M = 2.0
BELOW_M = 1.0                 # the frame shows this much under the ground line
MAX_PIXELS = 30e6             # a bigger frame is drawn at a lower PPM
CLOSE_PX = 5                  # the drawing's gaps this small are closed before the outside is filled
RUN_PAST_M = 2.0              # a level line that runs this far past both ends of the building is the ground or a level mark's line
GROUND_TOL_M = 0.10           # on a sloped ground the pictures are cut this far above the ground's profile (the drawn ground line lies in it)
MIN_FILL = 0.50               # the silhouette must fill this share of its box, else the fill leaked
MIN_BOX_SHARE = 0.60          # ... and its box must cover this share of the linework's box
JUMP_M = 0.05                 # a depth step this big between neighbouring pixels draws an outline
COLOURS = {"wall": (255, 255, 255), "floor": (255, 255, 255), "ceiling": (255, 255, 255), "roof": (240, 150, 150),
           "glass": (150, 200, 245), "frame": (170, 170, 170), "door": (215, 190, 150), "balcony": (235, 235, 235),
           "railing": (150, 150, 150), "stair": (250, 250, 250)}
FRAME_M, FRAME_TRIES = 1.5, 3    # a sheet border: an outermost long line this far beside or above the model
BACKGROUND, EARTH, INK = (236, 236, 236), (214, 214, 214), (40, 40, 40)
TAG_MIN_M, TAG_MAX_M, TAG_SEGS, TAG_TEXT = 0.15, 0.8, 8, 2   # a tag: a ring this wide, of at least so many pieces, round a text this short
ORANGE, BLUE, GREY = (255, 128, 0), (0, 80, 255), (70, 70, 70)
DIFF_MISSING, DIFF_EXTRA, DIFF_BOTH, DIFF_LINE = (225, 40, 40), (255, 170, 60), (205, 205, 205), (30, 30, 30)


class Frame:
    def __init__(self, x0, x1, h0, h1, ppm=PPM):
        if (x1 - x0) * (h1 - h0) * ppm * ppm > MAX_PIXELS:
            ppm = math.sqrt(MAX_PIXELS / ((x1 - x0) * (h1 - h0)))
        self.x0, self.h1, self.h0, self.x1, self.ppm = x0, h1, h0, x1, ppm
        self.w, self.h = int(math.ceil((x1 - x0) * ppm)), int(math.ceil((h1 - h0) * ppm))

    def uv(self, X, H):
        return (np.asarray(X) - self.x0) * self.ppm, (self.h1 - np.asarray(H)) * self.ppm

    def row(self, height):
        return int(round((self.h1 - height) * self.ppm))


# ---------------------------------------------------------------- the model

def _ring_faces(pts, z0, z1, is_hole, n):
    """Vertical quads of one ring that face the viewer. pts (k,2); z0, z1 (k,) heights at the vertices. -> (m,4,3) corners."""
    a, b = pts, np.roll(pts, -1, axis=0)
    area2 = float(np.sum(pts[:, 0] * b[:, 1] - b[:, 0] * pts[:, 1]))
    sign = (1.0 if area2 > 0 else -1.0) * (-1.0 if is_hole else 1.0)
    d = b - a
    out = sign * np.stack([d[:, 1], -d[:, 0]], axis=1)            # outward normal of the solid (not unit)
    keep = (out @ n) > 1e-9 * np.maximum(np.hypot(d[:, 0], d[:, 1]), 1e-12)
    za, zb, ta, tb = z0, np.roll(z0, -1), z1, np.roll(z1, -1)
    q = np.stack([np.column_stack([a, za]), np.column_stack([b, zb]), np.column_stack([b, tb]), np.column_stack([a, ta])], axis=1)
    return q[keep]


def _plane(spec, xy):
    return np.full(len(xy), float(spec)) if isinstance(spec, (int, float)) else spec[0] + spec[1] * xy[:, 0] + spec[2] * xy[:, 1]


def prism_triangles(p, n):
    """Triangles (k,3,3) of the faces of one prism that face a viewer standing on the side of the unit vector n (world x, y)."""
    tris = []
    if p.get("mesh"):
        v = np.array(p["mesh"]["verts"], float)
        for f in p["mesh"]["faces"]:
            P = v[f]
            nrm = np.zeros(3)
            for i in range(len(P)):                      # Newell normal; the faces are ordered outward
                q, r = P[i], P[(i + 1) % len(P)]
                nrm += [(q[1] - r[1]) * (q[2] + r[2]), (q[2] - r[2]) * (q[0] + r[0]), (q[0] - r[0]) * (q[1] + r[1])]
            if nrm[0] * n[0] + nrm[1] * n[1] > 1e-9 * (np.linalg.norm(nrm) or 1.0):
                tris += [P[[0, i, i + 1]] for i in range(1, len(P) - 1)]
        return np.array(tris).reshape(-1, 3, 3)
    z0s, z1s = p.get("z0_plane", p["z0"]), p.get("z1_plane", p["z1"])
    rings = [(np.array(p["ext"], float), False)] + [(np.array(h, float), True) for h in p.get("holes") or []]
    for pts, hole in rings:
        if len(pts) < 3:
            continue
        for q in _ring_faces(pts, _plane(z0s, pts), _plane(z1s, pts), hole, n):
            tris += [q[[0, 1, 2]], q[[0, 2, 3]]]
    for key, spec, sgn in (("z1_plane", z1s, -1.0), ("z0_plane", z0s, 1.0)):    # sloped tops and undersides can face the viewer
        if key in p and (sgn * (spec[1] * n[0] + spec[2] * n[1])) > 1e-9:
            from shapely.geometry import Polygon
            from shapely import constrained_delaunay_triangles
            poly = Polygon(p["ext"], p.get("holes") or [])
            for tri in constrained_delaunay_triangles(poly.buffer(0)).geoms:
                xy = np.array(tri.exterior.coords)[:3]
                tris.append(np.column_stack([xy, _plane(spec, xy)]))
    return np.array(tris).reshape(-1, 3, 3)


def model_extent(prisms, m: SideMap):
    """(X min, X max, top height) of the model on this side's elevation axis, the ground left out."""
    xs, top = [], -math.inf
    for p in prisms:
        if p["cls"] == "ground":
            continue
        pts = np.array(p["mesh"]["verts"], float)[:, :2] if p.get("mesh") else np.array(p["ext"], float)
        xs.append(m.world_to_elev(pts[:, 0], pts[:, 1], 0.0)[0])
        top = max(top, p["z1"])
    xs = np.concatenate(xs)
    return float(xs.min()), float(xs.max()), top


def render_model(prisms, m: SideMap, fr: Frame):
    """Z-buffer of the model on the frame. -> dict(ids (prism index or -1), depth, cls (class index or -1), rgb, edges)."""
    classes = sorted(COLOURS)
    storeys = {}
    owner, tri_list = [], []
    for i, p in enumerate(prisms):
        if p["cls"] == "ground" or p["cls"] not in COLOURS:
            continue
        t = prism_triangles(p, m.n)
        if len(t):
            tri_list.append(t)
            owner += [i] * len(t)
    H, W = fr.h, fr.w
    zbuf = np.full((H, W), -np.inf, np.float32)
    ids = np.full((H, W), -1, np.int32)
    if tri_list:
        T = np.concatenate(tri_list)
        owner = np.array(owner)
        along = (T[..., 0] - m.anchor[0]) * m.t[0] + (T[..., 1] - m.anchor[1]) * m.t[1]
        u, v = fr.uv(m.s * along + m.c, T[..., 2])
        d = T[..., 0] * m.n[0] + T[..., 1] * m.n[1]
        for k in range(len(T)):
            _fill_triangle(zbuf, ids, u[k], v[k], d[k], owner[k])
    cls_of = np.array([classes.index(p["cls"]) if p["cls"] in classes else -1 for p in prisms] + [-1])
    st_of = np.array([storeys.setdefault(p["storey"], len(storeys)) for p in prisms] + [-1])
    cls = cls_of[ids]                                      # ids == -1 picks the trailing -1
    key = np.where(ids >= 0, cls * 1000 + st_of[ids], -1)
    row_g = fr.row(m.ground)
    below = np.arange(H)[:, None] > row_g
    ids[below.repeat(W, 1)] = -1
    cls[below.repeat(W, 1)] = -1
    key[below.repeat(W, 1)] = -1
    fg = ids >= 0
    edges = np.zeros((H, W), bool)
    for dy, dx in ((0, 1), (1, 0)):
        a, b = key[: H - dy, : W - dx], key[dy:, dx:]
        za, zb = zbuf[: H - dy, : W - dx], zbuf[dy:, dx:]
        diff = (a != b) | (fg[: H - dy, : W - dx] & fg[dy:, dx:] & (np.abs(np.nan_to_num(za, neginf=0) - np.nan_to_num(zb, neginf=0)) > JUMP_M))
        edges[: H - dy, : W - dx] |= diff
    rgb = np.empty((H, W, 3), np.uint8)
    rgb[:] = BACKGROUND
    rgb[below.repeat(W, 1)] = EARTH
    for ci, name in enumerate(classes):
        rgb[cls == ci] = COLOURS[name]
    return {"ids": ids, "depth": zbuf, "cls": cls, "classes": classes, "rgb": rgb, "edges": edges & ~below.repeat(W, 1),
            "mask": fg & (cls >= 0), "row_ground": row_g}


def _fill_triangle(zbuf, ids, u, v, d, owner):
    xmin, xmax = max(int(math.floor(u.min())), 0), min(int(math.ceil(u.max())), zbuf.shape[1] - 1)
    ymin, ymax = max(int(math.floor(v.min())), 0), min(int(math.ceil(v.max())), zbuf.shape[0] - 1)
    if xmin > xmax or ymin > ymax:
        return
    den = (v[1] - v[2]) * (u[0] - u[2]) + (u[2] - u[1]) * (v[0] - v[2])
    if abs(den) < 1e-9:
        return
    xs = np.arange(xmin, xmax + 1) + 0.5
    ys = (np.arange(ymin, ymax + 1) + 0.5)[:, None]
    a = ((v[1] - v[2]) * (xs - u[2]) + (u[2] - u[1]) * (ys - v[2])) / den
    b = ((v[2] - v[0]) * (xs - u[2]) + (u[0] - u[2]) * (ys - v[2])) / den
    c = 1.0 - a - b
    inside = (a >= -1e-7) & (b >= -1e-7) & (c >= -1e-7)
    if not inside.any():
        return
    dd = a * d[0] + b * d[1] + c * d[2]
    sub, sid = zbuf[ymin: ymax + 1, xmin: xmax + 1], ids[ymin: ymax + 1, xmin: xmax + 1]
    upd = inside & (dd > sub + 1e-4)
    sub[upd] = dd[upd]
    sid[upd] = owner


def model_picture(r, fr, with_ground_line=True, profile=None):
    img = r["rgb"].copy()
    img[r["edges"]] = INK
    if with_ground_line and 0 <= r["row_ground"] < fr.h:
        img[r["row_ground"]] = INK
    if profile is not None:
        draw_ground(img, profile, fr, INK)
    return img


def draw_ground(img, profile, fr: Frame, colour):
    """A sloped ground in a picture: under the profile ((X, height) rows) the picture fades to EARTH, the profile in `colour`."""
    if profile is None or len(profile) < 2:
        return
    u, v = fr.uv(profile[:, 0], profile[:, 1])
    cols = np.arange(fr.w) + 0.5
    top = np.interp(cols, u, v, left=np.nan, right=np.nan)
    under = np.arange(fr.h)[:, None] > top[None, :]
    img[under] = (img[under].astype(np.float32) * 0.4 + np.array(EARTH, np.float32) * 0.6).astype(np.uint8)
    pts = np.round(np.column_stack([u, v]) * 16).astype(np.int32)
    cv2.polylines(img, [pts], False, colour, 2, cv2.LINE_AA, 4)


# ---------------------------------------------------------------- the drawing

def tag_pieces(f, unit_m) -> np.ndarray:
    """True for the segments of a tag: one drawn entity that is a small ring (a circle round a flat or axis number) with a
    short text in it. A tag is the sheet's own mark, not a part of the building: painted, it becomes a round window."""
    z = np.load(f.segments)
    seg, ent = z["seg"], z["seg_ent"] if "seg_ent" in z.files else None
    tag = np.zeros(len(seg), bool)
    if ent is None or not len(seg) or not f.json.is_file():
        return tag
    texts = [t for t in (f.data().get("texts") or []) if isinstance(t, dict) and len(str(t.get("text", "")).strip()) <= TAG_TEXT]
    if not texts:
        return tag
    at = np.array([[t["x"], t["y"]] for t in texts], float)
    order = np.argsort(ent, kind="stable")
    es = ent[order]
    starts = np.flatnonzero(np.r_[True, es[1:] != es[:-1]])
    for a, c in zip(starts, np.r_[starts[1:], len(es)]):
        if c - a < TAG_SEGS:
            continue
        sg = seg[order[a:c]]
        x0, x1, y0, y1 = sg[:, [0, 2]].min(), sg[:, [0, 2]].max(), sg[:, [1, 3]].min(), sg[:, [1, 3]].max()
        w, h = x1 - x0, y1 - y0
        if not (TAG_MIN_M <= w * unit_m <= TAG_MAX_M and TAG_MIN_M <= h * unit_m <= TAG_MAX_M and abs(w - h) <= 0.2 * max(w, h)):
            continue
        if ((at[:, 0] >= x0 - w / 2) & (at[:, 0] <= x1 + w / 2) & (at[:, 1] >= y0 - h / 2) & (at[:, 1] <= y1 + h / 2)).any():
            tag[order[a:c]] = True
    return tag


def dimension_pieces(f):
    """Which of the sheet's segments are the lines of a dimension (the DWG's own entity kind: never a part of the building)."""
    z = np.load(f.segments)
    if "seg_ent" not in z.files or "ent_handle" not in z.files or not f.json.is_file():
        return np.zeros(len(z["seg"]), bool)
    dims = {str(d.get("handle")) for d in f.data().get("dimensions") or [] if isinstance(d, dict)}
    return np.array([str(h) in dims for h in z["ent_handle"]], bool)[z["seg_ent"]] if dims else np.zeros(len(z["seg"]), bool)


def sheet_segments(ingest_dir, brief, m: SideMap, tags: bool = True, dims: bool = True):
    """The sheet's segments (n,4) as (X0, H0, X1, H1) in metres on the elevation axis, kept to the sheet's region.
    tags=False leaves out the sheet's tags (`tag_pieces`), dims=False the lines of its dimensions (`dimension_pieces`)."""
    f = sheet_files(ingest_dir, m.sheet, m.region)
    if f is None or not f.segments.is_file():
        return np.zeros((0, 4))
    seg = np.load(f.segments)["seg"]
    keep = np.ones(len(seg), bool)
    if not tags:
        keep &= ~tag_pieces(f, m.unit_m)
    if not dims:
        keep &= ~dimension_pieces(f)
    seg = seg[keep]
    if m.region:
        x0, y0, x1, y1 = m.region
        g = 0.01 * max(x1 - x0, y1 - y0)
        mid_x, mid_y = (seg[:, 0] + seg[:, 2]) / 2, (seg[:, 1] + seg[:, 3]) / 2
        seg = seg[(mid_x >= x0 - g) & (mid_x <= x1 + g) & (mid_y >= y0 - g) & (mid_y <= y1 + g)]
    u, h = m.unit_m, getattr(m, "height_unit_m", m.unit_m)       # a section's heights can have their own scale (section.py)
    return np.column_stack([seg[:, 0] * u, (seg[:, 1] - m.zero_y) * h, seg[:, 2] * u, (seg[:, 3] - m.zero_y) * h])


def draw_lines(img, segs, fr: Frame, colour, aa=True):
    """Draw segments (X0, H0, X1, H1) metres onto an RGB image in place."""
    if not len(segs):
        return
    u0, v0 = fr.uv(segs[:, 0], segs[:, 1])
    u1, v1 = fr.uv(segs[:, 2], segs[:, 3])
    keep = (np.maximum(u0, u1) >= -1) & (np.minimum(u0, u1) <= fr.w) & (np.maximum(v0, v1) >= -1) & (np.minimum(v0, v1) <= fr.h)
    pts = np.clip(np.stack([np.column_stack([u0, v0]), np.column_stack([u1, v1])], axis=1)[keep], -1e6, 1e6)
    pts = np.round(pts * 16).astype(np.int32)
    cv2.polylines(img, list(pts), False, colour, 1, cv2.LINE_AA if aa else cv2.LINE_8, 4)


def under_ground(fr: Frame, row_ground, profile=None):
    """Mask of the frame at and under the ground: from the row `row_ground` down on a flat ground; with a profile ((X, height)
    rows of a sloped ground) from GROUND_TOL_M above it down, column by column (past its ends the ground stays level)."""
    rows = np.full(fr.w, row_ground, float)
    if profile is not None and len(profile):
        X = fr.x0 + (np.arange(fr.w) + 0.5) / fr.ppm
        rows = np.round((fr.h1 - (np.interp(X, profile[:, 0], profile[:, 1]) + GROUND_TOL_M)) * fr.ppm)
    return np.arange(fr.h)[:, None] >= rows[None, :]


def without_level_lines(segs, mx0, mx1):
    """An elevation's lines without the level lines that run RUN_PAST_M past both ends of the building (mx0, mx1): the drawn
    ground and the lines of level marks. Left in, one above the ground cut makes the linework's box far wider than the building."""
    if not len(segs):
        return segs
    lo, hi = np.minimum(segs[:, 0], segs[:, 2]), np.maximum(segs[:, 0], segs[:, 2])
    level = np.abs(segs[:, 1] - segs[:, 3]) < 0.02
    return segs[~(level & (lo < mx0 - RUN_PAST_M) & (hi > mx1 + RUN_PAST_M))]


def drawing_silhouette(segs, fr: Frame, row_ground, box_check=True, profile=None):
    """The drawing's building as a mask on the frame, above the ground line, plus an honest note.
    Raster the linework, close gaps of CLOSE_PX, fill from the outside (4-connected, the ground line closes the bottom),
    keep the pieces that are at least a tenth of the biggest. -> (mask, info). box_check=False: the silhouette's box is not
    held against the linework's (a section's ground lines and axis lines run far past the building). profile: a sloped
    ground's (X, height) rows: the ground line is then that profile, not one row (`under_ground`)."""
    H, W = fr.h, fr.w
    img = np.zeros((H, W, 3), np.uint8)
    draw_lines(img, segs, fr, (255, 255, 255), aa=False)
    lines = img[..., 0]
    if row_ground < 0 or row_ground >= H:
        return np.zeros((H, W), bool), {"usable": False, "note": "the ground line is outside the frame"}
    below = under_ground(fr, row_ground, profile)
    lines[below] = 0
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (CLOSE_PX, CLOSE_PX))
    closed = cv2.morphologyEx(lines, cv2.MORPH_CLOSE, k)
    pad = np.ones((H + 1, W + 2), np.uint8)               # 1 = empty, 0 = line; a border of empty pixels left, right and top
    pad[1:H + 1, 1:W + 1] = np.where((closed > 0) | below, 0, 1)   # the ground closes the bottom
    pad[row_ground + 2:, :] = 0
    seed_mask = np.zeros((pad.shape[0] + 2, pad.shape[1] + 2), np.uint8)
    cv2.floodFill(pad, seed_mask, (0, 0), 2, flags=4)
    outside = pad[1:H + 1, 1:W + 1] == 2
    sil = ~outside
    sil[below] = False
    sil = cv2.morphologyEx(sil.astype(np.uint8), cv2.MORPH_OPEN, k)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(sil, connectivity=8)
    if n <= 1:
        return np.zeros((H, W), bool), {"usable": False, "note": "no closed shape above the ground line"}
    big = stats[1:, cv2.CC_STAT_AREA].max()
    keep = [i for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] >= 0.1 * big]
    mask = np.isin(lab, keep)
    ys, xs = np.nonzero(mask)
    box = (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)
    fill = float(mask.sum()) / max((box[2] - box[0]) * (box[3] - box[1]), 1)
    # the linework's own box (pieces of at least a tenth of the biggest), to see whether the fill kept the whole building
    nl, ll, ls, _ = cv2.connectedComponentsWithStats(closed, connectivity=8)
    info = {"fill_of_box": round(fill, 3), "box_m": [round(box[0] / fr.ppm, 2), round((H - box[3]) / fr.ppm, 2),
                                                      round(box[2] / fr.ppm, 2), round((H - box[1]) / fr.ppm, 2)], "usable": True, "note": ""}
    if nl > 1:
        lb = ls[1:, cv2.CC_STAT_AREA].max()
        lk = [i for i in range(1, nl) if ls[i, cv2.CC_STAT_AREA] >= 0.1 * lb]
        x0, y0 = min(ls[i, cv2.CC_STAT_LEFT] for i in lk), min(ls[i, cv2.CC_STAT_TOP] for i in lk)
        x1 = max(ls[i, cv2.CC_STAT_LEFT] + ls[i, cv2.CC_STAT_WIDTH] for i in lk)
        y1 = max(ls[i, cv2.CC_STAT_TOP] + ls[i, cv2.CC_STAT_HEIGHT] for i in lk)
        share = float((box[2] - box[0]) * (box[3] - box[1])) / max((x1 - x0) * (y1 - y0), 1)
        info["box_share_of_linework"] = round(share, 3)
        if box_check and share < MIN_BOX_SHARE:
            info.update(usable=False, note=f"the fill leaked: the silhouette's box is {share:.0%} of the linework's box")
    if fill < MIN_FILL:
        info.update(usable=False, note=(info["note"] + "; " if info["note"] else "") + f"the fill leaked: the silhouette fills {fill:.0%} of its box")
    return mask, info


# ---------------------------------------------------------------- opening offsets

def opening_offsets(brief, check, prisms, m: SideMap):
    """For the plan openings on this side that check.facade paired with an elevation opening: where the built model has them
    along the wall against where the elevation draws them (metres, model minus drawing)."""
    storeys = brief["storeys"]
    src = fac._sources(storeys)
    idx = {mrg.norm(s["name"]): i for i, s in enumerate(storeys)}
    side = next(x for x in brief["facade"]["sides"] if x["sheet"] == m.sheet)
    plan_by, elev_by, _ = fac._collect(brief, side, m.n, src, idx)
    parts = opening_parts(prisms)
    rows, missing = [], 0
    for si, ps in plan_by.items():
        es = elev_by.get(si, [])
        for i, j, _ in fac._greedy(ps, es, m.s, m.c):
            op, e = ps[i]["op"], es[j]
            g = parts.get(f"{storeys[si]['name']}:{op['id']}")
            if g is None:
                missing += 1
                continue
            xy, z0, z1 = g
            along = (xy[:, 0] - m.anchor[0]) * m.t[0] + (xy[:, 1] - m.anchor[1]) * m.t[1]
            model_mid = float((along.min() + along.max()) / 2)
            drawn = m.s * (e["pos"] - m.c)
            rows.append({"storey": storeys[si]["name"], "opening": op["id"], "kind": op["kind"], "drawn_along": round(drawn, 3),
                         "model_along": round(model_mid, 3), "offset_m": round(model_mid - drawn, 3),
                         "width_drawn": e["w"], "width_model": round(float(along.max() - along.min()), 3)})
    offs = np.abs([r["offset_m"] for r in rows])
    return {"n": len(rows), "missing_in_model": missing, "median_abs_m": round(float(np.median(offs)), 3) if len(offs) else None,
            "worst_abs_m": round(float(offs.max()), 3) if len(offs) else None, "openings": rows}


def without_frame(segs, m: SideMap, mx0, mx1, mtop):
    """A sheet's border is no building: a long upright line more than FRAME_M beside the model with nothing of the drawing
    beyond it, and a long level line that far above the model's top, are left out (each check at most FRAME_TRIES times,
    for double borders). -> the segments without them."""
    if not len(segs):
        return segs
    keep = np.ones(len(segs), bool)
    X0, X1 = np.minimum(segs[:, 0], segs[:, 2]), np.maximum(segs[:, 0], segs[:, 2])
    H0, H1 = np.minimum(segs[:, 1], segs[:, 3]), np.maximum(segs[:, 1], segs[:, 3])
    tall, wide = (H1 - H0) >= 0.8 * max(mtop - m.ground, 1.0), (X1 - X0) >= 0.8 * max(mx1 - mx0, 1.0)
    upright, level = (X1 - X0) <= 0.02, (H1 - H0) <= 0.02
    for _ in range(FRAME_TRIES):
        k = segs[keep]
        if not len(k):
            break
        left, right, top = k[:, [0, 2]].min(), k[:, [0, 2]].max(), k[:, [1, 3]].max()
        drop = keep & ((upright & tall & (((X0 <= left + 0.02) & (left < mx0 - FRAME_M)) | ((X1 >= right - 0.02) & (right > mx1 + FRAME_M))))
                       | (level & wide & (H1 >= top - 0.02) & (top > mtop + FRAME_M)))
        if not drop.any():
            break
        keep &= ~drop
    return segs[keep]


def side_masks(prisms, m: SideMap, segs):
    """The model and the drawing's silhouette on one frame. -> dict(fr, r (render_model), sil, info, info1, mtop, dtop)."""
    mx0, mx1, mtop = model_extent(prisms, m)
    segs = without_frame(segs, m, mx0, mx1, mtop)
    if getattr(m, "ground_cut", False):
        segs = without_level_lines(segs, mx0, mx1)
    # stage 1: the drawing's building on the sheet's own region, to find the frame
    if m.region:
        rx0, ry0, rx1, ry1 = m.region
        rX0, rX1, rH1 = rx0 * m.unit_m, rx1 * m.unit_m, (ry1 - m.zero_y) * getattr(m, "height_unit_m", m.unit_m)
    else:
        rX0, rX1, rH1 = (segs[:, [0, 2]].min(), segs[:, [0, 2]].max(), segs[:, [1, 3]].max()) if len(segs) else (mx0, mx1, mtop)
    f1 = Frame(rX0, rX1, m.ground - BELOW_M, max(rH1, m.ground + 1.0))
    box_check = getattr(m, "box_check", True)
    profile = getattr(m, "ground_profile", None) if getattr(m, "ground_cut", False) else None   # an elevation on a sloped ground
    sil1, info1 = drawing_silhouette(segs, f1, f1.row(m.ground), box_check, profile)
    if info1["usable"]:
        bx0, by0, bx1, by1 = info1["box_m"]
        dX0, dX1, dtop = f1.x0 + bx0, f1.x0 + bx1, f1.h0 + by1
    else:
        dX0, dX1, dtop = rX0, rX1, rH1
    fr = Frame(min(dX0, mx0) - PAD_M, max(dX1, mx1) + PAD_M, m.ground - BELOW_M, max(dtop, mtop) + PAD_M)
    r = render_model(prisms, m, fr)
    if profile is not None:                                    # the model too ends at the ground's profile
        r["mask"] = r["mask"] & ~under_ground(fr, r["row_ground"], profile)
    sil, info = drawing_silhouette(segs, fr, r["row_ground"], box_check, profile)
    return {"fr": fr, "r": r, "sil": sil, "info": info, "info1": info1, "mtop": mtop, "dtop": dtop if info1["usable"] else None}


def score(prisms, m: SideMap, segs):
    """One number for how well the model's silhouette is the drawing's on this side: intersection over union of the two
    (the rasters of the covers / outside numbers). -> {"iou": float, "usable": bool}."""
    s = side_masks(prisms, m, segs)
    sil, mod = s["sil"], s["r"]["mask"]
    union = int((sil | mod).sum())
    usable = bool(s["info"]["usable"] and s["info1"]["usable"] and sil.any() and mod.any())
    return {"iou": round(float((sil & mod).sum()) / union, 4) if union else 0.0, "usable": usable}


def diff_picture(sil, mod, segs, fr: Frame):
    """Red: the drawing's building the model does not cover. Orange: the model stands, the drawing has nothing.
    Light grey: both. White: neither. The drawing's lines thin and dark on top."""
    img = np.full((fr.h, fr.w, 3), 255, np.uint8)
    img[sil & mod] = DIFF_BOTH
    img[sil & ~mod] = DIFF_MISSING
    img[mod & ~sil] = DIFF_EXTRA
    draw_lines(img, segs, fr, DIFF_LINE)
    return img


# ---------------------------------------------------------------- one sheet

def silhouette_json(s):
    """The silhouette numbers of `side_masks`' result: areas, tops, the model's cover of the drawing, its part outside, IoU."""
    fr, sil, mod, info, info1, mtop, dtop = s["fr"], s["sil"], s["r"]["mask"], s["info"], s["info1"], s["mtop"], s["dtop"]
    d_area, m_area = int(sil.sum()), int(mod.sum())
    inter = int((sil & mod).sum())
    sil_json = {"drawing_silhouette": info, "drawing_area_m2": round(d_area / fr.ppm ** 2, 1), "model_area_m2": round(m_area / fr.ppm ** 2, 1),
                "model_top_m": round(float(mtop), 2), "drawing_top_m": round(float(dtop), 2) if dtop is not None else None,
                "model_covers_drawing": round(inter / d_area, 3) if d_area else None,
                "model_outside_drawing": round((m_area - inter) / m_area, 3) if m_area else None,
                "model_iou": round(inter / (d_area + m_area - inter), 4) if d_area + m_area - inter else None,
                "measure_usable": bool(info["usable"] and info1["usable"] and d_area and m_area)}
    if not sil_json["measure_usable"]:
        sil_json["note"] = "the silhouette measure is not usable: " + (info["note"] or info1["note"] or "an empty silhouette")
    return sil_json


def process_sheet(brief, check, prisms, ingest_dir, sheet, out_dir, origin=None):
    m = SideMap(brief, check, sheet, origin)
    segs = sheet_segments(ingest_dir, brief, m)
    s = side_masks(prisms, m, segs)
    fr, r, sil = s["fr"], s["r"], s["sil"]
    mod = r["mask"]
    sil_json = silhouette_json(s)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    white = np.full((fr.h, fr.w, 3), 255, np.uint8)
    drawing = white.copy()
    draw_lines(drawing, segs, fr, GREY)
    model = model_picture(r, fr, profile=m.ground_profile)
    overlay = (r["rgb"].astype(np.float32) * 0.5 + 127.5).astype(np.uint8)
    overlay[r["edges"]] = ORANGE
    if 0 <= r["row_ground"] < fr.h:
        overlay[r["row_ground"]] = ORANGE
    draw_ground(overlay, m.ground_profile, fr, ORANGE)
    draw_lines(overlay, segs, fr, BLUE)
    diff = diff_picture(sil, mod, segs, fr)
    for name, img in (("drawing", drawing), ("model", model), ("overlay", overlay), ("diff", diff)):
        Image.fromarray(img).save(out / f"{sheet}_{name}.png")
    return {**m.as_json(), "frame": {"x0_m": round(fr.x0, 2), "x1_m": round(fr.x1, 2), "h0_m": round(fr.h0, 2), "h1_m": round(fr.h1, 2),
                                      "px_per_m": round(fr.ppm, 2), "size_px": [fr.w, fr.h]},
            "segments": int(len(segs)), "openings": opening_offsets(brief, check, prisms, m), "silhouette": sil_json,
            "diff": f"{sheet}_diff.png" if sil_json["measure_usable"] else "not usable: " + sil_json["note"].split(": ", 1)[-1]}


def run(build_dir, check_dir, ingest_dir, out_dir):
    prisms = json.loads((Path(build_dir) / "prisms.json").read_text(encoding="utf-8"))
    brief = json.loads((Path(check_dir) / "brief.json").read_text(encoding="utf-8"))
    check = json.loads((Path(check_dir) / "check.json").read_text(encoding="utf-8"))
    from wenart2.build import recipe
    origin = recipe.build(brief).origin
    res = {"project": brief.get("project"), "sheets": {}}
    for sh in brief.get("sheets", []):
        if sh.get("role") != "elevation" or sh["id"] not in (check.get("facade") or {}).get("sides", {}) or sh.get("zero_y") is None:
            continue
        res["sheets"][sh["id"]] = process_sheet(brief, check, prisms, ingest_dir, sh["id"], out_dir, origin)
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    (Path(out_dir) / "elevations.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    return res
