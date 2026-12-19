"""Compare the (snapped) brief with the drawing's own numbers. Returns the room rows and the mismatches."""
import json
import math
import re
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import Polygon

from wenart2.check.merge import norm
from wenart2.check.sheetfiles import brief_region, sheet_json

AREA_TOL = 0.05       # room area against its area text
DIM_TOL = 0.03        # dimension against the edge length
OPENING_TOL = 0.05    # opening width against its tag
HEIGHT_TOL_M = 0.05   # storey height against the level difference
EDGE_END_M = 0.30     # a dimension's points lie this close to the edge's ends
BESIDE_M = 1.5        # a dimension text lies this close to the edge line
PARALLEL_DEG = 10.0
GATE = (0.6, 1.6)     # a number text counts for an edge only when it is of its order of size
CROP_M = 1.0

NUM = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*$")
TAG = re.compile(r"(\d+(?:[.,]\d+)?)\s*[/xX\u00d7]\s*\d")


def number(text):
    m = NUM.match(text or "")
    return float(m.group(1).replace(",", ".")) if m else None


def tag_width_m(tag):
    m = TAG.search(tag or "")
    return float(m.group(1).replace(",", ".")) / 100 if m else None


def _crop(pts, unit_m):
    p = np.asarray(pts, float)
    g = CROP_M / unit_m
    return [float(p[:, 0].min() - g), float(p[:, 1].min() - g), float(p[:, 0].max() + g), float(p[:, 1].max() + g)]


def _parallel(d1, d2):
    c = abs(d1[0] * d2[1] - d1[1] * d2[0]) / (math.hypot(*d1) * math.hypot(*d2))
    return c <= math.sin(math.radians(PARALLEL_DEG))


def _sheet_json(ingest_dir, sid, cache, region=None):
    if sid not in cache:
        cache[sid] = sheet_json(ingest_dir, sid, region, {"texts": [], "dimensions": []})
    return cache[sid]


def _storey_dims(brief, si, st, ingest_dir, cache, out):
    """Dimensions and number texts against the edges of this storey's rooms."""
    unit_m = brief["unit_m"]
    sid = st.get("sheet")
    data = _sheet_json(ingest_dir, sid, cache, brief_region(brief, sid))
    edges = []        # (room index, edge index, a, b)
    polys = []
    for ri, room in enumerate(st.get("rooms", [])):
        pts = np.asarray(room["outline"], float)
        polys.append(Polygon(pts))
        for i in range(len(pts)):
            a, b = pts[i], pts[(i + 1) % len(pts)]
            if np.hypot(*(b - a)) > 0:
                edges.append((ri, i, a, b))
    if not edges:
        return
    A = np.array([e[2] for e in edges])
    B = np.array([e[3] for e in edges])
    L = np.hypot(*(B - A).T)
    D = (B - A) / L[:, None]
    N = np.stack([-D[:, 1], D[:, 0]], 1)
    tol = EDGE_END_M / unit_m
    seen = set()

    def report(k, drawn_m, handle, extra_pts, what):
        measured = float(L[k] * unit_m)
        key = (k, round(drawn_m, 4), what)
        if key in seen:
            return
        seen.add(key)
        if abs(measured / drawn_m - 1) > DIM_TOL:
            ri, i = edges[k][0], edges[k][1]
            out.append({"path": f"storeys[{si}].rooms[{ri}].outline[{i}]", "kind": "dimension", "what": what,
                        "drawn": round(drawn_m, 4), "measured": round(measured, 4), "ratio": round(measured / drawn_m, 4),
                        "unit": "m", "sheet": sid, "handle": handle, "storey": st["name"], "room": st["rooms"][ri]["id"],
                        "crop": _crop([A[k], B[k], *extra_pts], unit_m)})

    for dm in data.get("dimensions", []):
        if not dm.get("p1") or not dm.get("p2"):
            continue
        p1, p2 = np.array(dm["p1"], float), np.array(dm["p2"], float)
        v = p2 - p1
        if np.hypot(*v) == 0:
            continue
        cm = number(dm.get("text"))
        drawn = cm / 100 if cm else (dm.get("measured") or 0) * unit_m
        if drawn <= 0:
            continue
        for k in range(len(edges)):
            if not _parallel(v, D[k]):
                continue
            t = np.array([(p1 - A[k]) @ D[k], (p2 - A[k]) @ D[k]])
            lat = np.array([(p1 - A[k]) @ N[k], (p2 - A[k]) @ N[k]])
            if abs(t.min()) <= tol and abs(t.max() - L[k]) <= tol and np.abs(lat).max() <= 2 * tol:
                report(k, drawn, dm["handle"], [p1, p2], "DIMENSION")

    for tx in data.get("texts", []):
        cm = number(tx["text"])
        if cm is None or cm <= 0:
            continue
        drawn = cm / 100
        pt = np.array([tx["x"], tx["y"]], float)
        if any(shapely.contains_xy(p, pt[0], pt[1]) for p in polys):
            continue                                    # inside a room: an area or a label
        rot = math.radians(tx.get("rotation", 0.0))
        td = np.array([math.cos(rot), math.sin(rot)])
        t = np.einsum("ij,ij->i", pt - A, D)
        lat = np.abs(np.einsum("ij,ij->i", pt - A, N))
        par = np.abs(td[0] * D[:, 1] - td[1] * D[:, 0]) <= math.sin(math.radians(PARALLEL_DEG))
        size = L * unit_m / drawn
        ok = par & (t >= 0) & (t <= L) & (lat * unit_m <= BESIDE_M) & (size >= GATE[0]) & (size <= GATE[1])
        if ok.any():
            k = int(np.argmin(np.where(ok, lat, np.inf)))
            report(k, drawn, tx["handle"], [pt], "text")


def item_key(m):
    """The item a mismatch is about, as [type, storey, id]; the reader answers once per item."""
    k = m["kind"]
    if k in ("dimension", "area"):
        return ["room", m["storey"], m["room"]]
    if k == "opening_width":
        return ["opening", m["storey"], m["opening"]]
    if k == "storey_height":
        return ["storey", m["storey"], ""]
    return ["facade", m["storey"], m["side"]]


def planfix_changed(read_dir) -> dict:
    """{(type, storey, id): time} of the second-look items a planfix answer (`<read dir>/planfix_<sheet>.json`, its
    `changed`) corrected, with that answer file's mtime_ns: a room or an opening by its id on each storey the sheet draws (a
    `like` storey too); a changed opening also makes the facade items of those storeys new (id "*": any side). An outline or
    a balcony change concerns the storey outline only: no second-look item."""
    read = Path(read_dir)
    f = read / "set.json"
    try:
        storeys = (json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}).get("storeys") or []
    except ValueError:
        storeys = []
    sheet_of = {norm(s.get("name", "")): s for s in storeys if isinstance(s, dict)}

    def sheet(s):                                              # a `like` storey is drawn on its source storey's sheet
        for _ in range(len(sheet_of) + 1):
            if not s.get("like"):
                return s.get("sheet")
            s = sheet_of.get(norm(s["like"]), {})
        return None
    out = {}
    for f in sorted(read.glob("planfix_*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        sid, t = (d.get("sheet") if isinstance(d, dict) else None) or f.stem[len("planfix_"):], f.stat().st_mtime_ns
        names = [n for n, s in sheet_of.items() if sheet(s) == sid]
        for c in (d.get("changed") or []) if isinstance(d, dict) else []:
            what = c.get("what") if isinstance(c, dict) else None
            for n in names if what in ("room", "opening") and c.get("id") not in (None, "") else []:
                out[(what, n, str(c["id"]))] = max(t, out.get((what, n, str(c["id"])), 0))
                if what == "opening":
                    out[("facade", n, "*")] = max(t, out.get(("facade", n, "*"), 0))
    return out


def changed_at(changed: dict, key):
    """The time of the planfix that changed this second-look item [type, storey, id], or None."""
    typ, storey, ident = key
    return changed.get((typ, norm(storey), "*" if typ == "facade" else str(ident)))


def second_look_log(read_dir) -> list:
    """The verdicts of `<read dir>/second_look.json` without those a planfix overrode: an answer about an item a planfix
    changed counts only when it is newer than that planfix answer (`at`: the answer file's mtime_ns)."""
    f = Path(read_dir) / "second_look.json"
    log = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
    changed = planfix_changed(read_dir) if log else {}
    return [v for v in log if (t := changed_at(changed, v["key"])) is None or (v.get("at") or 0) > t]


def settle(mism, read_dir):
    """Split the mismatches by `<read dir>/second_look.json`: those whose item the reader last answered "kept" or
    "drawing_disagrees" are settled (with the verdict), the rest stay open. A later answer replaces an earlier one; an
    answer older than a planfix that changed its item does not count (`second_look_log`)."""
    last = {}
    for v in second_look_log(read_dir):
        last[tuple(v["key"])] = v
    open_, settled = [], []
    for m in mism:
        v = last.get(tuple(item_key(m)))
        if v and v["verdict"] in ("kept", "drawing_disagrees"):
            settled.append({**m, "verdict": v["verdict"], "reason": v.get("reason"), "answer": v["id"]})
        else:
            open_.append(m)
    return open_, settled


def areas_as_read(brief):
    """{room path: area in m2} of the rooms as the reader drew them; call it before the snap moves the corners."""
    u2 = brief["unit_m"] ** 2
    return {f"storeys[{si}].rooms[{ri}]": round(abs(Polygon(r["outline"]).area) * u2, 3)
            for si, st in enumerate(brief.get("storeys", [])) for ri, r in enumerate(st.get("rooms", []))}


def compare(brief, ingest_dir, as_read=None):
    unit_m = brief["unit_m"]
    rooms, mism, cache = [], [], {}
    storeys = brief.get("storeys", [])
    for si, st in enumerate(storeys):
        sid = st.get("sheet")
        for ri, room in enumerate(st.get("rooms", [])):
            area = abs(Polygon(room["outline"]).area) * unit_m ** 2
            at = room.get("area_text")
            row = {"path": f"storeys[{si}].rooms[{ri}]", "storey": st["name"], "id": room["id"], "name": room["name"],
                   "area": round(area, 3), "area_text": at, "ratio": round(area / at, 4) if at else None}
            if as_read is not None:                    # the area before the snap, beside the snapped one
                row["area_read"] = as_read.get(row["path"])
            row["ok"] = None if not at else abs(area / at - 1) <= AREA_TOL
            rooms.append(row)
            if row["ok"] is False:
                mism.append({"path": row["path"], "kind": "area", "drawn": at, "measured": row["area"], "ratio": row["ratio"],
                             "unit": "m2", "sheet": sid, "storey": st["name"], "room": room["id"],
                             "crop": _crop(room["outline"], unit_m)})
        if sid and st.get("rooms"):
            _storey_dims(brief, si, st, ingest_dir, cache, mism)
        for oi, op in enumerate(st.get("openings", [])):
            w = tag_width_m(op.get("tag"))
            a, b = np.asarray(op["at"], float)
            measured = float(np.hypot(*(b - a)) * unit_m)
            if w and abs(measured / w - 1) > OPENING_TOL:
                mism.append({"path": f"storeys[{si}].openings[{oi}]", "kind": "opening_width", "drawn": round(w, 4),
                             "measured": round(measured, 4), "ratio": round(measured / w, 4), "unit": "m", "sheet": sid,
                             "storey": st["name"], "opening": op["id"], "tag": op["tag"], "crop": _crop([a, b], unit_m)})
        if si + 1 < len(storeys):
            diff = storeys[si + 1]["level"] - st["level"]
            if abs(st["height"] - diff) > HEIGHT_TOL_M:
                sheet_id = (st.get("ev") or {}).get("sheet") or sid
                reg = next((s["region"] for s in brief.get("sheets", []) if s["id"] == sheet_id), None)
                mism.append({"path": f"storeys[{si}].height", "kind": "storey_height", "drawn": round(diff, 3),
                             "measured": st["height"], "ratio": round(st["height"] / diff, 4) if diff else None, "unit": "m",
                             "sheet": sheet_id, "storey": st["name"], "crop": reg})
    return rooms, mism
