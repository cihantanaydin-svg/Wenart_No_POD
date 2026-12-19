"""The inspector's reading of extras (read/extras.json, in elevation coordinates) as plan solids (brief["extras"]).
An item stands on the wall the elevation shows: its along range comes from the sheet x. Its depth comes from `depth` (its x range on
a neighbouring elevation: both faces are then measured, no wall needed) or else from the wall's depth plus `out` and `back` (or a
plain guess). Its outline is turned into the plan frame recipe.build maps with zero shift.
An item with `"plan": true` (a part the plan look found, inspect/plan.py) is a box drawn on a plan sheet: its outline is in that
sheet's drawing units and only moves by the stack shift of the storey whose plan the sheet is. A plan item of kind "void" is a place
the plan draws open to the sky that the model roofs over: an outline and no levels; the build opens the roof and the ceilings over it."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from wenart2.check.roof import _num, _plan_of, _ring, stack_shift
from wenart2.inspect.mapping import SideMap

BOX_BACK, LEAN_BACK, GABLE_MIN, POST_IN = 0.6, 1.5, 1.0, 0.1
PLAN_CLASSES = ("wall", "roof", "balcony", "stair")      # what a part from a plan may be made of


def _footprint(model, z0):
    """The footprint of the storey whose level range holds z0 (above all: the top one, below all: the lowest)."""
    fps = [s for s in sorted(model.storeys, key=lambda s: s["level"]) if s.get("footprint") is not None]
    return next((s["footprint"] for s in reversed(fps) if s["level"] <= z0 + 1e-6), fps[0]["footprint"]) if fps else None


def _square(m):
    """(t, n) of the side as the elevation draws it: t along the wall as the check fitted it, n square to t and outward.
    SideMap.n can follow the north arrow and lean away from the wall (30 degrees on real13): a rectangle laid out with
    it is a parallelogram in the plan."""
    t = np.asarray(m.t, float) / float(np.hypot(*m.t))
    n = np.array([t[1], -t[0]])
    return t, (n if float(n @ m.n) >= 0 else -n)


def _depth_range(brief, report, it, m, model):
    """(near, far, None) the world depths, square to the item's wall, of the item's `depth` x range on a neighbouring
    elevation, or (None, None, why)."""
    d = it.get("depth")
    if not d:
        return None, None, None
    ds = d.get("sheet") if isinstance(d, dict) else None
    sh = next((s for s in brief.get("sheets", []) if s["id"] == ds), None)
    listed = any(x.get("sheet") == ds for x in (brief.get("facade") or {}).get("sides", []))
    why = f"{it.get('id')}: depth sheet {ds} is not a fitted elevation with a zero level"
    if ds not in (report.get("sides") or {}) or sh is None or sh.get("zero_y") is None or not listed or len(d.get("x") or []) != 2:
        return None, None, why
    md = SideMap(brief, {"facade": report}, ds, model.origin)
    td, n = _square(md)[0], _square(m)[1]
    if abs(float(td @ n)) < 0.7:
        return None, None, f"{it.get('id')}: depth sheet {ds} is not a neighbouring side of {it.get('sheet')}"
    al = md.sheet_to_side(np.array([float(x) for x in d["x"]]), md.zero_y)[0]
    d0, d1 = sorted(float(v) for v in (al + float(md.anchor @ td)) * float(td @ n))   # the neighbour's along axis is this wall's depth axis
    if d1 - d0 < 0.05:
        return None, None, f"{it.get('id')}: depth range on {ds} is empty"
    return d0, d1, None


def _one(brief, report, it, model):
    sheet = it.get("sheet")
    info = (report.get("sides") or {}).get(sheet)
    sh = next((s for s in brief.get("sheets", []) if s["id"] == sheet), None)
    if not info or sh is None or sh.get("zero_y") is None:
        return None, f"{it.get('id')}: sheet {sheet} is not a fitted elevation with a zero level"
    fp = _footprint(model, min(it["levels"]))
    if fp is None:
        return None, f"{it.get('id')}: no storey footprint"
    m = SideMap(brief, {"facade": report}, sheet, model.origin)
    a0, a1 = sorted(float(m.sheet_to_side(x, sh["zero_y"])[0]) for x in it["x"])
    pts = np.array(fp.exterior.coords)[:-1]
    along = np.array([float(m.world_to_side(x, y, 0)[0]) for x, y in pts])
    kind = it["kind"]
    t, n = _square(m)
    d0, d1, note = _depth_range(brief, report, it, m, model)
    if d0 is not None:
        df, back = d1, d1 - d0
    else:
        dep = pts @ n
        inside = (along >= a0) & (along <= a1)
        dw = float((dep[inside] if inside.any() else dep).max())
        out = float(it.get("out") or 0.0)
        df = dw + out
        back = it.get("back")
        if back is None:
            c = fp.centroid
            back = {"box": out if out > 0 else BOX_BACK, "lean_to": out if out > 0 else LEAN_BACK, "hip": out if out > 0 else LEAN_BACK,
                    "gable": max(GABLE_MIN, df - float(np.array([c.x, c.y]) @ n))}[kind]
    corner = lambda al, d: (al + float(m.anchor @ t)) * t + d * n  # noqa: E731
    to_plan = lambda p: [round(float(v), 3) for v in (p + np.array(model.origin)) / m.unit_m]  # noqa: E731
    ring = [corner(a0, df), corner(a1, df), corner(a1, df - back), corner(a0, df - back)]
    z0, z1 = sorted(float(z) for z in it["levels"])
    r = {"id": it["id"], "kind": kind, "outline": [to_plan(p) for p in ring], "z0": z0, "z1": z1,
         "cls": it.get("cls") or ("wall" if kind == "box" else "roof")}
    if kind != "box":
        r["axis"] = [round(float(v), 4) for v in n]
    posts = int(it.get("posts") or 0)
    if posts:
        ina = min(POST_IN, (a1 - a0) / 2)
        front = [(a0 + ina, df - POST_IN), (a1 - ina, df - POST_IN)]
        if posts == 1:
            ca = float(m.world_to_side(fp.centroid.x, fp.centroid.y, 0)[0])
            front = [max(front, key=lambda q: abs(q[0] - ca))]
        r["posts"] = [to_plan(corner(*q)) for q in front]
    for k in ("what", "sheet", "ev", "conf"):
        if it.get(k) is not None:
            r[k] = it[k]
    r["by"] = it.get("by") or "model"
    return r, note


def _from_plan(brief, it):
    """(extra, None) of an item placed by its outline on a plan sheet, or (None, why)."""
    id_, sheet = it.get("id"), it.get("sheet")
    on = [s for s in sorted(brief.get("storeys", []), key=lambda s: s["level"]) if _plan_of(brief, s).get("sheet") == sheet]
    if not on:
        return None, f"{id_}: sheet {sheet} is the plan of no storey"
    kind = it.get("kind") or "box"
    if kind not in ("box", "void"):
        return None, f"{id_}: a part from a plan is a box or a void, not {kind}"
    if kind == "void":
        ring, why = _ring(it.get("outline"), stack_shift(brief, on[0]))
        if ring is None:
            return None, f"{id_}: {why}"
        r = {"id": id_, "kind": "void", "outline": [[round(float(v), 3) for v in q] for q in ring], "plan": True}
        return _keep(r, it), None
    cls = it.get("cls") or "wall"
    if cls not in PLAN_CLASSES:
        return None, f"{id_}: class {cls} is not one of {', '.join(PLAN_CLASSES)}"
    if not (_num(it.get("z0")) and _num(it.get("z1"))) or it["z1"] <= it["z0"]:
        return None, f"{id_}: z1 must be above z0"
    ring, why = _ring(it.get("outline"), stack_shift(brief, on[0]))
    if ring is None:
        return None, f"{id_}: {why}"
    r = {"id": id_, "kind": "box", "outline": [[round(float(v), 3) for v in q] for q in ring], "z0": float(it["z0"]),
         "z1": float(it["z1"]), "cls": cls, "plan": True}
    return _keep(r, it), None


def _keep(r, it):
    """The extra `r` with the item's words, sheet, evidence and confidence."""
    for k in ("what", "sheet", "ev", "conf"):
        if it.get(k) is not None:
            r[k] = it[k]
    r["by"] = it.get("by") or "model"
    return r


def convert(brief, check_facade_report, read_dir):
    """(extras, notes): the plan solids of read/extras.json. No file: nothing."""
    f = Path(read_dir) / "extras.json"
    if not f.exists():
        return [], []
    items = [i for i in json.loads(f.read_text(encoding="utf-8")).get("extras", []) if not i.get("dropped")]
    if not items:
        return [], []
    from wenart2.build import recipe
    model = recipe.build(brief) if any(not i.get("plan") for i in items) else None
    out, notes = [], []
    for it in items:
        r, note = _from_plan(brief, it) if it.get("plan") else _one(brief, check_facade_report, it, model)
        if r:
            out.append(r)
        if note:
            notes.append(note)
    return out, notes
