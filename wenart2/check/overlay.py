"""The look at the whole plan (pipeline step 3, last part): the checked brief drawn over each plan sheet, so the reader
sees what the brief lacks.

    python -m wenart2.check overlay <ingest dir> <check dir> --out <dir>
        For every storey that has its own plan sheet (a `like` storey has none): `<sheet>_overlay.png`, the sheet's
        picture with the brief drawn over it, and `<sheet>_overlay_tiles/`, the sheet's zoom tiles (same file names,
        same regions) with the same drawing; `overlays.json` lists them per sheet with the item counts.
        Rooms: thin purple outlines with id and name. Openings: thick strokes on their `at` with the id (door orange,
        window blue, glazed door green). Stairs (olive) and balconies (teal): hatched, labelled `stair 0`, `balcony 1`
        (their place in the storey's list). The storey outline: dashed brown. A legend strip is added below the picture.
    python -m wenart2.check apply-complete <read dir>
        The reader's `complete_<sheet>.json` = {"sheet", "storey", "add": {rooms, openings, stairs, balconies},
        "delete": [{"kind", "id", "reason"}], "unread"} goes into the storey's plan file (found through set.json; a
        `like` storey uses its source storey's sheet). An add whose id is already in the file is refused with a note
        (a stair or balcony that is already there too). A delete of a stair or balcony names its place in the list
        (`stair 0`, or 0). A file already applied (same bytes, noted in `complete_applied.json`) is skipped.
"""
import argparse
import hashlib
import json
import re
from pathlib import Path

import jsonschema
import numpy as np
from PIL import Image, ImageChops, ImageDraw

from wenart2.check import merge as mrg
from wenart2.check import second
from wenart2.check.sheetfiles import brief_region, sheet_files
from wenart2.ingest import render
from wenart2.ingest import run as ing

COLOUR = {"door": (255, 110, 0), "window": (0, 100, 255), "glazed_door": (0, 170, 60)}
ROOM, STAIR, BALCONY, OUTLINE = (150, 0, 180), (170, 140, 0), (0, 160, 180), (110, 70, 0)
LEGEND_H = 30
PARTS = ("rooms", "openings", "stairs", "balconies")
KINDS = {"room": "rooms", "opening": "openings", "stair": "stairs", "balcony": "balconies"}
APPLIED = "complete_applied.json"
SAME_PLACE_M = 0.25      # an added opening this close to one the plan file already has is the same opening


# ---------------------------------------------------------------- drawing

def _px(view, pts):
    a = np.asarray(pts, float).reshape(-1, 2)
    u, v = view.to_px(a[:, 0], a[:, 1])
    return [(float(x), float(y)) for x, y in zip(u, v)]


def _dashed(d, xy, col, width, dash=16, gap=9):
    for (x0, y0), (x1, y1) in zip(xy, xy[1:]):
        n = float(np.hypot(x1 - x0, y1 - y0))
        t = 0.0
        while t < n:
            e = min(t + dash, n)
            d.line([(x0 + (x1 - x0) * t / n, y0 + (y1 - y0) * t / n), (x0 + (x1 - x0) * e / n, y0 + (y1 - y0) * e / n)], fill=col, width=width)
            t = e + gap


def _label(d, xy, text, col, size):
    size = max(size, 9)
    f = render.font(size)
    box = d.textbbox(xy, text, font=f)
    d.rectangle([box[0] - 2, box[1] - 1, box[2] + 2, box[3] + 1], fill=(255, 255, 255, 215))
    d.text(xy, text, fill=col, font=f)


def _hatch(layer, xy, col):
    """Diagonal lines inside the polygon `xy`."""
    w, h = layer.size
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).polygon(xy, fill=255)
    lines = Image.new("L", (w, h), 0)
    ld = ImageDraw.Draw(lines)
    for k in range(-h, w, 9):
        ld.line([(k, 0), (k + h, h)], fill=255, width=2)
    m = ImageChops.multiply(mask, lines).point(lambda v: v * 170 // 255)
    layer.paste(Image.new("RGBA", layer.size, (*col, 255)), (0, 0), m)


def _legend(w):
    im = Image.new("RGB", (w, LEGEND_H), (255, 255, 255))
    d = ImageDraw.Draw(im)
    f = render.font(13)
    x = 8
    for kind, col, text in (("line", COLOUR["door"], "door"), ("line", COLOUR["window"], "window"), ("line", COLOUR["glazed_door"], "glazed door"),
                            ("room", ROOM, "room: id name"), ("box", STAIR, "stair (hatched)"), ("box", BALCONY, "balcony (hatched)"),
                            ("dash", OUTLINE, "storey outline")):
        if kind == "line":
            d.line([(x, 15), (x + 26, 15)], fill=col, width=7)
        elif kind == "room":
            d.rectangle([x, 8, x + 26, 22], outline=col, width=2)
        elif kind == "box":
            d.rectangle([x, 8, x + 26, 22], outline=col, width=2)
            for k in (6, 12, 18):
                d.line([(x + k, 22), (x + k + 6, 8)], fill=col)
        else:
            _dashed(d, [(x, 15), (x + 26, 15)], col, 3, 6, 4)
        d.text((x + 32, 15), text, fill=(0, 0, 0), font=f, anchor="lm")
        x += 32 + int(d.textlength(text, font=f)) + 22
    return im


def draw(base: Image.Image, view, storey: dict, k: float = 1.0) -> Image.Image:
    """`base` (the sheet picture or a tile, RGB) with the storey's items drawn over it, and the legend strip below."""
    base = base.convert("RGB")
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    ring = storey.get("outline") or []
    if len(ring) >= 3:
        xy = _px(view, ring)
        _dashed(d, xy + [xy[0]], (*OUTLINE, 255), max(2, round(3 * k)))
    for part, col, name in (("stairs", STAIR, "stair"), ("balconies", BALCONY, "balcony")):
        for i, it in enumerate(storey.get(part) or []):
            xy = _px(view, it["outline"])
            _hatch(layer, xy, col)
            d.line(xy + [xy[0]], fill=(*col, 255), width=max(2, round(3 * k)))
    labels = []
    for r in storey.get("rooms") or []:
        xy = _px(view, r["outline"])
        d.line(xy + [xy[0]], fill=(*ROOM, 255), width=2)
        a = np.asarray(xy)
        labels.append(((float(a[:, 0].min()) + 4, float(a[:, 1].min()) + 3), f"{r['id']} {r.get('name', '')}".strip(), ROOM, round(12 * k)))
    for part, col, name in (("stairs", STAIR, "stair"), ("balconies", BALCONY, "balcony")):
        for i, it in enumerate(storey.get(part) or []):
            a = np.asarray(_px(view, it["outline"]))
            labels.append(((float(a[:, 0].mean()) - 20, float(a[:, 1].mean()) - 7), f"{name} {i}", col, round(12 * k)))
    for o in storey.get("openings") or []:
        (x0, y0), (x1, y1) = _px(view, o["at"])
        if np.hypot(x1 - x0, y1 - y0) < 4:                    # a point: still visible
            x0, x1 = x0 - 3, x1 + 3
        col = COLOUR.get(o.get("kind"), COLOUR["door"])
        d.line([(x0, y0), (x1, y1)], fill=(*col, 215), width=max(5, round(7 * k)))
        labels.append(((max(x0, x1) + 5, min(y0, y1) - 14), o["id"], col, round(11 * k)))
    out = Image.alpha_composite(base.convert("RGBA"), layer)
    ld = ImageDraw.Draw(out)
    for xy, text, col, size in labels:
        _label(ld, xy, text, (*col, 255), size)
    out = out.convert("RGB")
    w, h = out.size                                           # the margins keep the sheet's own ticks
    for box in ((0, 0, w, view.my), (0, h - view.my, w, h), (0, 0, view.mx, h), (w - view.mx, 0, w, h)):
        out.paste(base.crop(box), box[:2])
    strip = Image.new("RGB", (w, h + LEGEND_H), (255, 255, 255))
    strip.paste(out, (0, 0))
    strip.paste(_legend(w), (0, h))
    return strip


# ---------------------------------------------------------------- one sheet

def _entry(ingest_dir, sid, region):
    """(files, index entry) of sheet `sid`: the picture, the tiles and the view ingest made, or (None, None)."""
    f = sheet_files(ingest_dir, sid, region)
    if f is None:
        return None, None
    idx = json.loads((Path(ingest_dir) / "index.json").read_text(encoding="utf-8")) if (Path(ingest_dir) / "index.json").is_file() else {}
    for e in idx.get("derived", []) + idx.get("sheets", []):
        if e.get("id") == f.id and e.get("view") and f.png.is_file():
            return f, e
    return f, None


def sheet_overlay(ingest_dir, brief, storey, out: Path) -> dict:
    sid = storey["sheet"]
    region = brief_region(brief, sid)
    f, e = _entry(ingest_dir, sid, region)
    row = {"sheet": sid, "storey": storey["name"], "files": {}}
    if f is None:
        row["error"] = "no ingest files for this sheet"
        return row
    if e:
        v = e["view"]
        view = render.View(v["x0"], v["y0"], v["x1"], v["y1"], v["px_per_unit"], *v["margin_px"])
        base = Image.open(f.png)
        tiles = [(t["name"], t["region"]) for t in e.get("tiles", []) if (f.tiles / t["name"]).is_file()]
        s_tile = e["tile_px_per_unit"]
    else:                                                     # an old ingest folder: render the picture again, without tiles
        tmp = out / f"{sid}_base.png"
        view = ing.crop(Path(ingest_dir), f.base, region or f.region, tmp)
        base, tiles, s_tile = Image.open(tmp), [], None
    name = f"{sid}_overlay.png"
    draw(base, view, storey).save(out / name)
    row["files"]["overlay"] = name
    if e and f.tiles.is_dir() and tiles:
        tdir = out / f"{sid}_overlay_tiles"
        tdir.mkdir(exist_ok=True)
        for tn, reg in tiles:
            draw(Image.open(f.tiles / tn), render.View(*reg, s_tile), storey, 1.3).save(tdir / tn)
        row["files"]["tiles_dir"] = tdir.name
        row["files"]["tiles"] = [{"name": tn, "region": [round(x, 6) for x in reg]} for tn, reg in tiles]
    ops = storey.get("openings") or []
    row["counts"] = {"rooms": len(storey.get("rooms") or []), "doors": sum(o.get("kind") == "door" for o in ops),
                     "windows": sum(o.get("kind") == "window" for o in ops), "glazed_doors": sum(o.get("kind") == "glazed_door" for o in ops),
                     "stairs": len(storey.get("stairs") or []), "balconies": len(storey.get("balconies") or [])}
    return row


def overlays(ingest_dir, check_dir, out_dir) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    brief = second._load(Path(check_dir) / "brief.json")
    rows = [sheet_overlay(ingest_dir, brief, st, out) for st in brief.get("storeys", []) if st.get("sheet") and not st.get("like")]
    res = {"overlays": rows}
    second._dump(out / "overlays.json", res)
    return res


# ---------------------------------------------------------------- apply

def _ident(it):
    return it.get("id") if isinstance(it, dict) else None


def _index_of(ident):
    m = re.search(r"\d+", str(ident))
    return int(m.group()) if m else None


def _same_place(op, others, near):
    """The id of an opening whose middle lies within `near` (drawing units) of this one's middle, or None."""
    try:
        m = np.mean(np.asarray(op["at"], float), axis=0)
    except (KeyError, TypeError, ValueError):
        return None
    for o in others:
        try:
            if float(np.hypot(*(np.mean(np.asarray(o["at"], float), axis=0) - m))) <= near:
                return o.get("id")
        except (KeyError, TypeError, ValueError):
            continue
    return None


def _valid(part, item):
    name = {"rooms": "room", "openings": "opening", "stairs": "stair", "balconies": "balcony"}[part]
    errs = list(jsonschema.Draft202012Validator({"$ref": f"#/$defs/{name}", "$defs": mrg.SCHEMA["$defs"]}).iter_errors(item))
    return "; ".join(e.message[:100] for e in errs[:2])


def _apply_one(read, c) -> dict:
    res = {"added": 0, "deleted": 0, "notes": []}
    note = res["notes"].append
    storey, sheet = c.get("storey"), c.get("sheet")
    f, p = second._plan_file(read, storey or "", sheet)
    if p is None:
        note(f"no plan file for storey {storey!r}")
        return res
    ids = {_ident(it) for part in ("rooms", "openings") for it in p.get(part) or []}
    near = SAME_PLACE_M / float((second._load(read / "set.json", {}) or {}).get("unit_m") or 1.0)
    for dl in c.get("delete") or []:
        part = KINDS.get(dl.get("kind")) if isinstance(dl, dict) else None
        if part is None:
            note(f"delete {dl!r}: kind is not opening, room, stair or balcony")
    drop = {"rooms": set(), "openings": set(), "stairs": set(), "balconies": set()}
    for dl in c.get("delete") or []:
        part = KINDS.get(dl.get("kind")) if isinstance(dl, dict) else None
        if part is None:
            continue
        rows = p.get(part) or []
        if part in ("rooms", "openings"):
            hit = [k for k, it in enumerate(rows) if it.get("id") == dl.get("id")]
        else:
            k = _index_of(dl.get("id"))
            hit = [k] if k is not None and 0 <= k < len(rows) else []
        if hit:
            drop[part].add(hit[0])
        else:
            note(f"delete {dl.get('kind')} {dl.get('id')!r}: not in {f.name} (already gone?)")
    for part, ks in drop.items():
        if ks:
            p[part] = [it for k, it in enumerate(p[part]) if k not in ks]
            res["deleted"] += len(ks)
    for part in PARTS:
        for it in (c.get("add") or {}).get(part) or []:
            bad = _valid(part, it) if isinstance(it, dict) else "not an object"
            if bad:
                note(f"add {part[:-1]} {_ident(it)!r} refused: {bad}")
            elif part in ("rooms", "openings") and it.get("id") in ids:
                note(f"add {part[:-1]} {it['id']!r} refused: the id is already in {f.name}")
            elif part == "openings" and _same_place(it, p.get("openings") or [], near):
                # the plan file has it; the checked brief may leave it out on purpose (a tall panel of the storey below covers it)
                note(f"add opening {it['id']!r} refused: {_same_place(it, p.get('openings') or [], near)!r} is already at that place in {f.name}")
            elif part in ("stairs", "balconies") and any(o.get("outline") == it["outline"] for o in p.get(part) or []):
                note(f"add {part[:-1]} refused: a {part[:-1]} with this outline is already in {f.name}")
            else:
                p.setdefault(part, []).append(it)
                ids.add(_ident(it))
                res["added"] += 1
    if res["added"] or res["deleted"]:
        second._dump(f, p)
    return res


def apply_complete(read_dir) -> list:
    read = Path(read_dir)
    log = second._load(read / APPLIED, [])
    results = []
    for f in sorted(read.glob("complete_*.json")):
        if f.name == APPLIED:
            continue
        digest = hashlib.sha1(f.read_bytes()).hexdigest()[:12]
        if any(x.get("file") == f.name and x.get("digest") == digest for x in log):
            results.append({"file": f.name, "added": 0, "deleted": 0, "notes": [], "already": True})
            continue
        try:
            c = json.loads(f.read_text(encoding="utf-8"))
            assert isinstance(c, dict)
        except (ValueError, AssertionError):
            results.append({"file": f.name, "added": 0, "deleted": 0, "notes": ["does not parse as a JSON object"]})
            continue
        r = {"file": f.name, **_apply_one(read, c)}
        if not any(n.startswith("no plan file") for n in r["notes"]):
            log.append({"file": f.name, "digest": digest, "added": r["added"], "deleted": r["deleted"]})
        results.append(r)
    second._dump(read / APPLIED, log)
    return results


def main(argv):
    ap = argparse.ArgumentParser(prog="wenart2.check")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("overlay")
    p.add_argument("ingest")
    p.add_argument("check")
    p.add_argument("--out", required=True)
    q = sub.add_parser("apply-complete")
    q.add_argument("read")
    a = ap.parse_args(argv)
    if a.cmd == "overlay":
        res = overlays(a.ingest, a.check, a.out)
        for r in res["overlays"]:
            print(f"{r['sheet']} ({r['storey']}): " + (r.get("error") or f"{r['files']['overlay']}, {len(r['files'].get('tiles', []))} tiles, {r['counts']}"))
        print(f"{len(res['overlays'])} overlays -> {a.out}")
        return 0
    res = apply_complete(a.read)
    for r in res:
        print(f"{r['file']}: " + ("already applied, skipped" if r.get("already") else f"added {r['added']}, deleted {r['deleted']}")
              + "".join(f"\n  note: {n}" for n in r["notes"]))
    return 1 if any(n.startswith(("no plan file", "does not parse")) for r in res for n in r["notes"]) else 0
