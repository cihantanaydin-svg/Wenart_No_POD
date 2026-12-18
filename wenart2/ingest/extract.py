"""DXF model space -> flat lists: segments, texts, dimensions, block inserts, hatches.

No unit is assumed. Coordinates stay float64 world values; pixel maths elsewhere subtracts a local origin.
Everything inside blocks and dimensions is exploded with ezdxf (`recursive_decompose`), nested blocks too.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

import ezdxf
import numpy as np
from ezdxf import colors as ezcolors
from ezdxf import disassemble
from ezdxf.path import make_path
from ezdxf.tools.text import plain_mtext

ARC_STEP = math.radians(8.0)        # chord pieces of an arc are at most 8 degrees

_UNICODE_ESCAPE = re.compile(r"\\U\+([0-9A-Fa-f]{4})")
_PERCENT_CODE = re.compile(r"%%(?:([cCdDpP%])|(\d{3})|([uUoOkK]))")
_PERCENT_SYMBOL = {"c": "\u00d8", "d": "\u00b0", "p": "\u00b1", "%": "%"}


def decode_cad_text(text):
    """Decode ``\\U+XXXX`` and ``%%c %%d %%p %%%`` and ``%%nnn``; drop ``%%u %%o %%k``."""
    if not isinstance(text, str) or ("\\U+" not in text and "%%" not in text):
        return text
    out = _UNICODE_ESCAPE.sub(lambda m: chr(int(m.group(1), 16)), text)

    def percent(m):
        if m.group(1):
            return _PERCENT_SYMBOL[m.group(1).lower()]
        return chr(int(m.group(2))) if m.group(2) else ""

    return _PERCENT_CODE.sub(percent, out)


@dataclass
class Extraction:
    ents: list = field(default_factory=list)       # (handle, layer, (r, g, b)) of the parents of segments
    seg: np.ndarray = None                         # (N, 4) float64 x1 y1 x2 y2
    seg_ent: np.ndarray = None                     # (N,) int32 index into ents
    seg_top: np.ndarray = None                     # (N,) int32 index into tops
    tops: list = field(default_factory=list)       # (handle, layer, dxftype) of every model-space entity kept
    texts: list = field(default_factory=list)      # dicts + private keys (_top, _rgb, _box)
    dims: list = field(default_factory=list)
    inserts: list = field(default_factory=list)
    hatches: list = field(default_factory=list)    # dicts + _paths (list of (n,2) float64), _fill, _rgb, _top
    closed_tops: set = field(default_factory=set)   # top-level closed polylines (frame candidates)
    hidden_layers: dict = field(default_factory=dict)


def _rgb_of_aci(aci: int) -> tuple:
    if aci in (7, 0, 255) or aci < 0:
        return (0, 0, 0)
    r, g, b = ezcolors.aci2rgb(aci)
    return _darken(r, g, b)


def _darken(r, g, b) -> tuple:
    lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
    if lum > 0.62:
        k = 0.62 / lum
        r, g, b = r * k, g * k, b * k
    return (int(r), int(g), int(b))


class _Style:
    """Layer lookup: colour and visibility, cached."""

    def __init__(self, doc):
        self.layers = {}
        for lay in doc.layers:
            name = lay.dxf.name
            try:
                hidden = lay.is_off() or lay.is_frozen()
            except Exception:
                hidden = False
            tc = lay.dxf.get("true_color", None)
            rgb = _darken(*ezcolors.int2rgb(tc)) if tc else _rgb_of_aci(abs(int(lay.dxf.get("color", 7))))
            self.layers[name] = (rgb, hidden)

    def layer(self, name):
        return self.layers.get(name, ((0, 0, 0), False))

    def rgb(self, e, parent_rgb, layer_name):
        d = e.dxf
        tc = d.get("true_color", None)
        if tc:
            return _darken(*ezcolors.int2rgb(tc))
        c = d.get("color", 256)
        if c == 256:
            return self.layer(layer_name)[0]
        if c == 0:
            return parent_rgb
        return _rgb_of_aci(c)


def _arc_pts(cx, cy, r, a0, a1, n=None):
    sweep = (a1 - a0) % (2 * math.pi) or 2 * math.pi
    n = n or max(1, math.ceil(sweep / ARC_STEP))
    t = a0 + sweep * np.arange(n + 1) / n
    return np.column_stack([cx + r * np.cos(t), cy + r * np.sin(t)])


def _ocs_flip(e, pts):
    ext = e.dxf.get("extrusion", None)
    if ext is not None and ext[2] < 0:
        pts = pts.copy()
        pts[:, 0] = -pts[:, 0]
    return pts


def _bulge_pts(p, closed):
    """p: (n,3) x y bulge -> polyline vertices with arcs as chord pieces."""
    out = []
    n = len(p)
    last = n if closed else n - 1
    for i in range(last):
        x1, y1, b = p[i]
        x2, y2 = p[(i + 1) % n][:2]
        out.append((x1, y1))
        if abs(b) > 1e-9:
            c = math.hypot(x2 - x1, y2 - y1)
            if c == 0:
                continue
            theta = 4 * math.atan(b)               # signed sweep
            r = c / (2 * math.sin(abs(theta) / 2))
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            h = r * math.cos(abs(theta) / 2) * (1 if abs(theta) < math.pi else -1)
            nx, ny = -(y2 - y1) / c, (x2 - x1) / c  # left normal
            s = 1 if b > 0 else -1
            cx, cy = mx + s * nx * h, my + s * ny * h
            a0 = math.atan2(y1 - cy, x1 - cx)
            k = max(1, math.ceil(abs(theta) / ARC_STEP))
            for j in range(1, k):
                a = a0 + theta * j / k
                out.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    out.append((p[-1][0], p[-1][1]) if not closed else (p[0][0], p[0][1]))
    return np.array(out)


def _flatten_path(e):
    """Any curve-like entity -> list of (n,2) vertex arrays, through ezdxf paths (rare entity kinds)."""
    path = make_path(e)
    cv = np.array([(v.x, v.y) for v in path.control_vertices()]) if hasattr(path, "control_vertices") else None
    if cv is None or len(cv) == 0:
        return []
    diag = float(np.hypot(*(cv.max(0) - cv.min(0))))
    dist = max(diag * 0.001, 1e-12)
    return [np.array([(v.x, v.y) for v in sub.flattening(dist)]) for sub in path.sub_paths()]


def _poly_segments(pts, closed=False):
    if len(pts) < 2:
        return np.zeros((0, 4))
    if closed and not np.allclose(pts[0], pts[-1]):
        pts = np.vstack([pts, pts[:1]])
    return np.column_stack([pts[:-1], pts[1:]])


def _entity_polylines(v):
    """Vertex arrays (list) of a drawable entity v in WCS, or None for non-geometry."""
    t = v.dxftype()
    d = v.dxf
    if t == "LINE":
        return [np.array([(d.start[0], d.start[1]), (d.end[0], d.end[1])])]
    if t == "LWPOLYLINE":
        p = np.array(list(v.get_points("xyb")))
        if len(p) < 2:
            return []
        return [_ocs_flip(v, _bulge_pts(p, bool(v.closed)))]
    if t == "ARC":
        a0, a1 = math.radians(d.start_angle), math.radians(d.end_angle)
        return [_ocs_flip(v, _arc_pts(d.center[0], d.center[1], d.radius, a0, a1))]
    if t == "CIRCLE":
        return [_ocs_flip(v, _arc_pts(d.center[0], d.center[1], d.radius, 0.0, 2 * math.pi))]
    if t in ("ELLIPSE", "SPLINE", "POLYLINE"):
        try:
            return _flatten_path(v)
        except Exception:
            return []
    if t == "SOLID" or t == "TRACE":
        q = [d.get(k) for k in ("vtx0", "vtx1", "vtx3", "vtx2")]
        if any(x is None for x in q):
            return []
        return [_ocs_flip(v, np.array([(x[0], x[1]) for x in q] + [(q[0][0], q[0][1])]))]
    return None


def _text_of(v):
    t = v.dxftype()
    if t == "MTEXT":
        return plain_mtext(decode_cad_text(v.text), split=False).strip()
    return decode_cad_text(v.dxf.get("text", "")).strip()


_MT_ALIGN = {1: "tl", 2: "tc", 3: "tr", 4: "ml", 5: "mc", 6: "mr", 7: "bl", 8: "bc", 9: "br"}
_H = {0: "l", 1: "c", 2: "r", 3: "l", 4: "c", 5: "l"}
_V = {0: "b", 1: "b", 2: "m", 3: "t"}


def _text_record(v, handle, layer, rgb, top, via):
    t = v.dxftype()
    d = v.dxf
    txt = _text_of(v)
    if not txt:
        return None
    if t == "MTEXT":
        h = float(d.get("char_height", 0) or 0)
        rot = float(v.get_rotation())
        x, y = d.insert[0], d.insert[1]
        align = _MT_ALIGN.get(d.get("attachment_point", 1), "tl")
    else:
        h = float(d.get("height", 0) or 0)
        rot = float(d.get("rotation", 0) or 0)
        ha, va = d.get("halign", 0), d.get("valign", 0)
        x, y = d.insert[0], d.insert[1]
        if (ha or va) and ha not in (3, 5):
            ap = d.get("align_point", None)
            if ap is not None and (ap[0] or ap[1]):
                x, y = ap[0], ap[1]
        align = _V.get(va, "b") + _H.get(ha, "l")
    if h <= 0:
        h = 1.0
    lines = txt.split("\n")
    w = max(len(s) for s in lines) * h * 0.6
    hh = len(lines) * h * (1.4 if t == "MTEXT" else 1.0)
    # box before rotation, anchored at (x, y)
    ax = {"l": 0.0, "c": -0.5, "r": -1.0}[align[1]]
    ay = {"b": 0.0, "m": -0.5, "t": -1.0}[align[0]]
    corners = np.array([(ax * w, ay * hh), ((ax + 1) * w, ay * hh), ((ax + 1) * w, (ay + 1) * hh), (ax * w, (ay + 1) * hh)])
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    wx = x + corners[:, 0] * c - corners[:, 1] * s
    wy = y + corners[:, 0] * s + corners[:, 1] * c
    rec = {"handle": handle, "layer": layer, "text": txt, "x": float(x), "y": float(y), "height": h,
           "rotation": rot}
    if align != "bl":
        rec["align"] = align
    if via:
        rec["in_block"] = via
    rec["_top"] = top
    rec["_rgb"] = rgb
    rec["_box"] = (float(wx.min()), float(wy.min()), float(wx.max()), float(wy.max()))
    return rec


_DIM_KINDS = {0: "linear", 1: "aligned", 2: "angular", 3: "diameter", 4: "radius", 5: "angular3p", 6: "ordinate"}


def _dim_record(e, handle, layer, generated_text):
    d = e.dxf
    kind = _DIM_KINDS.get(d.get("dimtype", 0) & 7, "other")
    pt = lambda k: (float(d.get(k)[0]), float(d.get(k)[1])) if d.get(k, None) is not None else None  # noqa: E731
    if kind in ("linear", "aligned", "ordinate"):
        p1, p2 = pt("defpoint2"), pt("defpoint3")
    else:
        p1, p2 = pt("defpoint"), pt("defpoint2") or pt("defpoint4")
    meas = d.get("actual_measurement", None)
    override = d.get("text", "") or ""
    shown = override if override not in ("", "<>") else (generated_text or "")
    rec = {"handle": handle, "layer": layer, "kind": kind, "p1": p1, "p2": p2,
           "measured": float(meas) if meas is not None else None, "text": shown}
    if override not in ("", "<>"):
        rec["override"] = True
    return rec


def _hatch_record(e, handle, layer, rgb, top):
    paths = []
    try:
        for p in ezdxf.path.from_hatch(e):
            pts = np.array([(v.x, v.y) for v in p.flattening(max(_path_diag(p) * 0.001, 1e-12))])
            if len(pts) >= 2:
                paths.append(pts)
    except Exception:
        return None
    if not paths:
        return None
    allp = np.vstack(paths)
    bbox = [float(allp[:, 0].min()), float(allp[:, 1].min()), float(allp[:, 0].max()), float(allp[:, 1].max())]
    return {"handle": handle, "layer": layer, "bbox": bbox, "area": _even_odd_area(paths),
            "pattern": e.dxf.get("pattern_name", ""), "_solid": bool(e.dxf.get("solid_fill", 0)), "_paths": paths,
            "_rgb": rgb, "_top": top}


def _path_diag(p):
    cv = np.array([(v.x, v.y) for v in p.control_vertices()])
    return float(np.hypot(*(cv.max(0) - cv.min(0)))) if len(cv) else 0.0


def _even_odd_area(paths):
    try:
        from shapely.geometry import Polygon

        acc = None
        for p in paths:
            if len(p) < 3:
                continue
            g = Polygon(p).buffer(0)
            acc = g if acc is None else acc.symmetric_difference(g)
        return float(acc.area) if acc is not None else 0.0
    except Exception:
        return float(max((abs(0.5 * np.sum(p[:-1, 0] * p[1:, 1] - p[1:, 0] * p[:-1, 1])) for p in paths), default=0.0))


def extract(dxf_path) -> Extraction:
    """Read ``dxf_path`` and return the flat lists (see Extraction)."""
    doc = ezdxf.readfile(str(dxf_path))
    style = _Style(doc)
    out = Extraction()
    ent_ids: dict = {}
    segs: list = []
    seg_ent: list = []
    seg_top: list = []

    def ent_id(handle, layer, rgb):
        k = (handle, layer, rgb)
        i = ent_ids.get(k)
        if i is None:
            i = ent_ids[k] = len(out.ents)
            out.ents.append(k)
        return i

    # fast path numpy buffers for plain top-level lines
    line_buf: list = []
    ms = doc.modelspace()
    for e in ms:
        t = e.dxftype()
        layer = e.dxf.get("layer", "0")
        rgb0, hidden = style.layer(layer)
        if hidden:
            out.hidden_layers[layer] = out.hidden_layers.get(layer, 0) + 1
            continue
        handle = e.dxf.handle
        top = len(out.tops)
        out.tops.append((handle, layer, t))
        rgb = style.rgb(e, (0, 0, 0), layer)
        if t == "LINE":
            s, en = e.dxf.start, e.dxf.end
            line_buf.append((s[0], s[1], en[0], en[1], ent_id(handle, layer, rgb), top))
            continue
        if t in ("TEXT", "MTEXT"):
            r = _text_record(e, handle, layer, rgb, top, None)
            if r:
                out.texts.append(r)
            continue
        if t == "HATCH":
            r = _hatch_record(e, handle, layer, rgb, top)
            if r:
                out.hatches.append(r)
            continue
        is_dim = t == "DIMENSION"
        is_ins = t == "INSERT"
        gen_text = None
        if t in ("LWPOLYLINE", "POLYLINE") and getattr(e, "is_closed", False):
            out.closed_tops.add(top)
        ins_pts = []
        try:
            parts = list(disassemble.recursive_decompose([e])) if (is_dim or is_ins or t in ("LEADER", "MLEADER", "MLINE")) else [e]
        except Exception:
            parts = []
        for v in parts:
            vt = v.dxftype()
            vlayer = v.dxf.get("layer", layer)
            if vlayer == "0":
                vlayer = layer
            if style.layer(vlayer)[1]:
                continue
            vrgb = style.rgb(v, rgb, vlayer) if v is not e else rgb
            if vt in ("TEXT", "MTEXT", "ATTRIB"):
                if vt == "ATTRIB" and v.dxf.get("invisible", 0):
                    continue
                h = v.dxf.handle if (vt == "ATTRIB" and v.dxf.hasattr("handle")) else handle
                via = e.dxf.get("name", None) if is_ins else None
                r = _text_record(v, h, vlayer, vrgb, top, via)
                if r:
                    if is_dim:
                        gen_text = gen_text or r["text"]
                        r["_dim"] = True
                    out.texts.append(r)
                continue
            if vt == "HATCH":
                r = _hatch_record(v, handle, vlayer, vrgb, top)
                if r:
                    out.hatches.append(r)
                continue
            polys = _entity_polylines(v)
            if not polys:
                continue
            eid = ent_id(handle, vlayer, vrgb)
            for pl in polys:
                sg = _poly_segments(pl)
                if len(sg):
                    segs.append(sg)
                    seg_ent.append(np.full(len(sg), eid, np.int32))
                    seg_top.append(np.full(len(sg), top, np.int32))
                    if is_ins:
                        ins_pts.append(pl)
        if is_dim:
            out.dims.append(_dim_record(e, handle, layer, gen_text))
        if is_ins:
            d = e.dxf
            bbox = None
            if ins_pts:
                a = np.vstack(ins_pts)
                bbox = [float(a[:, 0].min()), float(a[:, 1].min()), float(a[:, 0].max()), float(a[:, 1].max())]
            out.inserts.append({"handle": handle, "block": d.get("name", ""), "layer": layer,
                                "x": float(d.insert[0]), "y": float(d.insert[1]),
                                "rotation": float(d.get("rotation", 0.0)),
                                "scale": [float(d.get("xscale", 1.0)), float(d.get("yscale", 1.0))], "bbox": bbox,
                                "_top": top})

    if line_buf:
        lb = np.array(line_buf, dtype=np.float64)
        segs.append(lb[:, :4])
        seg_ent.append(lb[:, 4].astype(np.int32))
        seg_top.append(lb[:, 5].astype(np.int32))
    if segs:
        out.seg = np.vstack(segs)
        out.seg_ent = np.concatenate(seg_ent)
        out.seg_top = np.concatenate(seg_top)
    else:
        out.seg = np.zeros((0, 4))
        out.seg_ent = np.zeros(0, np.int32)
        out.seg_top = np.zeros(0, np.int32)
    return out
