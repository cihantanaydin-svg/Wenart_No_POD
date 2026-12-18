"""Brief -> prisms (pure Python + shapely, no Blender).

A prism is {cls, polygon (shapely, holes allowed), z0, z1, storey, id, inferred}. Roof solids that are not prisms
carry `mesh` ({verts, faces}) and polygon None. All lengths are metres, the origin is the building's centre in plan,
z is the absolute level (0 = level 0.00 of the drawings).

Walls of a storey = footprint minus the rooms, cut in z bands so every opening is a real hole (no booleans).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from shapely import affinity
from shapely.geometry import MultiPolygon, Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

from wenart2.build.classes import CLASSES, MASK_COLOURS, PASS_INDEX  # noqa: F401

SLAB = 0.25          # floor slab thickness, and the gap between a storey's walls and the next level
SHELL = 0.25         # wall thickness of a storey that has an outline and no rooms
GROUND_RADIUS = 300.0
CUT_HALF_DEPTH = 0.25   # an opening cuts this far each side of the wall's centre line
FRAME_W, FRAME_HALF_DEPTH, GLASS_HALF_DEPTH, LEAF_HALF_DEPTH = 0.05, 0.07, 0.01, 0.025
DEFAULTS = {"door": (0.0, 2.10), "window": (0.90, 1.40), "glazed_door": (0.0, 2.20)}  # (sill, height)
STEP_RISE = 0.18
BARREL_SEGMENTS = 8
END_OVERHANG = 0.40   # gable, shed and barrel roofs: most they project past the walls at the ridge ends
ROOF_REACH = 0.60     # the roof stays inside the storey below the top storey grown by this


@dataclass
class Model:
    prisms: list = field(default_factory=list)
    rooms: list = field(default_factory=list)      # {id, name, type, flat, storey, polygon, z, height}
    openings: list = field(default_factory=list)   # {id, kind, storey, mid, width, z0, z1, rooms, inferred, dir}
    footprint: Polygon | None = None               # the largest storey footprint, metres, centred
    top_z: float = 0.0
    ground_z: float = 0.0
    street_side: str | None = None
    origin: tuple = (0.0, 0.0)
    storeys: list = field(default_factory=list)    # {name, level, z1, footprint}


def build(brief: dict) -> Model:
    u = float(brief["unit_m"])
    storeys = sorted(brief["storeys"], key=lambda s: s["level"])
    byname = {s["name"]: s for s in storeys}

    def plan_of(s, seen=()):
        if s.get("like") and s["like"] in byname and s["name"] not in seen:
            return plan_of(byname[s["like"]], seen + (s["name"],))
        return s

    ref = next((a for a in (plan_of(s).get("anchor") for s in storeys) if a), None)

    def shift(s):
        """drawing units that bring this storey's anchor onto the lowest anchored storey's (0 without anchors)"""
        a = plan_of(s).get("anchor")
        return (ref["at"][0] - a["at"][0], ref["at"][1] - a["at"][1]) if ref and a else (0.0, 0.0)

    pts = []  # origin: centre of the bounds of every (shifted) plan point
    for s in storeys:
        p, (dx, dy) = plan_of(s), shift(s)
        for q in list(p.get("outline") or []) + [q for r in p.get("rooms") or [] for q in r["outline"]]:
            pts.append((q[0] + dx, q[1] + dy))
    if not pts:
        raise ValueError("brief has no plan points")
    xs, ys = [q[0] * u for q in pts], [q[1] * u for q in pts]
    ox, oy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2

    def Pof(s):
        dx, dy = shift(s)
        return lambda q: ((q[0] + dx) * u - ox, (q[1] + dy) * u - oy)

    def ring(r, s):
        return Polygon([Pof(s)(q) for q in r]).buffer(0)

    def footprint_of(s):
        p = plan_of(s)
        rooms = [ring(r["outline"], s) for r in p.get("rooms") or []]
        ru = unary_union(rooms) if rooms else None
        o = ring(p["outline"], s) if p.get("outline") else (ru.buffer(SHELL, join_style=2) if ru is not None else None)
        if o is None:
            return None, None
        return _biggest(o.union(ru) if ru is not None else o), ru

    site = brief.get("site") or {}
    gl = site.get("ground_level") or 0.0
    m = Model(ground_z=gl, street_side=site.get("street_side"), origin=(ox, oy))
    out = m.prisms
    fps = []
    for i, s in enumerate(storeys):
        p = plan_of(s)
        level = s["level"]
        nxt = storeys[i + 1]["level"] if i + 1 < len(storeys) else None
        zt = (nxt if nxt is not None else level + s["height"]) - SLAB
        fp, room_union = footprint_of(s)
        if fp is None:
            continue
        name = s["name"]
        walls = fp.difference(room_union) if room_union is not None else fp.difference(fp.buffer(-SHELL, join_style=2))
        fps.append((level, fp))
        m.storeys.append({"name": name, "level": level, "z1": zt, "footprint": fp, "height": s["height"]})
        for r in p.get("rooms") or []:
            m.rooms.append({"id": r["id"], "name": r["name"], "type": r["type"], "flat": r.get("flat"),
                            "storey": name, "polygon": ring(r["outline"], s), "z": level, "height": zt - level})
        slab = fp  # floor slab, with a hole where the storey below has its stairs, inside the walls only
        if i > 0:
            enclosed = fp.intersection(room_union.buffer(SHELL, join_style=2)) if room_union is not None else fp
            holes = [ring(st["outline"], storeys[i - 1]) for st in plan_of(storeys[i - 1]).get("stairs") or []]
            if holes:
                slab = fp.difference(unary_union(holes).intersection(enclosed))
        _slab(out, "floor", slab, fp, level - SLAB, level, name)
        if nxt is None:
            _slab(out, "ceiling", fp, fp, zt, zt + SLAB, name)
        else:  # what the storey above does not cover is a terrace roof
            up, _ = footprint_of(storeys[i + 1])
            exposed = fp.difference(up.buffer(0.01)) if up is not None else fp
            if exposed.area > 0.5:
                _add(out, "roof", exposed, zt, zt + SLAB, name, f"{name}:terrace")
        cuts = []
        for o in p.get("openings") or []:
            c, ps, rec = _opening(o, Pof(s), level, zt, name)
            cuts.append(c)
            out.extend(ps)
            m.openings.append(rec)
        _walls(out, walls, cuts, level, zt, name)
        for k, st in enumerate(p.get("stairs") or []):
            rise = (nxt - level) if nxt is not None else s["height"]
            _stair(out, ring(st["outline"], s), st.get("up"), level, rise, name, k)
        for k, b in enumerate(p.get("balconies") or []):
            _balcony(out, ring(b["outline"], s), fp, b, level, name, k, fps[-2][1] if len(fps) > 1 else None)

    top = m.storeys[-1]
    m.footprint = max((f for _, f in fps), key=lambda f: f.area)
    m.top_z = top["level"] + top["height"]
    below = m.storeys[-2]["footprint"] if len(m.storeys) > 1 else None
    _roof(out, brief.get("roof"), top["footprint"], m.top_z, top["name"], below)
    ground = box(-GROUND_RADIUS, -GROUND_RADIUS, GROUND_RADIUS, GROUND_RADIUS)
    low = [f for lv, f in fps if lv <= gl + 0.05]
    if low:
        ground = ground.difference(unary_union(low))
    _add(out, "ground", ground, gl - 0.3, gl, "site", "ground")
    return m


def prisms(brief: dict) -> list[dict]:
    return build(brief).prisms


# ---------------------------------------------------------------- pieces

def _biggest(g):
    return max(g.geoms, key=lambda x: x.area) if isinstance(g, MultiPolygon) else g


def _add(out, cls, geom, z0, z1, storey, id_, inferred=False):
    if geom is None or geom.is_empty or z1 - z0 < 1e-4:
        return
    for g in (geom.geoms if hasattr(geom, "geoms") else [geom]):
        if isinstance(g, Polygon) and g.area > 1e-4:
            out.append({"cls": cls, "polygon": orient(g), "z0": z0, "z1": z1, "storey": storey, "id": id_,
                        "inferred": inferred})


def _slab(out, cls, geom, fp, z0, z1, storey):
    """A slab a hair inside the walls, plus a wall-class edge ring, so the outside reads as one wall face."""
    _add(out, cls, geom.buffer(-0.02, join_style=2), z0, z1, storey, f"{storey}:{cls}")
    _add(out, "wall", fp.difference(fp.buffer(-0.02, join_style=2)), z0, z1, storey, f"{storey}:{cls}_edge")


def _rect(mid, d, half_len, half_depth):
    n = (-d[1], d[0])
    return Polygon([(mid[0] + d[0] * a + n[0] * b, mid[1] + d[1] * a + n[1] * b)
                    for a, b in ((-half_len, -half_depth), (half_len, -half_depth), (half_len, half_depth), (-half_len, half_depth))])


def _opening(o, P, level, zt, storey):
    a, b = P(o["at"][0]), P(o["at"][1])
    mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    L = math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0
    d = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
    kind, w = o["kind"], float(o["width"])
    dsill, dh = DEFAULTS[kind]
    inferred = o.get("height") is None or o.get("sill") is None
    sill = o["sill"] if o.get("sill") is not None else dsill
    h = o["height"] if o.get("height") is not None else dh
    z0 = level + sill
    z1 = min(z0 + h, zt)
    cut = (_rect(mid, d, w / 2, CUT_HALF_DEPTH), z0, z1)
    fw, parts, oid = FRAME_W, [], f"{storey}:{o['id']}"

    def add(cls, mid_, hl, hd, za, zb):
        _add(parts, cls, _rect(mid_, d, hl, hd), za, zb, storey, oid, inferred)

    add("frame", mid, w / 2, FRAME_HALF_DEPTH, z1 - fw, z1)  # head
    for sgn in (-1, 1):  # jambs
        jm = (mid[0] + d[0] * sgn * (w / 2 - fw / 2), mid[1] + d[1] * sgn * (w / 2 - fw / 2))
        add("frame", jm, fw / 2, FRAME_HALF_DEPTH, z0, z1)
    if kind == "window":
        add("frame", mid, w / 2, FRAME_HALF_DEPTH, z0, z0 + fw)  # sill bar
    if kind == "door":
        add("door", mid, w / 2 - fw, LEAF_HALF_DEPTH, z0, z1 - fw)
    else:
        add("glass", mid, w / 2 - fw, GLASS_HALF_DEPTH, z0 + (fw if kind == "window" else 0.0), z1 - fw)
    rec = {"id": o["id"], "kind": kind, "storey": storey, "mid": mid, "width": w, "z0": z0, "z1": z1,
           "rooms": o.get("rooms") or [], "inferred": inferred, "dir": d}
    return cut, parts, rec


def _walls(out, walls, cuts, level, zt, storey):
    if walls.is_empty:
        return
    zs = sorted({level, zt} | {min(max(z, level), zt) for c in cuts for z in (c[1], c[2])})
    bands = []
    for a, b in zip(zs, zs[1:]):
        if b - a < 1e-4:
            continue
        key = tuple(i for i, c in enumerate(cuts) if c[1] <= a + 1e-6 and c[2] >= b - 1e-6)
        if bands and bands[-1][2] == key:
            bands[-1][1] = b
        else:
            bands.append([a, b, key])
    for a, b, key in bands:
        g = walls.difference(unary_union([cuts[i][0] for i in key])) if key else walls
        _add(out, "wall", g, a, b, storey, f"{storey}:walls")


def _stair(out, poly, up, level, rise_total, storey, k):
    if poly.is_empty:
        return
    mrr = poly.minimum_rotated_rectangle
    cs = list(mrr.exterior.coords)[:4]
    e1 = (cs[1][0] - cs[0][0], cs[1][1] - cs[0][1])
    e2 = (cs[2][0] - cs[1][0], cs[2][1] - cs[1][1])
    d = up if up and math.hypot(*up) > 0 else (e1 if math.hypot(*e1) >= math.hypot(*e2) else e2)
    ang = math.degrees(math.atan2(d[1], d[0]))
    c = mrr.centroid
    r = affinity.rotate(poly, -ang, origin=c)
    x0, y0, x1, y1 = r.bounds
    n = max(3, int(round(rise_total / STEP_RISE)))
    for i in range(n - 1):
        piece = r.intersection(box(x0 + (x1 - x0) * i / (n - 1), y0 - 1, x1, y1 + 1))
        _add(out, "stair", affinity.rotate(piece, ang, origin=c), level, level + (i + 1) * rise_total / n,
             storey, f"{storey}:stair{k}")


def _balcony(out, poly, fp, b, level, storey, k, below=None):
    # no floor where the storey below is itself solid (a terrace over a lower flat): it would overlap its roof slab
    floor = poly.difference(fp)
    _add(out, "balcony", floor if below is None else floor.difference(below.buffer(0.01)), level - 0.15, level, storey, f"{storey}:balcony{k}")
    if b.get("railing", "solid") != "none":
        rail = poly.difference(poly.buffer(-0.06)).difference(fp.buffer(0.02))
        _add(out, "railing", rail, level, level + 1.05, storey, f"{storey}:railing{k}")


def _roof(out, roof, fp, zb, storey, below=None):
    inferred = roof is None or roof.get("pitch") is None
    roof = roof or {"form": "flat"}
    form = roof.get("form", "flat")
    if form in ("flat", "terrace"):
        par = roof.get("parapet")
        par = par if par is not None else (1.0 if form == "terrace" else 0.5)
        _add(out, "roof", fp, zb, zb + 0.10, storey, "roof:deck", roof.get("parapet") is None)
        if par > 0.10:
            _add(out, "wall", fp.difference(fp.buffer(-0.2, join_style=2)), zb + 0.10, zb + par, storey, "roof:parapet")
        return
    if form == "mansard":
        form = "hip"
    mrr = fp.minimum_rotated_rectangle
    cs = list(mrr.exterior.coords)[:4]
    e1 = (cs[1][0] - cs[0][0], cs[1][1] - cs[0][1])
    e2 = (cs[2][0] - cs[1][0], cs[2][1] - cs[1][1])
    axes = [(e1, math.hypot(*e1)), (e2, math.hypot(*e2))]
    pick = max(axes, key=lambda t: t[1])
    if roof.get("ridge") in ("x", "y"):
        want = (1, 0) if roof["ridge"] == "x" else (0, 1)
        pick = max(axes, key=lambda t: abs(t[0][0] * want[0] + t[0][1] * want[1]) / (t[1] or 1))
    a = (pick[0][0] / pick[1], pick[0][1] / pick[1])  # ridge axis
    b = (-a[1], a[0])                                 # across
    c = mrr.centroid
    ov = roof["overhang"] if roof.get("overhang") is not None else 0.5
    pitch = roof["pitch"] if roof.get("pitch") is not None else (10.0 if form == "shed" else 30.0)
    la0 = max(abs((q[0] - c.x) * a[0] + (q[1] - c.y) * a[1]) for q in cs)
    wb0 = max(abs((q[0] - c.x) * b[0] + (q[1] - c.y) * b[1]) for q in cs)
    # gable, shed and barrel: the overhang is the eaves (across the ridge); the ridge ends project a little
    la = la0 + (ov if form == "hip" else min(ov, END_OVERHANG))
    wb = wb0 + ov
    if below is not None:  # never past the storey below, grown by ROOF_REACH
        ext = []
        for ax in (a, b):
            d = [(q[0] - c.x) * ax[0] + (q[1] - c.y) * ax[1] for q in below.buffer(ROOF_REACH, join_style=2).exterior.coords]
            ext.append(min(max(d), -min(d)))
        la, wb = max(min(la, ext[0]), la0), max(min(wb, ext[1]), wb0)
    t = math.tan(math.radians(pitch))
    f = 0.2  # fascia height

    def V(sa, sb, z):
        return [c.x + a[0] * sa + b[0] * sb, c.y + a[1] * sa + b[1] * sb, z]

    if form in ("gable", "shed", "barrel"):  # a profile across, extruded along the ridge axis
        if form == "gable":
            prof = [(-wb, 0), (wb, 0), (wb, f), (0, f + wb * t), (-wb, f)]
        elif form == "shed":
            prof = [(-wb, 0), (wb, 0), (wb, f + 2 * wb * t), (-wb, f)]
        else:
            rise = roof.get("rise") or 0.4 * wb
            inferred = roof.get("rise") is None
            r = (wb * wb + rise * rise) / (2 * rise)
            th = math.asin(min(wb / r, 1.0)) if rise <= wb else math.pi - math.asin(wb / r)
            arc = [(r * math.sin(-th + 2 * th * j / BARREL_SEGMENTS),
                    f + rise - r + r * math.cos(-th + 2 * th * j / BARREL_SEGMENTS)) for j in range(BARREL_SEGMENTS + 1)]
            prof = [(-wb, 0), (wb, 0)] + [(pb, pz) for pb, pz in reversed(arc)]  # arc from +b to -b
        k = len(prof)
        verts = [V(s, pb, zb + pz) for s in (-la, la) for pb, pz in prof]
        faces = [list(range(k)), list(range(k, 2 * k))]
        faces += [[i, (i + 1) % k, k + (i + 1) % k, k + i] for i in range(k)]
    else:  # hip
        ra = max(la - wb, 0.0)
        verts = [V(sa, sb, zb) for sa, sb in ((-la, -wb), (la, -wb), (la, wb), (-la, wb))]
        verts += [V(sa, sb, zb + f) for sa, sb in ((-la, -wb), (la, -wb), (la, wb), (-la, wb))]
        h = f + min(wb, la) * t
        faces = [[0, 1, 2, 3]] + [[i, (i + 1) % 4, 4 + (i + 1) % 4, 4 + i] for i in range(4)]
        if ra > 0:
            verts += [V(-ra, 0, zb + h), V(ra, 0, zb + h)]
            faces += [[4, 5, 9, 8], [6, 7, 8, 9], [5, 6, 9], [7, 4, 8]]
        else:
            verts += [V(0, 0, zb + h)]
            faces += [[4, 5, 8], [5, 6, 8], [6, 7, 8], [7, 4, 8]]
    out.append({"cls": "roof", "polygon": None, "z0": zb, "z1": max(v[2] for v in verts), "storey": storey,
                "id": f"roof:{form}", "inferred": inferred, "mesh": {"verts": verts, "faces": _outward(verts, faces)}})


def _outward(verts, faces):
    """Flip the faces of a convex solid so every normal points away from its centre."""
    cx, cy, cz = (sum(v[i] for v in verts) / len(verts) for i in range(3))
    res = []
    for f in faces:
        p = [verts[i] for i in f]
        n = [0.0, 0.0, 0.0]
        for i in range(len(p)):  # Newell normal
            q, r = p[i], p[(i + 1) % len(p)]
            n[0] += (q[1] - r[1]) * (q[2] + r[2])
            n[1] += (q[2] - r[2]) * (q[0] + r[0])
            n[2] += (q[0] - r[0]) * (q[1] + r[1])
        mx, my, mz = (sum(q[i] for q in p) / len(p) - (cx, cy, cz)[i] for i in range(3))
        res.append(list(f) if n[0] * mx + n[1] * my + n[2] * mz >= 0 else list(reversed(f)))
    return res


def to_json(prs: list[dict]) -> list[dict]:
    """Plain lists for Blender (which has no shapely)."""
    res = []
    for p in prs:
        d = {k: p[k] for k in ("cls", "z0", "z1", "storey", "id", "inferred")}
        if p.get("polygon") is not None:
            d["ext"] = [list(c) for c in p["polygon"].exterior.coords][:-1]
            d["holes"] = [[list(c) for c in r.coords][:-1] for r in p["polygon"].interiors]
        if p.get("mesh"):
            d["mesh"] = p["mesh"]
        res.append(d)
    return res
