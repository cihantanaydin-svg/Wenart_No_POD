"""Cameras from a recipe Model (pure Python + shapely).

Interior: 1 or 2 per room, eye about 1.5 m, wide lens, from a corner far from the windows looking across the room
toward them. Exterior: two street-level three-quarter views from the street-side corners and one high view.
Camera = {id, kind, room, position, target, lens, sensor, clip}. Metres, centred plan, absolute z.
"""
from __future__ import annotations

import math

from shapely.geometry import LineString, Point

from wenart2.build.recipe import Model

SENSOR = 36.0           # mm, horizontal; the frame is 3:2
INTERIOR_LENS = 18.0    # wide: 90 degrees across
EXTERIOR_LENS = 24.0
EYE = 1.5               # v1 used 1.4 m with 24 mm; 1.5 m here (the brief's number)
EXTERIOR_EYE = 1.6
TWO_VIEWS_AREA = 15.0   # m2: a room this big gets a second camera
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


def project(cam, p):
    """(x, y, depth) of a world point in the camera's normalised frame: x, y in [-1, 1] inside the picture."""
    f, r, u = _basis(cam["position"], cam["target"])
    v = [p[i] - cam["position"][i] for i in range(3)]
    z = sum(v[i] * f[i] for i in range(3))
    if z <= 1e-6:
        return None
    th, tv = (math.tan(a / 2) for a in fov(cam["lens"]))
    return sum(v[i] * r[i] for i in range(3)) / z / th, sum(v[i] * u[i] for i in range(3)) / z / tv, z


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


def _candidates(g):
    for d in (0.45, 0.25, 0.1):
        safe = g.buffer(-d, join_style=2)
        if not safe.is_empty:
            break
    else:
        return [g.representative_point().coords[0]]
    pts = []
    for part in (safe.geoms if hasattr(safe, "geoms") else [safe]):
        c = list(part.exterior.coords)[:-1]
        pts += c + [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in zip(c, c[1:] + c[:1])]
    return pts


def interior_cameras(model: Model, room_id: str) -> list[dict]:
    room = next((r for r in model.rooms if r["id"] == room_id), None)
    if room is None:
        raise KeyError(f"no room {room_id!r} in the model")
    g = room["polygon"]
    eye = room["z"] + min(EYE, 0.6 * room["height"])
    wins = room_windows(model, room)
    if wins:
        cx = sum(w["mid"][0] for w in wins) / len(wins)
        cy = sum(w["mid"][1] for w in wins) / len(wins)
        targets = [(cx, cy)] + [w["mid"] for w in wins]
    else:
        targets = [g.centroid.coords[0]]

    def make(cid, pos, tgt):
        return {"id": cid, "kind": "interior", "room": room_id, "position": [pos[0], pos[1], eye],
                "target": [tgt[0], tgt[1], eye], "lens": INTERIOR_LENS, "sensor": SENSOR, "clip": [0.05, 200.0]}

    scored = []
    for c in _candidates(g):
        for t in targets:
            dist = math.hypot(t[0] - c[0], t[1] - c[1])
            if dist < 0.3:
                continue
            cam = make("x", c, t)
            n = len(sees_window(cam, room, wins)) if wins else 0
            scored.append((n * 10 + min(dist, 8.0) - (3 if dist < 1.5 else 0), cam))
    if not scored:
        p = g.representative_point().coords[0]
        return [make(f"{room_id}_a", p, (p[0] + 1, p[1]))]
    scored.sort(key=lambda s: -s[0])
    first = scored[0][1]
    first["id"] = f"{room_id}_a"
    cams = [first]
    if room["polygon"].area >= TWO_VIEWS_AREA:
        a0 = _yaw(first)
        for _, cam in scored:
            far = math.dist(cam["position"][:2], first["position"][:2]) >= 1.5
            dyaw = abs((_yaw(cam) - a0 + math.pi) % (2 * math.pi) - math.pi)
            if far and dyaw >= math.radians(40) and (not wins or sees_window(cam, room, wins)):
                cam["id"] = f"{room_id}_b"
                cams.append(cam)
                break
    return cams


def _yaw(cam):
    return math.atan2(cam["target"][1] - cam["position"][1], cam["target"][0] - cam["position"][0])


# ------------------------------------------------------------------ exterior

def _fits(cam, pts, margin=0.88):
    for p in pts:
        pr = project(cam, p)
        if pr is None or abs(pr[0]) > margin or abs(pr[1]) > margin:
            return False
    return True


def exterior_cameras(model: Model) -> list[dict]:
    fp = model.footprint
    c = fp.centroid
    gl, top = model.ground_z, model.top_z
    h = top - gl
    corners = list(fp.exterior.coords)[:-1]
    pts = [(x, y, z) for x, y in corners for z in (gl, top + 1.0)]
    s = STREET.get(model.street_side or "down", (0, -1))
    t = (-s[1], s[0])
    tgt = [c.x, c.y, gl + min(0.45 * h, 6.0)]

    def norm(v):
        n = math.hypot(*v)
        return (v[0] / n, v[1] / n)

    def place(cid, d, elev_deg):
        el = math.radians(elev_deg)
        D = 8.0
        while D < 400:
            if elev_deg == 0:
                pos = [c.x + d[0] * D, c.y + d[1] * D, gl + EXTERIOR_EYE]
            else:
                pos = [c.x + d[0] * D * math.cos(el), c.y + d[1] * D * math.cos(el), tgt[2] + D * math.sin(el)]
            cam = {"id": cid, "kind": "exterior", "room": None, "position": pos, "target": list(tgt),
                   "lens": EXTERIOR_LENS, "sensor": SENSOR, "clip": [0.3, 800.0]}
            if _fits(cam, pts):
                return cam
            D *= 1.06
        return cam

    return [place("ext_street_l", norm((s[0] + 0.9 * t[0], s[1] + 0.9 * t[1])), 0),
            place("ext_street_r", norm((s[0] - 0.9 * t[0], s[1] - 0.9 * t[1])), 0),
            place("ext_high", norm((s[0] + 0.5 * t[0], s[1] + 0.5 * t[1])), 35)]


def plan(model: Model, interior: list[str] = (), exterior: bool = False) -> list[dict]:
    cams = []
    for rid in interior:
        cams += interior_cameras(model, rid)
    if exterior:
        cams += exterior_cameras(model)
    return cams
