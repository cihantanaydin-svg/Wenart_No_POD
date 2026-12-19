"""The plan's furniture as numbered candidates, for the reader to name (pass 7).

candidates(brief, ingest, storey, room)   the things the plan sheet draws inside a room, numbered row by row from the top left
card(brief, ingest, storey, room, cands, png)   the plan around the room with each candidate's number on it
write_job(brief_path, ingest, read, rooms_dir, rooms)   the cards, read/furniture_candidates.json and the job file
                           read/jobs/furniture.md; the reader writes read/furniture.json (prompt_furniture.md)

The DWG gives the geometry (a drawn entity, or a few small loose lines that touch), the reader gives the meaning.
No rule about layer or block names: a candidate is only a shape of the right size inside the room.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from shapely import contains_xy
from shapely.geometry import MultiPoint, Polygon

from wenart2.check.sheetfiles import brief_region, sheet_files

HERE = Path(__file__).resolve().parent
MAX_PER_ROOM = 80
MIN_SEGS = 4               # an entity with fewer segments is a loose line
INSIDE = 0.8               # share of an entity's segment midpoints that must lie in the room
LONG_M = (0.25, 4.5)       # the long side of a piece
SHORT_MIN_M = 0.15
SHRINK_M = 0.05            # loose lines count when they lie this far inside the room (not on its walls)
TOUCH_M = 0.02
ROW_M = 0.5                # candidates whose middles differ by less than this in y are one row
COLORS = [(220, 40, 40), (30, 110, 220), (20, 150, 60), (230, 130, 0), (160, 40, 200), (0, 150, 170)]
GREY, PURPLE = (205, 205, 205), (150, 60, 200)
TR = str.maketrans("ÇçĞğİıÖöŞşÜü", "CcGgIiOoSsUu")


def safe(name: str) -> str:
    """A file-safe name: Turkish letters as plain ones, anything else but letters, digits, `_`, `-`, `.` as `_`."""
    return re.sub(r"[^A-Za-z0-9_.-]", "_", name.translate(TR))


def _find(brief: dict, storey_name: str, room_id: str):
    """(storey, plan storey, room): a storey that is a copy (`like`) draws its rooms and sheet where the original does."""
    st = {s["name"]: s for s in brief["storeys"]}
    s = st[storey_name]
    plan = st[s["like"]] if s.get("like") else s
    room = next(r for r in plan["rooms"] if r["id"] == room_id)
    return s, plan, room


def _sheet(brief: dict, ingest, plan: dict):
    f = sheet_files(ingest, plan["sheet"], brief_region(brief, plan["sheet"]))
    if f is None or not f.segments.is_file():
        return None, None, [], {}
    z = np.load(f.segments, allow_pickle=True)
    inserts = {r["handle"]: r for r in (f.data().get("inserts") or []) if r.get("handle")}
    return z["seg"], z["seg_ent"], [str(h) for h in z["ent_handle"]], inserts


def _rect(points: np.ndarray, unit_m: float):
    """(four corners, [long, short] in metres) of the minimum rotated rectangle of the points."""
    r = MultiPoint([tuple(p) for p in points]).minimum_rotated_rectangle
    if r.geom_type != "Polygon":
        return None, [0.0, 0.0]
    c = np.array(r.exterior.coords)[:4]
    a, b = np.linalg.norm(c[1] - c[0]) * unit_m, np.linalg.norm(c[2] - c[1]) * unit_m
    return c, sorted([float(a), float(b)], reverse=True)


def _fits(size) -> bool:
    return LONG_M[0] <= size[0] <= LONG_M[1] and size[1] >= SHORT_MIN_M


def _groups(seg: np.ndarray, tol: float) -> list[np.ndarray]:
    """Index lists of segments that touch (an end of one within `tol` of an end of another)."""
    parent = list(range(len(seg)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    cells: dict = {}
    for i, s in enumerate(seg):
        for p in (s[:2], s[2:]):
            cx, cy = int(p[0] // tol), int(p[1] // tol)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for j, q in cells.get((cx + dx, cy + dy), ()):
                        if j != i and abs(q[0] - p[0]) <= tol and abs(q[1] - p[1]) <= tol:
                            parent[find(i)] = find(j)
            cells.setdefault((cx, cy), []).append((i, p))
    out: dict = {}
    for i in range(len(seg)):
        out.setdefault(find(i), []).append(i)
    return [np.array(v) for v in out.values()]


def _merge_nested(parts: list, seg: np.ndarray, unit: float) -> list:
    """Parts of one entity whose rectangles overlap by half of the smaller one are one piece (a cushion on its chair)."""
    parts = list(parts)
    i = 0
    while i < len(parts):
        a = Polygon(parts[i][1])
        for j in range(i + 1, len(parts)):
            b = Polygon(parts[j][1])
            if a.intersection(b).area >= 0.5 * min(a.area, b.area):
                idx = np.concatenate([parts[i][0], parts[j][0]])
                corners, size = _rect(seg[idx].reshape(-1, 2), unit)
                parts[i] = (idx, corners, size, parts[i][3], parts[i][4])
                del parts[j]
                i -= 1
                break
        i += 1
    return parts


def _long_runs(seg: np.ndarray, unit: float) -> np.ndarray:
    """True for the segments of a straight run longer than a piece can be: segments on one line (within 0.5 degrees and
    1 cm) that touch end to end. A grid line, an axis or a floor joint drawn in short pieces would join the pieces it crosses."""
    out = np.zeros(len(seg), bool)
    if not len(seg):
        return out
    d = seg[:, 2:] - seg[:, :2]
    ang = np.mod(np.arctan2(d[:, 1], d[:, 0]), np.pi)
    ang = np.where(ang > np.pi - np.radians(0.25), 0.0, ang)
    n = np.column_stack([-np.sin(ang), np.cos(ang)])
    t = np.column_stack([np.cos(ang), np.sin(ang)])
    off = (seg[:, :2] * n).sum(axis=1)
    key = np.column_stack([np.round(np.degrees(ang) / 0.5), np.round(off * unit / 0.01)]).astype(np.int64)
    a0, a1 = (seg[:, :2] * t).sum(axis=1), (seg[:, 2:] * t).sum(axis=1)
    lo, hi = np.minimum(a0, a1), np.maximum(a0, a1)
    order = np.lexsort((lo, key[:, 1], key[:, 0]))
    start = 0
    for k in range(1, len(order) + 1):
        new_line = k == len(order) or (key[order[k]] != key[order[k - 1]]).any()
        gap = not new_line and lo[order[k]] - hi[order[start:k]].max() > TOUCH_M / unit
        if new_line or gap:
            run = order[start:k]
            if (hi[run].max() - lo[run].min()) * unit > LONG_M[1]:
                out[run] = True
            start = k
    return out


def candidates(brief: dict, ingest_dir, storey_name: str, room_id: str) -> list[dict]:
    """[{"n", "outline", "handle", "block", "size_m": [long, short], "segs"}]: the pieces the plan sheet draws in the room."""
    unit = brief["unit_m"]
    _, plan, room = _find(brief, storey_name, room_id)
    seg, ent, handles, inserts = _sheet(brief, ingest_dir, plan)
    if seg is None or len(seg) == 0:
        return []
    ring = Polygon(room["outline"]).buffer(0)
    inner = ring.buffer(-SHRINK_M / unit)
    mid = (seg[:, :2] + seg[:, 2:]) / 2
    inside = contains_xy(ring, mid[:, 0], mid[:, 1])
    n_ent = len(handles)
    count = np.bincount(ent, minlength=n_ent)
    in_count = np.bincount(ent, weights=inside, minlength=n_ent)
    found = []
    for e in np.flatnonzero((count >= MIN_SEGS) & (in_count >= INSIDE * count)):
        idx = np.flatnonzero(ent == e)
        h = handles[e]
        block = (inserts.get(h) or {}).get("block") or None
        parts = []                      # one drawn entity can hold several pieces (a table block with its chairs): the touching
        for g in _groups(seg[idx], TOUCH_M / unit):     # parts that are a piece each, if there are two or more of them
            if len(g) >= MIN_SEGS:
                corners, size = _rect(seg[idx[g]].reshape(-1, 2), unit)
                if corners is not None and _fits(size):
                    parts.append((idx[g], corners, size, h, block))
        parts = _merge_nested(parts, seg, unit)
        if len(parts) >= 2:
            found += parts
            continue
        corners, size = _rect(seg[idx].reshape(-1, 2), unit)
        if corners is not None and _fits(size):
            found.append((idx, corners, size, h, block))
    length = np.hypot(seg[:, 2] - seg[:, 0], seg[:, 3] - seg[:, 1]) * unit
    in_room = contains_xy(inner, mid[:, 0], mid[:, 1]) if not inner.is_empty else np.zeros(len(seg), bool)
    # Loose lines: what no piece above took. A sofa drawn as plain lines with corner arcs is such a set: the arcs are
    # small entities of their own, and without them its lines do not touch. Entities larger than a piece stay out.
    taken = np.zeros(len(seg), bool)
    for idx, *_ in found:
        taken[idx] = True
    lo = np.full((n_ent, 2), np.inf)
    hi = np.full((n_ent, 2), -np.inf)
    for col in (slice(0, 2), slice(2, 4)):
        np.minimum.at(lo, ent, seg[:, col])
        np.maximum.at(hi, ent, seg[:, col])
    small = ((hi - lo).max(axis=1) * unit <= LONG_M[1])[ent]
    loose = np.flatnonzero(~taken & small & in_room & (length <= LONG_M[1]))            # no axis or grid line joins pieces
    loose = loose[~_long_runs(seg[loose], unit)]                                        # nor one drawn in short pieces
    for g in _groups(seg[loose], TOUCH_M / unit):
        if len(g) >= MIN_SEGS:
            idx = loose[g]
            corners, size = _rect(seg[idx].reshape(-1, 2), unit)
            if corners is not None and _fits(size):
                found.append((idx, corners, size, None, None))
    found.sort(key=lambda f: -f[2][0] * f[2][1])
    found = found[:MAX_PER_ROOM]
    mids = np.array([f[1].mean(axis=0) for f in found]) if found else np.zeros((0, 2))
    order, row_y = [], None                       # rows from the top of the sheet down, each from left to right
    for i in np.argsort(-mids[:, 1], kind="stable"):
        if row_y is None or row_y - mids[i, 1] > ROW_M / unit:
            order.append([])
            row_y = mids[i, 1]
        order[-1].append(i)
    out = []
    for row in order:
        for i in sorted(row, key=lambda i: mids[i, 0]):
            idx, corners, size, h, block = found[i]
            out.append({"n": len(out) + 1, "outline": [[float(x), float(y)] for x, y in corners], "handle": h, "block": block,
                        "size_m": [round(size[0], 3), round(size[1], 3)], "segs": seg[idx].tolist()})
    return out


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def card(brief: dict, ingest_dir, storey_name: str, room_id: str, cands: list[dict], out_png, px_per_m: float = 90) -> Path:
    """The plan around the room (its bounds plus 0.6 m), up on the sheet is up in the picture."""
    unit = brief["unit_m"]
    _, plan, room = _find(brief, storey_name, room_id)
    ring = np.array(room["outline"], float)
    m = 0.6 / unit
    x0, y0, x1, y1 = ring[:, 0].min() - m, ring[:, 1].min() - m, ring[:, 0].max() + m, ring[:, 1].max() + m
    k = px_per_m * unit
    img = Image.new("RGB", (int((x1 - x0) * k) + 1, int((y1 - y0) * k) + 1), "white")
    d = ImageDraw.Draw(img)

    def px(q):
        return ((q[0] - x0) * k, (y1 - q[1]) * k)

    seg = _sheet(brief, ingest_dir, plan)[0]
    if seg is not None and len(seg):
        keep = ((np.maximum(seg[:, 0], seg[:, 2]) >= x0) & (np.minimum(seg[:, 0], seg[:, 2]) <= x1)
                & (np.maximum(seg[:, 1], seg[:, 3]) >= y0) & (np.minimum(seg[:, 1], seg[:, 3]) <= y1))
        for s in seg[keep]:
            d.line([px(s[:2]), px(s[2:4])], fill=GREY, width=1)
    d.line([px(q) for q in list(ring) + [ring[0]]], fill=PURPLE, width=3)
    font = _font(max(14, int(px_per_m * 0.2)))
    boxes = []
    for c in cands:
        col = COLORS[(c["n"] - 1) % len(COLORS)]
        for s in c["segs"]:
            d.line([px(s[:2]), px(s[2:4])], fill=(0, 0, 0), width=1)
        o = [px(q) for q in c["outline"]]
        d.line(o + [o[0]], fill=col, width=2)
        cx, cy = np.mean([p[0] for p in o]), np.mean([p[1] for p in o])
        l, t, r, b = d.textbbox((0, 0), str(c["n"]), font=font)
        w, h = r - l + 6, b - t + 4
        box = [cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2]
        while any(box[0] < q[2] and q[0] < box[2] and box[1] < q[3] and q[1] < box[3] for q in boxes):
            box[1] += h
            box[3] += h
        boxes.append(box)
        d.rectangle(box, fill="white")
        d.text((box[0] + 3 - l, box[1] + 2 - t), str(c["n"]), fill=col, font=font)
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png)
    return out_png


def _row(brief: dict, storey_name: str, room_id: str) -> dict:
    s, plan, room = _find(brief, storey_name, room_id)
    return {"storey": s["name"], "room": room_id, "name": room.get("name"), "type": room.get("type"), "sheet": plan["sheet"]}


def job_text(brief: dict, rows: list[dict], read) -> str:
    read = Path(read).resolve()
    rooms = "\n".join(f"- room `{r['key']}`: {r['name']}, type {r['type']}, sheet {r['sheet']}\n"
                      f"  - card: {Path(r['card']).resolve()}\n  - candidates: {len(r['candidates'])}" for r in rows)
    return (f"# Job furniture\n\nPass 7: what the plan's drawn furniture is, project {read.parent.name}.\n\n"
            "Do this one job, then stop. Do not read other files than the ones named here and write nothing else.\n\n"
            f"## Read first, in this order\n1. {HERE / 'prompt_common.md'}\n2. {HERE / 'prompt_furniture.md'}\n\n"
            f"## Rooms\n{rooms}\n\n## Output\n{read / 'furniture.json'}\n")


def write_job(brief_path, ingest_dir, read_dir, rooms_dir, rooms: list[str]) -> Path | None:
    """The cards into `rooms_dir`, furniture_candidates.json and jobs/furniture.md into `read_dir`; None when no room has a candidate."""
    brief = json.loads(Path(brief_path).read_text(encoding="utf-8"))
    read_dir, rooms_dir = Path(read_dir), Path(rooms_dir)
    rows, saved = [], {}
    for key in rooms:
        storey, room = key.split("/", 1)
        cands = candidates(brief, ingest_dir, storey, room)
        if not cands:
            continue
        png = card(brief, ingest_dir, storey, room, cands, rooms_dir / f"furniture_{safe(key.replace('/', '_'))}.png")
        row = {**_row(brief, storey, room), "key": key, "card": str(png), "candidates": cands}
        rows.append(row)
        saved[key] = {"sheet": row["sheet"], "card": str(png), "candidates": [{k: v for k, v in c.items() if k != "segs"} for c in cands]}
    if not rows:
        return None
    read_dir.mkdir(parents=True, exist_ok=True)
    (read_dir / "furniture_candidates.json").write_text(json.dumps({"rooms": saved}, indent=1, ensure_ascii=False), encoding="utf-8")
    job = read_dir / "jobs" / "furniture.md"
    job.parent.mkdir(parents=True, exist_ok=True)
    job.write_text(job_text(brief, rows, read_dir), encoding="utf-8")
    return job


def main(argv=None):
    ap = argparse.ArgumentParser(prog="wenart2.read.furniture", description=__doc__.split("\n")[0])
    ap.add_argument("brief")
    ap.add_argument("ingest")
    ap.add_argument("read")
    ap.add_argument("--rooms-dir", required=True)
    ap.add_argument("--rooms", nargs="+", required=True, help='"<storey name>/<room id>" ...')
    a = ap.parse_args(sys.argv[1:] if argv is None else argv)
    job = write_job(a.brief, a.ingest, a.read, a.rooms_dir, a.rooms)
    print(job or "no candidates in these rooms")
    return 0 if job else 1


if __name__ == "__main__":
    raise SystemExit(main())
