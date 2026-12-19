"""The reader's ground (read/ground.json, prompt_ground.md) as brief["site"]["ground"]: points right outside the building with
the finished ground's level against 0.00. Each point is given on a plan sheet; here it gets the storey read from that sheet
(the lowest, when a sheet carries several). The build lays a sloped ground through the points (wenart2/build/recipe.py)."""
from __future__ import annotations

import json
from pathlib import Path

from wenart2.check.roof import _conf, _ev, _num, _pt

FAR_M = 15.0     # a ground level this far from every storey's level is a misreading


def convert(brief, read_dir) -> list[str]:
    """brief["site"]["ground"] from read_dir/ground.json (nothing when there is no such file or no good point). -> notes."""
    f = Path(read_dir) / "ground.json"
    if not f.is_file():
        return []
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except ValueError as e:
        return [f"ground.json is no JSON ({e}); no ground"]
    if not isinstance(data, dict):
        return ["ground.json is not an object; no ground"]
    by_sheet = {}
    for st in sorted(brief.get("storeys", []), key=lambda s: s["level"]):
        if st.get("sheet"):
            by_sheet.setdefault(st["sheet"], st)
    levels = [float(s["level"]) for s in brief.get("storeys", [])]
    out, notes = [], []
    for k, p in enumerate(data.get("points") or []):
        if not isinstance(p, dict):
            notes.append(f"ground point {k}: not an object; left out")
            continue
        st = by_sheet.get(p.get("sheet"))
        if st is None:
            notes.append(f"ground point {k}: sheet {p.get('sheet')!r} is no storey's sheet; left out")
            continue
        if not _pt(p.get("at")):
            notes.append(f"ground point {k}: no plan point `at`; left out")
            continue
        if not _num(p.get("level")):
            notes.append(f"ground point {k}: no level; left out")
            continue
        if levels and min(abs(p["level"] - v) for v in levels) > FAR_M:
            notes.append(f"ground point {k}: level {p['level']} is more than {FAR_M:g} m from every storey's level; left out")
            continue
        out.append({"at": [float(p["at"][0]), float(p["at"][1])], "storey": st["name"], "level": float(p["level"]),
                    "ev": _ev(p.get("ev"), p.get("sheet")), "conf": _conf(p.get("conf")), "by": "model"})
    if _num(data.get("zero")):
        notes.append(f"the site plan's 0.00 is at {data['zero']}")
    for x in data.get("unread") or []:
        notes.append(f"unread: {x}")
    if out:
        brief.setdefault("site", {"ev": {}, "conf": 0.5, "by": "model"})["ground"] = out
    return notes
