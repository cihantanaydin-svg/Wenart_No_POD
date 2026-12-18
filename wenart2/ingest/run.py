"""DWG (or DXF) -> sheets: images and indexes for the AI reader and the snapping check (pipeline step 1).

Outputs in the out folder: drawing.dxf, index.json, overview.png, and per sheet ``<id>.png``,
``<id>_tiles/rNcM.png``, ``<id>.json`` (small, for the reader) and ``<id>.segments.npz`` (for snapping); and
``strays.json`` with ``strays.segments.npz`` for what no sheet holds (a title under a plan). ``wenart2.ingest.resheet``
puts these together into the sheets the reader names.
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import time
from collections import Counter
from pathlib import Path

import numpy as np

from wenart2 import tools
from wenart2.ingest import render, split
from wenart2.ingest.extract import Extraction, extract

JSON_LIMIT = 150_000        # bytes; the reader opens <id>.json with a text tool
TILE_ZOOM = 3.0             # tiles are drawn at this many times the sheet picture's scale
TILE_OVERLAP = 0.2
VIEW_PAD = 0.015            # share of the sheet's long side added around its region in the pictures


class ConversionError(RuntimeError):
    pass


def convert(dwg: Path, dxf: Path) -> str:
    """DWG -> DXF with LibreDWG. No ``--as``: v1 measured that it can write an empty model space. Returns the
    converter's version line."""
    tool = tools.dwg2dxf()
    if tool is None:
        raise ConversionError("LibreDWG dwg2dxf not found (run scripts/cloud-setup.sh, or export a DXF from the CAD program)")
    if dxf.exists():
        dxf.unlink()
    r = subprocess.run([tool, "-y", "-o", str(dxf), str(dwg)], capture_output=True, text=True, errors="replace", timeout=600)
    if r.returncode != 0 or not dxf.is_file():
        raise ConversionError(f"dwg2dxf failed on {dwg.name} (exit {r.returncode}): {(r.stderr or r.stdout)[-300:]}")
    ver = Path(tool).parent / "VERSION"
    return "libredwg dwg2dxf " + (ver.read_text().splitlines()[0].strip() if ver.is_file() else "unknown")


# ---------------------------------------------------------------- assignment of items to sheets

def _inside(pts, region, tol):
    return ((pts[:, 0] >= region[0] - tol) & (pts[:, 0] <= region[2] + tol) &
            (pts[:, 1] >= region[1] - tol) & (pts[:, 1] <= region[3] + tol))


def _owner_of_points(pts: np.ndarray, regions, order, tol) -> np.ndarray:
    """Index of the smallest region holding each point, -1 for none."""
    owner = np.full(len(pts), -1, int)
    for k in order:
        m = (owner < 0) & _inside(pts, regions[k], tol)
        owner[m] = k
    return owner


def _hatch_edges(ex: Extraction) -> np.ndarray:
    out = []
    for h in ex.hatches:
        for p in h["_paths"]:
            out.append(np.column_stack([p[:-1], p[1:]]))
    return np.vstack(out) if out else np.zeros((0, 4))


def _anchor(rec: dict, kind: str):
    if kind == "text":
        b = rec["_box"]
        return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    if kind == "dim":
        if rec.get("p1") and rec.get("p2"):
            return (rec["p1"][0] + rec["p2"][0]) / 2, (rec["p1"][1] + rec["p2"][1]) / 2
        return None
    if kind == "insert":
        b = rec.get("bbox")
        return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) if b else (rec["x"], rec["y"])
    b = rec["bbox"]
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


# ---------------------------------------------------------------- json helpers

def _r(v, d):
    return None if v is None else round(float(v), d)


def _rl(vals, d):
    return None if vals is None else [round(float(v), d) for v in vals]


def _sheet_json(sheet: dict, d: int | None) -> str:
    """Compact JSON, one record per line. d: decimals (None keeps full precision)."""
    def rr(v):
        return (float(v) if d is None else round(float(v), d)) + 0.0

    def rl(vals):
        return None if vals is None else [rr(v) for v in vals]

    head = {k: sheet[k] for k in ("id", "region", "view", "segments_file", "n_segments", "decimals") if k in sheet}
    head["decimals"] = d
    lines = ["{"]
    lines.append(json.dumps(head, ensure_ascii=False, separators=(",", ":"))[1:-1] + ",")
    parts = []
    for name in ("texts", "dimensions", "inserts", "hatches"):
        recs = sheet[name]
        rows = []
        for r in recs:
            r = dict(r)
            if name == "dimensions":
                r = {k: v for k, v in r.items() if k not in ("layer", "text_at", "_at")}
                if r.get("kind") == "linear":
                    del r["kind"]
            for k in ("x", "y", "height", "rotation", "measured", "area"):
                if k in r and r[k] is not None:
                    r[k] = rr(r[k])
            for k in ("p1", "p2", "bbox"):
                if k in r and r[k] is not None:
                    r[k] = [x if isinstance(x, str) else rr(x) for x in r[k]]
            if "scale" in r:
                r["scale"] = [round(v, 4) for v in r["scale"]]
            rows.append(json.dumps(r, ensure_ascii=False, separators=(",", ":")))
        parts.append(f'"{name}":[\n' + ",\n".join(rows) + "\n]")
    lines.append(",\n".join(parts))
    lines.append("}")
    return "\n".join(lines) + "\n"


def _clean(txt: str) -> str:
    """Join surrogate pairs a DXF text left split and replace lone ones, so the file is valid UTF-8 (real26)."""
    return txt.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _write_sheet_json(path: Path, sheet: dict, s_tile: float) -> dict:
    """Full precision first; if over the limit, round to a quarter pixel of the tile pictures; report."""
    txt = _clean(_sheet_json(sheet, None))
    d = None
    if len(txt.encode()) > JSON_LIMIT:
        d = max(0, math.ceil(-math.log10(0.25 / s_tile)))
        txt = _clean(_sheet_json(sheet, d))
    path.write_text(txt, encoding="utf-8")
    return {"bytes": len(txt.encode()), "decimals": d}


# ---------------------------------------------------------------- loading a written sheet (crop)

def load_sheet(out: Path, sheet_id: str) -> tuple[render.SheetData, dict]:
    meta = json.loads((out / f"{sheet_id}.json").read_text(encoding="utf-8"))
    z = np.load(out / meta["segments_file"], allow_pickle=False)
    seg_rgb = z["ent_rgb"][z["seg_ent"]] if len(z["seg"]) else np.zeros((0, 3), np.uint8)
    hatches = []
    off, hid = z["hatch_path_off"], z["hatch_path_hatch"]
    for i in range(len(z["hatch_handle"])):
        paths = [z["hatch_pts"][off[j]:off[j + 1]] for j in np.nonzero(hid == i)[0]]
        hatches.append({"paths": paths, "solid": bool(z["hatch_solid"][i]), "rgb": tuple(int(c) for c in z["hatch_rgb"][i])})
    texts = []
    for t, c in zip(meta["texts"], z["text_rgb"]):
        texts.append({**t, "rgb": tuple(int(v) for v in c)})
    for dm, c, at, al in zip(meta["dimensions"], z["dimtext_rgb"], z["dimtext_at"], z["dimtext_align"]):
        if not np.isnan(at[0]):
            texts.append({"text": dm["text"], "x": at[0], "y": at[1], "height": at[2], "rotation": at[3], "align": str(al),
                          "rgb": tuple(int(v) for v in c)})
    return render.SheetData(z["seg"], seg_rgb, hatches, texts), meta


def crop(out: Path, sheet_id: str, region, dest: Path) -> render.View:
    data, _ = load_sheet(out, sheet_id)
    view = render.fit_view(region)
    render.save_png(render.render(data, view), dest)
    return view


# ---------------------------------------------------------------- the records of one group of items

def _records(ex: Extraction, real_texts, ti, di, ii, hi, dim_text_by_handle):
    """(texts, dims, dim_rgb, inserts, hatches) of the items with these indexes, as the reader json and the npz hold them."""
    texts = sorted((real_texts[i] for i in ti), key=lambda t: (-round(t["y"] / max(t["height"], 1e-9)), t["x"]))
    dims = [ex.dims[i] for i in di]
    dim_rgb = []
    for dm in dims:
        tr = dim_text_by_handle.get(dm["handle"])
        if tr is not None:
            dm["text_at"] = [tr["x"], tr["y"], tr["height"], tr["rotation"], tr.get("align", "bl")]
        dim_rgb.append(tr["_rgb"] if tr is not None else (0, 0, 0))
    inserts = [{k2: v for k2, v in ex.inserts[i].items() if not k2.startswith("_")} for i in ii]
    hatches = [{k2: v for k2, v in ex.hatches[i].items() if not k2.startswith("_")} for i in hi]
    for h, i in zip(hatches, hi):
        if ex.hatches[i]["_solid"]:
            h["solid"] = True
    return texts, dims, dim_rgb, inserts, hatches


def _npz_arrays(ex: Extraction, sidx, uniq, local, texts, dims, dim_rgb, hi) -> dict:
    """The arrays of ``<id>.segments.npz`` for the segments ``sidx`` (entities ``uniq``, segment -> entity ``local``)."""
    h_pts, h_off, h_of = [], [0], []
    for n_, i in enumerate(hi):
        for p in ex.hatches[i]["_paths"]:
            h_pts.append(p)
            h_off.append(h_off[-1] + len(p))
            h_of.append(n_)
    return dict(
        seg=ex.seg[sidx], seg_ent=local.astype(np.int32),
        ent_handle=np.array([ex.ents[u][0] for u in uniq], dtype=str),
        ent_layer=np.array([ex.ents[u][1] for u in uniq], dtype=str),
        ent_rgb=np.array([ex.ents[u][2] for u in uniq], dtype=np.uint8).reshape(-1, 3),
        text_rgb=np.array([t["_rgb"] for t in texts], dtype=np.uint8).reshape(-1, 3),
        dimtext_rgb=np.array(dim_rgb, dtype=np.uint8).reshape(-1, 3),
        dimtext_at=np.array([(d_["text_at"][:4] if d_.get("text_at") else (np.nan,) * 4) for d_ in dims]).reshape(-1, 4),
        dimtext_align=np.array([(d_["text_at"][4] if d_.get("text_at") else "bl") for d_ in dims], dtype=str),
        hatch_handle=np.array([ex.hatches[i]["handle"] for i in hi], dtype=str),
        hatch_layer=np.array([ex.hatches[i]["layer"] for i in hi], dtype=str),
        hatch_pts=np.vstack(h_pts) if h_pts else np.zeros((0, 2)),
        hatch_path_off=np.array(h_off, dtype=np.int64), hatch_path_hatch=np.array(h_of, dtype=np.int32),
        hatch_solid=np.array([ex.hatches[i]["_solid"] for i in hi], dtype=bool),
        hatch_rgb=np.array([ex.hatches[i]["_rgb"] for i in hi], dtype=np.uint8).reshape(-1, 3))


def _write_strays(out: Path, ex: Extraction, real_texts, claimed, owners_, dim_text_by_handle, s_tile: float) -> dict | None:
    """What no sheet holds (a title under a plan, a note far off) goes to ``strays.json`` and ``strays.segments.npz``,
    in the format of a sheet, so that ``resheet`` can put it into a reader sheet whose region covers it."""
    town, down, iown, hown = owners_
    sidx = np.nonzero(~claimed)[0]
    ti, di, ii, hi = (list(np.nonzero(o < 0)[0]) for o in (town, down, iown, hown))
    for name in ("strays.json", "strays.segments.npz"):
        if (out / name).exists():
            (out / name).unlink()
    if not (len(sidx) or ti or di or ii or hi):
        return None
    texts, dims, dim_rgb, inserts, hatches = _records(ex, real_texts, ti, di, ii, hi, dim_text_by_handle)
    uniq, local = np.unique(ex.seg_ent[sidx], return_inverse=True)
    np.savez_compressed(out / "strays.segments.npz", **_npz_arrays(ex, sidx, uniq, local, texts, dims, dim_rgb, hi))
    boxes = [t["_box"] for t in texts] + [h["bbox"] for h in hatches] + [i["bbox"] for i in inserts if i.get("bbox")]
    boxes += [(*d["p1"], *d["p2"]) for d in dims if d.get("p1") and d.get("p2")]
    if len(sidx):
        sg = ex.seg[sidx]
        boxes.append((sg[:, [0, 2]].min(), sg[:, [1, 3]].min(), sg[:, [0, 2]].max(), sg[:, [1, 3]].max()))
    b = np.array(boxes, float).reshape(-1, 4)
    region = [float(b[:, 0].min()), float(b[:, 1].min()), float(b[:, 2].max()), float(b[:, 3].max())]
    jtexts = [{k2: v for k2, v in t.items() if not k2.startswith("_")} for t in texts]
    doc = {"id": "strays", "region": region, "segments_file": "strays.segments.npz", "n_segments": int(len(sidx)),
           "texts": jtexts, "dimensions": dims, "inserts": inserts, "hatches": hatches}
    jinfo = _write_sheet_json(out / "strays.json", doc, s_tile)
    return {"json": "strays.json", "segments": "strays.segments.npz", "region": region, "segments_n": int(len(sidx)),
            "texts": len(texts), "dimensions": len(dims), "inserts": len(inserts), "hatches": len(hatches),
            "json_bytes": jinfo["bytes"], "json_decimals": jinfo["decimals"]}


# ---------------------------------------------------------------- main

def ingest(src: str | Path, out: str | Path, log=print) -> dict:
    t0 = time.time()
    src, out = Path(src), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    dxf = out / "drawing.dxf"
    if src.suffix.lower() == ".dxf":
        if src.resolve() != dxf.resolve():
            shutil.copyfile(src, dxf)
        converter = "dxf given"
    else:
        converter = convert(src, dxf)
    t_conv = time.time() - t0
    ex = extract(dxf)
    t_ext = time.time() - t0
    if len(ex.seg) == 0 and not ex.texts:
        raise ConversionError("the model space has no drawable entity")

    # --- sheets by geometry
    hedges = _hatch_edges(ex)
    lines = np.vstack([ex.seg, hedges])
    own_texts = [t for t in ex.texts]
    boxes = np.array([t["_box"] for t in own_texts]) if own_texts else np.zeros((0, 4))
    group = np.concatenate([np.where(np.isin(ex.seg_top, list(ex.closed_tops)), ex.seg_top, -1), np.full(len(hedges), -1)])
    sheets, strays, shared = split.find_sheets(lines, boxes, group)
    allb = np.vstack([ex.seg[:, :2], ex.seg[:, 2:]]) if len(ex.seg) else np.zeros((1, 2))
    span = split.robust_span(np.column_stack([allb, allb])) or 1.0
    regions = [s["region"] for s in sheets]
    order = sorted(range(len(regions)), key=lambda k: (regions[k][2] - regions[k][0]) * (regions[k][3] - regions[k][1]))
    tol = 1e-9 * span

    mid = np.column_stack([(ex.seg[:, 0] + ex.seg[:, 2]) / 2, (ex.seg[:, 1] + ex.seg[:, 3]) / 2])
    is_long = shared[:len(ex.seg)]                      # frame and long lines belong to every sheet they cross
    seg_owner = np.where(is_long, -1, _owner_of_points(mid, regions, order, tol))
    sx0, sx1 = np.minimum(ex.seg[:, 0], ex.seg[:, 2]), np.maximum(ex.seg[:, 0], ex.seg[:, 2])
    sy0, sy1 = np.minimum(ex.seg[:, 1], ex.seg[:, 3]), np.maximum(ex.seg[:, 1], ex.seg[:, 3])

    def seg_mask(k):
        r = regions[k]
        long_in = is_long & (sx1 >= r[0]) & (sx0 <= r[2]) & (sy1 >= r[1]) & (sy0 <= r[3])
        return (seg_owner == k) | long_in

    def owners(recs, kind):
        pts = np.array([(_anchor(r, kind) or (np.nan, np.nan)) for r in recs]) if recs else np.zeros((0, 2))
        ok = ~np.isnan(pts[:, 0]) if len(pts) else np.zeros(0, bool)
        own = np.full(len(recs), -1, int)
        if len(pts):
            own[ok] = _owner_of_points(pts[ok], regions, order, tol + 0.0005 * span)
        return own

    dim_text_by_handle = {ex.tops[t["_top"]][0]: t for t in ex.texts if t.get("_dim")}
    top_of = {t[0]: i for i, t in enumerate(ex.tops)}
    real_texts = [t for t in ex.texts if not t.get("_dim")]
    town = owners(real_texts, "text")
    down = owners(ex.dims, "dim")
    iown = owners(ex.inserts, "insert")
    hown = owners(ex.hatches, "hatch")

    # --- views
    for i, s in enumerate(sheets):
        s["id"] = f"s{i + 1:02d}"
    for s in sheets:
        x0, y0, x1, y1 = s["region"]
        pad = VIEW_PAD * max(x1 - x0, y1 - y0, 1e-12)
        s["view"] = render.fit_view((x0 - pad, y0 - pad, x1 + pad, y1 + pad))

    index_sheets = []
    claimed = np.zeros(len(ex.seg), bool)          # segments some sheet holds
    for k, s in enumerate(sheets):
        view = s["view"]
        m = seg_mask(k)
        sidx = np.nonzero(m)[0]
        ti = [i for i in np.nonzero(town == k)[0]]
        di = list(np.nonzero(down == k)[0])
        ii = list(np.nonzero(iown == k)[0])
        hi = list(np.nonzero(hown == k)[0])
        texts, dims, dim_rgb, inserts, hatches = _records(ex, real_texts, ti, di, ii, hi, dim_text_by_handle)

        # --- npz for snapping
        eids = ex.seg_ent[sidx]
        uniq, local = np.unique(eids, return_inverse=True)
        seg_file = f"{s['id']}.segments.npz"
        np.savez_compressed(out / seg_file, **_npz_arrays(ex, sidx, uniq, local, texts, dims, dim_rgb, hi))
        claimed[sidx] = True

        # --- reader json
        jtexts = [{k2: v for k2, v in t.items() if not k2.startswith("_")} for t in texts]
        s_tile = view.s * TILE_ZOOM
        sheet_doc = {"id": s["id"], "region": s["region"], "view": view.to_json(), "segments_file": seg_file,
                     "n_segments": int(len(sidx)), "texts": jtexts, "dimensions": dims, "inserts": inserts,
                     "hatches": hatches}
        jinfo = _write_sheet_json(out / f"{s['id']}.json", sheet_doc, s_tile)

        # --- pictures
        rgb = np.array([ex.ents[u][2] for u in uniq], dtype=np.uint8).reshape(-1, 3)[local] if len(sidx) else np.zeros((0, 3), np.uint8)
        draw_texts = [{**t, "rgb": t["_rgb"]} for t in texts]
        for dm, c in zip(dims, dim_rgb):
            if dm.get("text_at"):
                x, y, h, rot, al = dm["text_at"]
                draw_texts.append({"text": dm["text"], "x": x, "y": y, "height": h, "rotation": rot, "align": al, "rgb": c})
        hatch_draw = [{"paths": ex.hatches[i]["_paths"], "solid": ex.hatches[i]["_solid"], "rgb": ex.hatches[i]["_rgb"]} for i in hi]
        data = render.SheetData(ex.seg[sidx], rgb, hatch_draw, draw_texts)
        render.save_png(render.render(data, view), out / f"{s['id']}.png")
        tiles = _tiles(data, view, s_tile, out / f"{s['id']}_tiles")

        # --- index entry
        tops = (set(ex.seg_top[sidx].tolist()) | {real_texts[i]["_top"] for i in ti} | {top_of[d_["handle"]] for d_ in dims}
                | {ex.inserts[i]["_top"] for i in ii} | {ex.hatches[i]["_top"] for i in hi})
        by_type = Counter(ex.tops[t][2] for t in tops)
        by_layer = Counter(ex.tops[t][1] for t in tops)
        biggest = sorted((t for t in texts if t["text"]), key=lambda t: (-t["height"], -len(t["text"])))[:5]
        index_sheets.append({
            "id": s["id"], "region": s["region"], "n_items": s["n_items"],
            "entities": {"total": len(tops), "by_type": dict(sorted(by_type.items())), "segments": int(len(sidx)),
                         "texts": len(texts), "dimensions": len(dims), "inserts": len(inserts), "hatches": len(hatches)},
            "layers": dict(sorted(by_layer.items(), key=lambda kv: -kv[1])),
            "largest_texts": [{"handle": t["handle"], "text": t["text"], "height": t["height"], "x": t["x"], "y": t["y"]}
                              for t in biggest],
            "px_per_unit": view.s, "view": view.to_json(),
            "files": {"png": f"{s['id']}.png", "json": f"{s['id']}.json", "segments": seg_file},
            "json_bytes": jinfo["bytes"], "json_decimals": jinfo["decimals"],
            "tile_px_per_unit": s_tile, "tiles": tiles})
        log(f"{s['id']} region {[round(v, 3) for v in s['region']]} segs {len(sidx)} texts {len(texts)}")

    # --- what no sheet holds
    tile_scales = sorted(e["tile_px_per_unit"] for e in index_sheets)
    stray_items = _write_strays(out, ex, real_texts, claimed, (town, down, iown, hown), dim_text_by_handle,
                                tile_scales[len(tile_scales) // 2] if tile_scales else 1.0)

    # --- overview
    if sheets:
        ux0 = min(r[0] for r in regions)
        uy0 = min(r[1] for r in regions)
        ux1 = max(r[2] for r in regions)
        uy1 = max(r[3] for r in regions)
        pad = VIEW_PAD * max(ux1 - ux0, uy1 - uy0)
        ov_view = render.fit_view((ux0 - pad, uy0 - pad, ux1 + pad, uy1 + pad))
        inside = _inside(mid, (ux0 - pad, uy0 - pad, ux1 + pad, uy1 + pad), 0)
        rgb_all = np.array([e[2] for e in ex.ents], dtype=np.uint8).reshape(-1, 3)[ex.seg_ent[inside]]
        ov = render.render(render.SheetData(ex.seg[inside], rgb_all), ov_view,
                           boxes=[(*s["region"], s["id"]) for s in sheets], texts_on=False)
        render.save_png(ov, out / "overview.png")
        overview_view = ov_view.to_json()
    else:
        overview_view = None

    by_layer_all = Counter(t[1] for t in ex.tops)
    by_type_all = Counter(t[2] for t in ex.tops)
    index = {
        "source": src.name, "dxf": "drawing.dxf", "converter": converter,
        "units": "unknown: all coordinates are in drawing units",
        "split": {"gap_fraction": split.GAP_FRACTION, "small_fraction": split.SMALL_FRACTION, "min_items": split.MIN_ITEMS, "span": span},
        "overview": {"png": "overview.png", "view": overview_view},
        "sheets": index_sheets,
        "strays": [{"region": c["region"], "n_items": c["n_items"]} for c in strays],
        "stray_items": stray_items,         # the entities no sheet holds: strays.json and strays.segments.npz, or None
        "counts": {"entities": len(ex.tops), "by_type": dict(sorted(by_type_all.items())),
                   "by_layer": dict(sorted(by_layer_all.items(), key=lambda kv: -kv[1]))},
        "hidden_layers_skipped": ex.hidden_layers,
        "unassigned": {"texts": int((town < 0).sum()), "dimensions": int((down < 0).sum()),
                       "inserts": int((iown < 0).sum()), "hatches": int((hown < 0).sum())},
        "seconds": {"convert": round(t_conv, 1), "extract": round(t_ext - t_conv, 1), "total": round(time.time() - t0, 1)},
    }
    (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    return index


def _tiles(data: render.SheetData, view: render.View, s_tile: float, tdir: Path) -> list:
    """Overlapping tiles of the sheet at s_tile. Empty tiles are skipped. Returns [{name, region}]."""
    tdir.mkdir(exist_ok=True)
    pw = (render.MAX_SIDE - 2 * render.MARGIN_X) / s_tile
    ph = (render.MAX_SIDE - 2 * render.MARGIN_Y) / s_tile
    w, h = view.x1 - view.x0, view.y1 - view.y0
    sx, sy = pw * (1 - TILE_OVERLAP), ph * (1 - TILE_OVERLAP)
    nc = 1 if w <= pw else math.ceil((w - pw) / sx) + 1
    nr = 1 if h <= ph else math.ceil((h - ph) / sy) + 1
    mid = np.column_stack([(data.seg[:, 0] + data.seg[:, 2]) / 2, (data.seg[:, 1] + data.seg[:, 3]) / 2]) if len(data.seg) else np.zeros((0, 2))
    tx = np.array([(t["x"], t["y"]) for t in data.texts]) if data.texts else np.zeros((0, 2))
    out = []
    for r in range(nr):
        for c in range(nc):
            x0 = view.x0 if nc == 1 else min(view.x0 + c * sx, view.x1 - pw)
            y1 = view.y1 if nr == 1 else max(view.y1 - r * sy, view.y0 + ph)
            x1, y0 = min(x0 + pw, view.x1), max(y1 - ph, view.y0)
            reg = (x0, y0, x1, y1)
            if not (len(mid) and _inside(mid, reg, 0).any()) and not (len(tx) and _inside(tx, reg, 0).any()):
                continue
            tv = render.View(x0, y0, x1, y1, s_tile)
            name = f"r{r}c{c}"
            render.save_png(render.render(data, tv), tdir / f"{name}.png")
            out.append({"name": f"{name}.png", "region": [x0, y0, x1, y1]})
    return out
