"""The inspector's reading of extras (read/extras.json, in elevation coordinates) as plan solids (brief["extras"]).
An item stands on the wall the elevation shows: its along range comes from the sheet x, its front face is the wall's depth plus `out`,
its back is `back` (or a plain guess), and its outline is turned into the plan frame recipe.build maps with zero shift."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from wenart2.inspect.mapping import SideMap

BOX_BACK, LEAN_BACK, GABLE_MIN, POST_IN = 0.6, 1.5, 1.0, 0.1


def _footprint(model, z0):
    """The footprint of the storey whose level range holds z0 (above all: the top one, below all: the lowest)."""
    fps = [s for s in sorted(model.storeys, key=lambda s: s["level"]) if s.get("footprint") is not None]
    return next((s["footprint"] for s in reversed(fps) if s["level"] <= z0 + 1e-6), fps[0]["footprint"]) if fps else None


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
    depth = m.depth(pts[:, 0], pts[:, 1])
    inside = (along >= a0) & (along <= a1)
    dw = float((depth[inside] if inside.any() else depth).max())
    out = float(it.get("out") or 0.0)
    df, kind = dw + out, it["kind"]
    back = it.get("back")
    if back is None:
        c = fp.centroid
        back = {"box": out if out > 0 else BOX_BACK, "lean_to": out if out > 0 else LEAN_BACK,
                "gable": max(GABLE_MIN, df - float(m.depth(c.x, c.y)))}[kind]
    corner = lambda al, d: np.array([float(v) for v in m.side_to_world_xy(al, d)])  # noqa: E731
    to_plan = lambda p: [round(float(v), 3) for v in (p + np.array(model.origin)) / m.unit_m]  # noqa: E731
    ring = [corner(a0, df), corner(a1, df), corner(a1, df - back), corner(a0, df - back)]
    z0, z1 = sorted(float(z) for z in it["levels"])
    r = {"id": it["id"], "kind": kind, "outline": [to_plan(p) for p in ring], "z0": z0, "z1": z1,
         "cls": it.get("cls") or ("wall" if kind == "box" else "roof")}
    if kind != "box":
        r["axis"] = [round(float(v), 4) for v in m.n]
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
    return r, None


def convert(brief, check_facade_report, read_dir):
    """(extras, notes): the plan solids of read/extras.json. No file: nothing."""
    f = Path(read_dir) / "extras.json"
    if not f.exists():
        return [], []
    items = [i for i in json.loads(f.read_text(encoding="utf-8")).get("extras", []) if not i.get("dropped")]
    if not items:
        return [], []
    from wenart2.build import recipe
    model = recipe.build(brief)
    out, notes = [], []
    for it in items:
        r, note = _one(brief, check_facade_report, it, model)
        if r:
            out.append(r)
        else:
            notes.append(note)
    return out, notes
