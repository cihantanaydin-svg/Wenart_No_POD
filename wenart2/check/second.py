"""The reader's second look at the mismatches (pipeline step 3, last part).

    python -m wenart2.check packets <ingest dir> <check dir> --out <dir>
        One packet per item with open mismatches (a room, an opening, a storey, or a facade side and storey):
        `<id>.json` (the item as it stands, its path, storey, sheet, the mismatches with the drawing's text or tag and
        its handle) and `<id>.png` (the sheet around the item, at least 1.5 m on every side, drawn by ingest's `crop`,
        with the item drawn over it in colour). A facade packet also has `<id>_plan.png`; a `facade_offset`
        mismatch (a matched pair whose positions differ) lands in the facade packet of its side and plan storey: the elevation
        opening with an orange line where the plan puts it, and the plan opening. `packets.json` lists them per
        sheet. A dimension mismatch of a room whose area as read (before the snap) is within 5 % of
        its area text is held back: the area already confirms the room.
    python -m wenart2.check apply <read dir> <answers dir> [--packets <dir>]
        The reader writes `<id>.answer.json` = {"id", "verdict": corrected | kept | drawing_disagrees, "item", "reason"}
        for each packet. `corrected` items go back into the plan_<sheet>.json or vertical.json they came from;
        every verdict is appended to `<read dir>/second_look.json`, which the next check reads (compare.settle); an answer that
        ends with a note is logged too (with the note), so it is applied once.
        In a facade answer an entry without `index` (elevation) or with an `id` not on the plan (plan) is added; an
        entry `{"index": n, "delete": true}` or `{"id": "...", "delete": true}` is removed. Indices mean the openings
        the packet showed (matched by storey, kind, x, width; one no longer there is skipped with a note): replacements first, then deletions from the highest index down, then additions at the end.
        An answer file already applied (same bytes, noted in second_look.json) is skipped, so a second run changes nothing.
        After a planfix (`<read dir>/planfix_<sheet>.json` lists the items it changed; an outline change concerns the storey
        outline only) an answer older than that file is applied only to an item the planfix did not change, and its verdict
        no longer settles a changed item: a mismatch there is a new packet (compare.second_look_log).
"""
import argparse
import hashlib
import json
import re
import unicodedata
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from wenart2.check import compare as cmp
from wenart2.check import facade as fac
from wenart2.check import merge as mrg
from wenart2.check.sheetfiles import brief_region, sheet_files, sheet_json
from wenart2.ingest import render
from wenart2.ingest import run as ing

MARGIN_M = 1.5
VERDICTS = ("corrected", "kept", "drawing_disagrees")
ITEM, BAD, EVIDENCE = (230, 0, 200), (255, 110, 0), (0, 110, 255)     # magenta, orange, blue
ITEM_PATH = re.compile(r"storeys\[(\d+)\]\.(rooms|openings)\[(\d+)\]")
FACADE_PATH = re.compile(r"facade\.sides\[(\d+)\]\.openings\[(\d+)\]")


def _load(path, default=None):
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def _dump(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def slug(text):
    s = str(text).replace("İ", "I").replace("ı", "i")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-") or "x"


# ---------------------------------------------------------------- pictures

def _box(pts, g):
    p = np.asarray(pts, float).reshape(-1, 2)
    return [float(p[:, 0].min() - g), float(p[:, 1].min() - g), float(p[:, 0].max() + g), float(p[:, 1].max() + g)]


def _union(boxes):
    b = np.array([x for x in boxes if x], float)
    return [float(b[:, 0].min()), float(b[:, 1].min()), float(b[:, 2].max()), float(b[:, 3].max())]


def _data_sheet(ingest_dir, sid, region):
    """The ingest sheet to draw from: `sid`, or when it has no files (a sheet the reader split off a bigger one) the
    sheet whose region holds the middle of `region`."""
    f = sheet_files(ingest_dir, sid, region)
    return f.base if f else sid


def _picture(ingest_dir, sid, region, shapes, dest):
    """Crop with ingest's `crop`, then draw `shapes` [(kind, points, colour, label)] over it. Returns an error text or None."""
    try:
        view = ing.crop(Path(ingest_dir), _data_sheet(ingest_dir, sid, region), region, dest)
    except (OSError, KeyError, ValueError) as e:
        return f"no picture: {e}"
    im = Image.open(dest).convert("RGB")
    d = ImageDraw.Draw(im)
    f = render.font(15)
    for kind, pts, col, label in shapes:
        a = np.asarray(pts, float).reshape(-1, 2)
        u, v = view.to_px(a[:, 0], a[:, 1])
        xy = [(float(x), float(y)) for x, y in zip(u, v)]
        if kind == "poly":
            d.line(xy + [xy[0]], fill=col, width=4)
        elif kind == "line":
            d.line(xy, fill=col, width=6 if col == ITEM else 4)
        elif kind == "ring":
            x, y = xy[0]
            d.ellipse([x - 16, y - 16, x + 16, y + 16], outline=col, width=3)
        if label:
            x, y = xy[0][0] + 8, xy[0][1] - 22
            box = d.textbbox((x, y), label, font=f)
            d.rectangle([box[0] - 2, box[1] - 2, box[2] + 2, box[3] + 2], fill=(255, 255, 255))
            d.text((x, y), label, fill=col, font=f)
    im.save(dest)
    return None


# ---------------------------------------------------------------- packets

def _loc(path):
    """'storeys[2].rooms[5].outline[1]' -> (2, 'rooms', 5)"""
    si, part, k = ITEM_PATH.search(path).groups()
    return int(si), part, int(k)


def _row(m, data):
    """One mismatch as the reader sees it: what the drawing says, what code measured, the text or tag and its handle."""
    row = {k: m[k] for k in ("kind", "what", "drawn", "measured", "difference", "unit", "tag", "where", "side", "elevation_sheet",
                             "elevation_opening", "elevation_storey", "note") if k in m}
    h = m.get("handle")
    if h:
        row["handle"] = h
        hit = next((x for x in data.get("dimensions", []) + data.get("texts", []) if x.get("handle") == h), None)
        if hit:
            row["text"] = hit.get("text")
    return row


def _evidence(m, data):
    """Shapes for the drawing's own dimension or number text behind a dimension mismatch."""
    h = m.get("handle")
    for dm in data.get("dimensions", []):
        if dm.get("handle") == h and dm.get("p1") and dm.get("p2"):
            return [("line", [dm["p1"], dm["p2"]], EVIDENCE, f"dimension {dm.get('text')}")]
    for tx in data.get("texts", []):
        if tx.get("handle") == h:
            return [("ring", [[tx["x"], tx["y"]]], EVIDENCE, f"text {tx['text']}")]
    return []


def _sheet_data(ingest_dir, sid, cache, region=None):
    if sid not in cache:
        cache[sid] = sheet_json(ingest_dir, sid, region, {"texts": [], "dimensions": []})
    return cache[sid]


def _one(brief, key, ms, ingest_dir, cache):
    """Build the packet of one item: (packet dict, [(region, shapes, kind of picture)])."""
    unit_m = brief["unit_m"]
    g = MARGIN_M / unit_m
    typ, storey, ident = key
    m0 = ms[0]
    data = _sheet_data(ingest_dir, m0["sheet"], cache, brief_region(brief, m0["sheet"]))
    pk = {"type": typ, "storey": storey, "sheet": m0["sheet"], "unit_m": unit_m, "mismatches": [_row(m, data) for m in ms]}
    pics = []
    if typ in ("room", "opening"):
        si, part, k = _loc(m0["path"])
        st = brief["storeys"][si]
        item = st[part][k]
        pk.update(path=f"storeys[{si}].{part}[{k}]", item=item, targets=[{"part": part, "storey": st["name"], "sheet": st.get("sheet"), "id": item["id"]}])
        if typ == "room":
            out = np.asarray(item["outline"], float)
            area = max(m["measured"] for m in ms if m["kind"] == "area") if any(m["kind"] == "area" for m in ms) else None
            label = f"{item['id']} {item['name']}" + (f": outline {area} m2, area text {item.get('area_text')}" if area else "")
            shapes = [("poly", out, ITEM, label)]
            boxes = [_box(out, g)] + [m["crop"] for m in ms]
            for m in ms:
                if m["kind"] == "dimension":
                    i = int(re.search(r"outline\[(\d+)\]", m["path"]).group(1))
                    shapes.append(("line", [out[i], out[(i + 1) % len(out)]], BAD, f"drawn {m['drawn']} m, measured {m['measured']} m"))
                    shapes += _evidence(m, data)
        else:
            a, b = np.asarray(item["at"], float)
            m = ms[0]
            shapes = [("line", [a, b], ITEM, f"{item['id']} {item.get('tag') or ''}: tag {m['drawn']} m, measured {m['measured']} m")]
            boxes = [_box([a, b], g)]
        pics.append((_union(boxes), shapes, "plan"))
    elif typ == "storey":
        st = next(s for s in brief["storeys"] if s["name"] == storey)
        pk.update(path=m0["path"], item={k: st.get(k) for k in ("name", "level", "height", "ev", "conf", "by")}, targets=[{"part": "storey", "storey": storey}])
        if m0.get("crop"):
            pics.append((m0["crop"], [("label", [m0["crop"][:2]], ITEM, f"{storey}: height {m0['measured']} m, level difference {m0['drawn']} m")], "section"))
    else:                                                    # facade: elevation openings and plan openings of one side and storey
        side = ident
        stn = mrg.norm(storey)
        elev = [m for m in ms if m.get("where") == "elevation"]
        plan = [m for m in ms if m.get("where") == "plan"]
        off = [m for m in ms if m["kind"] == "facade_offset"]       # a matched pair whose positions differ: plan opening and elevation opening
        sides = brief["facade"]["sides"]
        epath = elev[0]["path"] if elev else off[0]["elevation_path"] if off else None
        ai = int(FACADE_PATH.search(epath).group(1)) if epath else next(i for i, s in enumerate(sides) if s["side"] == side)
        eitems, seen = [], set()
        shapes, boxes = [], []
        sheet_row = next((s for s in brief.get("sheets", []) if s["id"] == sides[ai]["sheet"]), {})
        st = next((s for s in brief["storeys"] if mrg.norm(s["name"]) == stn), None)

        def draw_elevation(j, ste, crop, plan_x=None):
            """The elevation opening j of side ai in the picture, with the plan's position as an orange line when `plan_x` is given."""
            o = sides[ai]["openings"][j]
            eitems.append({"index": j, **o})
            seen.add(j)
            x0, x1 = o["x"] - o["width"] / 2 / unit_m, o["x"] + o["width"] / 2 / unit_m
            if sheet_row.get("zero_y") is not None and ste is not None:
                y0 = sheet_row["zero_y"] + (ste["level"] + (o.get("sill") or 0.0)) / unit_m
                y1 = y0 + (o.get("height") or ste["height"]) / unit_m
            else:
                y0, y1 = crop[1], crop[3]
            shapes.append(("poly", [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], ITEM, f"#{j} {o['kind']} {o['width']} m"))
            boxes.append(_box([[x0, y0], [x1, y1]], g))
            if plan_x is not None:
                shapes.append(("line", [[plan_x, y0], [plan_x, y1]], BAD, "the plan puts it here"))
                boxes.append(_box([[plan_x, y0], [plan_x, y1]], g))

        for m in elev:
            draw_elevation(int(FACADE_PATH.search(m["path"]).group(2)), st, m["crop"])
        pitems, ptarget, pshapes, pboxes = [], {}, [], []
        for m in plan + off:
            si, _, k = _loc(m["path"])
            op = brief["storeys"][si]["openings"][k]
            pitems.append(op)
            ptarget[op["id"]] = {"storey": brief["storeys"][si]["name"], "sheet": brief["storeys"][si].get("sheet")}
            pshapes.append(("line", op["at"], ITEM, f"{op['id']} {op.get('tag') or ''}" + (f": {abs(m['difference'])} m from where the elevation draws it" if m["kind"] == "facade_offset" else "")))
            pboxes.append(_box(op["at"], g))
            ste = next((s for s in brief["storeys"] if mrg.norm(s["name"]) == mrg.norm(m.get("elevation_storey", ""))), None)
            if m["kind"] == "facade_offset" and m["elevation_path"].startswith(f"facade.sides[{ai}]") and m["elevation_opening"] not in seen:
                draw_elevation(m["elevation_opening"], ste, m["crop"], m["measured"] / unit_m)
        if not pitems and st is not None:                    # an elevation opening with no plan opening: show the storey's outline
            src = fac._sources(brief["storeys"])[brief["storeys"].index(st)]
            ring = brief["storeys"][src].get("outline") or []
            if len(ring) >= 3:
                pshapes.append(("poly", ring, EVIDENCE, f"{storey} outline, {side} side"))
                pboxes.append(_box(ring, g))
        pk.update(path=[m["path"] for m in ms], item={"side": side, "storey": storey, "elevation_openings": eitems, "plan_openings": pitems},
                  targets=[{"part": "facade", "side": side, "side_index": ai, "storey": storey, "plan": ptarget}], notes=sorted({m["note"] for m in ms}))
        if boxes:
            pk["sheet"] = sides[ai]["sheet"]
            pics.append((_union(boxes), shapes, "elevation"))
        if pboxes:
            psheet = next((m["sheet"] for m in plan + off), None) or (st or {}).get("sheet")
            pk["plan_sheet"] = psheet
            pics.append((_union(pboxes), pshapes, "plan", psheet))
    return pk, pics


def packets(ingest_dir, check_dir, out_dir):
    check_dir, out = Path(check_dir), Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    brief = _load(check_dir / "brief.json")
    mism = _load(check_dir / "mismatches.json", [])
    rooms = {r["path"]: r for r in (_load(check_dir / "check.json", {}) or {}).get("rooms", [])}
    groups, held = {}, {}
    for m in mism:
        if m["kind"] == "dimension":
            rp = re.sub(r"\.outline\[\d+\]$", "", m["path"])
            r = rooms.get(rp, {})
            if r.get("area_read") and r.get("area_text") and abs(r["area_read"] / r["area_text"] - 1) <= cmp.AREA_TOL:   # as read, before the snap
                held.setdefault(rp, []).append(m)
                continue
        groups.setdefault(tuple(cmp.item_key(m)), []).append(m)
    cache, by_sheet = {}, {}
    for key, ms in groups.items():
        pk, pics = _one(brief, key, ms, ingest_dir, cache)
        pid = f"{pk['sheet']}_{key[0]}_{slug(key[1])}" + (f"_{slug(key[2])}" if key[2] else "")
        pk = {"id": pid, **pk, "images": []}
        for n, (region, shapes, what, *psheet) in enumerate(pics):
            name = f"{pid}.png" if n == 0 else f"{pid}_plan.png"
            err = _picture(ingest_dir, psheet[0] if psheet else pk["sheet"], region, shapes, out / name)
            pk["images"].append({"file": None if err else name, "what": what, "region": [round(v, 2) for v in region], **({"error": err} if err else {})})
        _dump(out / f"{pid}.json", pk)
        by_sheet.setdefault(pk["sheet"], []).append({"id": pid, "type": key[0], "storey": key[1], "item": key[2],
                                                     "mismatches": len(ms), "images": [i["file"] for i in pk["images"]]})
    summary = {"packets": by_sheet, "n_packets": sum(map(len, by_sheet.values())), "n_mismatches_sent": sum(map(len, groups.values())),
               "held_back": sum(map(len, held.values())),
               "held_back_rooms": [{"path": p, "room": rooms[p]["id"], "storey": rooms[p]["storey"], "area": rooms[p]["area"],
                                    "area_text": rooms[p]["area_text"], "dimension_mismatches": len(v)} for p, v in held.items()]}
    _dump(out / "packets.json", summary)
    return summary


# ---------------------------------------------------------------- apply

def _set_sheet(read_dir, storey):
    """The plan sheet of a storey by set.json: a `like` storey has its source storey's sheet."""
    sj = _load(Path(read_dir) / "set.json", {}) or {}
    rows = {mrg.norm(s.get("name", "")): s for s in sj.get("storeys", [])}
    st = rows.get(mrg.norm(storey))
    for _ in range(len(rows)):
        if st is None or not st.get("like"):
            break
        st = rows.get(mrg.norm(st["like"]))
    return st.get("sheet") if st else None


def _plan_file(read_dir, storey, sheet):
    sid = _set_sheet(read_dir, storey)
    if sid and (Path(read_dir) / f"plan_{sid}.json").is_file():
        f = Path(read_dir) / f"plan_{sid}.json"
        return f, _load(f)
    for f in sorted(Path(read_dir).glob("plan_*.json")):
        p = _load(f)
        if p.get("storey") and mrg.norm(p["storey"]) == mrg.norm(storey):
            return f, p
    for f in sorted(Path(read_dir).glob("plan_*.json")):
        p = _load(f)
        if sheet and (p.get("sheet") or f.stem[len("plan_"):]) == sheet:
            return f, p
    return None, None


def _put_plan(read_dir, part, storey, sheet, item, add=False, delete=False, replace=True):
    """Replace the item with the same id in the storey's plan file; `delete` removes it, `add` appends it when it is not there.
    With `replace` False an item whose id is already in the file is refused (an add of an id the packet did not show)."""
    f, p = _plan_file(read_dir, storey, sheet)
    if p is None:
        return f"no plan file for storey {storey!r}"
    rows = p.setdefault(part, [])
    for k, old in enumerate(rows):
        if old.get("id") == item.get("id"):
            if not replace and not delete:
                return f"{part} id {item.get('id')!r} is already in {f.name} and the packet did not show it; not replaced"
            if delete:
                del rows[k]
            else:
                rows[k] = item
            _dump(f, p)
            return None
    if add and not delete:
        rows.append(item)
        _dump(f, p)
        return None
    return f"{part} id {item.get('id')!r} is not in {f.name}"


NO_ITEM = "verdict corrected without an item"
ELEV_KEY = ("storey", "kind", "x", "width")


def _same_opening(a, b):
    return all((a.get(k) == b.get(k)) or (isinstance(a.get(k), (int, float)) and isinstance(b.get(k), (int, float))
                                          and abs(a[k] - b[k]) <= 1e-6 * max(1.0, abs(a[k]))) for k in ELEV_KEY)


def _positions(rows, shown, indices):
    """{packet index: position in `rows` now}. An index the packet showed names that opening (storey, kind, x, width),
    wherever it stands now; two equal ones are taken in order. An index the packet did not show means the position."""
    pos, taken = {}, {}
    for i in sorted(indices):
        c = shown.get(i)
        if c is None:
            if isinstance(i, int) and 0 <= i < len(rows):
                pos[i] = i
            continue
        rank = sum(1 for j, o in shown.items() if j < i and _same_opening(o, c))
        hits = [k for k, r in enumerate(rows) if _same_opening(r, c)]
        if rank < len(hits):
            pos[i] = hits[rank]
    return pos


def _put_elevation(side, entries, shown=None):
    """Replacements by index, then deletions from the highest index down, then additions. Returns notes.
    `shown`: {index: opening} as the packet showed them; an index is matched to that opening, and skipped with a note
    when it is no longer in the side (so an answer applied twice, or edited, deletes nothing by a stale number)."""
    notes, rows = [], side["openings"] if side else []
    shown = shown or {}
    pos = _positions(rows, shown, {e["index"] for e in entries if e.get("index") is not None})
    lost = lambda i: notes.append(f"elevation opening {i} not in vertical.json" + (" any more (it was changed or deleted since the packet)" if i in shown else ""))  # noqa: E731
    for e in entries:
        i = e.get("index")
        if i is not None and not e.get("delete"):
            if i in pos:
                rows[pos[i]] = {k: x for k, x in e.items() if k not in ("index", "delete")}
            else:
                lost(i)
    dels = sorted({e["index"] for e in entries if e.get("delete") and e.get("index") is not None})
    for i in sorted(dels, key=lambda i: pos.get(i, -1), reverse=True):
        if i in pos:
            del rows[pos[i]]
        else:
            lost(i)
    for e in entries:
        if e.get("index") is None:
            if e.get("delete"):
                notes.append("elevation delete without an index")
            elif side is None or not e.get("storey"):
                notes.append("elevation opening to add has no storey" if side is not None else "no side in vertical.json to add to")
            else:
                new = {k: x for k, x in e.items() if k != "delete"}
                if new not in rows:                          # an answer half applied before is not added twice
                    rows.append(new)
    return notes


def _apply_one(read_dir, packet, a):
    """Write a corrected item into the read files. Returns a note when it could not."""
    t, item = packet["targets"][0], a.get("item")
    if not isinstance(item, dict):
        return NO_ITEM
    if t["part"] in ("rooms", "openings"):
        return _put_plan(read_dir, t["part"], t["storey"], t["sheet"], item)
    vf = Path(read_dir) / "vertical.json"
    v = _load(vf, {"storeys": []})
    notes = []
    if t["part"] == "storey":
        row = next((s for s in v.setdefault("storeys", []) if mrg.norm(s.get("name", "")) == mrg.norm(t["storey"])), None)
        if row is None:
            row = {"name": t["storey"]}
            v["storeys"].append(row)
        row.update({k: x for k, x in item.items() if k != "name"})
    else:
        sides = (v.get("facade") or {}).get("sides", [])
        k = t.get("side_index")
        side = sides[k] if isinstance(k, int) and 0 <= k < len(sides) and sides[k].get("side") == t["side"] \
            else next((s for s in sides if s.get("side") == t["side"]), None)
        shown = {e["index"]: e for e in (packet.get("item") or {}).get("elevation_openings", []) if isinstance(e, dict) and "index" in e}
        notes += _put_elevation(side, [e for e in item.get("elevation_openings", []) if isinstance(e, dict)], shown)
        for op in item.get("plan_openings", []):
            if not isinstance(op, dict):
                continue
            where = t["plan"].get(op.get("id")) or {"storey": t["storey"], "sheet": next(iter(t["plan"].values()), {}).get("sheet")}
            n = _put_plan(read_dir, "openings", where["storey"], where["sheet"], op, add=True, delete=bool(op.get("delete")),
                          replace=op.get("id") in t["plan"])
            if n:
                notes.append(n)
    _dump(vf, v)
    return "; ".join(notes) or None


def apply(read_dir, answers_dir, packets_dir=None):
    read, ans, pdir = Path(read_dir), Path(answers_dir), Path(packets_dir or answers_dir)
    log = _load(read / "second_look.json", [])
    changed = cmp.planfix_changed(read)
    results = []
    for f in sorted(ans.glob("*.answer.json")):
        a = _load(f)
        pk = _load(pdir / f"{a.get('id')}.json") if isinstance(a, dict) else None
        if pk is None or a.get("verdict") not in VERDICTS:
            results.append({"id": a.get("id") if isinstance(a, dict) else f.name, "verdict": None, "note": "no packet or unknown verdict; skipped"})
            continue
        t = pk["targets"][0]
        key = [{"rooms": "room", "openings": "opening"}.get(t["part"], t["part"]), t["storey"], t.get("id") or t.get("side") or ""]
        fixed = cmp.changed_at(changed, key)
        if fixed is not None and f.stat().st_mtime_ns < fixed:                # the planfix corrected this item after the answer
            results.append({"id": a["id"], "verdict": a["verdict"], "note": "the planfix changed this item after this answer; not applied"})
            continue
        digest = hashlib.sha1(f.read_bytes()).hexdigest()[:12]
        if any(x.get("id") == a["id"] and x.get("answer") == digest for x in log):      # this very answer was applied before
            results.append({"id": a["id"], "verdict": a["verdict"], "note": None, "already": True})
            continue
        note = _apply_one(read, pk, a) if a["verdict"] == "corrected" else None
        if note != NO_ITEM:                                  # an answer that was applied, with notes or not, is logged: it is not applied twice
            log.append({"id": a["id"], "key": key, "verdict": a["verdict"], "reason": a.get("reason"), "answer": digest,
                        "at": f.stat().st_mtime_ns, **({"note": note} if note else {})})
        results.append({"id": a["id"], "verdict": a["verdict"], "note": note})
    _dump(read / "second_look.json", log)
    return results


def main(argv):
    ap = argparse.ArgumentParser(prog="wenart2.check")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("packets")
    p.add_argument("ingest")
    p.add_argument("check")
    p.add_argument("--out", required=True)
    q = sub.add_parser("apply")
    q.add_argument("read")
    q.add_argument("answers")
    q.add_argument("--packets", default=None, help="where the packet json files are (default: the answers folder)")
    a = ap.parse_args(argv)
    if a.cmd == "packets":
        s = packets(a.ingest, a.check, a.out)
        print(f"{s['n_packets']} packets for {s['n_mismatches_sent']} mismatches, {s['held_back']} dimension mismatches held back "
              f"(their room's area as read is within 5 % of its area text); {', '.join(f'{k}: {len(v)}' for k, v in s['packets'].items())} -> {a.out}")
        return 0
    res = apply(a.read, a.answers, a.packets)
    for r in res:
        print(f"{r['id']}: {r['verdict']}" + (f" ({r['note']})" if r["note"] else " (already applied, skipped)" if r.get("already") else ""))
    return 0 if all(not r["note"] for r in res) else 1
