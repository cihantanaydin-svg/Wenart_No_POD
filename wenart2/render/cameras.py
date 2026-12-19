"""Cameras from a recipe Model (pure Python + shapely).

Interior: candidate cameras (0.5 m inside each corner and wall middle, eye 1.5 m, wide lens) looking at each glazed
opening and across the room; each is scored from the room polygon and its openings (2D ray casts) and the best one
is kept, or the best two when they look 60 degrees apart and the room is over 15 m2. The score parts go into the
camera (`score`), so cameras.json says why a view was chosen. Exterior: two street-level three-quarter views from the
street-side corners and one high view (on a sloped site a second one, `ext_high_2`, from the opposite corner); every
exterior camera at eye height stands on the model's ground at its own place (`Model.ground_at`). The camera stands back and the lens frames: the building's projected box fills
the picture (6 % free on the tight axis) with a 24 to 90 mm lens (35 to 90 mm for the high view); it steps back further
only when the shortest lens does not fit. After these three come one square-on view per street side (`ext_front`,
`ext_front_2`): the camera stands on the side's outward normal through the middle of the facade, looks straight at it,
level at eye height, with a 70 to 90 mm lens and 5 % margin round the whole building (never closer than the street views). The frame shape follows that box: landscape 1536x1024, square 1280x1280 or portrait 1152x1440. The street
views are architectural two-point perspective: level camera at eye height, framed with the lens shift (`shift_x`,
`shift_y`, Blender's convention: a fraction of the sensor width, positive looks right / higher), so verticals stay vertical.
Camera = {id, kind, room, position, target, lens, sensor, shift_x, shift_y, clip, resolution, aspect[, score | distance]}
(exterior: `distance` is the horizontal distance to the building's nearest corner).
Metres, centred plan, absolute z.
"""
from __future__ import annotations

import math
import re

import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import nearest_points

from wenart2.build.recipe import Model, z_at

SENSOR = 36.0           # mm, horizontal; the frame is 3:2
INTERIOR_LENS = 18.0    # wide: 90 degrees across
STREET_LENSES = (24.0, 90.0)   # street views: the lens frames the building, the camera stands back
HIGH_LENSES = (35.0, 90.0)
FRONT_LENSES = (70.0, 90.0)   # square-on street views: a long lens, so the facade has no perspective to speak of
FRONT_FILL = 1 / 1.05   # the building's box spans this share of the picture on its tight axis (5 % margin)
STREET_HEIGHTS, STREET_WIDTHS, STREET_MIN_M = 1.5, 1.2, 25.0  # street distance from the nearest corner: the largest of these
HIGH_HEIGHTS = 2.0      # high view: at least this x the building height from the nearest corner, at roof + height / HIGH_ABOVE
HIGH_ABOVE = 3.0
EDGE_MIN_M = 10.0       # exterior cameras stand at least this far from the footprint
MAX_SHIFT_Y = 0.45      # street views: the vertical lens shift stays under this fraction of the frame width
FILL = 0.94             # exterior: the building's box spans this share of the picture on its tight axis (6 % free)
FRAMES = ((1.22, (1536, 1024)), (0.894, (1280, 1280)), (0.0, (1152, 1440)))  # (box width/height above, frame)
INTERIOR_FRAME = (1536, 1024)
NEAR_WALL = 0.8         # m: a wall of the room closer than this to the lens inside the picture is a bad view
INSET = 0.5             # m: candidate cameras stand this far inside the walls
MIN_YAW_APART = 60.0    # degrees: the second view of a big room
EYE = 1.5               # v1 used 1.4 m with 24 mm; 1.5 m here (the brief's number)
EXTERIOR_EYE = 1.6
TWO_VIEWS_AREA = 15.0   # m2: a room over this gets a second camera
STREET = {"up": (0, 1), "down": (0, -1), "left": (-1, 0), "right": (1, 0)}


def fov(lens, aspect=1.5):
    h = 2 * math.atan(SENSOR / 2 / lens)
    return h, 2 * math.atan(SENSOR / aspect / 2 / lens)


def _basis(pos, target):
    f = [target[i] - pos[i] for i in range(3)]
    n = math.sqrt(sum(c * c for c in f))
    f = [c / n for c in f]
    r = [f[1] * 1 - f[2] * 0, f[2] * 0 - f[0] * 1, 0.0]  # f x up(0,0,1)
    rn = math.hypot(r[0], r[1]) or 1.0
    r = [r[0] / rn, r[1] / rn, 0.0]
    u = [r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0]]
    return f, r, u


def _tangents(cam, p):
    """(right, up, depth): the point's sideways and upward offset per metre of depth (no lens, no shift)."""
    f, r, u = _basis(cam["position"], cam["target"])
    v = [p[i] - cam["position"][i] for i in range(3)]
    z = sum(v[i] * f[i] for i in range(3))
    if z <= 1e-6:
        return None
    return sum(v[i] * r[i] for i in range(3)) / z, sum(v[i] * u[i] for i in range(3)) / z, z


def project(cam, p):
    """(x, y, depth) of a world point in the camera's normalised frame: x, y in [-1, 1] inside the picture."""
    t = _tangents(cam, p)
    if t is None:
        return None
    aspect = cam.get("aspect", 1.5)
    th = SENSOR / 2 / cam["lens"]
    tv = th / aspect
    # a lens shift is a fraction of the sensor width: 2 of the half width, 2 * aspect of the half height
    return t[0] / th - 2 * cam.get("shift_x", 0.0), t[1] / tv - 2 * aspect * cam.get("shift_y", 0.0), t[2]


# ------------------------------------------------------------------ interior

def room_windows(model: Model, room: dict) -> list[dict]:
    g = room["polygon"]
    return [o for o in model.openings if o["kind"] in ("window", "glazed_door") and o["storey"] == room["storey"]
            and g.distance(Point(o["mid"])) <= 0.6]


def sees_window(cam: dict, room: dict, windows: list[dict], margin: float = 0.92) -> list[dict]:
    """The windows a camera sees: inside the frame, with a clear line inside the room."""
    g = room["polygon"].buffer(0.3)
    seen = []
    for w in windows:
        pr = project(cam, (w["mid"][0], w["mid"][1], (w["z0"] + w["z1"]) / 2))
        if pr is None or abs(pr[0]) > margin or abs(pr[1]) > margin or pr[2] < 0.4:
            continue
        if g.contains(LineString([cam["position"][:2], w["mid"]])):
            seen.append(w)
    return seen


STAIR_CLEAR = 0.3     # m: a camera keeps this far from the steps of a stair in its room
FURN_FLAT = 0.1       # m: a rug and the like are no hindrance
FURN_CLEAR = 0.25     # m: a camera keeps this far from the footprint of a piece of furniture
TALL_M, TALL_NEAR = 1.0, 0.6   # a piece taller than this, nearer than that on the side the camera looks to: no camera

def _candidates(g):
    """Points inset INSET from each corner and each wall middle of the room polygon (less if the room is narrow)."""
    for d in (INSET, 0.3, 0.15):
        safe = g.buffer(-d, join_style=2)
        if not safe.is_empty:
            break
    else:
        return [g.representative_point().coords[0]]
    pts = []
    for part in (safe.geoms if hasattr(safe, "geoms") else [safe]):
        c = list(part.exterior.coords)[:-1]
        pts += c + [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in zip(c, c[1:] + c[:1])]
    return [p for p in pts if g.contains(Point(p))]


def _tall_ahead(tall, c, t):
    """True when a tall piece stands within TALL_NEAR of c on the side of the view c -> t."""
    d = (t[0] - c[0], t[1] - c[1])
    for poly in tall:
        q = nearest_points(poly, Point(c))[0]
        if q.distance(Point(c)) < TALL_NEAR and (q.x - c[0]) * d[0] + (q.y - c[1]) * d[1] > 0:
            return True
    return False


def view_fan(g, pos, yaw, half=math.radians(45), n=41):
    """Rays across the picture from pos inside polygon g: [(angle, distance to the first wall)], left to right."""
    out = []
    for k in range(n):
        a = yaw - half + 2 * half * k / (n - 1)
        end = (pos[0] + 80 * math.cos(a), pos[1] + 80 * math.sin(a))
        hit = g.intersection(LineString([pos, end]))
        parts = [q for q in (hit.geoms if hasattr(hit, "geoms") else [hit]) if q.length > 0]
        out.append((a, min(parts, key=lambda q: q.distance(Point(pos))).length if parts else 0.0))
    return out


def _opening_points(o, nx=5, nz=3):
    d = o["dir"]
    return [(o["mid"][0] + d[0] * o["width"] * (i / (nx - 1) - 0.5), o["mid"][1] + d[1] * o["width"] * (i / (nx - 1) - 0.5),
             o["z0"] + (o["z1"] - o["z0"]) * j / (nz - 1)) for i in range(nx) for j in range(nz)]


def _in_frame(cam, p, margin=0.97):
    pr = project(cam, p)
    return pr is not None and pr[2] > 0.3 and abs(pr[0]) <= margin and abs(pr[1]) <= margin


def _clear(g, pos, q):
    """A straight line from pos to q (a point on or just past a wall) that stays inside the room (0.3 m slack)."""
    wide = g.buffer(0.3)
    if not wide.contains(Point(q)):  # an opening's end can run past the room's corner: aim at the nearest wall point
        q = nearest_points(g, Point(q))[0].coords[0]
    return wide.contains(LineString([pos, q]))


def score_view(room: dict, glazing: list[dict], cam: dict) -> dict:
    """Why a camera is good or bad, from the room polygon and its glazed openings. Parts:
    glazing: glazed openings seen whole inside the frame (a glazed door counts 2, a window 1, small ones less);
    floor: share of the room's floor in the picture (rays stop at the walls); near_wall: shortest wall distance inside
    the picture, penalised when under NEAR_WALL; cut: penalty when the biggest glazing is cut by the frame edge."""
    g = room["polygon"]
    pos = cam["position"][:2]
    fan = view_fan(g, pos, _yaw(cam))
    pts = [(pos[0], pos[1])] + [(pos[0] + d * math.cos(a), pos[1] + d * math.sin(a)) for a, d in fan]
    floor = sum(Polygon([pts[0], pts[i], pts[i + 1]]).area for i in range(1, len(pts) - 1)) / g.area
    seen, glaze = [], 0.0
    for o in glazing:
        ps = _opening_points(o)
        mid = o["mid"]
        ray = (mid[0] - pos[0], mid[1] - pos[1])
        rl = math.hypot(*ray) or 1e-9
        grazing = abs(ray[0] * o["dir"][1] - ray[1] * o["dir"][0]) / rl < math.sin(math.radians(20))
        if grazing or not all(_in_frame(cam, q) for q in ps) or not all(_clear(g, pos, q[:2]) for q in ps[::3]):
            continue
        seen.append(o["id"])
        glaze += (2.0 if o["kind"] == "glazed_door" else 1.0) * min(o["width"], 2.0) / 2.0
    cut = 0.0
    if glazing:
        big = max(glazing, key=lambda o: o["width"] * (o["z1"] - o["z0"]))
        inside = [_in_frame(cam, q) for q in _opening_points(big)]
        cut = 1.5 if any(inside) and not all(inside) else 0.0
    near = min(d for _, d in fan)
    parts = {"glazing": round(glaze, 3), "seen": seen, "floor": round(floor, 3), "near_wall_m": round(near, 2),
             "near_wall": 3.0 if near < NEAR_WALL else 0.0, "cut": cut}
    parts["total"] = round(glaze + 2.0 * floor - parts["near_wall"] - cut, 3)
    return parts


def find_room(model: Model, spec: str) -> dict:
    """A room by `room id` (the lowest storey that has it) or `storey name/room id`."""
    room = next((r for r in model.rooms if r["id"] == spec), None)
    if room is not None:
        return room
    for k, ch in enumerate(spec):
        if ch == "/":
            st, rid = spec[:k].strip().casefold(), spec[k + 1:].strip()
            room = next((r for r in model.rooms if r["id"] == rid and r["storey"].casefold() == st), None)
            if room is not None:
                return room
    raise KeyError(f"no room {spec!r} in the model; rooms: "
                   + ", ".join(f"{r['storey']}/{r['id']}" for r in model.rooms))


def interior_cameras(model: Model, spec: str, res=None) -> list[dict]:
    room = find_room(model, spec)
    room_id = room["id"]
    if sum(r["id"] == room_id for r in model.rooms) > 1:  # the same id on two storeys: the camera ids say which
        room_id = re.sub(r"\W+", "_", room["storey"]).strip("_") + "_" + room["id"]
    g = room["polygon"]
    res = tuple(res or INTERIOR_FRAME)
    eye = room["z"] + min(EYE, 0.6 * room["height"])
    glazing = room_windows(model, room)
    centre = g.centroid if g.contains(g.centroid) else g.representative_point()

    def make(cid, pos, tgt):
        return {"id": cid, "kind": "interior", "room": room["id"], "storey": room["storey"], "position": [pos[0], pos[1], eye],
                "target": [tgt[0], tgt[1], eye], "lens": INTERIOR_LENS, "sensor": SENSOR, "shift_x": 0.0, "shift_y": 0.0,
                "clip": [0.05, 200.0], "resolution": list(res), "aspect": res[0] / res[1]}

    corners = list(g.exterior.coords)[:-1]
    scored = []
    steps = [(q["polygon"] if q.get("polygon") is not None else Polygon(q["ext"])).buffer(STAIR_CLEAR)   # no camera on or in a flight of stairs
             for q in getattr(model, "prisms", [])                      # (a model's prisms carry `polygon`; prisms.json carries `ext`)
             if q.get("cls") == "stair" and (q.get("polygon") is not None or q.get("ext"))
             and q["z1"] > room["z"] and q["z0"] < room["z"] + room["height"]]
    spots = [c for c in _candidates(g) if not any(st.contains(Point(c)) for st in steps)]
    pieces = [f for f in getattr(model, "furniture", []) if f["storey"] == room["storey"] and f["top"] - room["z"] > FURN_FLAT]
    spots = [c for c in spots if not any(f["polygon"].buffer(FURN_CLEAR).contains(Point(c)) for f in pieces)] or spots
    tall = [f["polygon"] for f in pieces if f["top"] - room["z"] > TALL_M]
    for c in spots or _candidates(g):
        far = max(corners, key=lambda q: math.dist(q, c))
        for t in [centre.coords[0], far] + [o["mid"] for o in glazing]:
            if math.dist(t, c) < 0.3:
                continue
            if _tall_ahead(tall, c, t):
                continue
            cam = make("x", c, t)
            cam["score"] = score_view(room, glazing, cam)
            scored.append(cam)
    if not scored:
        p = g.representative_point().coords[0]
        return [make(f"{room_id}_a", p, (p[0] + 1, p[1]))]
    scored.sort(key=lambda cam: -cam["score"]["total"])
    first = scored[0]
    first["id"] = f"{room_id}_a"
    cams = [first]
    if g.area > TWO_VIEWS_AREA:
        a0 = _yaw(first)
        for cam in scored[1:]:
            if abs((_yaw(cam) - a0 + math.pi) % (2 * math.pi) - math.pi) >= math.radians(MIN_YAW_APART):
                cam["id"] = f"{room_id}_b"
                cams.append(cam)
                break
    return cams


def _yaw(cam):
    return math.atan2(cam["target"][1] - cam["position"][1], cam["target"][0] - cam["position"][0])


# ------------------------------------------------------------------ exterior

BURIED_M = 0.5        # a part whose top is this far under the ground is buried


def _building_points(model: Model) -> np.ndarray:
    """(n, 3) points of everything above the ground: every prism's outline at its bottom and top, every mesh vertex
    (roofs, balconies and overhangs count), rounded to 5 cm and de-duplicated."""
    pts = []
    g = model.ground_z
    for p in model.prisms:
        if p["cls"] == "ground" or p.get("z1", g) <= g - BURIED_M:   # a buried storey is not in any picture: it must not widen the frame
            continue
        if p.get("mesh"):
            pts += [tuple(q) for q in p["mesh"]["verts"]]
        else:
            pts += [(x, y, z) for x, y in p["polygon"].exterior.coords
                    for z in (z_at({"z0": g, **p}, x, y) if "z0_plane" in p or "z1_plane" in p else (p.get("z0", g), p["z1"]))]   # a sloped slab: its corners
    return np.unique(np.round(np.array(pts, float), 2), axis=0)


def _tangents_all(cam, P):
    """(right, up) offsets per metre of depth for an (n, 3) array of points; None if one is behind the camera."""
    f, r, u = (np.array(v) for v in _basis(cam["position"], cam["target"]))
    V = P - np.array(cam["position"])
    z = V @ f
    return None if (z <= 1e-6).any() else ((V @ r) / z, (V @ u) / z)


def _frame_for(cam, P):
    """The frame whose shape is closest to the building's projected box (landscape, square or portrait)."""
    tx, ty = _tangents_all(cam, P)
    ratio = (tx.max() - tx.min()) / (ty.max() - ty.min())
    return next(f for lo, f in FRAMES if ratio > lo)


def _nearest_corner(fp, x, y):
    return min(math.hypot(x - cx, y - cy) for cx, cy in list(fp.exterior.coords)[:-1])


def _back_to(fp, c, d, need):
    """The distance from the plan centre c along d at which the footprint's nearest corner is `need` metres away (and
    the footprint itself at least EDGE_MIN_M, so a very wide building never gets a camera standing over it)."""
    D = 0.0
    while (_nearest_corner(fp, c.x + d[0] * D, c.y + d[1] * D) < need
           or fp.distance(Point(c.x + d[0] * D, c.y + d[1] * D)) < EDGE_MIN_M):
        D += 0.25
    return D


def _fit(make, fp, c, d, need, P, res, lens_range, max_shift_y=None, fill=FILL):
    """The camera `make(D)` that stands at least `need` metres from the footprint's nearest corner and lets the lens do
    the framing: the focal length in `lens_range` at which the building's projected box, centred with the lens shift,
    spans `fill` of the picture on its tight axis. If even the shortest lens does not fit (or the vertical shift would
    pass `max_shift_y`), it steps back 3 % at a time. Returns the camera with `lens`, `shift_x`, `shift_y`,
    `resolution`, `aspect` and `distance` (horizontal, to the nearest corner)."""
    D = _back_to(fp, c, d, need)
    while _tangents_all(make(D), P) is None:  # part of the building beside or behind the lens: further back
        D *= 1.03
    res = res or _frame_for(make(D), P)
    aspect = res[0] / res[1]
    for _ in range(400):
        cam = {**make(D), "aspect": aspect, "resolution": list(res), "shift_x": 0.0, "shift_y": 0.0}
        t = _tangents_all(cam, P)
        if t is not None:
            ext_x, ext_y = np.ptp(t[0]), np.ptp(t[1])
            lens = SENSOR / 2 / (max(ext_x, ext_y * aspect) / (2 * fill))  # half the sensor over the half-width needed
            if lens >= lens_range[0]:
                lens = min(lens, lens_range[1])
                cam["lens"] = round(float(lens), 2)
                # a shift is a fraction of the sensor width: the box's middle tangent times the lens over the sensor
                cam["shift_x"] = float((t[0].max() + t[0].min()) / 2 * cam["lens"] / SENSOR)
                cam["shift_y"] = float((t[1].max() + t[1].min()) / 2 * cam["lens"] / SENSOR)
                if max_shift_y is None or abs(cam["shift_y"]) <= max_shift_y:
                    cam["position"] = [float(v) for v in cam["position"]]
                    cam["distance"] = round(_nearest_corner(fp, cam["position"][0], cam["position"][1]), 2)
                    return cam
        D *= 1.03
    raise RuntimeError("no camera frames the building")


SEE_OVER = 0.3   # a street camera sees the building's foot this far over the ground on its way


def _street_camera(cid, fp, c, d, pts, eye, h, res=None):
    """Level camera at eye height (`eye(x, y)`: the ground there plus EXTERIOR_EYE) on direction d from the plan centre c. It stands back (the largest of 1.5 x the
    building's height, 1.2 x its width across the view and STREET_MIN_M from the nearest corner) and the lens, 24 to
    90 mm, frames the building; the lens shift centres it, so verticals stay vertical."""
    sx, sy = -d[1], d[0]
    across = np.ptp([x * sx + y * sy for x, y in fp.exterior.coords])
    need = max(STREET_HEIGHTS * h, STREET_WIDTHS * across, STREET_MIN_M)

    def make(D):
        x, y = c.x + d[0] * D, c.y + d[1] * D
        z = eye(x, y)
        return {"id": cid, "kind": "exterior", "room": None, "position": [x, y, z], "target": [c.x, c.y, z], "sensor": SENSOR,
                "clip": [0.3, 800.0]}
    return _fit(make, fp, c, d, need, pts, res, STREET_LENSES, MAX_SHIFT_Y)


def _street_sides(model: Model, streets) -> list[str]:
    """The street sides (up, down, left, right) of the brief: `site.streets`, else `site.street_side`, else down."""
    words = list(streets or []) or [w for w in re.split(r"[,/ +&]+", model.street_side or "") if w]
    sides = [w.lower() for w in words if w.lower() in STREET]
    return list(dict.fromkeys(sides)) or ["down"]


def _front_camera(cid, fp, d, pts, eye, h, res, min_distance):
    """Square-on view of the facade whose outward normal is d: stands on the normal through the middle of the facade
    (the middle of the footprint's extent along the facade), looks straight at it, level at eye height; the lens
    (70 to 90 mm) frames the whole building with 5 % margin, the lens shift centres it."""
    sx, sy = -d[1], d[0]
    tc = [x * sx + y * sy for x, y in fp.exterior.coords]
    m = fp.centroid
    shift = (min(tc) + max(tc)) / 2 - (m.x * sx + m.y * sy)
    m = Point(m.x + sx * shift, m.y + sy * shift)
    need = max(STREET_HEIGHTS * h, STREET_WIDTHS * np.ptp(tc), STREET_MIN_M, min_distance)

    def make(D):
        x, y = m.x + d[0] * D, m.y + d[1] * D
        z = eye(x, y)
        return {"id": cid, "kind": "exterior", "room": None, "position": [x, y, z], "target": [m.x, m.y, z], "sensor": SENSOR,
                "clip": [0.3, 800.0]}
    return _fit(make, fp, m, d, need, pts, res, FRONT_LENSES, MAX_SHIFT_Y, FRONT_FILL)


def exterior_cameras(model: Model, res=None, streets=None) -> list[dict]:
    """res: one fixed frame (an explicit --res), or None to follow each view's projected box. streets: the brief's
    `site.streets` (else the model's street_side) for the square-on views."""
    fp = model.footprint
    c = fp.centroid
    gl, top = model.ground_z, model.top_z
    h = top - gl
    s = STREET.get(model.street_side or "down", (0, -1))
    t = (-s[1], s[0])

    def norm(v):
        n = math.hypot(*v)
        return (v[0] / n, v[1] / n)

    def high(cid, d):
        def make(D):
            return {"id": cid, "kind": "exterior", "room": None, "position": [c.x + d[0] * D, c.y + d[1] * D, top + h / HIGH_ABOVE],
                    "target": [c.x, c.y, gl + h / 2], "sensor": SENSOR, "clip": [0.3, 800.0]}
        return _fit(make, fp, c, d, HIGH_HEIGHTS * h, bp, res, HIGH_LENSES)

    bp = _building_points(model)

    def eye(x, y):   # a camera stands on the ground of its own place. Where the ground on its way hides the building's foot (a
        at = getattr(model, "ground_at", None)   # retaining step on a slope), it stands just high enough to see that foot over it
        if not at:
            return model.ground_z + EXTERIOR_EYE
        way = []
        for k in range(41):
            px, py = x + (c.x - x) * k / 40, y + (c.y - y) * k / 40
            if fp.contains(Point(px, py)):
                break
            way.append((k, at(px, py)))
        (n, foot), z = way[-1], at(x, y) + EXTERIOR_EYE
        over = [(g - foot * k / n) / (1 - k / n) for k, g in way[:-1]] if n else []   # the eye height whose line to the foot clears each point
        return max([z] + [v + SEE_OVER for v in over if v + SEE_OVER > z])
    cams = [_street_camera("ext_street_l", fp, c, norm((s[0] + 0.9 * t[0], s[1] + 0.9 * t[1])), bp, eye, h, res),
            _street_camera("ext_street_r", fp, c, norm((s[0] - 0.9 * t[0], s[1] - 0.9 * t[1])), bp, eye, h, res),
            high("ext_high", norm((s[0] + 0.5 * t[0], s[1] + 0.5 * t[1])))]
    if getattr(model, "ground", None) is not None and not model.ground.flat:   # a sloped site: the far corner too, so the low side is seen
        cams.append(high("ext_high_2", norm((-s[0] - 0.5 * t[0], -s[1] - 0.5 * t[1]))))
    near = min(cam["distance"] for cam in cams[:2])
    for i, side in enumerate(_street_sides(model, streets)[:2]):
        cams.append(_front_camera("ext_front" if i == 0 else "ext_front_2", fp, STREET[side], bp, eye, h, res, near))
    return cams


def plan(model: Model, interior: list[str] = (), exterior: bool = False, res=None, streets=None) -> list[dict]:
    """res: an explicit (width, height) for every view, or None for the automatic frames. streets: `site.streets`."""
    cams = []
    for rid in interior:
        cams += interior_cameras(model, rid, res)
    if exterior:
        cams += exterior_cameras(model, res, streets)
    return cams
