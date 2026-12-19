"""One elevation sheet <-> the built model, for one side of the building.

Three frames meet here.
  sheet      the elevation sheet's drawing units (x right, y up); heights are (y - zero_y) * unit_m
  side       `along` = metres along the wall from the storey anchor, in direction t (the plan direction check.facade used),
             and `height` = metres above level 0.00 (the model's z)
  world      the built model's metres: (drawing + anchor shift) * unit_m - origin (wenart2/build/recipe.py)
check.json gives, per elevation sheet, the plan side and the fit  elevation position = s * along + c  (metres, where the
elevation position is sheet x * unit_m, see wenart2/check/facade.py `fit`). All storeys share one anchor in the world.
"""
from __future__ import annotations

import math

import numpy as np

from wenart2.check import facade as fac


def world_anchor(brief, origin):
    """World metres of the storeys' common anchor point: the first anchor by level, as recipe.build shifts every plan onto it.
    Without any anchor the plan position of check.facade is measured from the drawing's (0, 0)."""
    u = float(brief["unit_m"])
    storeys = sorted(brief["storeys"], key=lambda s: s["level"])
    by = {s["name"]: s for s in storeys}

    def plan_of(s, seen=()):
        if s.get("like") and s["like"] in by and s["name"] not in seen:
            return plan_of(by[s["like"]], seen + (s["name"],))
        return s

    ref = next((a for a in (plan_of(s).get("anchor") for s in storeys) if a), None)
    at = ref["at"] if ref else (0.0, 0.0)
    return np.array([at[0] * u - origin[0], at[1] * u - origin[1]])


def wall_directions(brief, sheet_side, plan_side):
    """(outward normal n, direction along the wall t) of the wall an elevation shows. t is as check.facade used it; n is
    square to t. (It used to follow the north arrow: a side elevation then counted as facing the street camera, and its
    words went into that view's prompt.)"""
    n, why = fac.side_normal(sheet_side["side"], brief.get("site") or {})
    if n is not None:
        nm = min(fac.AXES, key=lambda k: -(fac.AXES[k][0] * n[0] + fac.AXES[k][1] * n[1]))
        n = np.array(n if plan_side == nm else fac.AXES[plan_side], float)
    else:
        n = np.array(fac.AXES[plan_side], float)
    t0 = np.array([-n[1], n[0]])
    storeys = brief.get("storeys", [])
    tsum = np.zeros(2)
    for si in sorted(set(fac._sources(storeys))):
        ring = storeys[si].get("outline") or []
        if len(ring) < 3:
            continue
        for a, b, en in fac._edges(ring):
            if np.dot(en, n) >= abs(en[0] * n[1] - en[1] * n[0]):
                d = b - a
                tsum += d if np.dot(d, t0) >= 0 else -d
    t = tsum / np.hypot(*tsum) if np.hypot(*tsum) > 0 else t0
    square = np.array([t[1], -t[0]])            # an elevation is drawn square to its wall: the view runs across t, whatever the
    return (square if float(square @ n) >= 0 else -square), t      # north arrow says (it leans 30 degrees on real13, 27 on real07)


class SideMap:
    """Sheet (x, y), side (along, height) and world (x, y, z) of one elevation sheet. All methods take numbers or arrays."""

    def __init__(self, brief, check, sheet, origin=None):
        self.sheet = sheet
        self.unit_m = float(brief["unit_m"])
        sh = next(x for x in brief["sheets"] if x["id"] == sheet)
        side = next(x for x in (brief.get("facade") or {}).get("sides", []) if x["sheet"] == sheet)
        info = check["facade"]["sides"][sheet]
        self.region = sh.get("region")
        self.zero_y = float(sh["zero_y"])
        self.title_side, self.plan_side = side["side"], info["plan_side"]
        self.s, self.c = float(info["direction"]), float(info["offset_m"])
        self.ground = float((brief.get("site") or {}).get("ground_level") or 0.0)
        if origin is None:
            from wenart2.build import recipe
            origin = recipe.build(brief).origin
        self.origin = tuple(origin)
        self.anchor = world_anchor(brief, origin)
        self.n, self.t = wall_directions(brief, side, self.plan_side)

    # sheet <-> side
    def sheet_to_side(self, x, y):
        """(along, height) in metres of a point of the sheet."""
        return self.s * (np.asarray(x) * self.unit_m - self.c), (np.asarray(y) - self.zero_y) * self.unit_m

    def side_to_sheet(self, along, height):
        return (self.s * np.asarray(along) + self.c) / self.unit_m, self.zero_y + np.asarray(height) / self.unit_m

    # world <-> side
    def world_to_side(self, x, y, z):
        """(along, height) of world points, and `depth` (metres toward the viewer, along the outward normal)."""
        px, py = np.asarray(x) - self.anchor[0], np.asarray(y) - self.anchor[1]
        return px * self.t[0] + py * self.t[1], np.asarray(z)

    def depth(self, x, y):
        return np.asarray(x) * self.n[0] + np.asarray(y) * self.n[1]

    def side_to_world_xy(self, along, depth=0.0):
        """World (x, y) of a side position at the given depth (a point on the wall plane for depth = world depth of the wall)."""
        along, depth = np.asarray(along, float), np.asarray(depth, float)
        # solve  p.t = along + anchor.t,  p.n = depth   (t and n are orthonormal up to the turned-wall averaging)
        a = np.array([self.t, self.n])
        rhs = np.stack([along + self.anchor @ self.t, depth])
        sol = np.linalg.solve(a, rhs.reshape(2, -1)).reshape((2,) + rhs.shape[1:])
        return sol[0], sol[1]

    # world <-> the elevation's own metre axis (what the sheet draws: x * unit_m)
    def world_to_elev(self, x, y, z):
        """(X, height): X = s * along + c, the sheet's x in metres; the frame of every picture of this side."""
        along, h = self.world_to_side(x, y, z)
        return self.s * along + self.c, h

    def sheet_to_elev(self, x, y):
        return np.asarray(x) * self.unit_m, (np.asarray(y) - self.zero_y) * self.unit_m

    def as_json(self):
        return {"sheet": self.sheet, "title_side": self.title_side, "plan_side": self.plan_side, "direction": self.s,
                "offset_m": self.c, "normal": [round(float(v), 4) for v in self.n], "along_dir": [round(float(v), 4) for v in self.t],
                "zero_y": self.zero_y, "unit_m": self.unit_m, "ground_level": self.ground,
                "anchor_world": [round(float(v), 3) for v in self.anchor], "origin": [round(float(v), 3) for v in self.origin]}


def opening_parts(prisms):
    """{"<storey>:<opening id>": (along-free xy points (k,2), z0, z1)} of the frame, glass and door parts of the built model."""
    out = {}
    for p in prisms:
        if p["cls"] not in ("frame", "glass", "door") or ":" not in str(p["id"]):
            continue
        pts = np.array(p["mesh"]["verts"], float)[:, :2] if p.get("mesh") else np.array(p["ext"], float)
        o = out.setdefault(p["id"], [[], math.inf, -math.inf])
        o[0].append(pts)
        o[1], o[2] = min(o[1], p["z0"]), max(o[2], p["z1"])
    return {k: (np.vstack(v[0]), v[1], v[2]) for k, v in out.items()}
