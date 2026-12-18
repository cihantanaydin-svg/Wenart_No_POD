"""Draw a region of a sheet to a PNG with labelled coordinate ticks (drawing units) on the margins.

A `View` maps world to pixel and back (float64; the maths subtracts the view's own corner, so a drawing far from
the origin keeps its precision). Pixel (u, v) are continuous with pixel centres at integers, as in OpenCV.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

MAX_SIDE = 1568
MARGIN_X = 64       # left and right margins hold the y labels
MARGIN_Y = 26       # top and bottom margins hold the x labels
SHIFT = 3           # sub-pixel bits for cv2 drawing
MIN_TEXT_PX = 4.5   # below this a text is drawn as a short grey line

_FONT_PATHS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
]


def _find_font() -> str | None:
    for p in _FONT_PATHS:
        if os.path.isfile(p):
            return p
    try:
        import matplotlib

        p = os.path.join(os.path.dirname(matplotlib.__file__), "mpl-data", "fonts", "ttf", "DejaVuSans.ttf")
        return p if os.path.isfile(p) else None
    except Exception:
        return None


_FONT_FILE = _find_font()
_FONTS: dict = {}


def font(size: float):
    key = round(size * 2) / 2
    f = _FONTS.get(key)
    if f is None:
        f = ImageFont.truetype(_FONT_FILE, key) if _FONT_FILE else ImageFont.load_default(key)
        _FONTS[key] = f
    return f


@dataclass
class View:
    """Plot area [x0,y0]-[x1,y1] in drawing units drawn at ``s`` pixels per unit inside margins mx, my."""
    x0: float
    y0: float
    x1: float
    y1: float
    s: float
    mx: int = MARGIN_X
    my: int = MARGIN_Y

    @property
    def size(self) -> tuple[int, int]:
        return (int(round((self.x1 - self.x0) * self.s)) + 2 * self.mx, int(round((self.y1 - self.y0) * self.s)) + 2 * self.my)

    def to_px(self, x, y):
        """World -> pixel (u, v); works on numbers and arrays."""
        return self.mx + (np.asarray(x) - self.x0) * self.s, self.my + (self.y1 - np.asarray(y)) * self.s

    def to_world(self, u, v):
        return self.x0 + (np.asarray(u) - self.mx) / self.s, self.y1 - (np.asarray(v) - self.my) / self.s

    def to_json(self) -> dict:
        w, h = self.size
        return {"x0": self.x0, "y0": self.y0, "x1": self.x1, "y1": self.y1, "px_per_unit": self.s,
                "margin_px": [self.mx, self.my], "size_px": [w, h]}


def fit_view(region, max_side: int = MAX_SIDE, s: float | None = None) -> View:
    """The view of ``region`` at the largest scale that fits max_side x max_side (or at scale ``s`` if given,
    clipped to fit)."""
    x0, y0, x1, y1 = (float(v) for v in region)
    w, h = max(x1 - x0, 1e-12), max(y1 - y0, 1e-12)
    fit = min((max_side - 2 * MARGIN_X) / w, (max_side - 2 * MARGIN_Y) / h)
    return View(x0, y0, x1, y1, fit if s is None else min(s, fit))


@dataclass
class SheetData:
    seg: np.ndarray                                   # (n,4) float64 x1 y1 x2 y2
    seg_rgb: np.ndarray                               # (n,3) uint8
    hatches: list = field(default_factory=list)       # dicts: paths (list of (k,2)), solid, rgb
    texts: list = field(default_factory=list)         # dicts: text x y height rotation [align] rgb


def _nice_step(raw: float) -> float:
    p = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 5, 10):
        if m * p >= raw:
            return m * p
    return 10 * p


def _fmt(v: float, step: float) -> str:
    d = max(0, -int(math.floor(math.log10(step) + 1e-9)))
    return f"{v:.{d}f}"


def _ticks(lo: float, hi: float, s: float, target_px: float = 110.0):
    step = _nice_step(target_px / s)
    first = math.ceil(lo / step - 1e-9)
    vals = [k * step for k in range(first, int(math.floor(hi / step + 1e-9)) + 1)]
    return step, vals


def _poly_list(a: np.ndarray, view: View):
    u, v = view.to_px(a[:, 0], a[:, 1])
    return np.round(np.column_stack([u, v]) * (1 << SHIFT)).astype(np.int32)


def _draw_segments(img, seg, rgb, view: View):
    if len(seg) == 0:
        return
    pad = 2 / view.s
    m = ((np.maximum(seg[:, 0], seg[:, 2]) >= view.x0 - pad) & (np.minimum(seg[:, 0], seg[:, 2]) <= view.x1 + pad)
         & (np.maximum(seg[:, 1], seg[:, 3]) >= view.y0 - pad) & (np.minimum(seg[:, 1], seg[:, 3]) <= view.y1 + pad))
    seg, rgb = seg[m], rgb[m]
    if len(seg) == 0:
        return
    u1, v1 = view.to_px(seg[:, 0], seg[:, 1])
    u2, v2 = view.to_px(seg[:, 2], seg[:, 3])
    pts = np.clip(np.round(np.stack([u1, v1, u2, v2], axis=1) * (1 << SHIFT)), -2e8, 2e8).astype(np.int32)
    pts = pts.reshape(-1, 2, 2)
    key = (rgb[:, 0].astype(np.int64) << 16) | (rgb[:, 1].astype(np.int64) << 8) | rgb[:, 2]
    uniq = np.unique(key)
    # coloured lines first, black last, so walls stay on top
    for k in sorted(uniq, key=lambda k: -int(k)):
        sel = pts[key == k]
        col = (int(k) >> 16, (int(k) >> 8) & 255, int(k) & 255)       # the canvas is RGB
        cv2.polylines(img, list(sel), False, col, 1, cv2.LINE_AA, SHIFT)


def _draw_hatches(img, hatches, view: View):
    for h in hatches:
        if not h.get("solid"):
            continue
        polys = [_poly_list(p, view) for p in h["paths"] if len(p) >= 3]
        if polys:
            r, g, b = h["rgb"]
            cv2.fillPoly(img, polys, (r, g, b), cv2.LINE_8, SHIFT)


def _block_offsets(n: int, h: float, v: str, multi: bool):
    """Line-centre offsets (world units, + is up) of an n-line text block anchored at v ('b', 'm' or 't')."""
    lh = 1.4 * h if multi else h
    if v == "t":
        return [-(i + 0.5) * lh for i in range(n)]
    if v == "m":
        return [(n / 2 - (i + 0.5)) * lh for i in range(n)]
    return [(n - 1 - i) * lh + 0.5 * h for i in range(n)]


def _draw_texts(img, texts, view: View, pil_ops: list):
    """Collect text drawing ops; tiny texts become short grey lines in ``img`` directly."""
    for t in texts:
        h = float(t["height"])
        px = h * view.s
        x, y = t["x"], t["y"]
        if not (view.x0 - 20 * h <= x <= view.x1 + 20 * h and view.y0 - 20 * h <= y <= view.y1 + 20 * h):
            continue
        align = t.get("align", "bl")
        lines = str(t["text"]).split("\n")
        rot = math.radians(float(t.get("rotation", 0.0)))
        c, s_ = math.cos(rot), math.sin(rot)
        offs = _block_offsets(len(lines), h, align[0], len(lines) > 1)
        r, g, b = t.get("rgb", (0, 0, 0))
        fsize = px / 0.72
        for ln, vo in zip(lines, offs):
            if not ln:
                continue
            if px < MIN_TEXT_PX:
                w = len(ln) * h * 0.6
                u_c = {"l": w / 2, "c": 0.0, "r": -w / 2}[align[1]]
                cx, cy = x + u_c * c - vo * s_, y + u_c * s_ + vo * c
                dx, dy = w / 2 * c, w / 2 * s_
                (u1, u2), (v1, v2) = view.to_px(np.array([cx - dx, cx + dx]), np.array([cy - dy, cy + dy]))
                col = (int(r * 0.5 + 127), int(g * 0.5 + 127), int(b * 0.5 + 127))
                cv2.line(img, (int(round(u1 * 8)), int(round(v1 * 8))), (int(round(u2 * 8)), int(round(v2 * 8))), col, 1,
                         cv2.LINE_AA, 3)
                continue
            f = font(fsize)
            wpx = f.getlength(ln)
            u_c = {"l": wpx / 2, "c": 0.0, "r": -wpx / 2}[align[1]] / view.s
            cx, cy = x + u_c * c - vo * s_, y + u_c * s_ + vo * c
            u, v = view.to_px(cx, cy)
            pil_ops.append((ln, float(u), float(v), fsize, math.degrees(rot), (r, g, b), wpx))


def _paint_texts(pil: Image.Image, ops):
    d = ImageDraw.Draw(pil)
    for ln, u, v, fsize, rot, rgb, wpx in ops:
        f = font(fsize)
        if abs(rot) < 0.5:
            d.text((u, v), ln, font=f, fill=rgb, anchor="mm")
            continue
        r = int(wpx / 2 + fsize) + 2
        tmp = Image.new("L", (2 * r + 1, 2 * r + 1), 0)
        ImageDraw.Draw(tmp).text((r, r), ln, font=f, fill=255, anchor="mm")
        tmp = tmp.rotate(rot, resample=Image.BILINEAR)
        pil.paste(Image.new("RGB", tmp.size, rgb), (int(round(u)) - r, int(round(v)) - r), tmp)


def _frame(pil: Image.Image, view: View):
    """Grid, border and the labelled ticks on the four margins."""
    d = ImageDraw.Draw(pil)
    w, h = pil.size
    f = font(12)
    step_x, xs = _ticks(view.x0, view.x1, view.s)
    step_y, ys = _ticks(view.y0, view.y1, view.s)
    x_l, y_t = view.mx, view.my
    x_r, y_b = w - view.mx, h - view.my
    d.rectangle([x_l, y_t, x_r, y_b], outline=(120, 120, 120))
    fy = f                                   # a long y label (a paper-scale sheet far from the origin) gets a smaller font, never a cut one
    for size in (12, 11, 10, 9, 8):
        fy = font(size)
        if max((d.textlength(_fmt(yv, step_y), font=fy) for yv in ys), default=0) <= view.mx - 9:
            break
    for xv in xs:
        u = float(view.to_px(xv, 0)[0])
        d.line([(u, y_t - 5), (u, y_t)], fill=(60, 60, 60))
        d.line([(u, y_b), (u, y_b + 5)], fill=(60, 60, 60))
        lab = _fmt(xv, step_x)
        d.text((u, y_b + 7), lab, font=f, fill=(0, 0, 160), anchor="mt")
        d.text((u, y_t - 7), lab, font=f, fill=(0, 0, 160), anchor="mb")
    for yv in ys:
        v = float(view.to_px(0, yv)[1])
        d.line([(x_l - 5, v), (x_l, v)], fill=(60, 60, 60))
        d.line([(x_r, v), (x_r + 5, v)], fill=(60, 60, 60))
        lab = _fmt(yv, step_y)
        d.text((x_l - 7, v), lab, font=fy, fill=(0, 0, 160), anchor="rm")
        d.text((x_r + 7, v), lab, font=fy, fill=(0, 0, 160), anchor="lm")


def _grid(img, view: View):
    w, h = view.size
    _, xs = _ticks(view.x0, view.x1, view.s)
    _, ys = _ticks(view.y0, view.y1, view.s)
    for xv in xs:
        u = int(round(float(view.to_px(xv, 0)[0])))
        cv2.line(img, (u, view.my), (u, h - view.my), (232, 232, 232), 1)
    for yv in ys:
        v = int(round(float(view.to_px(0, yv)[1])))
        cv2.line(img, (view.mx, v), (w - view.mx, v), (232, 232, 232), 1)


def render(data: SheetData, view: View, boxes=None, texts_on: bool = True) -> np.ndarray:
    """RGB uint8 image of the view. ``boxes``: optional [(x0,y0,x1,y1,label)] drawn in red (overview)."""
    w, h = view.size
    img = np.full((h, w, 3), 255, np.uint8)
    _grid(img, view)
    _draw_hatches(img, data.hatches, view)
    if len(data.seg):
        _draw_segments(img, data.seg, data.seg_rgb, view)
    ops: list = []
    if texts_on:
        _draw_texts(img, data.texts, view, ops)
    # white margins over anything that ran past the plot area
    img[:view.my, :] = 255
    img[h - view.my:, :] = 255
    img[:, :view.mx] = 255
    img[:, w - view.mx:] = 255
    pil = Image.fromarray(img)
    _paint_texts(pil, ops)
    if boxes:
        d = ImageDraw.Draw(pil)
        for x0, y0, x1, y1, lab in boxes:
            (ua, ub), (va, vb) = view.to_px(np.array([x0, x1]), np.array([y1, y0]))
            d.rectangle([ua, va, ub, vb], outline=(220, 0, 0), width=2)
            d.text((ua + 4, va + 3), lab, font=font(22), fill=(220, 0, 0))
    _frame(pil, view)
    return np.asarray(pil)


def save_png(arr: np.ndarray, path) -> None:
    cv2.imwrite(str(path), np.ascontiguousarray(arr[:, :, ::-1]), [cv2.IMWRITE_PNG_COMPRESSION, 3])
