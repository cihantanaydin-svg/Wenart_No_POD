"""The "geometry kept" number (lifted from v1 wenart/gate/edges.py: the lost-edge recall).

``kept(lines_png, render_png)``: the share of the guide's line pixels that have an edge of the render within 3 px
(exact Euclidean distance, ``cv2.distanceTransform``). 1.0 = every line has an edge of the render beside it.

Why recall and not edge IoU (v1): texture the paint adds creates many new edges, which drops an IoU, while recall
stays; a moved or removed wall loses its line, which recall sees.

Render edges are v1's: grey, Gaussian blur sigma 1.5, Canny(aperture 3, L2 gradient) with thresholds 25 x 0.5 and
75 x 0.5 (v1 ``TEST_FACTOR``: an edge that is only weaker in the render is not lost). A render of another size than
the lines image is resized to it.
"""
from __future__ import annotations

import numpy as np
from PIL import Image

from wenart2.paint.controls import line_mask

RADIUS_PX = 3.0
BLUR_SIGMA = 1.5
CANNY_LOW, CANNY_HIGH = 25 * 0.5, 75 * 0.5


def _gray(src) -> np.ndarray:
    img = src if isinstance(src, Image.Image) else Image.fromarray(src) if isinstance(src, np.ndarray) \
        else Image.open(src)
    return np.asarray(img.convert("L"))


def render_edges(gray: np.ndarray) -> np.ndarray:
    """bool H x W Canny edges of a grey render (v1 ``edges.canny`` with the test thresholds)."""
    import cv2
    blurred = cv2.GaussianBlur(gray, (0, 0), BLUR_SIGMA)
    return cv2.Canny(blurred, CANNY_LOW, CANNY_HIGH, apertureSize=3, L2gradient=True) > 0


def kept(lines_png, render_png) -> float:
    """Share (0..1) of the line pixels of ``lines_png`` with a render edge within 3 px; both are paths or arrays."""
    import cv2
    lines = line_mask(lines_png)
    if not lines.any():
        raise ValueError("the lines image has no line pixels")
    gray = _gray(render_png)
    if gray.shape != lines.shape:
        gray = cv2.resize(gray, (lines.shape[1], lines.shape[0]), interpolation=cv2.INTER_AREA)
    edges = render_edges(gray)
    if not edges.any():
        return 0.0
    dist = cv2.distanceTransform((~edges).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    return float((dist[lines] <= RADIUS_PX).mean())

