"""Match the plans' facade openings with the elevations' openings.

The plans say where an opening is; an elevation says what it looks like (shape, height, sill) and how many there are per
storey. Per elevation side: take the plan openings that stand in the outline's edges facing that side, measure their
position along the facade, fit direction and offset of the elevation's x axis on all storeys together, pair by position and
width, copy shape, arch rise, height and sill onto the plan openings, and list what is left over on either side.
Storeys that share a plan opening through `like` fill it once: the first storey's elevation opening wins, and a later one that
differs (shape, or height or sill by more than SAME_M) overwrites nothing and becomes a facade mismatch naming both storeys.
A pair whose positions differ by more than OFFSET_M is still matched but raises a `facade_offset` mismatch for the plan opening.
Geometry and the drawing's own numbers only. `apply(brief)` changes the brief in place and returns (report, mismatches).
"""
import itertools
import math

import re

import numpy as np
from shapely.geometry import Point, Polygon

from wenart2.check import compare as cmp
from wenart2.check import merge as mrg

SAME_M = 0.10         # two elevation openings that share one plan opening agree when height and sill differ by no more than this
POS_TOL_M = 0.60      # an opening's centre along the facade, plan against elevation
WIDTH_TOL = 0.25      # their widths, of the larger one
OFFSET_M = 0.15       # a pair stays matched, but when its two positions differ by more than this (after the fitted direction and offset) it is a `facade_offset` mismatch
DRAWN_FIT_PAIRS = 3   # an elevation says that a plan opening is not drawn only when at least this many of its openings fitted the plan
ON_OUTLINE_M = 0.50   # an opening with no "out" room counts as on the outline when its centre is this close to an edge
CROP_M = 1.0
BETTER_PAIRS, BETTER_RATIO = 2, 1.5   # a different assignment of elevations to walls wins only with this many more pairs AND this times as many (over the ones that move)
FREE_WALL_MAX_PLAN = 0                # an elevation may move to a wall no title names only when its named wall has at most this many plan openings
MAX_SIDES_SEARCHED = 6                # more elevations than this keep their names
AXES = {"up": (0.0, 1.0), "down": (0.0, -1.0), "left": (-1.0, 0.0), "right": (1.0, 0.0)}
STREET = {"up": (0.0, 1.0), "down": (0.0, -1.0), "left": (-1.0, 0.0), "right": (1.0, 0.0)}


def side_normal(word, site):
    """The outward normal of a facade in sheet coordinates (x right, y up), or (None, why)."""
    w = str(word).strip().lower()
    th = math.radians(site.get("north") or 0.0)
    n = (math.sin(th), math.cos(th))                       # north: `north` degrees clockwise from sheet up
    e = (math.cos(th), -math.sin(th))
    compass = {"north": n, "east": e, "south": (-n[0], -n[1]), "west": (-e[0], -e[1])}
    if w in compass:
        return compass[w], None if site.get("north") is not None else "site.north is empty; 0 degrees assumed"
    if w in ("front", "back", "left", "right"):
        u = STREET.get(str(site.get("street_side") or "").lower())
        if u is None:
            return None, f"side {word!r} needs site.street_side"
        f = {"front": u, "back": (-u[0], -u[1]), "left": (u[1], -u[0]), "right": (-u[1], u[0])}   # left/right as seen from the street
        return f[w], None
    return None, f"side {word!r} is not north/south/east/west/front/back/left/right"


def _sources(storeys):
    """storey index -> index of the storey whose plan it uses (itself, or the `like` chain's end)."""
    by = {mrg.norm(s["name"]): i for i, s in enumerate(storeys)}
    out = []
    for i, s in enumerate(storeys):
        j, seen = i, {i}
        while storeys[j].get("like") and mrg.norm(storeys[j]["like"]) in by and by[mrg.norm(storeys[j]["like"])] not in seen:
            j = by[mrg.norm(storeys[j]["like"])]
            seen.add(j)
        out.append(j)
    return out


def _edges(outline):
    """[(a, b, outward unit normal)] of a ring."""
    p = np.asarray(outline, float)
    q = np.roll(p, -1, axis=0)
    ccw = float(np.sum(p[:, 0] * q[:, 1] - q[:, 0] * p[:, 1])) > 0
    out = []
    for a, b in zip(p, q):
        d = b - a
        L = float(np.hypot(*d))
        if L > 0:
            out.append((a, b, np.array([d[1], -d[0]] if ccw else [-d[1], d[0]]) / L))
    return out


def _dist_to_segment(pt, a, b):
    d = b - a
    t = np.clip(np.dot(pt - a, d) / np.dot(d, d), 0.0, 1.0)
    return float(np.hypot(*(pt - (a + t * d))))


def _width_ok(w1, w2):
    return abs(w1 - w2) <= WIDTH_TOL * max(w1, w2, 1e-9)


def _greedy(plan, elev, s, c):
    """One-to-one pairs [(i, j, diff)] of plan items and elevation items under the map pos_e = s * pos_p + c."""
    cand = sorted((abs(s * p["pos"] + c - e["pos"]), i, j) for i, p in enumerate(plan) for j, e in enumerate(elev)
                  if abs(s * p["pos"] + c - e["pos"]) <= POS_TOL_M and _width_ok(p["w"], e["w"]))
    ui, uj, out = set(), set(), []
    for d, i, j in cand:
        if i not in ui and j not in uj:
            ui.add(i)
            uj.add(j)
            out.append((i, j, d))
    return out


def fit(plan_by, elev_by):
    """Direction s (+1 or -1) and offset c (m) of the elevation's x axis against the plan positions, on all storeys together.
    plan_by, elev_by: {storey index: [item]}. Returns (s, c, number of pairs)."""
    def score(s, c):
        n, tot = 0, 0.0
        for si, ps in plan_by.items():
            pairs = _greedy(ps, elev_by.get(si, []), s, c)
            n += len(pairs)
            tot += sum(d for _, _, d in pairs)
        return n, -tot

    cands = {(s, round(e["pos"] - s * p["pos"], 2)) for s in (1, -1) for si, ps in plan_by.items() for p in ps
             for e in elev_by.get(si, []) if _width_ok(p["w"], e["w"])}
    if not cands:
        return 1, 0.0, 0
    s, c = max(cands, key=lambda k: score(*k))
    pairs = [(plan_by[si][i], elev_by[si][j]) for si in plan_by for i, j, _ in _greedy(plan_by[si], elev_by.get(si, []), s, c)]
    if pairs:
        c2 = float(np.median([e["pos"] - s * p["pos"] for p, e in pairs]))
        if score(s, c2) >= score(s, c):
            c = c2
    return s, c, score(s, c)[0]


def _crop_elevation(brief, sheet, st, o):
    unit_m = brief["unit_m"]
    sh = next((x for x in brief.get("sheets", []) if x["id"] == sheet), None)
    g = CROP_M / unit_m
    x0, x1 = o["x"] - o["width"] / 2 / unit_m - g, o["x"] + o["width"] / 2 / unit_m + g
    if sh is None or sh.get("zero_y") is None or st is None:
        return [x0, sh["region"][1] if sh else 0.0, x1, sh["region"][3] if sh else 0.0]
    lo = st["level"] + (o.get("sill") or 0.0)
    hi = lo + (o.get("height") or st["height"])
    return [x0, sh["zero_y"] + lo / unit_m - g, x1, sh["zero_y"] + hi / unit_m + g]


def _fill(op, e, sheet, spans):
    """Copy shape, arch rise, height and sill of the elevation opening `e` onto the plan opening `op`."""
    shape = e.get("shape") or "rect"
    changed, was = [], []
    if shape != "rect" or spans > 1:
        new = {"shape": shape if shape != "rect" else None, "arch_rise": e.get("arch_rise"), "height": e.get("height"), "sill": e.get("sill")}
        if shape == "rect" and "shape" in op:
            new["shape"] = "rect"
        for k, v in new.items():
            if v is not None and op.get(k) != v:
                op[k] = v
                changed.append(k)
    else:                                   # the elevation draws the height and the sill; a plan's size tag that says otherwise gives way
        for k in ("height", "sill"):
            if e.get(k) is not None and (op.get(k) is None or abs(op[k] - e[k]) > SAME_M):
                if op.get(k) is not None:
                    was.append(f"{k} {op[k]:g}")
                op[k] = e[k]
                changed.append(k)
    if changed:
        ev = op.setdefault("ev", {})
        ev["text"] = (ev.get("text", "") + " | " if ev.get("text") else "") + f"facade {sheet}: {', '.join(changed)} from the elevation" + (f" (the plan said {', '.join(was)})" if was else "")
        ev["handles"] = list(ev.get("handles", [])) + [h for h in e.get("handles", []) if h not in ev.get("handles", [])]
        op["by"] = "code"
    return changed


def _same_look(a, b):
    """Two elevation openings look alike: the same shape, height and sill within SAME_M (an unwritten height or sill agrees)."""
    if (a.get("shape") or "rect") != (b.get("shape") or "rect"):
        return False
    return all(a.get(k) is None or b.get(k) is None or abs(a[k] - b[k]) <= SAME_M for k in ("height", "sill"))


def _collect(brief, side, n, src, idx):
    """For one elevation and one outward normal `n`: (plan items per storey on the walls facing n, elevation items per storey, unknown-storey items)."""
    storeys, unit_m = brief.get("storeys", []), brief["unit_m"]
    facing, tsum = {}, np.zeros(2)       # edges of every source storey facing n, and the direction along the facade
    t0 = np.array([-n[1], n[0]])
    for si in sorted(set(src)):
        ring = storeys[si].get("outline") or []
        if len(ring) < 3:
            continue
        es = _edges(ring)
        facing[si] = (es, [k for k, (a, b, en) in enumerate(es) if np.dot(en, n) >= abs(en[0] * n[1] - en[1] * n[0])])
        for k in facing[si][1]:
            d = es[k][1] - es[k][0]
            tsum += d if np.dot(d, t0) >= 0 else -d
    t = tsum / np.hypot(*tsum) if np.hypot(*tsum) > 0 else t0
    plan_by, elev_by, unknown = {}, {}, []
    for si, st in enumerate(storeys):
        s0 = src[si]
        if s0 not in facing:
            continue
        es, mine = facing[s0]
        anc = np.asarray((storeys[s0].get("anchor") or {}).get("at", (0.0, 0.0)), float)
        items = []
        for op in storeys[s0].get("openings", []):
            mid = np.mean(np.asarray(op["at"], float), axis=0)
            k = min(range(len(es)), key=lambda k: _dist_to_segment(mid, es[k][0], es[k][1]))
            dist = _dist_to_segment(mid, es[k][0], es[k][1]) * unit_m
            if k in mine and ("out" in (op.get("rooms") or []) or dist <= ON_OUTLINE_M):
                items.append({"op": op, "pos": float(np.dot(mid - anc, t)) * unit_m, "w": op["width"], "t": t})
        plan_by[si] = items
    for j, o in enumerate(side["openings"]):
        si = idx.get(mrg.norm(o["storey"]))
        e = {"j": j, "o": o, "pos": o["x"] * unit_m, "w": o["width"], "si": si}
        if si is None:
            unknown.append(e)
        else:
            elev_by.setdefault(si, []).append(e)
    return plan_by, elev_by, unknown


def _choose_walls(brief, sides, src, idx, report):
    """id(side) -> (outward normal, plan side label, pairs on the named wall). Every elevation is fitted against the four plan directions.
    The names are the default (two sheets with one name share their wall). A different assignment replaces it only when the elevations
    that move gain at least BETTER_PAIRS pairs and BETTER_RATIO times their pairs, and only if each mover ends alone on its wall: the wall
    of another elevation's title is free only when that elevation moves too (a swap), and a wall no title names is open only when the
    mover's named wall has no plan opening (FREE_WALL_MAX_PLAN; so none is dropped without a mismatch)."""
    site = brief.get("site") or {}
    cands, named, plan_n, order = {}, {}, {}, []     # id(side) -> {label: (normal, pairs)}; its named label; plan openings on the named wall
    for side in sides:
        n, why = side_normal(side["side"], site)
        if why:
            report["notes"].append(f"{side['sheet']}: {why}")
        if n is None:
            continue
        nm = min(AXES, key=lambda k: -(AXES[k][0] * n[0] + AXES[k][1] * n[1]))         # the axis nearest to the named normal
        vec = {k: np.array(v) for k, v in AXES.items()}
        vec[nm] = np.array(n)                                                           # the named wall keeps its own turned normal
        fits = {k: _collect(brief, side, v, src, idx)[:2] for k, v in vec.items()}
        cands[id(side)] = {k: (vec[k], fit(*fits[k])[2]) for k in vec}
        named[id(side)], plan_n[id(side)] = nm, sum(len(v) for v in fits[nm][0].values())
        order.append(side)
    pairs = lambda sd, k: cands[id(sd)][k][1]
    chosen = dict(named)
    titled = set(named.values())
    if len(order) <= MAX_SIDES_SEARCHED:
        best = None                      # (gain, -moves, assignment)
        for walls in itertools.product(AXES, repeat=len(order)):
            move = [(sd, k) for sd, k in zip(order, walls) if k != named[id(sd)]]
            if not move:
                continue
            on = {}
            for sd, k in zip(order, walls):
                on.setdefault(k, []).append(sd)
            if any(len(on[k]) > 1 for sd, k in move) or any(k not in titled and plan_n[id(sd)] > FREE_WALL_MAX_PLAN for sd, k in move):
                continue
            now, was = sum(pairs(sd, k) for sd, k in move), sum(pairs(sd, named[id(sd)]) for sd, _ in move)
            if now >= was + BETTER_PAIRS and now >= BETTER_RATIO * was and (best is None or (now - was, -len(move)) > best[:2]):
                best = (now - was, -len(move), {id(sd): k for sd, k in zip(order, walls)})
        if best:
            chosen = best[2]
    out = {}
    for sd in order:
        k = chosen[id(sd)]
        out[id(sd)] = (cands[id(sd)][k][0], k, pairs(sd, named[id(sd)]))
        if k != named[id(sd)]:
            report["notes"].append(f"{sd['sheet']} {sd['side']!r}: fits the plan's {k} side ({pairs(sd, k)} pairs) better than the named side "
                                   f"({pairs(sd, named[id(sd)])})")
    return out


def _copy_railings(brief, sides, chosen, src, users, report):
    """A balcony or terrace of the plan with no `railing` takes the kind of the elevation side its outer edges face
    (the one with the most edge length). A terrace on the lowest above-ground storey takes the side's `ground_railing`;
    a null kind changes nothing (the build then gives a ground terrace no railing)."""
    storeys, unit_m = brief.get("storeys", []), brief["unit_m"]
    gl = (brief.get("site") or {}).get("ground_level") or 0.0
    low = min((i for i, s in enumerate(storeys) if s["level"] >= gl - 0.05), key=lambda i: storeys[i]["level"], default=None)
    for si in sorted(set(src)):
        st = storeys[si]
        ring = st.get("outline") or []
        todo = [b for b in st.get("balconies") or [] if not b.get("railing") and len(b.get("outline") or []) >= 3]
        if len(ring) < 3 or not todo:
            continue
        ground = users[si] == [low]
        building = Polygon(ring).buffer(0).buffer(ON_OUTLINE_M / unit_m)
        for b in todo:
            votes = {}
            for a, c, en in _edges(b["outline"]):
                if building.contains(Point(*((a + c) / 2))):
                    continue                             # an edge on or inside the building's own wall is no outer edge
                for k, side in enumerate(sides):
                    if id(side) in chosen and np.dot(en, chosen[id(side)][0]) >= abs(en[0] * chosen[id(side)][0][1] - en[1] * chosen[id(side)][0][0]):
                        votes[k] = votes.get(k, 0.0) + float(np.hypot(*(c - a)))
            for k in sorted(votes, key=votes.get, reverse=True):
                kind = sides[k].get("ground_railing" if ground else "railing")
                if kind:
                    b["railing"], b["by"] = kind, "code"
                    ev = b.setdefault("ev", {})
                    ev["text"] = (ev["text"] + " | " if ev.get("text") else "") + f"railing {kind!r} from the {'ground_railing' if ground else 'railing'} of {sides[k]['sheet']}"
                    report.setdefault("railings", []).append({"storey": st["name"], "flat": b.get("flat"), "railing": kind, "sheet": sides[k]["sheet"]})
                    break


def storeys_ops(storeys):
    return [o for st in storeys for o in st.get("openings") or []]


def apply(brief):
    sides = (brief.get("facade") or {}).get("sides") or []
    report = {"sides": {}, "removed": [], "notes": []}
    mism = []
    if not sides:
        return report, mism
    storeys = brief.get("storeys", [])
    unit_m = brief["unit_m"]
    src = _sources(storeys)
    users = {}
    for i, j in enumerate(src):
        users.setdefault(j, []).append(i)
    idx = {mrg.norm(s["name"]): i for i, s in enumerate(storeys)}
    chosen = _choose_walls(brief, sides, src, idx, report)
    to_delete = {}                      # source storey index -> {id(op): op} candidates
    filled = {}                         # id(plan opening) -> (storey index, elevation opening) that filled it
    drawn, undrawn = set(), {}          # id(plan opening) an elevation draws; id -> opening that a well-fitted elevation leaves out
    for side in sides:
        name = side["side"]
        if id(side) not in chosen:
            continue
        n, label, named_pairs = chosen[id(side)]
        plan_by, elev_by, unknown = _collect(brief, side, n, src, idx)
        s, c, nfit = fit(plan_by, elev_by)
        info = {"side": name, "sheet": side["sheet"], "plan_side": label, "named_side_pairs": named_pairs, "direction": s, "offset_m": round(c, 3), "fit_pairs": nfit, "storeys": {}}
        report["sides"][side["sheet"]] = info          # keyed by sheet: two sheets may carry one title
        gone = {}                       # storey index -> {id(op)} excluded because a taller panel below replaces them
        for si, st in enumerate(storeys):
            if si not in plan_by and si not in elev_by:
                continue
            ps = [p for p in plan_by.get(si, []) if id(p["op"]) not in gone.get(si, set())]
            es_ = elev_by.get(si, [])
            pairs = _greedy(ps, es_, s, c)
            row = {"plan": len(plan_by.get(si, [])), "elevation": len(es_), "matched": len(pairs), "removed": len(plan_by.get(si, [])) - len(ps)}
            mi, mj = {i for i, _, _ in pairs}, {j for _, j, _ in pairs}
            row["unmatched_plan"] = [{"id": p["op"]["id"], "pos_m": round(p["pos"], 2), "width": p["w"]} for i, p in enumerate(ps) if i not in mi]
            row["unmatched_elevation"] = [{"index": e["j"], "kind": e["o"]["kind"], "x": e["o"]["x"], "width": e["w"]} for j, e in enumerate(es_) if j not in mj]
            info["storeys"][st["name"]] = row
            for i, j, d in pairs:
                op, ei = ps[i]["op"], es_[j]
                e = ei["o"]
                spans = e.get("spans") or 1
                if spans > 1:                           # the panel replaces the plan openings above it
                    top = set(range(si + 1, min(si + spans, len(storeys))))
                    for k in sorted(top):
                        for q in plan_by.get(k, []):
                            if (q["op"] is not op and abs(s * q["pos"] + c - ei["pos"]) <= POS_TOL_M and _width_ok(q["w"], ei["w"])
                                    and all(u in top for u in users[src[k]])):   # a shared (`like`) plan goes only when all its storeys are covered
                                for u in users[src[k]]:
                                    gone.setdefault(u, set()).add(id(q["op"]))
                                to_delete.setdefault(src[k], {})[id(q["op"])] = (q["op"], storeys[k]["name"], name, e["x"])
                first = filled.setdefault(id(op), (si, e))
                if first[0] == si:
                    _fill(op, e, side["sheet"], spans)
                    if d > OFFSET_M:                  # matched, but the plan builds the opening beside where the elevation draws it
                        mapped = s * ps[i]["pos"] + c
                        mism.append({"_op": op, "kind": "facade_offset", "drawn": round(ei["pos"], 3), "measured": round(mapped, 3),
                                     "difference": round(mapped - ei["pos"], 3), "unit": "m", "side": name, "sheet": storeys[src[si]].get("sheet"),
                                     "shift": [round(float(v), 6) for v in ps[i]["t"] * ((ei["pos"] - mapped) / s / unit_m)],   # plan units: onto the elevation's place
                                     "elevation_sheet": side["sheet"], "elevation_opening": ei["j"],
                                     "elevation_path": f"facade.sides[{sides.index(side)}].openings[{ei['j']}]", "storey": storeys[src[si]]["name"],
                                     "elevation_storey": st["name"], "opening": op["id"],
                                     "note": f"the plan puts opening {op['id']!r} {abs(mapped - ei['pos']):.2f} m from where the elevation draws it (positions along the facade)",
                                     "crop": cmp._crop(op["at"], unit_m)})
                elif not _same_look(first[1], e):             # a `like` storey sharing this plan opening sees it differently
                    mism.append({"path": f"facade.sides[{sides.index(side)}].openings[{ei['j']}]", "kind": "facade", "where": "elevation", "side": name,
                                 "sheet": side["sheet"], "storey": st["name"], "opening": ei["j"],
                                 "note": f"elevation opening differs from the one of storey {storeys[first[0]]['name']!r}, which shares plan opening "
                                         f"{op['id']!r} with storey {st['name']!r}; the first one was kept",
                                 "crop": _crop_elevation(brief, side["sheet"], st, e)})
            drawn.update(id(ps[i]["op"]) for i in mi)
            for p in (ps[i] for i in range(len(ps)) if i not in mi):
                a = p["op"]["at"]
                at = s * p["pos"] + c           # a plan opening drawn as one piece of a wider elevation opening counts as drawn
                if any(abs(at - e["pos"]) <= e["w"] / 2 + OFFSET_M for e in es_):
                    drawn.add(id(p["op"]))
                elif nfit >= DRAWN_FIT_PAIRS:
                    undrawn[id(p["op"])] = p["op"]
                mism.append({"_op": p["op"], "kind": "facade", "where": "plan", "side": name, "sheet": storeys[src[si]].get("sheet"),
                             "storey": st["name"], "opening": p["op"]["id"], "note": "plan opening with no opening in the elevation",
                             "crop": cmp._crop(a, unit_m)})
            for j, e in enumerate(es_):
                if j not in mj:
                    mism.append({"path": f"facade.sides[{sides.index(side)}].openings[{e['j']}]", "kind": "facade", "where": "elevation", "side": name,
                                 "sheet": side["sheet"], "storey": st["name"], "opening": e["j"],
                                 "note": "elevation opening with no opening in the plan", "crop": _crop_elevation(brief, side["sheet"], st, e["o"])})
        for e in unknown:
            row = info["storeys"].setdefault(e["o"]["storey"], {"plan": 0, "elevation": 0, "matched": 0, "removed": 0, "unmatched_plan": [], "unmatched_elevation": []})
            row["elevation"] += 1
            row["unmatched_elevation"].append({"index": e["j"], "kind": e["o"]["kind"], "x": e["o"]["x"], "width": e["w"]})
            mism.append({"path": f"facade.sides[{sides.index(side)}].openings[{e['j']}]", "kind": "facade", "where": "elevation", "side": name,
                         "sheet": side["sheet"], "storey": e["o"]["storey"], "opening": e["j"],
                         "note": "elevation opening on a storey the brief does not have", "crop": _crop_elevation(brief, side["sheet"], None, e["o"])})
    for op in storeys_ops(storeys):     # `drawn: false`: a fitted elevation of its wall draws nothing there (no dormer for it under a roof)
        op.pop("drawn", None)
        if id(op) in undrawn and id(op) not in drawn:
            op["drawn"] = False
    _copy_railings(brief, sides, chosen, src, users, report)
    for s0, ops in to_delete.items():
        storeys[s0]["openings"] = [o for o in storeys[s0]["openings"] if id(o) not in ops]
        report["removed"] += [{"storey": sname, "opening": op["id"], "side": side, "panel_x": x}
                              for op, sname, side, x in ops.values()]
    where = {id(o): (si, k) for si in set(src) for k, o in enumerate(storeys[si].get("openings", []))}
    for m in mism:
        op = m.pop("_op", None)
        if op is not None:
            m["path"] = "storeys[%d].openings[%d]" % where[id(op)]
    return report, mism


def follow_elevation(brief, settled):
    """An exterior is compared with its elevation: where the reader settled a `facade_offset` as "drawing_disagrees" (plan and
    elevation draw the opening in two places), the plan opening moves along its wall onto the elevation's place. -> what moved."""
    moved = []
    for m in settled:
        if m.get("kind") != "facade_offset" or m.get("verdict") != "drawing_disagrees" or not m.get("shift"):
            continue
        si, k = (int(x) for x in re.fullmatch(r"storeys\[(\d+)\]\.openings\[(\d+)\]", m["path"]).groups())
        op = brief["storeys"][si]["openings"][k]
        op["at"] = [[q[0] + m["shift"][0], q[1] + m["shift"][1]] for q in op["at"]]
        ev = op.setdefault("ev", {})
        ev["text"] = (ev["text"] + " | " if ev.get("text") else "") + f"moved {abs(m['difference']):.2f} m along the wall to where elevation {m['elevation_sheet']} draws it"
        op["by"] = "code"
        moved.append({"storey": m["storey"], "opening": op["id"], "by_m": abs(m["difference"]), "elevation_sheet": m["elevation_sheet"]})
    return moved


def totals(report):
    rows = [r for s in report["sides"].values() for r in s["storeys"].values()]
    return {"facade_plan": sum(r["plan"] for r in rows), "facade_elevation": sum(r["elevation"] for r in rows),
            "facade_matched": sum(r["matched"] for r in rows)}
