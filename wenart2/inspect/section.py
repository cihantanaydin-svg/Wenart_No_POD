"""The model cut along each section line of the brief (brief["sections"], wenart2/check/sections.py), seen square-on and laid
over the section sheet: the twin of elevation.py for the sections.

Per section four pictures at one scale and one frame, as for an elevation (`<sheet>_model.png` draws the faces that lie in
the cut plane dark, so slabs and walls read as cut), and one sections.json: the map, the ties' residuals, the silhouette
numbers, and each storey's floor in the model beside the nearest level mark the sheet writes.

Frames as in mapping.py, with the cut in place of the wall: `along` = metres along the cut line from its first point
(direction t, to the last point), `n` points from the cut toward the viewer (away from `looks`); the sheet's x in metres is
X = s * along + c, s and c fitted to the ties. The half of the model on the `looks` side stays.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
from PIL import Image
from shapely import build_area, constrained_delaunay_triangles
from shapely.geometry import MultiLineString, Polygon

from wenart2.check.roof import stack_shift
from wenart2.check.sections import MAX_RESIDUAL_M, fit_scale, round_scale
from wenart2.check.sheetfiles import sheet_files
from wenart2.inspect import elevation as el
from wenart2.inspect.mapping import STEP_M, SideMap, ground_along, site_ground

CUT = (70, 70, 70)       # the faces in the cut plane
CUT_TOL_M = 2e-3         # a pixel this close to the cut plane is on a cut face
EPS = 1e-9
FAR_M = 1000.0           # the half-plane that keeps the `looks` side reaches this far
JOG_M = 0.01             # a cut line whose corners lie this far off its first-to-last line is a jogged line
SEEN_REACH_M = 12.0      # openings this far behind the cut are listed as seen (the first wall behind the cut and the next)
SEEN_ALONG = 0.7         # a wall runs along the cut when the cosine between them is at least this
LEVEL = re.compile(r"^\s*([+\-±])\s*(\d+[.,]\d+)")     # a signed number with decimals at the text's start


class SectionError(ValueError):
    """A section whose map cannot be made."""


class SectionMap(SideMap):
    """Sheet (x, y), side (along, height) and world (x, y, z) of one section; the same methods as SideMap."""
    box_check = False        # a section's ground and axis lines run far past the building: `elevation.drawing_silhouette`

    def __init__(self, brief, section, origin=None):            # noqa: super().__init__ is the elevation's: not called
        self.sheet, self.name = section["sheet"], section.get("name", section["sheet"])
        self.plan_unit = float(brief["unit_m"])        # the plans' metres per unit; the sheet's own (unit_m) comes from the ties
        self.unit_m = section.get("unit_m")
        sh = next((x for x in brief["sheets"] if x["id"] == self.sheet), None)
        if sh is None:
            raise SectionError(f"no sheet {self.sheet} in the brief")
        self.region = sh.get("region")
        zy = section.get("zero_y", sh.get("zero_y"))
        if zy is None:
            raise SectionError("no zero_y")
        self.zero_y = float(zy)
        storey = next((s for s in brief["storeys"] if s["name"] == section.get("plan_storey")), None)
        if storey is None:
            raise SectionError(f"no storey {section.get('plan_storey')!r}")
        if origin is None:
            from wenart2.build import recipe
            origin = recipe.build(brief).origin
        self.origin = tuple(origin)
        self.ground = self.site_ground = float((brief.get("site") or {}).get("ground_level") or 0.0)
        self.shift = stack_shift(brief, storey)
        self.notes = []
        line = self.plan_to_world(section["line"])
        p0, p1 = line[0], line[-1]
        length = float(np.hypot(*(p1 - p0)))
        if length < EPS:
            raise SectionError("the cut line has no length")
        self.t = (p1 - p0) / length
        if len(line) > 2:
            off = float(np.abs((line[1:-1] - p0) @ np.array([-self.t[1], self.t[0]])).max())
            if off > JOG_M:
                self.notes.append(f"a jogged cut line (corners up to {off:.2f} m off): taken as the straight line from its first to its last point")
        self.anchor = p0                                            # along is measured from the cut's first point
        n0 = np.array([-self.t[1], self.t[0]])
        looks = self.plan_to_world([section["looks"]])[0]
        self.n = -n0 if float((looks - p0) @ n0) > 0 else n0          # toward the viewer, away from `looks`
        self.cut_depth = float(p0 @ self.n)
        self.title_side, self.plan_side = self.name, None
        self.fit_ties(section.get("ties") or [])
        self.ground_profile, self.ground_low = None, None    # a sloped ground: its profile along the cut, and its lowest point
        gnd = site_ground(brief)
        if gnd is not None and gnd.flat:
            self.ground = self.site_ground = float(gnd.level)
        elif gnd is not None:
            k = max(2, int(length / STEP_M) + 1)
            xy = p0 + np.linspace(0.0, length, k)[:, None] * self.t
            self.ground_low, self.ground_profile = ground_along(gnd, xy, lambda x, y: self.world_to_elev(x, y, 0.0)[0])

    # sheet <-> side, with the heights at their own scale
    def sheet_to_side(self, x, y):
        return self.s * (np.asarray(x) * self.unit_m - self.c), (np.asarray(y) - self.zero_y) * self.height_unit_m

    def side_to_sheet(self, along, height):
        return (self.s * np.asarray(along) + self.c) / self.unit_m, self.zero_y + np.asarray(height) / self.height_unit_m

    def sheet_to_elev(self, x, y):
        return np.asarray(x) * self.unit_m, (np.asarray(y) - self.zero_y) * self.height_unit_m

    def plan_to_world(self, pts):
        """World metres (k, 2) of points in the plan storey's drawing units, as recipe.build places that storey."""
        q = np.asarray(pts, float).reshape(-1, 2)
        return (q + np.asarray(self.shift)) * self.plan_unit - np.asarray(self.origin)

    def fit_ties(self, ties):
        """The sheet's scale (unit_m: the section's own, else fitted), then s (+1 or -1) and c of X = s * along + c by least
        squares over the ties; the residual of each in metres. Ties that disagree by more than MAX_RESIDUAL_M: no map."""
        if len(ties) < 2:
            raise SectionError("fewer than two ties")
        along = (self.plan_to_world([t["plan"] for t in ties]) - self.anchor) @ self.t
        if float(np.ptp(along)) < EPS:
            raise SectionError("the ties lie on one point of the cut")
        if self.unit_m is None:
            k, _ = fit_scale([t["x"] for t in ties], list(along))
            if k is None:
                raise SectionError("the ties lie on one x of the sheet")
            self.unit_m = k
        self.unit_m = float(self.unit_m)
        self.height_unit_m = round_scale(self.unit_m, self.plan_unit) or self.unit_m   # heights: the sheet's nominal scale
        if self.height_unit_m != self.unit_m:
            self.notes.append(f"along the cut the ties' scale {self.unit_m:.6f} m per unit; heights the sheet's nominal {self.height_unit_m:g}")
        X = np.array([t["x"] for t in ties], float) * self.unit_m
        best = None
        for s in (1.0, -1.0):
            c = float(np.mean(X - s * along))
            r = X - (s * along + c)
            if best is None or float(r @ r) < float(best[2] @ best[2]):
                best = (s, c, r)
        self.s, self.c, res = best
        if float(np.abs(res).max()) > MAX_RESIDUAL_M:
            raise SectionError(f"the ties disagree by up to {float(np.abs(res).max()):.2f} m")
        self.ties = [{"what": t.get("what", ""), "x": t["x"], "along_m": round(float(a), 3), "residual_m": round(float(v), 3)}
                     for t, a, v in zip(ties, along, res)]
        right = np.array([-self.n[1], self.n[0]])                   # the viewer's right hand
        self.s_looks = 1.0 if float(self.t @ right) >= 0 else -1.0
        if self.s != self.s_looks:
            self.notes.append("the ties read the sheet mirrored against `looks`: the sheet's x follows the ties")

    def as_json(self):
        return {"sheet": self.sheet, "name": self.name, "direction": self.s, "offset_m": round(self.c, 4),
                "direction_from_looks": self.s_looks, "normal": [round(float(v), 4) for v in self.n],
                "along_dir": [round(float(v), 4) for v in self.t], "cut_start_world": [round(float(v), 3) for v in self.anchor],
                "zero_y": self.zero_y, "unit_m": round(self.unit_m, 7), "height_unit_m": self.height_unit_m, "plan_unit_m": self.plan_unit, "site_ground_level": self.site_ground, "model_foot_m": round(self.ground, 3),
                "plan_shift": [round(float(v), 3) for v in self.shift], "origin": [round(float(v), 3) for v in self.origin],
                "ties": self.ties, "notes": self.notes}


# ---------------------------------------------------------------- the cut

def _half_plane(p0, t, n):
    a, b = p0 - FAR_M * t, p0 + FAR_M * t
    return Polygon([a, b, b - FAR_M * n, a - FAR_M * n])


def _plane_z(spec, xy):
    return float(spec) if isinstance(spec, (int, float)) else spec[0] + spec[1] * xy[:, 0] + spec[2] * xy[:, 1]


def clip_flat(p, keep):
    """A prism (ext, holes, z0/z1 or planes) clipped in plan by the half-plane `keep`. -> list of prisms."""
    poly = Polygon(p["ext"], p.get("holes") or []).buffer(0)
    g = poly.intersection(keep)
    out = []
    for q in getattr(g, "geoms", [g]):
        if not isinstance(q, Polygon) or q.is_empty or q.area < 1e-6:
            continue
        d = {k: v for k, v in p.items() if k not in ("ext", "holes")}
        d["ext"] = [list(c) for c in q.exterior.coords][:-1]
        d["holes"] = [[list(c) for c in r.coords][:-1] for r in q.interiors]
        xy = np.array(d["ext"], float)
        if "z0_plane" in p:
            d["z0"] = float(np.min(_plane_z(p["z0_plane"], xy)))
        if "z1_plane" in p:
            d["z1"] = float(np.max(_plane_z(p["z1_plane"], xy)))
        out.append(d)
    return out


def clip_mesh(verts, faces, p0, t, n):
    """A closed mesh clipped face by face by the vertical plane through p0 square to n (the -n side stays), closed with a cap
    in the plane whose faces look along +n. -> (verts, faces) or None when nothing stays."""
    V = np.asarray(verts, float)
    d = (V[:, :2] - p0) @ n
    out_v, out_f, cap = [], [], []
    for f in faces:
        P, D = V[f], d[f]
        poly, made = [], []                    # Sutherland-Hodgman; `made` marks the points the plane makes
        for i in range(len(P)):
            a, b, da, db = P[i], P[(i + 1) % len(P)], D[i], D[(i + 1) % len(P)]
            if da <= EPS:
                poly.append(a)
                made.append(None)
            if (da <= EPS) != (db <= EPS):
                poly.append(a + (b - a) * (da / (da - db)))
                made.append("exit" if da <= EPS else "entry")
        if len(poly) < 3:
            continue
        for i in range(len(poly)):             # the face leaves the solid at an exit and comes back at the next entry
            if made[i] == "exit" and made[(i + 1) % len(poly)] == "entry":
                cap.append((poly[i], poly[(i + 1) % len(poly)]))
        out_f.append(list(range(len(out_v), len(out_v) + len(poly))))
        out_v += [list(map(float, q)) for q in poly]
    if not out_f:
        return None
    if cap:
        segs = [[(round(float((a[:2] - p0) @ t), 7), round(float(a[2]), 7)), (round(float((b[:2] - p0) @ t), 7), round(float(b[2]), 7))]
                for a, b in cap]
        area = build_area(MultiLineString([s for s in segs if s[0] != s[1]]))
        for tri in getattr(constrained_delaunay_triangles(area), "geoms", []):
            c = np.array(tri.exterior.coords)[:3]
            pts = [[*(p0 + a * t), z] for a, z in c]
            e1, e2 = np.subtract(pts[1], pts[0]), np.subtract(pts[2], pts[0])
            if float(np.cross(e1, e2)[:2] @ n) < 0:
                pts = pts[::-1]
            out_f.append(list(range(len(out_v), len(out_v) + 3)))
            out_v += pts
    return out_v, out_f


def cut_prisms(prisms, m: SectionMap):
    """Every prism clipped by the cut plane; the `looks` half stays. The ground is not clipped."""
    keep = _half_plane(m.anchor, m.t, m.n)
    out = []
    for p in prisms:
        if p["cls"] == "ground":
            out.append(p)
        elif p.get("mesh"):
            r = clip_mesh(p["mesh"]["verts"], p["mesh"]["faces"], m.anchor, m.t, m.n)
            if r is not None:
                zs = [v[2] for v in r[0]]
                out.append({**p, "mesh": {"verts": r[0], "faces": r[1]}, "z0": min(zs), "z1": max(zs)})
        else:
            out += clip_flat(p, keep)
    return out


# ---------------------------------------------------------------- the sheet's level marks

def level_marks(ingest_dir, brief, m: SectionMap):
    """The level marks the sheet writes (+4.02, +0.60(78.60): the first number), in its region. -> sorted values in metres."""
    f = sheet_files(ingest_dir, m.sheet, m.region)
    if f is None or not f.json.is_file():
        return []
    vals = set()
    for t in f.data().get("texts") or []:
        if not isinstance(t, dict):
            continue
        if m.region and not (m.region[0] <= t.get("x", 0) <= m.region[2] and m.region[1] <= t.get("y", 0) <= m.region[3]):
            continue
        k = LEVEL.match(str(t.get("text", "")))
        if k:
            vals.add((-1.0 if k.group(1) == "-" else 1.0) * float(k.group(2).replace(",", ".")))
    return sorted(vals)


def levels(brief, prisms, marks):
    """Per storey: its floor in the model (the top of its floor slab, else its level) and the nearest mark."""
    rows = []
    for s in sorted(brief["storeys"], key=lambda s: s["level"]):
        tops = [p["z1"] for p in prisms if p.get("id") == f"{s['name']}:floor"]
        floor = max(tops) if tops else float(s["level"])
        near = min(marks, key=lambda v: abs(v - floor)) if marks else None
        rows.append({"storey": s["name"], "model_floor_m": round(floor, 3), "mark_m": near,
                     "diff_m": round(floor - near, 3) if near is not None else None})
    return rows


# ---------------------------------------------------------------- the openings the cut line crosses

CROSS_TOL_M = 0.05       # an opening's wall may lie this far past the ends of the cut line and still be crossed


def _places(m) -> int:
    """Decimals that keep a sheet x to about a centimetre (a sheet drawn in metres or coarser units needs more than one)."""
    return max(1, int(np.ceil(np.log10(max(m.unit_m, 1e-9) / 0.01))))


def openings_crossed(brief, section, model, origin=None):
    """The model's openings whose wall the cut line of `section` crosses, from the first of the cut to its last, as the
    build made them (`model.openings`, wenart2/build/recipe.py). Per opening: storey, id, kind, `x` (where the cut meets it, in
    the sheet's own x), width in m, `sill` and `head` in m above the storey's floor, and `z0`, `z1` as levels. -> list; [] when the
    section has no map."""
    try:
        m = SectionMap(brief, section, origin if origin is not None else model.origin)
    except SectionError:
        return []
    line = m.plan_to_world(section["line"])
    length = float(np.hypot(*(line[-1] - line[0])))
    level = {s["name"]: float(s["level"]) for s in brief["storeys"]}
    rows = []
    for o in model.openings:
        mid, d, half = np.asarray(o["mid"], float), np.asarray(o["dir"], float), o["width"] / 2
        a, b = mid - d * half, mid + d * half
        da, db = float((a - m.anchor) @ m.n), float((b - m.anchor) @ m.n)
        if da * db > 0 or abs(da - db) < EPS:                  # both ends on one side, or the wall runs along the cut
            continue
        along = float((a + (b - a) * da / (da - db) - m.anchor) @ m.t)
        if not -CROSS_TOL_M <= along <= length + CROSS_TOL_M:
            continue
        floor = level.get(o["storey"], 0.0)
        rows.append({"storey": o["storey"], "id": o["id"], "kind": o["kind"], "x": round(float(m.side_to_sheet(along, 0.0)[0]), _places(m)),
                     "width": round(float(o["width"]), 2), "sill": round(o["z0"] - floor, 2), "head": round(o["z1"] - floor, 2),
                     "z0": round(o["z0"], 2), "z1": round(o["z1"], 2)})
    return sorted(rows, key=lambda r: (r["x"], r["z0"]))


def openings_seen(brief, section, model, origin=None, reach=SEEN_REACH_M):
    """The model's openings in walls that face the cut from behind it (the wall runs along the cut line, on the `looks`
    side, at most `reach` m back): the section draws them in elevation. Per opening: storey, id, kind, `x0`..`x1` on the
    sheet, `sill`, `head`, `z0`, `z1`, `behind` (m). Nearest first. One further back may be hidden by a wall in front."""
    try:
        m = SectionMap(brief, section, origin if origin is not None else model.origin)
    except SectionError:
        return []
    line = m.plan_to_world(section["line"])
    length = float(np.hypot(*(line[-1] - line[0])))
    level = {s["name"]: float(s["level"]) for s in brief["storeys"]}
    rows = []
    for o in model.openings:
        mid, d, half = np.asarray(o["mid"], float), np.asarray(o["dir"], float), o["width"] / 2
        if abs(float(d @ m.t)) < SEEN_ALONG:                   # a wall across the cut is seen end-on
            continue
        back = -float((mid - m.anchor) @ m.n)
        along = sorted(float((mid + sg * d * half - m.anchor) @ m.t) for sg in (-1, 1))
        if not CROSS_TOL_M < back <= reach or along[1] < -CROSS_TOL_M or along[0] > length + CROSS_TOL_M:
            continue
        xs = sorted(float(m.side_to_sheet(a, 0.0)[0]) for a in along)
        floor = level.get(o["storey"], 0.0)
        rows.append({"storey": o["storey"], "id": o["id"], "kind": o["kind"], "x0": round(xs[0], _places(m)), "x1": round(xs[1], _places(m)),
                     "sill": round(o["z0"] - floor, 2), "head": round(o["z1"] - floor, 2), "z0": round(o["z0"], 2), "z1": round(o["z1"], 2),
                     "behind": round(back, 2)})
    return sorted(rows, key=lambda r: (r["behind"], r["x0"], r["z0"]))


def parts_shown(brief, section, model, origin=None):
    """The brief's extras as the section shows them: the ones the cut plane goes through and the ones that stand behind it
    (on the `looks` side). Per part: id, kind, `x0`..`x1` on the sheet, `z0`, `z1`, and `where` ("cut", or how far behind the
    cut in m). -> list; [] when the section has no map."""
    try:
        m = SectionMap(brief, section, origin if origin is not None else model.origin)
    except SectionError:
        return []
    kinds = {x["id"]: x["kind"] for x in brief.get("extras") or []}
    boxes = {}
    for p in model.prisms:
        if p["storey"] != "extras" or p.get("polygon") is None or not p["id"].startswith("extra:"):
            continue
        xid = p["id"].split(":")[1]
        pts = np.asarray(p["polygon"].exterior.coords, float) - m.anchor
        al, d = pts @ m.t, pts @ m.n
        b = boxes.setdefault(xid, [np.inf, -np.inf, np.inf, -np.inf, np.inf, -np.inf])
        boxes[xid] = [min(b[0], al.min()), max(b[1], al.max()), min(b[2], d.min()), max(b[3], d.max()), min(b[4], p["z0"]), max(b[5], p["z1"])]
    rows = []
    for xid, (a0, a1, d0, d1, z0, z1) in boxes.items():
        if d0 >= 0:                                            # wholly on the side the cut takes away
            continue
        xs = sorted(float(m.side_to_sheet(a, 0.0)[0]) for a in (a0, a1))
        rows.append({"id": xid, "kind": kinds.get(xid), "x0": round(xs[0], _places(m)), "x1": round(xs[1], _places(m)), "z0": round(z0, 2), "z1": round(z1, 2),
                     "where": "cut" if d1 > 0 else round(-d1, 2)})
    return sorted(rows, key=lambda r: r["x0"])


# ---------------------------------------------------------------- one section

def foot(m: SectionMap, solid) -> float:
    """The row the frame and both silhouettes stand on: the model's foot, or the lowest ground along the cut when that is lower."""
    low = min(p["z0"] for p in solid)
    return min(low, m.ground_low) if m.ground_low is not None else low


def process_section(brief, prisms, ingest_dir, section, out_dir, origin=None):
    m = SectionMap(brief, section, origin)
    cut = cut_prisms(prisms, m)
    solid = [p for p in cut if p["cls"] != "ground" and p["cls"] in el.COLOURS]
    if not solid:
        raise SectionError("the cut leaves nothing of the model on the `looks` side")
    m.ground = foot(m, solid)
    segs = el.sheet_segments(ingest_dir, brief, m)
    # the silhouette without the dimensions' lines: a chain across the axis lines above the roof closes a box the fill takes for building
    s = el.side_masks(cut, m, el.sheet_segments(ingest_dir, brief, m, dims=False))
    fr, r, sil = s["fr"], s["r"], s["sil"]
    oncut = r["mask"] & (np.abs(r["depth"] - m.cut_depth) < CUT_TOL_M)
    edges = r["edges"].copy()
    for dy, dx in ((0, 1), (1, 0)):
        a, b = oncut[: fr.h - dy, : fr.w - dx], oncut[dy:, dx:]
        edges[: fr.h - dy, : fr.w - dx] |= a != b
    rgb = r["rgb"].copy()
    rgb[oncut] = CUT
    row_site = fr.row(m.site_ground)
    model = rgb.copy()
    model[edges] = el.INK
    if m.ground_profile is not None:                           # a sloped ground: its line along the cut
        el.draw_ground(model, m.ground_profile, fr, el.INK)
    elif 0 <= row_site < fr.h:
        model[row_site, ~r["mask"][row_site]] = el.INK
    overlay = (rgb.astype(np.float32) * 0.5 + 127.5).astype(np.uint8)
    overlay[edges] = el.ORANGE
    el.draw_ground(overlay, m.ground_profile, fr, el.ORANGE)
    el.draw_lines(overlay, segs, fr, el.BLUE)
    drawing = np.full((fr.h, fr.w, 3), 255, np.uint8)
    el.draw_lines(drawing, segs, fr, el.GREY)
    diff = el.diff_picture(sil, r["mask"], segs, fr)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name, img in (("drawing", drawing), ("model", model), ("overlay", overlay), ("diff", diff)):
        Image.fromarray(img).save(out / f"{m.sheet}_{name}.png")
    sil_json = el.silhouette_json(s)
    return {**m.as_json(), "frame": {"x0_m": round(fr.x0, 2), "x1_m": round(fr.x1, 2), "h0_m": round(fr.h0, 2), "h1_m": round(fr.h1, 2),
                                      "px_per_m": round(fr.ppm, 2), "size_px": [fr.w, fr.h]},
            "segments": int(len(segs)), "cut_area_m2": round(float(oncut.sum()) / fr.ppm ** 2, 2), "silhouette": sil_json,
            "levels": levels(brief, prisms, level_marks(ingest_dir, brief, m)),
            "diff": f"{m.sheet}_diff.png" if sil_json["measure_usable"] else "not usable: " + sil_json["note"].split(": ", 1)[-1]}


def run(build_dir, check_dir, ingest_dir, out_dir):
    prisms = json.loads((Path(build_dir) / "prisms.json").read_text(encoding="utf-8"))
    brief = json.loads((Path(check_dir) / "brief.json").read_text(encoding="utf-8"))
    from wenart2.build import recipe
    origin = recipe.build(brief).origin
    res = {"project": brief.get("project"), "sections": {}, "skipped": []}
    for sec in brief.get("sections") or []:
        if sec["sheet"] in res["sections"]:
            res["skipped"].append({"sheet": sec["sheet"], "name": sec.get("name"), "why": "a second section on the same sheet"})
            continue
        try:
            res["sections"][sec["sheet"]] = process_section(brief, prisms, ingest_dir, sec, out_dir, origin)
        except SectionError as e:
            res["skipped"].append({"sheet": sec["sheet"], "name": sec.get("name"), "why": str(e)})
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    (Path(out_dir) / "sections.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    return res
