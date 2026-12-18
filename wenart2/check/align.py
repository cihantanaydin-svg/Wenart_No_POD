"""Anchors: one point of the building that every plan sheet draws, so storeys read from different sheets stack.

The plans of a set stand side by side in model space. An axis crossing (3/C) is the same point of the building on
every plan, so its position on each sheet says how far that sheet is shifted. An axis label is a short text (one
letter, or a number of 1 or 2 digits) that stands at two places with the same x (an axis running up the sheet) or the
same y (an axis running across). Geometry and text positions only, no reading rules.
"""
import json
import re
from collections import defaultdict
from pathlib import Path

SAME = 1.5          # drawing units: texts this close in x (or y) stand on one axis
MARGIN = 0.03       # of the region's width: a sheet cut out of a wider one keeps the axis labels just outside its edge
CONF_FOUND = 0.9
CONF_FALLBACK = 0.3
LABEL = re.compile(r"^(?:[A-Za-z]|\d{1,2})$")


def _overlap(a, b):
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0.0


def _ingest_sheets(ingest_dir):
    out = []
    for f in sorted(Path(ingest_dir).glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if isinstance(d, dict) and "region" in d and "texts" in d:
            out.append(d)
    return out


def _texts_in(sheets, region):
    """The texts inside `region`, taken from the ingest sheet that overlaps it most."""
    best = max(sheets, key=lambda d: _overlap(d["region"], region), default=None)
    if best is None or _overlap(best["region"], region) <= 0:
        return None, []
    m = MARGIN * (region[2] - region[0])
    x0, y0, x1, y1 = region[0] - m, region[1] - m, region[2] + m, region[3] + m
    return best["id"], [t for t in best["texts"] if x0 <= t["x"] <= x1 and y0 <= t["y"] <= y1]


def axes(texts):
    """{"up": {label: [(x, [handles])]}, "across": {label: [(y, [handles])]}}: every position a label stands on twice."""
    out = {"up": defaultdict(list), "across": defaultdict(list)}
    byl = defaultdict(list)
    for t in texts:
        s = str(t["text"]).strip()
        if LABEL.match(s):
            byl[s].append(t)
    for label, ts in byl.items():
        for kind, key, other in (("up", "x", "y"), ("across", "y", "x")):
            ts_sorted = sorted(ts, key=lambda t: t[key])
            groups, cur = [], [ts_sorted[0]]
            for t in ts_sorted[1:]:
                if t[key] - cur[-1][key] <= SAME:
                    cur.append(t)
                else:
                    groups.append(cur)
                    cur = [t]
            groups.append(cur)
            for g in groups:
                if len({round(t[other]) for t in g}) >= 2:
                    out[kind][label].append((sum(t[key] for t in g) / len(g), [t["handle"] for t in g]))
    return out


def _pick(per_sheet, kind):
    """The first label, in the first sheet's reading order, that stands on exactly one axis of every sheet."""
    first = per_sheet[0][kind]
    for label in sorted(first, key=lambda k: first[k][0][0] * (1 if kind == "up" else -1)):   # left to right, top to bottom
        if all(len(a[kind].get(label, [])) == 1 for a in per_sheet):
            return label
    return None


def _bounds_centre(pts):
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return [(min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2]


def _own_points(st):
    return (st.get("outline") or []) + [q for r in st.get("rooms") or [] for q in r["outline"]] \
        + [q for s in st.get("stairs") or [] for q in s["outline"]]


def _fallback(st, sheet):
    for what, pts in (("stairs", [q for s in st.get("stairs") or [] for q in s["outline"]]), ("outline", st.get("outline") or []),
                      ("rooms", [q for r in st.get("rooms") or [] for q in r["outline"]])):
        if pts:
            return {"name": f"{what} centre", "at": _bounds_centre(pts), "ev": {"sheet": sheet, "text": f"centre of the {what}' bounds"},
                    "conf": CONF_FALLBACK, "by": "code"}
    return None


def align(brief, ingest_dir):
    """Fills `anchor` of every storey that has plan points and none; returns the lines for check.json."""
    storeys = [s for s in brief.get("storeys", []) if not s.get("like") and _own_points(s)]
    todo = [s for s in storeys if not s.get("anchor")]
    if not todo:
        return []
    notes = []
    regions = {sh["id"]: sh["region"] for sh in brief.get("sheets", [])}
    ing = _ingest_sheets(ingest_dir)
    found, ok = [], True
    for s in storeys:
        sid, texts = _texts_in(ing, regions[s["sheet"]]) if s.get("sheet") in regions else (None, [])
        if sid is None:
            notes.append(f"anchor: storey {s['name']!r} has no sheet region that overlaps an ingest sheet")
            ok = False
            continue
        found.append((s, sid, texts, axes(texts)))
    pair = None
    if ok and len(found) == len(storeys) and found:
        per = [f[3] for f in found]
        up, across = _pick(per, "up"), _pick(per, "across")
        if up and across:
            pair = (up, across)
    if pair is None:
        if ok:
            notes.append("anchor: no up-axis and across-axis label stands on every plan sheet; anchors are the centres of the stairs' (else outline's) bounds, conf "
                         f"{CONF_FALLBACK}")
        for s in todo:
            s["anchor"] = _fallback(s, s.get("sheet", ""))
        return notes
    up, across = pair
    for s, sid, texts, ax in found:
        if s.get("anchor"):
            continue
        (x, hx), (y, hy) = ax["up"][up][0], ax["across"][across][0]
        s["anchor"] = {"name": f"{up}/{across}", "at": [x, y], "ev": {"sheet": sid, "handles": hx + hy, "text": f"{up}/{across}"},
                       "conf": CONF_FOUND, "by": "code"}
    notes.append(f"anchor: {up}/{across} on {len(found)} plan sheets")
    return notes
