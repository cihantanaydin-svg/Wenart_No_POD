"""The model cut level through each storey, seen straight down and laid over that storey's plan sheet: the twin of
section.py for the plans.

Per storey that has a plan sheet (a typical floor that shares one sheet is done once, for the lowest storey) four things:
  <sheet>_plan_drawing.png  the sheet's lines (dimensions and tags left out), grey
  <sheet>_plan_model.png    the model cut CUT_M above the storey's level, seen from above: the faces in the cut plane dark
                            (walls, slabs, roofs); below the cut what lies highest: floors, balcony slabs, stair treads, railings,
                            glass (blue), door leaves (beige), roofs of lower parts (pink), the ground (pale green); furniture left out;
                            a line at every step of a stair, and the storey's own stair above the cut light, with grey step lines
  <sheet>_plan_overlay.png  the model pale, its outlines orange, the sheet's lines blue over it
  plans.json                per sheet: storey, cut level, frame, px per m, and three numbers
                            `cut_wall_on_line`  share of the model's cut wall area within WALL_TOL_M of a drawn line
                            `cut_face_on_line`  share of the faces of the model's cut walls within WALL_TOL_M of a drawn line
                                                (the gates' measure, `wall_shares`; the scoreboard shows it)
                            `outline_on_line`   share of the outer outline of the model's cut within OUTLINE_TOL_M of a drawn line
Frame: world metres as in recipe.build (x right, y up, like the sheet), PPM pixels per metre. A storey's plan point q (drawing
units) is at world ((q + shift) * unit_m - origin), `shift` as `check.roof.stack_shift` and `origin` as `recipe.build(brief).origin`.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
from PIL import Image

from wenart2.check.roof import _plan_of, stack_shift
from wenart2.check.sheetfiles import sheet_files
from wenart2.inspect import elevation as el
from wenart2.read.jobs import NOTES_RULE, NOTES_SETTLED

CUT_M = 1.2              # the cut plane lies this far above the storey's level
WALL_TOL_M = 0.10        # a cut wall pixel this close to a drawn line is on the drawing
OUTLINE_TOL_M = 0.15     # a pixel of the cut's outer outline this close to a drawn line is on the drawing
PAD_M = 2.0
GATE_PAD_M = 8.0         # a gate's frame is set on its first model: wide, so a part only another variant has still lies in it
EPS = 1e-6
CUT_DARK = (80, 80, 80)
BLACK = (0, 0, 0)
WHITE = (255, 255, 255)
BELOW = {"wall": (232, 232, 232), "ceiling": (232, 232, 232), "floor": (212, 212, 212), "balcony": (198, 198, 198),
         "stair": (225, 225, 200), "railing": (150, 150, 150), "frame": (170, 170, 170), "glass": (150, 200, 245),
         "door": (215, 190, 150), "roof": (240, 150, 150), "ground": (205, 230, 200)}
DARK_WHEN_CUT = {"wall", "ceiling", "floor", "balcony", "roof"}    # other classes keep their colour in the cut
LEFT_OUT = {"furniture"}
DOOR_GLASS = (40, 170, 130)   # glass from the floor up (a glazed door) in the cut picture; a window's glass, over its sill, stays blue
DOOR_SILL_M = 0.2             # glass whose foot is at most this far above the storey's floor counts as from the floor
SKY = (255, 225, 60)     # a floor, terrace or roof below the cut with nothing of the building over it is tinted this yellow
OFF_CUT = (40, 90, 220)  # an opening of the storey that the cut plane misses (a high sill, a window on a landing), drawn where it stands
STEP_M = 0.05            # inside a stair a line is drawn where its top changes by more than this: one line per step
STAIR_UP = (242, 242, 230)    # the storey's own stair above the cut (the flight beyond a plan's break line), light
STAIR_UP_LINE = (150, 150, 150)   # its step lines in the model picture
STAIR_UP_ORANGE = (245, 190, 130)  # and in the overlay
PROMPT = Path(__file__).resolve().parent / "prompt_plans.md"
READ_PROMPTS = [Path(__file__).resolve().parents[1] / "read" / f"prompt_{n}.md" for n in ("common", "plan", "planfix")]
FIX_CAUSES = ("reading", "unsure")   # a difference outside with one of these causes goes back to the plan's reader
CLASSES = sorted(BELOW)


class PlanError(ValueError):
    """A storey whose plan cannot be laid over its sheet."""


class PlanMap:
    """Plan units of one storey <-> world metres."""

    def __init__(self, brief, storey, origin=None):
        self.unit = float(brief["unit_m"])
        self.shift = np.asarray(stack_shift(brief, storey), float)
        if origin is None:
            from wenart2.build import recipe
            origin = recipe.build(brief).origin
        self.origin = np.asarray(origin, float)

    def plan_to_world(self, pts):
        return (np.asarray(pts, float).reshape(-1, 2) + self.shift) * self.unit - self.origin

    def world_to_plan(self, pts):
        return (np.asarray(pts, float).reshape(-1, 2) + self.origin) / self.unit - self.shift


# ---------------------------------------------------------------- the storeys that get a picture

def plan_storeys(brief, ingest_dir):
    """[(storey, sheet id, [names of the storeys that share the plan])] one per plan sheet, the lowest storey of each; a storey
    whose sheet is no plan sheet of the brief or has no files is left out."""
    sheets = {s["id"]: s for s in brief["sheets"]}
    groups = {}
    for s in sorted(brief["storeys"], key=lambda s: s["level"]):
        sid = _plan_of(brief, s).get("sheet")
        if sid in sheets and sheets[sid].get("role") == "plan" and sheet_files(ingest_dir, sid, sheets[sid].get("region")) is not None:
            groups.setdefault(sid, []).append(s)
    return [(g[0], sid, [x["name"] for x in g[1:]]) for sid, g in groups.items()]


# ---------------------------------------------------------------- the model seen from above

def _plane(spec, x, y):
    return spec if isinstance(spec, (int, float)) else spec[0] + spec[1] * x + spec[2] * y


def _poly_mask(p, fr, box):
    """The prism's plan polygon on pixels i0:i1, j0:j1 of the frame (box), holes left out."""
    i0, j0, i1, j1 = box
    m = np.zeros((j1 - j0, i1 - i0), np.uint8)
    for ring, v in [(p["ext"], 1)] + [(h, 0) for h in p.get("holes") or []]:
        u, w = fr.uv(np.array(ring, float)[:, 0], np.array(ring, float)[:, 1])
        pts = np.round(np.column_stack([u - i0, w - j0]) * 16).astype(np.int32)
        cv2.fillPoly(m, [pts], v, lineType=cv2.LINE_8, shift=4)
    return m.astype(bool)


def _box(xy, fr):
    u, v = fr.uv(xy[:, 0], xy[:, 1])
    i0, i1 = max(int(np.floor(u.min())), 0), min(int(np.ceil(u.max())) + 1, fr.w)
    j0, j1 = max(int(np.floor(v.min())), 0), min(int(np.ceil(v.max())) + 1, fr.h)
    return (i0, j0, i1, j1) if i0 < i1 and j0 < j1 else None


def _spans(p, fr):
    """(box, mask, zlo, zhi) of one prism over the pixels it covers: its lowest and highest z at each pixel; None off the frame."""
    if p.get("mesh"):
        v = np.array(p["mesh"]["verts"], float)
        box = _box(v[:, :2], fr)
        if box is None:
            return None
        i0, j0, i1, j1 = box
        hi = np.full((j1 - j0, i1 - i0), -np.inf, np.float32)
        lo = hi.copy()
        ids = np.zeros(hi.shape, np.int32)
        for f in p["mesh"]["faces"]:
            P = v[f]
            u, w = fr.uv(P[:, 0], P[:, 1])
            for k in range(1, len(P) - 1):
                t = [0, k, k + 1]
                el._fill_triangle(hi, ids, u[t] - i0, w[t] - j0, P[t, 2], 0)
                el._fill_triangle(lo, ids, u[t] - i0, w[t] - j0, -P[t, 2], 0)
        return box, np.isfinite(hi), -lo, hi
    box = _box(np.array(p["ext"], float), fr)
    if box is None:
        return None
    i0, j0, i1, j1 = box
    mask = _poly_mask(p, fr, box)
    if "z0_plane" in p or "z1_plane" in p:
        x = fr.x0 + (np.arange(i0, i1) + 0.5) / fr.ppm
        y = fr.h1 - (np.arange(j0, j1) + 0.5)[:, None] / fr.ppm
        return box, mask, _plane(p.get("z0_plane", p["z0"]), x, y), _plane(p.get("z1_plane", p["z1"]), x, y)
    return box, mask, p["z0"], p["z1"]


def _off_cut(prisms, cut, fr, storey):
    """Mask of the storey's openings (their frames and glass) that the cut plane does not go through."""
    span, off = {}, np.zeros((fr.h, fr.w), bool)
    mine = [p for p in prisms if p["storey"] == storey and p["cls"] in ("frame", "glass")]
    for p in mine:
        a = span.setdefault(p["id"], [p["z0"], p["z1"]])
        a[0], a[1] = min(a[0], p["z0"]), max(a[1], p["z1"])
    for p in mine:
        if span[p["id"]][0] < cut - EPS and span[p["id"]][1] > cut + EPS:
            continue
        s = _spans(p, fr)
        if s is not None:
            (i0, j0, i1, j1), mask = s[0], s[1]
            off[j0:j1, i0:i1] |= mask
    return off


def top_view(prisms, cut, fr: el.Frame, storey=None):
    """The model below the level `cut`, seen from above. Per pixel the prism whose top is highest below the cut; a pixel is cut
    where that prism goes on up through the cut. With `storey`, that storey's openings the cut misses are marked (OFF_CUT) in
    the picture only. -> dict(idx (prism index or -1), cut (bool), top (m), cls (index or -1), key, rgb, edges, off)."""
    H, W = fr.h, fr.w
    top = np.full((H, W), -np.inf, np.float32)
    idx = np.full((H, W), -1, np.int32)
    cutf = np.zeros((H, W), bool)
    above = np.zeros((H, W), bool)
    for k, p in enumerate(prisms):
        if p["cls"] in LEFT_OUT or p["cls"] not in BELOW or p["z0"] >= cut - EPS:
            continue
        s = _spans(p, fr)
        if s is None:
            continue
        (i0, j0, i1, j1), mask, zlo, zhi = s
        valid = mask & (zlo < cut - EPS)
        t = np.minimum(zhi, cut)
        upd = valid & (t > top[j0:j1, i0:i1] + EPS)
        top[j0:j1, i0:i1][upd] = np.broadcast_to(t, upd.shape)[upd]
        idx[j0:j1, i0:i1][upd] = k
        cutf[j0:j1, i0:i1][upd] = (np.broadcast_to(zhi, upd.shape) > cut + EPS)[upd] & (p["cls"] != "ground")   # cut: it goes on above the plane (a wall that ends at it, under a sill, is not)
        if p["cls"] != "ground":                                    # something of the building stands over this pixel, above the cut
            above[j0:j1, i0:i1] |= mask & (np.broadcast_to(zhi, mask.shape) > cut + EPS)
    for p in prisms:                                                # and what lies wholly above the cut (the floors and the roof over it)
        if p["cls"] in LEFT_OUT or p["cls"] not in BELOW or p["cls"] == "ground" or p["z0"] < cut - EPS:
            continue
        s = _spans(p, fr)
        if s is not None:
            (i0, j0, i1, j1), mask = s[0], s[1]
            above[j0:j1, i0:i1] |= mask
    have = idx >= 0
    cls_of = np.array([CLASSES.index(p["cls"]) if p["cls"] in CLASSES else -1 for p in prisms] + [-1])
    st = {}
    st_of = np.array([st.setdefault(p["storey"], len(st)) for p in prisms] + [-1])
    cls = cls_of[idx]
    key = np.where(have, cls * 1000 + st_of[idx] + cutf * 500000, -1)
    rgb = np.full((H, W, 3), 255, np.uint8)
    for ci, name in enumerate(CLASSES):
        rgb[cls == ci] = BELOW[name]
        if name in DARK_WHEN_CUT:
            rgb[(cls == ci) & cutf] = CUT_DARK
    z0_of = np.array([p["z0"] for p in prisms] + [np.inf])
    to_floor = (cls == CLASSES.index("glass")) & (z0_of[idx] <= cut - CUT_M + DOOR_SILL_M)
    rgb[to_floor] = DOOR_GLASS                                          # glass that starts at the floor: a glazed door, not a window
    sky = have & ~cutf & ~above & np.isin(cls, [CLASSES.index(c) for c in ("floor", "balcony", "roof", "stair")])
    rgb[sky] = (rgb[sky].astype(np.float32) * 0.6 + np.array(SKY, np.float32) * 0.4).astype(np.uint8)   # open to the sky: nothing built over it
    off = _off_cut(prisms, cut, fr, storey) if storey is not None else np.zeros((H, W), bool)
    rgb[off] = OFF_CUT
    stair = cls == CLASSES.index("stair")
    edges = _edges(key, top, have, stair)
    up, up_edges = _stair_up(prisms, cut, fr, storey, cutf & np.isin(cls, [CLASSES.index(c) for c in DARK_WHEN_CUT]))
    rgb[up] = STAIR_UP
    return {"idx": idx, "cut": cutf, "top": top, "cls": cls, "key": key, "rgb": rgb, "edges": edges & ~up, "off": off, "sky": sky,
            "up": up, "up_edges": up_edges}


def _edges(key, top, have, stair):
    """Where the key changes, the top jumps more than el.JUMP_M, or a stair's top changes more than STEP_M (a step)."""
    H, W = key.shape
    edges = np.zeros((H, W), bool)
    for dy, dx in ((0, 1), (1, 0)):
        a, b = key[: H - dy, : W - dx], key[dy:, dx:]
        d = np.abs(np.nan_to_num(top[: H - dy, : W - dx], neginf=0) - np.nan_to_num(top[dy:, dx:], neginf=0))
        both = have[: H - dy, : W - dx] & have[dy:, dx:]
        step = stair[: H - dy, : W - dx] & stair[dy:, dx:] & (d > STEP_M)
        edges[: H - dy, : W - dx] |= (a != b) | (both & (d > el.JUMP_M)) | step
    return edges


def _stair_up(prisms, cut, fr, storey, walls):
    """The storey's own stair where it rises above the cut (as a plan draws the flight beyond its break line): the mask and
    its step lines, from the highest top of its pieces there. Not over a cut wall. Nothing without `storey`."""
    H, W = fr.h, fr.w
    top = np.full((H, W), -np.inf, np.float32)
    if storey is not None:
        for p in prisms:
            if p["cls"] != "stair" or p["storey"] != storey or p["z1"] <= cut + EPS:
                continue
            s = _spans(p, fr)
            if s is not None:
                (i0, j0, i1, j1), mask, _, zhi = s
                t = np.where(mask, np.broadcast_to(zhi, mask.shape), -np.inf)
                top[j0:j1, i0:i1] = np.maximum(top[j0:j1, i0:i1], t)
    up = np.isfinite(top) & ~walls
    return up, _edges(np.where(up, 0, -1), top, up, up)


# ---------------------------------------------------------------- the numbers

def drawn_distance(segs, fr: el.Frame):
    """Distance in metres from each pixel to the nearest drawn line (inf where there is none)."""
    img = np.zeros((fr.h, fr.w, 3), np.uint8)
    el.draw_lines(img, segs, fr, (255, 255, 255), aa=False)
    line = img[..., 0] > 0
    if not line.any():
        return np.full((fr.h, fr.w), np.inf, np.float32)
    return cv2.distanceTransform((~line).astype(np.uint8), cv2.DIST_L2, 3) / fr.ppm


def _faces(wall):
    """The pixels of the mask on its edge: the faces of the cut walls, not their core."""
    return wall & (cv2.erode(wall.astype(np.uint8), np.ones((3, 3), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0) == 0)


def cut_numbers(view, dist, fr: el.Frame, wall_class="wall"):
    """The shares near a drawn line: the cut wall area, the cut walls' faces (as `wall_shares`), the outer outline of the cut.
    None where nothing is cut."""
    wall = view["cut"] & (view["cls"] == CLASSES.index(wall_class))
    face = _faces(wall)
    solid = view["cut"] & (view["cls"] >= 0)
    filled = cv2.morphologyEx(solid.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    h = np.pad(filled, 1)
    ff = h.copy()
    cv2.floodFill(ff, np.zeros((h.shape[0] + 2, h.shape[1] + 2), np.uint8), (0, 0), 2, flags=4)
    filled = (ff[1:-1, 1:-1] != 2).astype(np.uint8)                   # the cut with its holes (rooms, courtyards) filled
    edge = (filled > 0) & (cv2.erode(filled, np.ones((3, 3), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0) == 0)
    return {"cut_wall_area_m2": round(float(wall.sum()) / fr.ppm ** 2, 2),
            "cut_wall_on_line": round(float((wall & (dist <= WALL_TOL_M)).sum()) / wall.sum(), 3) if wall.any() else None,
            "cut_face_on_line": round(float((face & (dist <= WALL_TOL_M)).sum()) / face.sum(), 3) if face.any() else None,
            "outline_length_m": round(float(edge.sum()) / fr.ppm, 1),
            "outline_on_line": round(float((edge & (dist <= OUTLINE_TOL_M)).sum()) / edge.sum(), 3) if edge.any() else None}


# ---------------------------------------------------------------- the plans' part of a gate's measure

def wall_cut(prisms, cut, fr: el.Frame, classes=("wall",)):
    """Mask of the solids of these classes (the walls) the level `cut` goes through. Only those are drawn, so a gate can ask it
    of every variant."""
    m = np.zeros((fr.h, fr.w), bool)
    for p in prisms:
        if p["cls"] not in classes or p.get("z0", -np.inf) >= cut - EPS:
            continue
        s = _spans(p, fr)
        if s is not None:
            (i0, j0, i1, j1), mask, zlo, zhi = s
            m[j0:j1, i0:i1] |= mask & (zlo < cut - EPS) & (zhi > cut + EPS)
    return m


def gate_frames(brief, ingest_dir, prisms, origin) -> dict:
    """{plan sheet: (storey name, frame, distance to the sheet's lines)}: set on a gate's first model, so every variant of it is
    measured in the same frame."""
    out = {}
    for storey, sheet, _ in plan_storeys(brief, ingest_dir):
        try:
            pm = PlanMap(brief, storey, origin)
            fr = frame_of(brief, storey, prisms, pm, GATE_PAD_M)
            segs = sheet_lines(ingest_dir, brief, sheet, pm)
        except (PlanError, ValueError, KeyError):
            continue
        if len(segs):
            out[sheet] = (storey["name"], fr, drawn_distance(segs, fr))
    return out


def wall_shares(frames, prisms, levels, classes=("wall",)) -> dict:
    """{plan sheet: {"iou": the share of the faces of the storey's cut walls (solids of `classes`) that lie on a drawn line,
    "usable"}} for a model's prisms and its storey levels ({name: level}). The share stands where a side has its outline's IoU
    in a gate's sum."""
    out = {}
    for sheet, (name, fr, dist) in frames.items():
        wall = wall_cut(prisms, levels[name] + CUT_M, fr, classes) if name in levels else np.zeros((1, 1), bool)
        ok = bool(wall.any())
        if ok:      # the faces of the cut walls, not their area: a thick solid the plan draws (a column) has its core far from every line
            face = _faces(wall)
            out[sheet] = {"iou": round(float((face & (dist <= WALL_TOL_M)).sum()) / float(face.sum()), 4), "usable": True}
        else:
            out[sheet] = {"iou": 0.0, "usable": False}
    return out


# ---------------------------------------------------------------- one sheet

def sheet_lines(ingest_dir, brief, sheet, pm: PlanMap):
    """The sheet's lines (n,4) as world metres (X0, Y0, X1, Y1), without dimensions and tags."""
    sh = next(s for s in brief["sheets"] if s["id"] == sheet)
    m = SimpleNamespace(sheet=sheet, region=sh.get("region"), unit_m=pm.unit, zero_y=0.0)
    segs = el.sheet_segments(ingest_dir, brief, m, tags=False, dims=False)
    off = pm.shift * pm.unit - pm.origin
    return segs + np.array([off[0], off[1], off[0], off[1]]) if len(segs) else segs


def frame_of(brief, storey, prisms, pm: PlanMap, pad=PAD_M):
    """The storey's own model and its plan's points, plus `pad`."""
    plan = _plan_of(brief, storey)
    pts = [np.array(plan.get("outline") or [], float).reshape(-1, 2)] + [np.array(r["outline"], float).reshape(-1, 2) for r in plan.get("rooms") or []]
    xy = [pm.plan_to_world(q) for q in pts if len(q)]
    for p in prisms:
        if p["storey"] in (storey["name"], "extras") and p["cls"] not in LEFT_OUT | {"ground"}:
            v = np.array(p["mesh"]["verts"], float)[:, :2] if p.get("mesh") else np.array(p["ext"], float)
            xy.append(v)
    if not xy:
        raise PlanError("no plan points and no model for this storey")
    xy = np.vstack(xy)
    return el.Frame(xy[:, 0].min() - pad, xy[:, 0].max() + pad, xy[:, 1].min() - pad, xy[:, 1].max() + pad)


def process_storey(brief, prisms, ingest_dir, storey, sheet, same, out_dir, origin=None):
    pm = PlanMap(brief, storey, origin)
    cut = float(storey["level"]) + CUT_M
    fr = frame_of(brief, storey, prisms, pm)
    segs = sheet_lines(ingest_dir, brief, sheet, pm)
    view = top_view(prisms, cut, fr, storey["name"])
    if not view["cut"].any():
        raise PlanError("the cut plane meets nothing of the model")
    dist = drawn_distance(segs, fr)
    model = view["rgb"].copy()
    model[view["edges"]] = BLACK
    model[view["up_edges"]] = STAIR_UP_LINE
    overlay = (view["rgb"].astype(np.float32) * 0.5 + 127.5).astype(np.uint8)
    overlay[view["edges"]] = el.ORANGE
    overlay[view["up_edges"]] = STAIR_UP_ORANGE
    overlay[view["off"]] = OFF_CUT
    el.draw_lines(overlay, segs, fr, el.BLUE)
    drawing = np.full((fr.h, fr.w, 3), 255, np.uint8)
    el.draw_lines(drawing, segs, fr, el.GREY)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name, img in (("drawing", drawing), ("model", model), ("overlay", overlay)):
        Image.fromarray(img).save(out / f"{sheet}_plan_{name}.png")
    return {"storey": storey["name"], "also_for": same, "cut_level_m": round(cut, 3), "unit_m": pm.unit,
            "plan_shift": [round(float(v), 3) for v in pm.shift], "origin": [round(float(v), 3) for v in pm.origin],
            "frame": {"x0_m": round(fr.x0, 2), "x1_m": round(fr.x1, 2), "y0_m": round(fr.h0, 2), "y1_m": round(fr.h1, 2),
                      "px_per_m": round(fr.ppm, 2), "size_px": [fr.w, fr.h]},
            "segments": int(len(segs)), **cut_numbers(view, dist, fr)}


def run(build_dir, check_dir, ingest_dir, out_dir):
    prisms = json.loads((Path(build_dir) / "prisms.json").read_text(encoding="utf-8"))
    brief = json.loads((Path(check_dir) / "brief.json").read_text(encoding="utf-8"))
    from wenart2.build import recipe
    origin = recipe.build(brief).origin
    res = {"project": brief.get("project"), "cut_above_level_m": CUT_M, "sheets": {}, "skipped": []}
    for storey, sheet, same in plan_storeys(brief, ingest_dir):
        try:
            res["sheets"][sheet] = process_storey(brief, prisms, ingest_dir, storey, sheet, same, out_dir, origin)
        except PlanError as e:
            res["skipped"].append({"sheet": sheet, "storey": storey["name"], "why": str(e)})
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    (Path(out_dir) / "plans.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    return res


# ---------------------------------------------------------------- the inspector's job

def _notes_read(notes, n) -> str:
    """The client's notes as item n of a job's "read first" list, or nothing."""
    return f"{n}. {Path(notes).resolve()}  (the client's own notes)\n" if notes else ""


def _notes_rule(notes, reader=False) -> str:
    return ((f"{NOTES_RULE} " if reader else "") + f"{NOTES_SETTLED}\n\n") if notes else ""


def plan_parts(read_dir) -> list:
    """The parts the model already has from earlier plan looks: the items of read/extras.json with `"plan": true` that are not
    dropped."""
    f = Path(read_dir) / "extras.json"
    items = (json.loads(f.read_text(encoding="utf-8")).get("extras") or []) if f.is_file() else []
    return [i for i in items if isinstance(i, dict) and i.get("plan") and not i.get("dropped")]


def _part_line(x) -> str:
    """One line of the job's list of parts: id, kind, cls, sheet, levels, the outline's box in sheet units, what."""
    q = np.array(x.get("outline") or [], float).reshape(-1, 2)
    box = (f"x {q[:, 0].min():g} - {q[:, 0].max():g}, y {q[:, 1].min():g} - {q[:, 1].max():g}" if len(q) else "no outline")
    lv = f", z0 {x['z0']}, z1 {x['z1']}" if "z0" in x or "z1" in x else ""
    what = " ".join(str(x.get("what") or "").split()[:8])
    return (f"- {x.get('id')}: {x.get('kind')}" + (f" {x['cls']}" if x.get("cls") else "") + f", sheet {x.get('sheet')}{lv}, "
            f"outline within {box}" + (f": {what}" if what else ""))


def job_text(check_dir, ingest_dir, inspect_dir, answer, notes=None) -> str:
    """The job file of the plan look: per plan sheet the cut pictures (`inspect plans` wrote them), the sheet's own files and
    the two shares; the parts the model already has from earlier plan looks (read/extras.json beside the answer), so the look
    can correct or drop them by their ids. `notes`: the client's notes file, read with the prompt."""
    brief = json.loads((Path(check_dir) / "brief.json").read_text(encoding="utf-8"))
    ins = Path(inspect_dir).resolve()
    res = json.loads((ins / "plans.json").read_text(encoding="utf-8"))
    sheets, blocks = {s["id"]: s for s in brief["sheets"]}, []
    for sid, r in res["sheets"].items():
        f = sheet_files(ingest_dir, sid, sheets[sid].get("region"))
        also = f"; the storeys {', '.join(r['also_for'])} share this plan" if r.get("also_for") else ""
        blocks.append("\n".join([
            f"### {sid}  (storey {r['storey']}, cut at level {r['cut_level_m']}{also})",
            f"- overlay: {ins / (sid + '_plan_overlay.png')}", f"- the model's cut alone: {ins / (sid + '_plan_model.png')}",
            f"- the drawing alone: {ins / (sid + '_plan_drawing.png')}", f"- the sheet's own picture: {f.png.resolve()}",
            f"- zoom tiles in {f.tiles.resolve()}/ (the ticks on their margins are drawing units)",
            f"- texts, dimensions: {f.json.resolve()}",
            f"- share of the model's cut wall area on a drawn line: {r['cut_wall_on_line']}; "
            f"share of the model's outer outline on a drawn line: {r['outline_on_line']}"]))
    body = "\n\n".join(blocks) if blocks else "No plan sheet has a cut picture: answer `{\"differences\": [], \"parts\": [], \"agrees\": []}`."
    have = plan_parts(Path(answer).parent)
    parts = ("## Parts the model already has from earlier plan looks (sheet units)\n\n" + "\n".join(map(_part_line, have)) + "\n\n"
             if have else "")
    storeys = "\n".join(f"- {s['name']}: level {s['level']}, height {s['height']}"
                         + (f", plan sheet {_plan_of(brief, s).get('sheet')}" if _plan_of(brief, s).get("sheet") else "")
                         for s in sorted(brief["storeys"], key=lambda s: s["level"]))
    return (f"# Job plans: the model cut through each storey, against the plan sheets, project {Path(ingest_dir).resolve().parent.name}\n\n"
            "Do this one job, then stop. Do not read other files than the ones named here.\n\n"
            f"## Read first\n1. {PROMPT}\n{_notes_read(notes, 2)}\n{_notes_rule(notes)}## Storeys (name, level, height in metres)\n\n{storeys}\n\n## Plan sheets\n\n{body}\n\n{parts}"
            "## Answer\nYour whole answer is one JSON object with the keys `differences`, `parts` and `agrees` and nothing else, as the "
            f"prompt says. The caller saves it as {Path(answer).resolve()}.\n")


# ---------------------------------------------------------------- the inspector's parts into read/extras.json

SAME_KEYS = ("kind", "cls", "sheet", "outline", "z0", "z1")


def _same_part(a, b) -> bool:
    """Two plan parts are one when these values are equal (a missing key equals a missing key)."""
    return all(a.get(k, SAME_KEYS) == b.get(k, SAME_KEYS) for k in SAME_KEYS)


def _free_id(id_, taken) -> str:
    """`id_` if no item has it; else for `p<n>` the next `p<number>` after every `p<n>` and `plan_p<n>` taken, else `plan_<id>`
    (then `plan_<id>_2`, `_3`...)."""
    if id_ not in taken:
        return id_
    if re.fullmatch(r"p\d+", id_):
        nums = [int(m.group(1)) for t in taken if isinstance(t, str) and (m := re.fullmatch(r"(?:plan_)?p(\d+)", t))]
        return f"p{max(nums) + 1}"
    new, k = f"plan_{id_}", 1
    while new in taken:
        k += 1
        new = f"plan_{id_}_{k}"
    return new


def merge_parts(read_dir) -> str:
    """The `parts` of read/plan_look.json (boxes and voids) go into read/extras.json as items with `"plan": true`
    (check/extras.py places them by their outline). Every other item stays with its flags. In this order, per part:
    - a part that is the same as an earlier plan item (same kind, cls, sheet, outline, z0, z1) is that item: nothing changes;
    - `{"id", "drop": true, "why"}` with an earlier plan item's id marks that item dropped ("the plan look: <why>"); an id of
      no plan item is ignored and named in the returned line;
    - a part with an earlier plan item's id replaces that item in its place, its flags (dropped, judged) gone, so the gate
      measures it again (the job lists those ids, `job_text`);
    - any other part is added; if its id is taken (by an item that is not a plan item) it gets a free one (`_free_id`).
    So merging one look twice changes nothing. A look written before the job listed the ids is already merged, and as the
    equal-content test comes first, merging it again changes nothing either. Returns one line."""
    read = Path(read_dir)
    look, f = read / "plan_look.json", read / "extras.json"
    if not look.is_file():
        return "plans-merge: no plan_look.json, nothing merged"
    parts = [x for x in json.loads(look.read_text(encoding="utf-8")).get("parts") or [] if isinstance(x, dict)]
    data = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {"extras": []}
    items = list(data.get("extras") or [])
    at = {i.get("id"): k for k, i in enumerate(items) if i.get("plan")}       # an earlier plan item's place, by its id
    taken, added, there, replaced, dropped, unknown = {i.get("id") for i in items}, [], set(), set(), set(), []
    for x in parts:
        if x.get("drop"):
            k = at.get(x.get("id"))
            if k is None:
                unknown.append(str(x.get("id")))
                continue
            why = f"the plan look: {x.get('why') or 'not drawn'}"
            if items[k].get("dropped") and items[k].get("dropped_why") == why:
                there.add(k)
            else:
                items[k] = {**items[k], "dropped": True, "dropped_why": why}
                dropped.add(k)
            continue
        same = next((k for k, i in enumerate(items) if i.get("plan") and _same_part(i, x)), None)
        if same is not None:
            there.add(same)
            continue
        if x.get("id") in at:
            k = at[x["id"]]
            items[k] = {kk: v for kk, v in {**x, "plan": True}.items() if kk not in ("dropped", "dropped_why", "judged")}
            replaced.add(k)
            continue
        new = {**x, "id": _free_id(str(x.get("id") or f"p{len(added) + 1}"), taken), "plan": True}
        added.append(new)
        taken.add(new["id"])
    if added or replaced or dropped:
        data["extras"] = items + added
        f.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    touched = there | replaced | dropped
    return (f"plans-merge: {len(added)} parts added from plan_look.json into extras.json, {len(replaced)} replaced, "
            f"{len(dropped)} dropped, {len(there)} already there, {len(items) - len(touched)} other items kept"
            + (f"; no plan item has the id {', '.join(unknown)}: ignored" if unknown else ""))


# ---------------------------------------------------------------- the reading faults back to the plan's reader

def reading_faults(read_dir) -> dict:
    """{sheet: [differences]} of read/plan_look.json with side "outside" and a cause in FIX_CAUSES, in the look's order."""
    look = Path(read_dir) / "plan_look.json"
    rows = (json.loads(look.read_text(encoding="utf-8")).get("differences") or []) if look.is_file() else []
    out: dict = {}
    for d in rows:
        if isinstance(d, dict) and d.get("side") == "outside" and d.get("cause") in FIX_CAUSES and d.get("sheet"):
            out.setdefault(str(d["sheet"]), []).append(d)
    return out


def planfix_text(sid, faults, check_dir, ingest_dir, inspect_dir, read_dir, notes=None) -> str:
    """The reader's job for one plan sheet: the prompts, the sheet's files and cut pictures, the reading to correct, the
    look's differences word for word, the answer file."""
    brief = json.loads((Path(check_dir) / "brief.json").read_text(encoding="utf-8"))
    read, ins = Path(read_dir).resolve(), Path(inspect_dir).resolve()
    sheet = next((s for s in brief.get("sheets") or [] if s.get("id") == sid), None)
    f = sheet_files(ingest_dir, sid, sheet.get("region")) if sheet else None
    files = ([f"- the sheet's own picture: {f.png.resolve()}", f"- zoom tiles in {f.tiles.resolve()}/ (the ticks on their margins are drawing units)",
              f"- texts, dimensions: {f.json.resolve()}"] if f is not None else ["- no files of the sheet: work from the cut pictures"])
    cuts = [f"- {what}: {ins / f'{sid}_plan_{k}.png'}" for k, what in
            (("overlay", "the model's cut over the drawing"), ("model", "the model's cut alone"), ("drawing", "the drawing alone"))
            if (ins / f"{sid}_plan_{k}.png").is_file()]
    reads = "".join(f"{i}. {p}\n" for i, p in enumerate(READ_PROMPTS, 1)) + _notes_read(notes, len(READ_PROMPTS) + 1)
    diffs = "\n".join(f"- {json.dumps(d, ensure_ascii=False)}" for d in faults)
    answer = read / f"planfix_{sid}.json"
    return (f"# Job planfix_{sid}: correct the plan reading of sheet {sid}, project {Path(ingest_dir).resolve().parent.name}\n\n"
            "Do this one job, then stop. Do not read other files than the ones named here.\n\n"
            f"## Read first, in this order\n{reads}(this job is the pass in file 3)\n\n{_notes_rule(notes, reader=True)}"
            f"## The sheet {sid}\n" + "\n".join(files + cuts) + "\n\n"
            f"## The reading to correct\n{read / f'plan_{sid}.json'}\n\n"
            f"## The look's differences on this sheet (side outside, cause reading or unsure), word for word\n{diffs}\n\n"
            "## Answer\nCorrect the reading file as the pass says (or leave it as it is), then write the answer, one JSON object "
            '{"sheet", "changed": [{"what", "id", "why"}], "kept": [{"difference", "why"}]}, '
            f"to {answer}. Reply in at most 3 lines: what you changed, what you kept.\n")


def planfix_jobs(check_dir, ingest_dir, inspect_dir, read_dir, notes=None) -> list:
    """One reader job read/jobs/planfix_<sheet>.md per plan sheet with a reading fault outside (`reading_faults`) and a
    reading file read/plan_<sheet>.json -> [(job file, answer file read/planfix_<sheet>.json)]."""
    read = Path(read_dir).resolve()
    out = []
    for sid, faults in reading_faults(read).items():
        if not (read / f"plan_{sid}.json").is_file():
            continue
        job = read / "jobs" / f"planfix_{sid}.md"
        job.parent.mkdir(parents=True, exist_ok=True)
        job.write_text(planfix_text(sid, faults, check_dir, ingest_dir, inspect_dir, read, notes), encoding="utf-8")
        out.append((job, read / f"planfix_{sid}.json"))
    return out
