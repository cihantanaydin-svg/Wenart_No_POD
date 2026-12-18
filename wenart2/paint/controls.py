"""Control images for the ControlNet, from a guide folder's lines.png or depth.png (lifted from v1
wenart/polish/controls.py: ``depth`` and ``geometry``). The Union model reads the control type from the image itself.

- ``lines``: v1's ``geometry`` control: the lines white on black, dilated to 2 px, RGB. lines.png may be white lines on
  black or black lines on white; the minority colour is the line.
- ``depth`` (VideoX-Fun convention, near = bright): a 16-bit depth.png is millimetres, 0 = no surface; v1's formula:
  vmin = 2nd and vmax = 85th percentile of the valid depths, x = 1 - clip((d - vmin) / (vmax - vmin), 0, 1), background 0.
  An 8-bit depth.png is taken as a ready control (near bright, background 0).

Sizes are multiples of 16 (``size16``); the control is resized to that size.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

DEPTH_P_LOW = 2.0
DEPTH_P_HIGH = 85.0
LINES_WIDTH_PX = 2


def size16(width: int, height: int) -> tuple[int, int]:
    """The size rounded up to multiples of 16."""
    return -(-int(width) // 16) * 16, -(-int(height) // 16) * 16


def _rgb(grey: np.ndarray) -> np.ndarray:
    return np.repeat(np.asarray(grey, dtype=np.uint8)[:, :, None], 3, axis=2)


def line_mask(src) -> np.ndarray:
    """bool H x W of the line pixels of a lines image (path or array): the minority side of the 50 % grey level."""
    g = np.asarray((Image.fromarray(src) if isinstance(src, np.ndarray) else Image.open(src)).convert("L"))
    bright = g > 127
    return bright if bright.mean() < 0.5 else ~bright


def lines_control(path) -> np.ndarray:
    """White lines (dilated to 2 px) on black, RGB uint8, at the lines image's size."""
    import cv2
    wide = cv2.dilate(line_mask(path).astype(np.uint8), np.ones((LINES_WIDTH_PX, LINES_WIDTH_PX), np.uint8))
    return _rgb(np.where(wide > 0, 255, 0))


def depth_control(path) -> np.ndarray:
    """Near = bright depth control, RGB uint8, at the depth image's size (see the module docstring)."""
    img = Image.open(path)
    if img.mode in ("I;16", "I"):
        d = np.asarray(img).astype(np.float64)
        valid = d > 0
        out = np.zeros(d.shape, dtype=np.float64)
        if valid.any():
            vals = d[valid]
            vmin, vmax = np.percentile(vals, DEPTH_P_LOW), np.percentile(vals, DEPTH_P_HIGH)
            out[valid] = 1.0 - np.clip((vals - vmin) / max(vmax - vmin, 1e-6), 0.0, 1.0)
        return _rgb(np.rint(out * 255.0))
    return _rgb(np.asarray(img.convert("L")))


def make_control(guide, kind: str) -> np.ndarray:
    """The control image of ``kind`` (``lines`` or ``depth``) from ``guide/lines.png`` or ``guide/depth.png``,
    resized to multiples of 16."""
    import cv2
    if kind not in ("lines", "depth"):
        raise ValueError(f"unknown control {kind!r} (expected lines or depth)")
    path = Path(guide) / f"{kind}.png"
    if not path.is_file():
        raise FileNotFoundError(path)
    arr = lines_control(path) if kind == "lines" else depth_control(path)
    w, h = size16(arr.shape[1], arr.shape[0])
    return arr if (w, h) == (arr.shape[1], arr.shape[0]) else cv2.resize(arr, (w, h), interpolation=cv2.INTER_AREA)
