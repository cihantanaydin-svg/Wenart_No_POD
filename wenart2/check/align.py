"""Anchors: one point of the building that every plan sheet draws, so storeys read from different sheets stack.

The plans of a set stand side by side in model space. An axis crossing (3/C) is the same point of the building on
every plan, so its position on each sheet says how far that sheet is shifted. An axis label is a short text (at most 3
characters) that stands at two places on one vertical line (an axis running up the sheet) or one horizontal line (an axis
running across) of a plan sheet, and does so on every plan sheet. Geometry and text positions only, no reading rules.
The reader's `anchor` and the set's `anchor_axes` win when given.

All storeys of a building stack on one kind of point. When some storeys have the reader's anchor and code cannot find that
crossing on the other sheets, the reader's point is carried across with its offset from the stairs' centre on the storeys
that have both; when no storey has both, every storey stacks on the stairs' centre (else the outline's), and the reader's
anchors are overwritten for stacking only.
"""
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from wenart2.check.sheetfiles import derived_files, sheet_files

SAME_M = 0.015      # metres: texts this close in x (or y) stand on one axis
APART_M = 0.05      # metres: two places of a label on one line are at least this far apart
MARGIN = 0.03       # of the region's width: a sheet cut out of a wider one keeps the axis labels just outside its edge
CONF_FOUND = 0.9
CONF_FALLBACK = 0.3
MAX_LABEL = 3      # characters: an axis label is short
CONF_CARRIED = 0.5


def _overlap(a, b):
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0.0


def _ingest_sheets(ingest_dir):
    """The ingest sheets' jsons: not the strays (their region covers all of model space), not the derived sheets."""
    out = []
    skip = derived_files(ingest_dir) | {"strays.json", "index.json"}
    for f in sorted(Path(ingest_dir).glob("*.json")):
        if f.name in skip:
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if isinstance(d, dict) and "region" in d and "texts" in d:
            out.append(d)
    return out


def _own_sheet(ingest_dir, sid, region):
    """The json of sheet `sid` as sheetfiles names it (a derived sheet first), with the id of the sheet it belongs to."""
    f = sheet_files(ingest_dir, sid, region) if region else None
    if f is None or not f.json.is_file():
        return None
    try:
        d = f.data()
    except ValueError:
        return None
    return {**d, "id": f.id} if isinstance(d, dict) and "texts" in d else None


def _texts_in(sheets, region, own=None):
    """The texts inside `region`: from `own`, the sheet the reader read (its files by id), when it overlaps the region, else
    from the ingest sheet that overlaps it most."""
    if own is not None and "region" in own and _overlap(own["region"], region) > 0:
        best = own
    else:
        best = max(sheets, key=lambda d: _overlap(d["region"], region), default=None)
    if best is None or _overlap(best["region"], region) <= 0:
        return None, []
    m = MARGIN * (region[2] - region[0])
    x0, y0, x1, y1 = region[0] - m, region[1] - m, region[2] + m, region[3] + m
    return best["id"], [t for t in best["texts"] if x0 <= t["x"] <= x1 and y0 <= t["y"] <= y1]


def axes(texts, unit_m=0.01):
    """{"up": {label: [(x, [handles])]}, "across": {label: [(y, [handles])]}}: every position a label stands on twice."""
    same, apart = SAME_M / unit_m, APART_M / unit_m
    out = {"up": defaultdict(list), "across": defaultdict(list)}
    byl = defaultdict(list)
    for t in texts:
        s = str(t["text"]).strip()
        if 0 < len(s) <= MAX_LABEL:
            byl[s].append(t)
    for label, ts in byl.items():
        for kind, key, other in (("up", "x", "y"), ("across", "y", "x")):
            ts_sorted = sorted(ts, key=lambda t: t[key])
            groups, cur = [], [ts_sorted[0]]
            for t in ts_sorted[1:]:
                if t[key] - cur[-1][key] <= same:
                    cur.append(t)
                else:
                    groups.append(cur)
                    cur = [t]
            groups.append(cur)
            for g in groups:
                if max(t[other] for t in g) - min(t[other] for t in g) >= apart:
                    out[kind][label].append((sum(t[key] for t in g) / len(g), [t["handle"] for t in g]))
    return out


def _pick(per_sheet, kind):
    """The first label, in the first sheet's reading order, that stands on exactly one axis of every sheet."""
    first = per_sheet[0][kind]
    for label in sorted(first, key=lambda k: first[k][0][0] * (1 if kind == "up" else -1)):   # left to right, top to bottom
        if all(len(a[kind].get(label, [])) == 1 for a in per_sheet):
            return label
    return None


def _crossing(ax, up, across):
    """((x, y), handles) where axis `up` and axis `across` cross on one sheet, or None when either is not exactly one axis there."""
    u, a = ax["up"].get(up, []), ax["across"].get(across, [])
    if len(u) != 1 or len(a) != 1:
        return None
    return (u[0][0], a[0][0]), u[0][1] + a[0][1]


def _named(ax, name):
    """The crossing called `name` ("3/C", or "C/3") on a sheet, from the labels that stand on its axes."""
    n = str(name).strip().upper()
    for up in ax["up"]:
        for across in ax["across"]:
            if n in (f"{up}/{across}".upper(), f"{across}/{up}".upper()):
                c = _crossing(ax, up, across)
                if c:
                    return c
    return None


def _bounds_centre(pts):
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return [(min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2]


def _own_points(st):
    return (st.get("outline") or []) + [q for r in st.get("rooms") or [] for q in r["outline"]] \
        + [q for s in st.get("stairs") or [] for q in s["outline"]]


def _stairs(st):
    return [q for s in st.get("stairs") or [] for q in s["outline"]]


def _centre_anchor(st, what, sheet):
    pts = _stairs(st) if what == "stairs" else st.get("outline") or [q for r in st.get("rooms") or [] for q in r["outline"]]
    return {"name": f"{what} centre", "at": _bounds_centre(pts), "ev": {"sheet": sheet, "text": f"centre of the {what}' bounds"},
            "conf": CONF_FALLBACK, "by": "code"}


def _centres(storeys):
    """Every storey on the same kind of point: the stairs' centre when each storey has stairs, else the outline's (rooms') centre."""
    what = "stairs" if all(_stairs(s) for s in storeys) else "outline"
    for s in storeys:
        s["anchor"] = _centre_anchor(s, what, s.get("sheet", ""))
    return what


def _names(ss):
    return ", ".join(s["name"] for s in ss)


def align(brief, ingest_dir, anchor_axes=None):
    """Gives every storey that has plan points an anchor of one kind; returns the lines for check.json.
    `anchor_axes` is the set's {"up": label, "across": label} when the reader gave one."""
    storeys = [s for s in brief.get("storeys", []) if not s.get("like") and _own_points(s)]
    todo = [s for s in storeys if not s.get("anchor")]
    if not todo:
        return []
    have = [s for s in storeys if s.get("anchor")]
    notes = []
    regions = {sh["id"]: sh["region"] for sh in brief.get("sheets", [])}
    ing = _ingest_sheets(ingest_dir)
    found, ok = [], True
    for s in storeys:
        own = _own_sheet(ingest_dir, s["sheet"], regions.get(s["sheet"]))
        sid, texts = _texts_in(ing, regions[s["sheet"]], own) if s.get("sheet") in regions else (None, [])
        if sid is None:
            notes.append(f"anchor: storey {s['name']!r} has no sheet region that overlaps an ingest sheet")
            ok = False
            continue
        found.append((s, sid, texts, axes(texts, brief["unit_m"])))
    complete = ok and len(found) == len(storeys) and bool(found)

    def coded(s, sid, name, at, handles):
        s["anchor"] = {"name": name, "at": [at[0], at[1]], "ev": {"sheet": sid, "handles": handles, "text": name}, "conf": CONF_FOUND, "by": "code"}

    if have:                                  # the reader's anchor wins; code finds the same crossing on the other sheets or carries its point
        name = have[0]["anchor"]["name"]
        hits = {id(s): _named(ax, name) for s, _, _, ax in found if not s.get("anchor")}
        carried = [s for s in todo if not hits.get(id(s))]
        rest = []
        if carried:                           # offset between the reader's point and the stairs' centre, on storeys that have both
            offs = [(s["anchor"]["at"][0] - c[0], s["anchor"]["at"][1] - c[1]) for s in have if _stairs(s) for c in [_bounds_centre(_stairs(s))]]
            if offs and all(_stairs(s) for s in carried):
                off = (float(np.median([o[0] for o in offs])), float(np.median([o[1] for o in offs])))
            else:
                off = None
            if off is None:
                what = _centres(storeys)
                notes.append(f"anchor: no storey has both the reader's point and stairs for {_names(carried)}; every storey stacks on the {what} centre "
                             f"(reader's anchors overwritten for stacking), conf {CONF_FALLBACK}: {_names(storeys)}")
                return notes
            for s in carried:
                c = _bounds_centre(_stairs(s))
                s["anchor"] = {"name": name, "at": [c[0] + off[0], c[1] + off[1]],
                               "ev": {"sheet": s.get("sheet", ""), "text": f"reader's {name} carried from the stairs' centre by ({off[0]:.4g}, {off[1]:.4g})"},
                               "conf": CONF_CARRIED, "by": "code"}
            rest = carried
        for s, sid, _, ax in found:
            if hits.get(id(s)):
                coded(s, sid, name, *hits[id(s)])
        seen = [s for s in todo if s not in rest]
        notes.append(f"anchor: {name} (the reader's) stacks {_names(have)}; found by its axis labels on {_names(seen) or 'none'}"
                     + (f"; carried by the offset to the stairs' centre on {_names(rest)}" if rest else ""))
        return notes

    pair = None
    if complete:
        per = [f[3] for f in found]
        up, across = _pick(per, "up"), _pick(per, "across")
        if anchor_axes and anchor_axes.get("up") and anchor_axes.get("across"):
            a, b = str(anchor_axes["up"]).strip(), str(anchor_axes["across"]).strip()
            if all(_crossing(x, a, b) for x in per):
                up, across = a, b
            else:
                notes.append(f"anchor: the set's anchor_axes {a}/{b} do not stand on one axis each on every plan sheet; looked for another pair")
        if up and across:
            pair = (up, across)
    if pair is None:
        if ok:
            notes.append("anchor: no up-axis and across-axis label stands on every plan sheet")
        what = _centres(storeys)
        notes.append(f"anchor: stacked on the {what} centre, conf {CONF_FALLBACK}: {_names(storeys)}")
        return notes
    up, across = pair
    for s, sid, texts, ax in found:
        coded(s, sid, f"{up}/{across}", *_crossing(ax, up, across))
    notes.append(f"anchor: {up}/{across} on {len(found)} plan sheets: {_names(storeys)}")
    return notes
