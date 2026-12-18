"""The sheets the AI reader names, made from model space: ``python -m wenart2.ingest resheet <ingest dir> <set.json>``.

Ingest cuts model space by geometry; the reader then names the real sheets. A reader sheet may be a part of an ingest
sheet or several ingest pieces joined, and may hold strays (a title under the plan). For every sheet row of set.json
that is not an ingest sheet with the same region (within 1 % of its size) this writes a full sheet beside the ingest
files, made from everything in model space inside the row's region: ``<id>.png``, ``<id>_tiles/``, ``<id>.json`` and
``<id>.segments.npz``, in the format and with the tiling of ingest's own sheets. A row whose id is an ingest sheet's
id with another region gets ``<id>_r`` as file name, so the ingest files stay. index.json lists them under
``derived``.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import numpy as np

from wenart2.ingest import render
from wenart2.ingest import run as ingest_run

RESERVED = {"strays", "index", "overview", "drawing"}     # ingest's own file names: no derived sheet takes them
SAFE_ID = re.compile(r"[A-Za-z0-9_-]+")
SAME_REGION = 0.01      # a row region within this share of the ingest sheet's size is that ingest sheet
EDGE = 0.001            # share of the region's long side that an item may lie outside it and still count as inside


def same_region(a, b, share: float = SAME_REGION) -> bool:
    size = max(b[2] - b[0], b[3] - b[1], 1e-12)
    return all(abs(x - y) <= share * size for x, y in zip(a, b))


def _overlap(a, b) -> float:
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    return max(w, 0) * max(h, 0)


def _within(inner, outer, tol) -> bool:
    return (inner[0] >= outer[0] - tol and inner[1] >= outer[1] - tol
            and inner[2] <= outer[2] + tol and inner[3] <= outer[3] + tol)


def _in(x, y, r, tol) -> bool:
    return r[0] - tol <= x <= r[2] + tol and r[1] - tol <= y <= r[3] + tol


def _remove_dir(d: Path):
    if d.is_symlink():
        d.unlink()
    elif d.exists():
        shutil.rmtree(d)


def _file_base(sid: str, taken: set) -> str:
    """The file name stem of reader sheet `sid`: the id itself when it is a plain name nobody else has (ingest's ids and
    files, the names already given); else a safe name with ``_r``. `taken` holds the lower-case names that are not free."""
    if SAFE_ID.fullmatch(sid) and sid.lower() not in taken:
        return sid
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", sid).strip("_") or "sheet"
    base, n = f"{stem}_r", 1
    while base.lower() in taken:
        n += 1
        base = f"{stem}_r{n}"
    return base


def _delete_derived(out: Path, files: dict, protected: set):
    """Removes the files of one derived sheet, only when they are plain names of a derived stem inside `out`."""
    try:
        names = [files[k] for k in ("png", "json", "segments", "tiles")]
    except (KeyError, TypeError):
        return
    if not all(isinstance(n, str) and n and Path(n).name == n for n in names):
        return
    stem = Path(files["json"]).stem
    if (not SAFE_ID.fullmatch(stem) or stem.lower() in protected
            or names != [f"{stem}.png", f"{stem}.json", f"{stem}.segments.npz", f"{stem}_tiles"]):
        return
    for n in names[:3]:
        (out / n).unlink(missing_ok=True)
    _remove_dir(out / names[3])


# ---------------------------------------------------------------- reading a written sheet

def _read(out: Path, json_name: str, seg_name: str) -> dict:
    meta = json.loads((out / json_name).read_text(encoding="utf-8"))
    z = np.load(out / seg_name, allow_pickle=False)
    off, hid = z["hatch_path_off"], z["hatch_path_hatch"]
    hpaths = [[z["hatch_pts"][off[j]:off[j + 1]] for j in np.nonzero(hid == i)[0]] for i in range(len(z["hatch_handle"]))]
    return {"region": meta["region"], "meta": meta, "z": {k: z[k] for k in z.files}, "hpaths": hpaths}


def _anchor_text(t):
    return t["x"], t["y"]


def _anchor_dim(d, at):
    if d.get("p1") and d.get("p2"):
        return (d["p1"][0] + d["p2"][0]) / 2, (d["p1"][1] + d["p2"][1]) / 2
    return (at[0], at[1]) if not np.isnan(at[0]) else None


def _anchor_box(r):
    b = r.get("bbox")
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) if b else (r["x"], r["y"])


class Pack:
    """What one derived sheet holds: arrays of the npz and the records of the json, in matching order."""

    def __init__(self):
        self.ents: dict = {}                                    # (handle, layer, rgb) -> global index
        self.seg, self.gent = [], []
        self.texts, self.text_rgb = [], []
        self.dims, self.dim_rgb, self.dim_at, self.dim_align = [], [], [], []
        self.inserts = []
        self.hatches, self.hpaths, self.hsolid, self.hrgb = [], [], [], []

    def add(self, src: dict, region, whole: bool, tol: float):
        z, meta = src["z"], src["meta"]
        gmap = np.array([self.ents.setdefault((str(h), str(la), tuple(int(c) for c in c3)), len(self.ents))
                         for h, la, c3 in zip(z["ent_handle"], z["ent_layer"], z["ent_rgb"])], dtype=np.int64)
        seg = z["seg"]
        if whole:
            keep = np.ones(len(seg), bool)
        else:
            keep = ((np.maximum(seg[:, 0], seg[:, 2]) >= region[0] - tol) & (np.minimum(seg[:, 0], seg[:, 2]) <= region[2] + tol)
                    & (np.maximum(seg[:, 1], seg[:, 3]) >= region[1] - tol) & (np.minimum(seg[:, 1], seg[:, 3]) <= region[3] + tol))
        self.seg.append(seg[keep])
        self.gent.append(gmap[z["seg_ent"]][keep] if len(seg) else np.zeros(0, np.int64))
        n = {"segments": int(keep.sum()), "texts": 0, "dimensions": 0, "inserts": 0, "hatches": 0}
        for t, c in zip(meta["texts"], z["text_rgb"]):
            if whole or _in(*_anchor_text(t), region, tol):
                self.texts.append(t)
                self.text_rgb.append(c)
                n["texts"] += 1
        for d, c, at, al in zip(meta["dimensions"], z["dimtext_rgb"], z["dimtext_at"], z["dimtext_align"]):
            a = _anchor_dim(d, at)
            if whole or (a is not None and _in(*a, region, tol)):
                self.dims.append(d)
                self.dim_rgb.append(c)
                self.dim_at.append(at)
                self.dim_align.append(str(al))
                n["dimensions"] += 1
        for r in meta["inserts"]:
            if whole or _in(*_anchor_box(r), region, tol):
                self.inserts.append(r)
                n["inserts"] += 1
        for r, paths, solid, c in zip(meta["hatches"], src["hpaths"], z["hatch_solid"], z["hatch_rgb"]):
            if whole or _in(*_anchor_box(r), region, tol):
                self.hatches.append(r)
                self.hpaths.append(paths)
                self.hsolid.append(bool(solid))
                self.hrgb.append(c)
                n["hatches"] += 1
        return n

    def empty(self) -> bool:
        return not (sum(len(s) for s in self.seg) or self.texts or self.dims or self.inserts or self.hatches)

    def arrays(self) -> dict:
        seg = np.vstack(self.seg) if self.seg else np.zeros((0, 4))
        gent = np.concatenate(self.gent) if self.gent else np.zeros(0, np.int64)
        if len(seg):                                            # long lines come with every sheet they cross: once
            _, first = np.unique(np.column_stack([seg, gent]), axis=0, return_index=True)
            first.sort()
            seg, gent = seg[first], gent[first]
        used, local = np.unique(gent, return_inverse=True)
        table = sorted(self.ents.items(), key=lambda kv: kv[1])
        ents = [table[g][0] for g in used]
        texts = sorted(range(len(self.texts)), key=lambda i: (-round(self.texts[i]["y"] / max(self.texts[i]["height"], 1e-9)),
                                                              self.texts[i]["x"]))
        self.texts = [self.texts[i] for i in texts]
        self.text_rgb = [self.text_rgb[i] for i in texts]
        h_pts, h_off, h_of = [], [0], []
        for n_, paths in enumerate(self.hpaths):
            for p in paths:
                h_pts.append(p)
                h_off.append(h_off[-1] + len(p))
                h_of.append(n_)
        return dict(
            seg=seg, seg_ent=local.astype(np.int32),
            ent_handle=np.array([e[0] for e in ents], dtype=str), ent_layer=np.array([e[1] for e in ents], dtype=str),
            ent_rgb=np.array([e[2] for e in ents], dtype=np.uint8).reshape(-1, 3),
            text_rgb=np.array(self.text_rgb, dtype=np.uint8).reshape(-1, 3),
            dimtext_rgb=np.array(self.dim_rgb, dtype=np.uint8).reshape(-1, 3),
            dimtext_at=np.array(self.dim_at, dtype=float).reshape(-1, 4), dimtext_align=np.array(self.dim_align, dtype=str),
            hatch_handle=np.array([h["handle"] for h in self.hatches], dtype=str),
            hatch_layer=np.array([h["layer"] for h in self.hatches], dtype=str),
            hatch_pts=np.vstack(h_pts) if h_pts else np.zeros((0, 2)),
            hatch_path_off=np.array(h_off, dtype=np.int64), hatch_path_hatch=np.array(h_of, dtype=np.int32),
            hatch_solid=np.array(self.hsolid, dtype=bool), hatch_rgb=np.array(self.hrgb, dtype=np.uint8).reshape(-1, 3))


# ---------------------------------------------------------------- one derived sheet

def make_sheet(out: Path, sid: str, region, base: str, sources: list, log=print) -> dict | None:
    """Writes the files of reader sheet ``sid`` (file base name ``base``) from ``sources`` [(json, npz, label)] and returns
    its index entry, or None when nothing lies in the region."""
    region = [float(v) for v in region]
    tol = EDGE * max(region[2] - region[0], region[3] - region[1], 1e-12)
    pack = Pack()
    used, counts = [], {}
    for jn, sn, label in sources:
        src = _read(out, jn, sn)
        n = pack.add(src, region, label != "strays" and _within(src["region"], region, tol), tol)
        if any(n.values()):
            used.append(label)
            counts[label] = n
    if pack.empty():
        return None
    arr = pack.arrays()
    for name in (f"{base}.segments.npz", f"{base}.json", f"{base}.png"):            # never write through a link
        (out / name).unlink(missing_ok=True)
    pad = ingest_run.VIEW_PAD * max(region[2] - region[0], region[3] - region[1], 1e-12)
    view = render.fit_view((region[0] - pad, region[1] - pad, region[2] + pad, region[3] + pad))
    s_tile = view.s * ingest_run.TILE_ZOOM
    seg_file = f"{base}.segments.npz"
    np.savez_compressed(out / seg_file, **arr)
    n_seg = int(len(arr["seg"]))
    doc = {"id": sid, "region": region, "view": view.to_json(), "segments_file": seg_file, "n_segments": n_seg,
           "texts": pack.texts, "dimensions": pack.dims, "inserts": pack.inserts, "hatches": pack.hatches}
    jinfo = ingest_run._write_sheet_json(out / f"{base}.json", doc, s_tile)
    data, _ = ingest_run.load_sheet(out, base)
    render.save_png(render.render(data, view), out / f"{base}.png")
    tdir = out / f"{base}_tiles"
    _remove_dir(tdir)
    tiles = ingest_run._tiles(data, view, s_tile, tdir)
    log(f"{sid} region {[round(v, 3) for v in region]} from {used} segs {n_seg} texts {len(pack.texts)}")
    return {"id": sid, "region": region, "from": [u for u in used if u != "strays"], "from_strays": "strays" in used, "strays_present": (out / "strays.json").is_file(),
            "entities": {"segments": n_seg, "texts": len(pack.texts), "dimensions": len(pack.dims),
                         "inserts": len(pack.inserts), "hatches": len(pack.hatches)},
            "px_per_unit": view.s, "view": view.to_json(),
            "files": {"png": f"{base}.png", "json": f"{base}.json", "segments": seg_file, "tiles": f"{base}_tiles"},
            "json_bytes": jinfo["bytes"], "json_decimals": jinfo["decimals"], "tile_px_per_unit": s_tile, "tiles": tiles}


# ---------------------------------------------------------------- the command

def resheet(ingest: str | Path, set_json: str | Path, force: bool = False, log=print) -> list[dict]:
    """Derived sheets for every sheet row of set.json that is no ingest sheet; written beside the ingest files, listed in
    index.json under ``derived`` (which this replaces). A derived sheet already listed with the same region (and
    the same strays file) is kept unless ``force``. Returns the list."""
    out = Path(ingest)
    index_path = out / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    rows = json.loads(Path(set_json).read_text(encoding="utf-8")).get("sheets", [])
    ingest_sheets = {s["id"]: s for s in index["sheets"]}
    have = {d["id"]: d for d in index.get("derived", [])}
    strays = (out / "strays.json").is_file() and (out / "strays.segments.npz").is_file()
    protected = {n.lower() for n in RESERVED} | {i.lower() for i in ingest_sheets}     # names of ingest files: never touched
    taken = set(protected)
    derived, wanted = [], set()
    for row in rows:
        sid, region = row.get("id"), row.get("region")
        if not isinstance(sid, str) or not sid or not isinstance(region, list) or len(region) != 4 or sid in wanted:
            continue
        if sid in ingest_sheets and same_region(region, ingest_sheets[sid]["region"]):
            continue
        wanted.add(sid)
        base = _file_base(sid, taken)
        taken.add(base.lower())
        parts = [s for s in index["sheets"] if _overlap(s["region"], region) > 0]
        old = have.get(sid)
        if (old and not force and old["files"].get("json") == f"{base}.json" and old["region"] == [float(v) for v in region] and (out / old["files"]["png"]).is_file()
                and old.get("strays_present") == strays and (out / old["files"]["segments"]).is_file() and (out / old["files"]["json"]).is_file()):
            derived.append(old)
            continue
        sources = [(f"{s['id']}.json", f"{s['id']}.segments.npz", s["id"]) for s in parts]
        if strays:
            sources.append(("strays.json", "strays.segments.npz", "strays"))
        entry = make_sheet(out, sid, region, base, sources, log)
        if entry:
            derived.append(entry)
    kept = {e["files"]["json"] for e in derived}
    for d in index.get("derived", []):                       # files of a derived sheet that is not in the new list (not asked
        if d.get("files", {}).get("json") not in kept:        # for, or its region holds nothing now): derived files only
            _delete_derived(out, d.get("files"), protected)
    index["derived"] = derived
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    return derived
