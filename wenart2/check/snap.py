"""Snap room outlines and opening ends onto the DWG's drawn segments. Geometry only, no reading rules.

An edge of a room outline moves onto a drawn line that is nearly parallel to it, overlaps it and lies within
NEAR_M of the edge as read. Lines that lie close together are told apart by the room's `area_text` (the choice that
brings the room's area closest); without one the nearest line wins. A snapped room whose area is under 70 % or over
130 % of its area as read stays as read. A room or opening the reader settled in the second look (`second_look.json`,
verdict corrected or kept) is not snapped. New corners are the intersections of the
snapped edges. Opening ends move to the nearest segment end along their wall line.

A room edge never snaps onto a line that lies on or outside the storey outline, or closer than INSET_M inside it (that
is the facade wall's outer face); and the snapped room is never further from its area text than the room as read.
After a storey's rooms are snapped, a room whose overlap with another room grew, or one of whose edges now lies closer than
CLOSE_M to an edge of another room where it did not before, goes back to its nearest-line snap (the area text no longer
chooses); if it still overlaps more than as read, back to as read. So an area text never pulls an edge through a wall.
A sheet the reader named that is no ingest sheet has its own segments file (index.json `derived`, made by
`wenart2.ingest resheet`); an old folder without one uses the segments of the ingest sheet it is a part of (s03c -> s03).
"""
import json
import math
import re
from pathlib import Path

import numpy as np
from shapely.geometry import LineString, Point, Polygon

TOL_M = 0.30        # how far a corner may move
NEAR_M = 0.15       # how far an edge may move from where it was read
KEEP_AREA = (0.70, 1.30)   # a snapped room outside this share of its area as read is thrown away
ANGLE_DEG = 6.0     # "nearly parallel"
GAP_M = 0.005       # lines closer than this are one line
MIN_SUPPORT = 0.25  # a line must cover this share of the edge
KEEP_SUPPORT = 0.5  # and at least this share of the best line's cover
INSET_M = 0.08      # a candidate line must lie at least this far inside the storey outline
CLOSE_M = 0.05      # two room edges closer than this where they were not before: the snap pulled one through a wall
OVERLAP_M2 = 0.05   # two rooms overlapping by more than this are an overlap
GROW_M2 = 0.01      # an overlap that grew by less than this is rounding
COS = math.cos(math.radians(ANGLE_DEG))


class Sheet:
    def __init__(self, ingest_dir, sheet, file=None):
        z = np.load(Path(ingest_dir) / (file or f"{sheet}.segments.npz"))
        self.seg = z["seg"]
        self.ent = z["seg_ent"]
        self.handle = z["ent_handle"]

    def near(self, x0, y0, x1, y1):
        s = self.seg
        m = (np.maximum(s[:, 0], s[:, 2]) >= x0) & (np.minimum(s[:, 0], s[:, 2]) <= x1) \
            & (np.maximum(s[:, 1], s[:, 3]) >= y0) & (np.minimum(s[:, 1], s[:, 3]) <= y1)
        ids = np.nonzero(m)[0]
        return ids, s[ids]


def signed_area(pts):
    p = np.asarray(pts, float)
    return 0.5 * float(np.sum(p[:, 0] * np.roll(p[:, 1], -1) - np.roll(p[:, 0], -1) * p[:, 1]))


def edge_candidates(sheet, ids, S, a, b, n, tol, gap, inside=None):
    """Lines near edge a->b, nearest the inside (offset along the inward normal n) first. `inside(point)` False drops a line."""
    d = b - a
    L = float(np.hypot(*d))
    d = d / L
    sd = S[:, 2:] - S[:, :2]
    sl = np.hypot(sd[:, 0], sd[:, 1])
    cosang = np.abs(sd @ d) / np.where(sl > 0, sl, 1)
    p, q = S[:, :2] - a, S[:, 2:] - a
    tp, tq, sp, sq = p @ d, q @ d, p @ n, q @ n
    lo, hi = np.maximum(np.minimum(tp, tq), 0), np.minimum(np.maximum(tp, tq), L)
    ov = hi - lo
    dt = tq - tp
    w = sp + (sq - sp) * ((lo + hi) / 2 - tp) / np.where(np.abs(dt) > 1e-12, dt, 1)
    m = (sl > 0) & (cosang >= COS) & (ov > 0) & (np.abs(w) <= tol)
    if inside is not None:
        for j in np.nonzero(m)[0]:
            if not inside(a + d * ((lo[j] + hi[j]) / 2) + n * w[j]):
                m[j] = False
    k = np.nonzero(m)[0]
    if not len(k):
        return []
    k = k[np.argsort(w[k])]
    cuts = np.nonzero(np.diff(w[k]) > gap)[0] + 1
    out = []
    for g in np.split(k, cuts):
        rep = g[np.argmax(ov[g])]
        top = g[np.argsort(-ov[g])][:4]
        out.append({"offset": float(np.average(w[g], weights=ov[g])), "support": float(ov[g].sum()),
                    "p": S[rep, :2].copy(), "d": sd[rep] / sl[rep],
                    "handles": [str(sheet.handle[sheet.ent[ids[i]]]) for i in top]})
    best = max(c["support"] for c in out)
    out = [c for c in out if c["support"] >= MIN_SUPPORT * L and c["support"] >= KEEP_SUPPORT * best]
    return sorted(out, key=lambda c: -c["offset"])


def _corner(l1, l2, v, tol, snapped):
    (p1, d1), (p2, d2) = l1, l2
    cr = d1[0] * d2[1] - d1[1] * d2[0]
    if abs(cr) < 1e-3:                       # one straight run: slide the vertex onto the snapped line(s)
        proj = [p + d * ((v - p) @ d) for (p, d), s in zip((l1, l2), snapped) if s]
        return np.mean(proj, axis=0) if proj else v
    t = ((p2[0] - p1[0]) * d2[1] - (p2[1] - p1[1]) * d2[0]) / cr
    x = p1 + t * d1
    return x if np.hypot(*(x - v)) <= 3 * tol else v


def _vertices(pts, lines, snapped, tol):
    n = len(pts)
    return np.array([_corner(lines[i - 1], lines[i], pts[i], tol, (snapped[i - 1], snapped[i])) for i in range(n)])


def snap_ring(sheet, ring, area_text, unit_m, outline=None):
    """Returns (new ring, per edge info). `area_text` in m2 or None; `outline` the storey outline (same units) or None."""
    pts = np.asarray(ring, float)
    n = len(pts)
    tol = TOL_M / unit_m
    near = NEAR_M / unit_m
    ccw = signed_area(pts) > 0
    x0, y0 = pts.min(0) - tol
    x1, y1 = pts.max(0) + tol
    ids, S = sheet.near(x0, y0, x1, y1)
    read = []
    cands = []
    inside = None
    if outline is not None and len(outline) >= 3:
        core = Polygon(outline).buffer(-INSET_M / unit_m, join_style=2)
        if not core.is_empty:
            inside = lambda q: core.contains(Point(q))  # noqa: E731
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        d = b - a
        L = float(np.hypot(*d))
        if L == 0:
            read.append((a, np.array([1.0, 0.0])))
            cands.append([])
            continue
        d = d / L
        read.append((a, d))
        nrm = np.array([-d[1], d[0]]) if ccw else np.array([d[1], -d[0]])
        cands.append(edge_candidates(sheet, ids, S, a, b, nrm, near, GAP_M / unit_m, inside) if len(S) else [])
    if not area_text:                        # nothing to tell lines apart: the nearest one
        cands = [[min(c, key=lambda x: abs(x["offset"]))] if c else [] for c in cands]
    choice = [0 if c else None for c in cands]

    def build(ch):
        lines = [(cands[i][ch[i]]["p"], cands[i][ch[i]]["d"]) if ch[i] is not None else read[i] for i in range(n)]
        return _vertices(pts, lines, [c is not None for c in ch], tol)

    def miss(ch):
        v = build(ch)
        poly = Polygon(v)
        if not poly.is_valid or poly.area == 0:
            return math.inf
        return abs(poly.area * unit_m ** 2 - area_text) / area_text

    if area_text and any(len(c) > 1 for c in cands):
        best = miss(choice)
        for _ in range(6):
            changed = False
            for i in range(n):
                for j in range(len(cands[i])):
                    if j != choice[i]:
                        trial = choice[:i] + [j] + choice[i + 1:]
                        m = miss(trial)
                        if m < best - 1e-9:
                            best, choice, changed = m, trial, True
            if not changed:
                break
    if area_text:                            # never end further from the area text than the room as read
        unsnapped = [None] * n
        was = miss(unsnapped)
        for ch in (choice, [0 if c else None for c in cands], unsnapped):
            if miss(ch) <= was + 1e-9:
                choice = ch
                break
    if any(c is not None for c in choice):   # a snap that changes the room's size that much is a wrong line
        was, now = Polygon(pts).area, Polygon(build(choice)).area
        if was <= 0 or not (KEEP_AREA[0] <= now / was <= KEEP_AREA[1]):
            choice = [None] * n
    new = build(choice)
    info = [{"snapped": c is not None, "n_lines": len(cands[i]),
             "offset_m": round(cands[i][c]["offset"] * unit_m, 4) if c is not None else None,
             "handles": cands[i][c]["handles"] if c is not None else []} for i, c in enumerate(choice)]
    return new.tolist(), info


def _poly(ring):
    p = Polygon(ring)
    return p if p.is_valid else p.buffer(0)


def _overlap_of(polys, i):
    return sum(polys[i].intersection(q).area for j, q in enumerate(polys) if j != i and polys[i].intersects(q))


def _close_edges(rings, i, near):
    """{(edge of room i, other room, edge of that room)} that lie closer than `near` (drawing units)."""
    edges = [[LineString([r[k], r[(k + 1) % len(r)]]) for k in range(len(r))] for r in rings]
    out = set()
    for j in range(len(rings)):
        if j == i:
            continue
        for a, ea in enumerate(edges[i]):
            for b, eb in enumerate(edges[j]):
                if ea.distance(eb) < near:
                    out.add((a, j, b))
    return out


def guard_rooms(read, chosen, nearest, unit_m, fixed=()):
    """Which variant each room of one storey ends with: 0 as chosen, 1 nearest-line snap, 2 as read. An overlap that grew or a new
    close edge sends a chosen snap to the nearest-line one; an overlap that still grew sends it to as read.
    `read`, `chosen`: rings; `nearest`: a function ring index -> its nearest-line ring; `fixed`: rooms that stay as read."""
    n = len(read)
    near = CLOSE_M / unit_m
    near_rings = {}

    def ring_of(i, st):
        if st == 1 and i not in near_rings:
            near_rings[i] = nearest(i)
        return [chosen[i], near_rings.get(i), read[i]][st]

    state = [2 if i in fixed else 0 for i in range(n)]
    base_polys = [_poly(r) for r in read]
    base_ov = [_overlap_of(base_polys, i) for i in range(n)]
    base_close = [_close_edges(read, i, near) for i in range(n)]
    for _ in range(3):
        rings = [ring_of(i, state[i]) for i in range(n)]
        polys = [_poly(r) for r in rings]
        bad = [i for i in range(n) if state[i] < 2 and (_overlap_of(polys, i) - base_ov[i] > GROW_M2 / unit_m ** 2
                                                         or (state[i] == 0 and _close_edges(rings, i, near) - base_close[i]))]
        if not bad:
            break
        for i in bad:
            state[i] += 1
    return state


def room_overlaps(brief):
    """[(storey, room a, room b, m2)] of the room pairs that overlap by more than OVERLAP_M2."""
    out, u2 = [], brief["unit_m"] ** 2
    for st in brief.get("storeys", []):
        rs = [(r["id"], _poly(r["outline"])) for r in st.get("rooms") or []]
        for i, (a, pa) in enumerate(rs):
            for b, pb in rs[i + 1:]:
                m2 = pa.intersection(pb).area * u2 if pa.intersects(pb) else 0.0
                if m2 > OVERLAP_M2:
                    out.append((st["name"], a, b, round(m2, 3)))
    return out


def snap_opening(sheet, at, unit_m):
    """Moves both ends to the nearest segment ends along the wall line. Returns (new at, [handle or None] x 2)."""
    a, b = np.asarray(at[0], float), np.asarray(at[1], float)
    tol = TOL_M / unit_m
    L = float(np.hypot(*(b - a)))
    if L == 0:
        return [list(a), list(b)], [None, None]
    d = (b - a) / L
    nrm = np.array([-d[1], d[0]])
    lo, hi = np.minimum(a, b) - tol, np.maximum(a, b) + tol
    ids, S = sheet.near(lo[0], lo[1], hi[0], hi[1])
    if not len(S):
        return [list(a), list(b)], [None, None]
    sd = S[:, 2:] - S[:, :2]
    sl = np.hypot(sd[:, 0], sd[:, 1])
    par = (sl > 0) & (np.abs(sd @ d) / np.where(sl > 0, sl, 1) >= COS)
    E = np.concatenate([S[par, :2], S[par, 2:]])
    eid = np.concatenate([ids[par]] * 2)
    along, lat = (E - a) @ d, (E - a) @ nrm
    ok = np.abs(lat) <= tol
    res, handles = [], []
    for t in (0.0, L):
        m = ok & (np.abs(along - t) <= tol)
        if not m.any():
            res.append(t)
            handles.append(None)
            continue
        k = np.nonzero(m)[0]
        j = k[np.argmin(np.abs(along[k] - t) + 1e-6 * np.abs(lat[k]))]
        res.append(float(along[j]))
        handles.append(str(sheet.handle[sheet.ent[eid[j]]]))
    if res[1] - res[0] < 0.5 * L:            # both ends fell on one jamb: leave as read
        return [list(a), list(b)], [None, None]
    return [(a + d * res[0]).tolist(), (a + d * res[1]).tolist()], handles


def _add_handles(item, handles, sheet_id):
    ev = item.setdefault("ev", {})
    ev.setdefault("sheet", sheet_id)
    have = ev.setdefault("handles", [])
    have.extend(h for h in dict.fromkeys(handles) if h and h not in have)


def _sheet_of(ingest_dir, sid):
    """The segments of sheet `sid`: its derived sheet's, else the ingest sheet's, else its parent's when the reader split an
    old folder (s03c -> s03); None without any."""
    index = Path(ingest_dir) / "index.json"
    for d in (json.loads(index.read_text(encoding="utf-8")).get("derived", []) if index.is_file() else []):
        if d["id"] == sid and (Path(ingest_dir) / d["files"]["segments"]).exists():
            return Sheet(ingest_dir, sid, d["files"]["segments"])
    for name in (sid, re.sub(r"(?<=\d)[a-z]+$", "", sid)):
        if (Path(ingest_dir) / f"{name}.segments.npz").exists():
            return Sheet(ingest_dir, name)
    return None


def settled_items(read_dir):
    """{(room | opening, storey, id)} the reader settled in the second look (last verdict corrected or kept)."""
    f = Path(read_dir) / "second_look.json" if read_dir else None
    last = {}
    for v in (json.loads(f.read_text(encoding="utf-8")) if f and f.exists() else []):
        last[tuple(v["key"])] = v["verdict"]
    return {k for k, v in last.items() if v in ("corrected", "kept")}


def snap(brief, ingest_dir, read_dir=None):
    """Snaps the brief in place. Returns a report: per room the edge infos, and what found no line."""
    done = settled_items(read_dir)
    unit_m = brief["unit_m"]
    rep = {"rooms": [], "openings": [], "unsnapped": []}
    sheets = {}
    for si, st in enumerate(brief.get("storeys", [])):
        sid = st.get("sheet")
        if not sid or st.get("like") or not (st.get("rooms") or st.get("openings")):
            continue
        if sid not in sheets:
            sheets[sid] = _sheet_of(ingest_dir, sid)
        sh = sheets[sid]
        rooms = st.get("rooms", [])
        out = []                                  # per room: (new ring, edge info) as the area text chose, or None when not snapped
        for ri, room in enumerate(rooms):
            path = f"storeys[{si}].rooms[{ri}]"
            if ("room", st["name"], room["id"]) in done:
                out.append(None)
            elif sh is None:
                rep["unsnapped"].append({"path": path, "reason": f"no segments file for {sid}"})
                out.append(None)
            else:
                out.append(snap_ring(sh, room["outline"], room.get("area_text"), unit_m, st.get("outline")))
        read = [r["outline"] for r in rooms]
        chosen = [o[0] if o else r for o, r in zip(out, read)]
        near_cache = {}

        def nearest(i):                           # the nearest-line snap of room i: the area text chooses nothing
            if i not in near_cache:
                near_cache[i] = snap_ring(sh, read[i], None, unit_m, st.get("outline")) if rooms[i].get("area_text") else out[i]
            return near_cache[i]

        state = guard_rooms(read, chosen, lambda i: nearest(i)[0], unit_m, {i for i, o in enumerate(out) if o is None})
        for ri, room in enumerate(rooms):
            path = f"storeys[{si}].rooms[{ri}]"
            if out[ri] is None:
                rep["rooms"].append({"path": path, "edges": [{"snapped": False}] * len(room["outline"])})
                continue
            if state[ri] == 2:                    # back to as read
                new, info = read[ri], [{"snapped": False, "n_lines": 0, "offset_m": None, "handles": []}] * len(read[ri])
            else:
                new, info = (out[ri], nearest(ri))[state[ri]]
            room["outline"] = new
            _add_handles(room, [h for e in info for h in e["handles"]], sid)
            rep["rooms"].append({"path": path, "edges": info})
            rep["unsnapped"] += [{"path": f"{path}.outline[{i}]", "reason": "no line within 0.15 m"} for i, e in enumerate(info) if not e["snapped"]]
        for oi, op in enumerate(st.get("openings", [])):
            path = f"storeys[{si}].openings[{oi}]"
            if ("opening", st["name"], op["id"]) in done:
                rep["openings"].append({"path": path, "ends_snapped": [False, False]})
                continue
            if sh is None:
                rep["unsnapped"].append({"path": path, "reason": f"no segments file for {sid}"})
                continue
            new, hs = snap_opening(sh, op["at"], unit_m)
            op["at"] = new
            _add_handles(op, hs, sid)
            rep["openings"].append({"path": path, "ends_snapped": [h is not None for h in hs]})
            rep["unsnapped"] += [{"path": f"{path}.at[{i}]", "reason": "no segment end near"} for i, h in enumerate(hs) if h is None]
    return rep
