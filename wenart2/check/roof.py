"""The reader's roof planes (read/roof_planes.json, prompt_roof.md) as brief["roof"]["planes"] and ["flats"], in the plan
coordinates of one storey (`planes_storey`). The build makes the roof of them (recipe.py); a gate keeps them only when the
model then matches the elevations better (inspect/roof.py). Extras that the planes now stand for leave the brief."""
from __future__ import annotations

import json
import math
from pathlib import Path

from shapely.geometry import Polygon
from shapely.ops import unary_union

from wenart2.build.recipe import plane_levels as _levels

FLAT_KINDS = ("tower", "flat_roof", "terrace")
COVER_MIN = 0.5        # the planes and flats cover at least this share of the storey's footprint, else they are not over the building
REPLACE_MIN = 0.6      # an extra this much inside the planes (or a tower) is the same part drawn twice: the extra goes
DORMER_ALONG = 0.7     # a gable or hip part whose ridge runs this much along the fall of the plane under it (cosine) is a dormer on it
UNLEVELLED_OVER = 0.5  # a plane with neither low nor high is kept only when this share of it lies over the storey's footprint
LEVEL_PAD = 0.5        # m: how far a plane's level range is grown when it is compared with an extra's


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _pt(q):
    return isinstance(q, (list, tuple)) and len(q) == 2 and all(_num(v) for v in q)


def _ev(ev, sheet):
    """Only what the brief's `ev` allows."""
    ev = ev if isinstance(ev, dict) else {}
    out = {}
    if isinstance(ev.get("sheet") or sheet, str):
        out["sheet"] = ev.get("sheet") if isinstance(ev.get("sheet"), str) else sheet
    if isinstance(ev.get("handles"), list):
        out["handles"] = [str(h) for h in ev["handles"]]
    if isinstance(ev.get("text"), str):
        out["text"] = ev["text"]
    return out


def _conf(v):
    return min(max(float(v), 0.0), 1.0) if _num(v) else 0.5


def _ring(outline, shift):
    """(moved outline, polygon) or (None, why)."""
    if not isinstance(outline, list) or len(outline) < 3 or not all(_pt(q) for q in outline):
        return None, "an outline of fewer than 3 points"
    ring = [[q[0] + shift[0], q[1] + shift[1]] for q in outline]
    poly = Polygon(ring).buffer(0)
    if poly.is_empty or poly.area <= 0:
        return None, "an outline without area"
    return ring, poly


def _plan_of(brief, s):
    byname, seen = {x["name"]: x for x in brief.get("storeys", [])}, set()
    while s.get("like") in byname and s["name"] not in seen:
        seen.add(s["name"])
        s = byname[s["like"]]
    return s


def footprint(brief, s):
    """The storey's footprint in its own plan's drawing units: its outline, else the union of its rooms."""
    p = _plan_of(brief, s)
    if p.get("outline"):
        return Polygon(p["outline"]).buffer(0)
    rooms = [Polygon(r["outline"]).buffer(0) for r in p.get("rooms") or [] if len(r.get("outline") or []) >= 3]
    return unary_union(rooms) if rooms else None


def stack_shift(brief, s):
    """Drawing units that bring this storey's plan into the frame the set is stacked on (the build's `shift`)."""
    storeys = sorted(brief.get("storeys", []), key=lambda x: x["level"])
    ref = next((a for a in (_plan_of(brief, x).get("anchor") for x in storeys) if a), None)
    a = _plan_of(brief, s).get("anchor")
    return (ref["at"][0] - a["at"][0], ref["at"][1] - a["at"][1]) if ref and a else (0.0, 0.0)


def ceiling(brief):
    top = max(brief.get("storeys", []), key=lambda s: s["level"])
    return top["level"] + top["height"]


def run_m(plane, unit_m):
    """The plane's extent along its fall, in metres."""
    f = plane["fall"]
    ts = [(q[0] * f[0] + q[1] * f[1]) * unit_m for q in plane["outline"]]
    return max(ts) - min(ts)


def plane_levels(plane, roof, ceil, unit_m):
    """(low, high, why) in metres as the build makes them (recipe.plane_levels); a plane without `high` stops at the roof's top."""
    run = run_m(plane, unit_m)
    low, slope, why = _levels(plane, roof, ceil, run)
    if why:
        return None, None, why
    high = plane["high"] if plane.get("high") is not None else low + slope * run
    return low, (min(high, roof["top"]) if plane.get("high") is None and roof.get("top") is not None else high), None


def _plane(p, k, shift, sheet, roof, ceil, unit_m):
    pid = str(p.get("id") or f"p{k}")
    ring, poly = _ring(p.get("outline"), shift)
    if ring is None:
        return None, f"plane {pid}: {poly}; left out"
    fall = p.get("fall")
    if not (isinstance(fall, list) and len(fall) == 2 and all(_pt(q) for q in fall)):
        return None, f"plane {pid}: no fall of two points; left out"
    dx, dy = fall[1][0] - fall[0][0], fall[1][1] - fall[0][1]
    n = math.hypot(dx, dy)
    if n < 1e-9:
        return None, f"plane {pid}: the fall's two points are one; left out"
    slope = p.get("slope_pct")
    low, high = (p.get(k_) if _num(p.get(k_)) else None for k_ in ("low", "high"))
    item = {"id": pid, "outline": ring, "fall": [dx / n, dy / n],
            "pitch": math.degrees(math.atan(slope / 100)) if _num(slope) and slope > 0 else None,
            "low": low, "high": high, "ev": _ev(p.get("ev"), sheet), "conf": _conf(p.get("conf")), "by": "model"}
    why = plane_levels(item, roof, ceil, unit_m)[2]
    return (None, f"plane {pid}: {why}; left out") if why else (item, None)


def _flat(f, k, shift, sheet):
    fid = str(f.get("id") or f"t{k}")
    if f.get("kind") not in FLAT_KINDS:
        return None, f"flat {fid}: the kind {f.get('kind')!r} is not one of {', '.join(FLAT_KINDS)}; left out"
    ring, poly = _ring(f.get("outline"), shift)
    if ring is None:
        return None, f"flat {fid}: {poly}; left out"
    if not _num(f.get("level")):
        return None, f"flat {fid}: no level; left out"
    return {"id": fid, "kind": f["kind"], "outline": ring, "level": f["level"], "ev": _ev(f.get("ev"), sheet),
            "conf": _conf(f.get("conf")), "by": "model"}, None


def convert(brief, read_dir) -> list[str]:
    """Writes the planes and flats of read/roof_planes.json into brief["roof"] (in place); returns the notes. No file, an answer
    the gate dropped, or no valid plane or flat: nothing changes."""
    f = Path(read_dir) / "roof_planes.json"
    if not f.is_file():
        return []
    data = json.loads(f.read_text(encoding="utf-8"))
    if data.get("dropped"):
        return [f"roof planes dropped by the gate ({data.get('dropped_why', '')}); left out"]
    storeys = brief.get("storeys") or []
    if not storeys:
        return ["no storeys: roof planes left out"]
    byname = {s["name"]: s for s in storeys}
    a, sheet = data.get("anchor"), data.get("sheet") if isinstance(data.get("sheet"), str) else None
    if a:
        if a.get("storey") not in byname:
            return [f"roof planes: the anchor's storey {a.get('storey')!r} is not a storey of the brief; left out"]
        if not (_pt(a.get("at")) and _pt(a.get("same_as"))):
            return ["roof planes: the anchor needs `at` and `same_as`, two points; left out"]
        shift, storey = (a["same_as"][0] - a["at"][0], a["same_as"][1] - a["at"][1]), a["storey"]
    elif any(_plan_of(brief, s).get("anchor") for s in storeys):
        return ["roof planes: no anchor, and the brief's storeys have anchors; left out"]
    else:
        shift, storey = (0.0, 0.0), max(storeys, key=lambda s: s["level"])["name"]
    fp = footprint(brief, byname[storey])
    if fp is None or fp.is_empty:
        return [f"roof planes: storey {storey} has no footprint to lay them on; left out"]
    notes, planes, flats = [], [], []
    roof, ceil, u = brief.get("roof") or {}, ceiling(brief), float(brief["unit_m"])
    for k, p in enumerate(data.get("planes") or []):
        item, note = _plane(p, k, shift, sheet, roof, ceil, u)
        if item and item["low"] is None and item["high"] is None:   # a lower roof without a level must not sit at the main eaves
            g = Polygon(item["outline"]).buffer(0)
            if g.intersection(fp).area < UNLEVELLED_OVER * g.area:
                item, note = None, f"plane {item['id']}: no level and not over the top storey: left out"
        notes += [note] if note else []
        planes += [item] if item else []
    for k, x in enumerate(data.get("flat") or []):
        item, note = _flat(x, k, shift, sheet)
        notes += [note] if note else []
        flats += [item] if item else []
    if not planes and not flats:
        return notes + ["roof planes: no valid plane or flat; nothing changed"]
    cover = unary_union([Polygon(x["outline"]).buffer(0) for x in planes + flats]).intersection(fp).area / fp.area
    if planes and cover < COVER_MIN:           # flats alone are parts cut out of a roof of one form: they need not cover it
        return notes + [f"roof planes: they cover {cover:.0%} of storey {storey}'s footprint, under {COVER_MIN:.0%}: "
                        "not over the building; left out"]
    if not brief.get("roof"):
        brief["roof"] = {"form": "flat", "ev": {"sheet": sheet, "text": "made for the roof plan's planes"} if sheet else
                         {"text": "made for the roof plan's planes"}, "conf": 0.5, "by": "model"}
    brief["roof"].update(planes=planes, flats=flats, planes_storey=storey)
    return notes + [f"roof planes: {len(planes)} planes and {len(flats)} flats on storey {storey} ({cover:.0%} of its footprint)"]


def _dormer(x, poly, falls) -> bool:
    """Is this gable or hip part a dormer standing on a plane? Its ridge (`axis`) then runs along that plane's fall; a part the
    planes stand for (a cross gable read again as two planes) has its planes falling to both sides, across its ridge."""
    ax = x.get("axis")
    if x["kind"] not in ("gable", "hip") or not ax or math.hypot(*ax) < 1e-9 or not falls:
        return False
    g, f = max(falls, key=lambda gf: gf[0].intersection(poly).area)
    n = math.hypot(*f)
    return n > 1e-9 and g.intersection(poly).area > 0 and abs(ax[0] * f[0] + ax[1] * f[1]) / (math.hypot(*ax) * n) >= DORMER_ALONG


def replace_extras(brief) -> tuple[list[dict], list[str]]:
    """Takes out of brief["extras"] every extra the roof's planes or towers now stand for; returns (the extras taken, notes).
    A roof-class extra goes when REPLACE_MIN of its footprint lies in the planes whose level range (LEVEL_PAD grown) meets its
    z0..z1; a wall-class box goes when REPLACE_MIN of it lies in a tower whose level is within LEVEL_PAD of its top or above and
    it rises more than LEVEL_PAD above the top storey's ceiling (it is the tower; a column far below the tower stays)."""
    roof = brief.get("roof") or {}
    extras = brief.get("extras") or []
    if not extras or not (roof.get("planes") or roof.get("flats")):
        return [], []
    s = next(x for x in brief["storeys"] if x["name"] == roof["planes_storey"])
    dx, dy = stack_shift(brief, s)            # extras are in the stacked frame, the planes in the storey's own
    moved = lambda ring: Polygon([(q[0] + dx, q[1] + dy) for q in ring]).buffer(0)   # noqa: E731
    ceil, u = ceiling(brief), float(brief["unit_m"])
    planes = [(moved(p["outline"]), *plane_levels(p, roof, ceil, u)[:2]) for p in roof.get("planes") or []]
    falls = [(moved(p["outline"]), p["fall"]) for p in roof.get("planes") or []]
    towers = [(moved(t["outline"]), t["level"]) for t in roof.get("flats") or [] if t["kind"] == "tower"]
    gone, keep, notes = [], [], []
    for x in extras:
        if x["kind"] == "void":               # an opening in the roof, not a part the planes could stand for
            keep.append(x)
            continue
        poly = Polygon(x["outline"]).buffer(0) if len(x["outline"]) >= 3 else Polygon()
        cls = x.get("cls") or ("wall" if x["kind"] == "box" else "roof")
        if cls == "roof":
            over = [g for g, lo, hi in planes if x["z0"] <= hi + LEVEL_PAD and x["z1"] >= lo - LEVEL_PAD]
        else:
            over = [g for g, lv in towers if x["kind"] == "box" and lv >= x["z1"] - LEVEL_PAD and x["z1"] > ceil + LEVEL_PAD]
        share = unary_union(over).intersection(poly).area / poly.area if over and poly.area > 0 else 0.0
        if share >= REPLACE_MIN and _dormer(x, poly, falls):
            keep.append(x)
            notes.append(f"extra {x['id']}: its ridge runs along the fall of the plane under it: a dormer on the roof, kept")
        elif share >= REPLACE_MIN:
            gone.append(x)
            notes.append(f"extra {x['id']}: replaced by the roof plan's planes")
        else:
            keep.append(x)
    if gone:
        if keep:
            brief["extras"] = keep
        else:
            del brief["extras"]
    return gone, notes
