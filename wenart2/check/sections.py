"""The reader's sections (read/sections.json, prompt_section.md) as brief["sections"]: where each section sheet cuts the
plans, in the coordinates of the storey whose plan sheet draws the marks (`plan_storey`), which side it looks at, and
the ties that put the sheet's x on the cut. `python -m wenart2.inspect sections` cuts the model along each line."""
from __future__ import annotations

import json
import math
from pathlib import Path

from wenart2.check.roof import _conf, _ev, _num, _pt

SCALE_TOL = 0.03       # a sheet scale this far off unit_m and off its round multiples is noted as odd
MAX_RESIDUAL_M = 0.15  # ties that disagree with each other by more than this after the fit: the section is left out
MIN_SPREAD_M = 1.0     # the ties must lie at least this far apart along the cut
ON_LINE_M = 0.01       # `looks` this close to the cut line is on it: no side
OFF_LINE_M = 0.5       # a tie this far off the cut line is moved onto it with a note


def _line_axes(line):
    """(start, unit t, length) of the straight line from the first to the last point."""
    (x0, y0), (x1, y1) = line[0], line[-1]
    n = math.hypot(x1 - x0, y1 - y0)
    return (x0, y0), ((x1 - x0) / n, (y1 - y0) / n) if n > 0 else (0.0, 0.0), n


def fit_scale(xs, along):
    """Least squares along = a * x + b over the ties (x in sheet units, along in metres). -> (k = |a|, the residuals in metres),
    (None, []) when the ties have one x."""
    mx, ma = sum(xs) / len(xs), sum(along) / len(along)
    vx = sum((x - mx) ** 2 for x in xs)
    if vx <= 0:
        return None, []
    a = sum((x - mx) * (v - ma) for x, v in zip(xs, along)) / vx
    return abs(a), [v - (ma + a * (x - mx)) for x, v in zip(xs, along)]


def round_scale(k, u):
    """The sheet's nominal scale: unit_m or a round multiple or part of it (a quarter-size copy: 4 * unit_m) within SCALE_TOL
    of the ties' k, else None (an odd scale)."""
    r = k / u
    for q, up in ((r, True), (1 / r, False)):
        if round(q) >= 1 and abs(q / round(q) - 1) <= SCALE_TOL:
            return u * round(q) if up else u / round(q)
    return None


def odd_scale(k, u):
    return round_scale(k, u) is None


def _item(s, k, brief, by_sheet, sections, u):
    name = str(s.get("name") or f"section {k}")
    sheet = s.get("sheet")
    if sheet not in sections:
        return None, f"{name}: sheet {sheet!r} is no section sheet of the brief; left out"
    cut = s.get("cut") if isinstance(s.get("cut"), dict) else {}
    st = by_sheet.get(cut.get("plan_sheet"))
    if st is None:
        return None, f"{name}: plan sheet {cut.get('plan_sheet')!r} is no storey's sheet; left out"
    line = cut.get("line")
    if not (isinstance(line, list) and len(line) >= 2 and all(_pt(q) for q in line)):
        return None, f"{name}: no cut line of two points or more; left out"
    p0, t, length = _line_axes(line)
    if length * u < MIN_SPREAD_M:
        return None, f"{name}: the cut line is {length * u:.2f} m long; left out"
    looks = s.get("looks")
    if not _pt(looks):
        return None, f"{name}: no `looks` point; left out"
    side = (looks[0] - p0[0]) * -t[1] + (looks[1] - p0[1]) * t[0]
    if abs(side) * u < ON_LINE_M:
        return None, f"{name}: `looks` lies on the cut line; left out"
    notes, ties = [], []
    for tie in s.get("ties") or []:
        if not (isinstance(tie, dict) and _num(tie.get("x")) and _pt(tie.get("plan"))):
            notes.append(f"{name}: a tie without x or plan point left out")
            continue
        q = tie["plan"]
        a = (q[0] - p0[0]) * t[0] + (q[1] - p0[1]) * t[1]
        off = (q[0] - p0[0]) * -t[1] + (q[1] - p0[1]) * t[0]
        on = [p0[0] + a * t[0], p0[1] + a * t[1]]
        if abs(off) * u > OFF_LINE_M:
            notes.append(f"{name}: tie {tie.get('what', '')!r} lies {abs(off) * u:.2f} m off the cut line; moved onto it")
        ties.append({"x": float(tie["x"]), "plan": [round(on[0], 3), round(on[1], 3)], "what": str(tie.get("what", "")), "_a": a})
    if len(ties) < 2:
        return None, f"{name}: fewer than two ties; left out"
    along = [x["_a"] * u for x in ties]
    if max(along) - min(along) < MIN_SPREAD_M:
        return None, f"{name}: the ties lie {max(along) - min(along):.2f} m apart along the cut; left out"
    k, res = fit_scale([x["x"] for x in ties], along)
    if k is None:
        return None, f"{name}: the ties lie on one x of the sheet; left out"
    if max(map(abs, res)) > MAX_RESIDUAL_M:
        return None, f"{name}: the ties disagree with each other by up to {max(map(abs, res)):.2f} m after the fit; left out"
    if odd_scale(k, u):
        notes.append(f"{name}: the ties give an odd scale, {k:.5f} m per sheet unit against unit_m {u} ({k / u:.3f} times)")
    zero_y = s.get("zero_y") if _num(s.get("zero_y")) else sections[sheet].get("zero_y")
    item = {"sheet": sheet, "name": name, "unit_m": round(k, 7), "line": [[float(q[0]), float(q[1])] for q in line], "plan_storey": st["name"],
            "looks": [float(looks[0]), float(looks[1])], "ties": [{k2: v for k2, v in x.items() if k2 != "_a"} for x in ties],
            "ev": _ev(s.get("ev"), cut.get("plan_sheet")), "conf": _conf(s.get("conf")), "by": "model"}
    if _num(zero_y):
        item["zero_y"] = float(zero_y)
    else:
        notes.append(f"{name}: no zero_y on the sheet or in the answer")
    return item, notes


def convert(brief, read_dir) -> list[str]:
    """brief["sections"] from read_dir/sections.json (nothing when there is no such file). -> notes."""
    f = Path(read_dir) / "sections.json"
    if not f.is_file():
        return []
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except ValueError as e:
        return [f"sections.json is no JSON ({e}); no sections"]
    u = float(brief["unit_m"])
    sections = {s["id"]: s for s in brief.get("sheets", []) if s.get("role") == "section"}
    by_sheet = {}
    for st in sorted(brief.get("storeys", []), key=lambda s: s["level"]):      # a sheet with several storeys: the lowest
        if st.get("sheet"):
            by_sheet.setdefault(st["sheet"], st)
    out, notes = [], []
    for k, s in enumerate((data.get("sections") if isinstance(data, dict) else None) or []):
        if not isinstance(s, dict):
            notes.append(f"section {k}: not an object; left out")
            continue
        item, more = _item(s, k, brief, by_sheet, sections, u)
        if item is None:
            notes.append(more)
            continue
        notes += more
        out.append(item)
    for x in (data.get("unread") or []) if isinstance(data, dict) else []:
        notes.append(f"unread: {x}")
    if out:
        brief["sections"] = out
    return notes
