"""Split model space into sheets by geometry only. No sheet roles are guessed here.

Items are lines (segments, hatch edges) and boxes (texts). Sizes are shares of the drawing's own span (no unit is
assumed). Steps:

1. Cluster with single linkage: items are drawn on a coarse grid, grown by one cell and labelled, so items
   closer than ``GAP_FRACTION`` of the span are one cluster. A title box that reaches into the gap between two
   plans stays with its own plan. (Far-apart islands are split off first with a coarse XY-cut; that only keeps
   the grid small.)
2. Small fragments (a dimension strip, a table) join the nearest bigger cluster.
3. A frame is a closed polyline whose box holds two or more clusters found without it. Frames are taken out and
   the clustering is done again, so a frame around several clusters does not merge them. A frame around one
   cluster stays: it is part of that sheet.
"""
from __future__ import annotations

import cv2
import numpy as np

LONG_FRACTION = 0.08    # a line longer than this share of the span may be a frame or ground line, not content
GAP_FRACTION = 0.001    # items closer than this (share of the span) are one cluster
SMALL_FRACTION = 0.03   # a cluster smaller than this (diagonal, share of the span) is a fragment
ISLAND_FRACTION = 0.01  # clusters at least this far apart (share of the span) are handled one by one
MIN_ITEMS = 20          # a cluster with fewer items that is not merged is a stray


def robust_span(bbox: np.ndarray) -> float:
    """Long side of the box holding the middle 99 % of item centres (strays far away do not count)."""
    c = (bbox[:, :2] + bbox[:, 2:]) / 2
    lo, hi = np.percentile(c, 0.5, axis=0), np.percentile(c, 99.5, axis=0)
    return float(max(hi - lo))


def _labels(lo, hi, gap):
    order = np.argsort(lo, kind="stable")
    l, h = lo[order], hi[order]
    cmax = np.maximum.accumulate(h)
    k = np.nonzero(l[1:] - cmax[:-1] >= gap)[0]
    if len(k) == 0:
        return None
    cuts = (l[k + 1] + cmax[k]) / 2
    return np.searchsorted(cuts, (lo + hi) / 2)


def xy_cut(bbox: np.ndarray, gap: float) -> list[np.ndarray]:
    """Clusters (index arrays) of the items split along empty bands of at least ``gap``."""
    out, stack = [], [np.arange(len(bbox))]
    while stack:
        idx = stack.pop()
        b = bbox[idx]
        for ax in (0, 1):
            lab = _labels(b[:, ax], b[:, ax + 2], gap)
            if lab is not None and lab.max() > 0:
                stack.extend(idx[lab == g] for g in np.unique(lab))
                break
        else:
            out.append(idx)
    return out


def _box_distance(a, b) -> float:
    dx = max(a[0] - b[2], b[0] - a[2], 0.0)
    dy = max(a[1] - b[3], b[1] - a[3], 0.0)
    return float(np.hypot(dx, dy))


def _link(lines: np.ndarray, boxes: np.ndarray, cell: float) -> np.ndarray:
    """Cluster label (from 0) per item of one island: first the lines (n,4: x1 y1 x2 y2), then the boxes (m,4:
    x0 y0 x1 y1). Items closer than about two cells share a label."""
    pts = np.vstack([lines[:, :2], lines[:, 2:], boxes[:, :2], boxes[:, 2:]])
    ox, oy = pts.min(axis=0)
    w = int((pts[:, 0].max() - ox) / cell) + 3
    h = int((pts[:, 1].max() - oy) / cell) + 3
    img = np.zeros((h, w), np.uint8)
    ln = np.floor((lines.reshape(-1, 2, 2) - (ox, oy)) / cell).astype(np.int32) + 1
    if len(ln):
        cv2.polylines(img, list(ln), False, 255, 1)
    bx = np.floor((boxes.reshape(-1, 2, 2) - (ox, oy)) / cell).astype(np.int32) + 1
    for r in bx:
        cv2.rectangle(img, (int(r[0][0]), int(r[0][1])), (int(r[1][0]), int(r[1][1])), 255, -1)
    img = cv2.dilate(img, np.ones((3, 3), np.uint8))
    _, lab = cv2.connectedComponents(img, connectivity=8)
    first = lab[ln[:, 0, 1], ln[:, 0, 0]] if len(ln) else np.zeros(0, int)
    firstb = lab[bx[:, 0, 1], bx[:, 0, 0]] if len(bx) else np.zeros(0, int)
    return np.concatenate([first, firstb]) - 1


def _clusters(lines, lb, boxes, keep_lines, span):
    """Single-linkage clusters of the kept lines and all boxes: list of dicts region / n_items."""
    nl = len(lines)
    ids = np.concatenate([np.nonzero(keep_lines)[0], nl + np.arange(len(boxes))])
    bbox = np.vstack([lb, boxes])
    cell = GAP_FRACTION * span / 2
    out = []
    for isl in xy_cut(bbox[ids], ISLAND_FRACTION * span):
        sel = ids[isl]
        il, ib = sel[sel < nl], sel[sel >= nl] - nl
        lab = _link(lines[il], boxes[ib], cell)
        allb = np.vstack([lb[il], boxes[ib]])
        order = np.argsort(lab, kind="stable")
        sl, sb = lab[order], allb[order]
        starts = np.r_[0, np.nonzero(np.diff(sl))[0] + 1]
        mn = np.minimum.reduceat(sb[:, :2], starts)
        mx = np.maximum.reduceat(sb[:, 2:], starts)
        cnt = np.diff(np.r_[starts, len(sl)])
        for a, z, n in zip(mn, mx, cnt):
            out.append({"region": [float(a[0]), float(a[1]), float(z[0]), float(z[1])], "n_items": int(n)})
    diag = lambda r: np.hypot(r[2] - r[0], r[3] - r[1])  # noqa: E731
    big = [c for c in out if diag(c["region"]) >= SMALL_FRACTION * span and c["n_items"] >= MIN_ITEMS]
    small = [c for c in out if c not in big]
    home = [dict(c) for c in big]           # distances use the clusters' own boxes, so merging does not chain
    strays = []
    for c in sorted(small, key=lambda c: -c["n_items"]):
        d = [_box_distance(c["region"], h["region"]) for h in home]
        k = int(np.argmin(d)) if d else -1
        if k >= 0 and d[k] <= SMALL_FRACTION * span:
            r, q = big[k]["region"], c["region"]
            big[k]["region"] = [min(r[0], q[0]), min(r[1], q[1]), max(r[2], q[2]), max(r[3], q[3])]
            big[k]["n_items"] += c["n_items"]
        elif c["n_items"] >= MIN_ITEMS:
            big.append(c)
        else:
            strays.append(c)
    return big, strays


def find_sheets(lines: np.ndarray, boxes: np.ndarray, group: np.ndarray | None = None):
    """``(sheets, strays, shared)``. ``lines`` (n,4) x1 y1 x2 y2 and ``boxes`` (m,4) x0 y0 x1 y1 hold every item.
    ``group`` (n,) gives the id of the closed polyline a line belongs to (-1 for none): these are the frame
    candidates. ``shared`` (n,) marks the lines that hold no cluster (frames, and long lines when leaving them out
    gives more sheets): they belong to every sheet they cross. Each sheet is a dict ``region`` [x0,y0,x1,y1] (the
    box of its items) and ``n_items``; strays are clusters too small to be a sheet."""
    lb = np.column_stack([np.minimum(lines[:, 0], lines[:, 2]), np.minimum(lines[:, 1], lines[:, 3]),
                          np.maximum(lines[:, 0], lines[:, 2]), np.maximum(lines[:, 1], lines[:, 3])])
    bbox = np.vstack([lb, boxes])
    shared = np.zeros(len(lines), bool)
    if len(bbox) == 0:
        return [], [], shared
    span = robust_span(bbox)
    if span <= 0:
        return [], [], shared
    group = np.full(len(lines), -1) if group is None else group
    cand = group >= 0
    big, strays = _clusters(lines, lb, boxes, ~cand, span)
    # (a) a closed polyline is a frame when its box holds two or more clusters found without it
    frames = set()
    for g in np.unique(group[cand]):
        m = group == g
        fx0, fy0, fx1, fy1 = lb[m, 0].min(), lb[m, 1].min(), lb[m, 2].max(), lb[m, 3].max()
        if sum(1 for c in big if c["region"][0] >= fx0 and c["region"][1] >= fy0 and c["region"][2] <= fx1
               and c["region"][3] <= fy1) >= 2:
            frames.add(int(g))
    shared = np.isin(group, list(frames))
    if len(np.unique(group[cand])) > 0:
        big, strays = _clusters(lines, lb, boxes, ~shared, span)
    # (b) long lines may hold sheets together too: leave them out when that gives more sheets
    ext = np.maximum(lb[:, 2] - lb[:, 0], lb[:, 3] - lb[:, 1])
    long = (ext > LONG_FRACTION * span) | cand
    if (long & ~shared).any():
        big_b, strays_b = _clusters(lines, lb, boxes, ~long, span)
        if len(big_b) > len(big):
            big, strays, shared = big_b, strays_b, long
    return _reading_order(big), strays, shared


def _reading_order(sheets):
    """Top row first, left to right inside a row (rows: centres less than half a median height apart)."""
    if not sheets:
        return sheets
    hs = sorted(s["region"][3] - s["region"][1] for s in sheets)
    tol = 0.5 * hs[len(hs) // 2]
    by_y = sorted(sheets, key=lambda s: -(s["region"][1] + s["region"][3]) / 2)
    rows, row, y0 = [], [], None
    for s in by_y:
        yc = (s["region"][1] + s["region"][3]) / 2
        if y0 is None or abs(yc - y0) <= tol:
            row.append(s)
            y0 = yc if y0 is None else y0
        else:
            rows.append(row)
            row, y0 = [s], yc
    rows.append(row)
    return [s for r in rows for s in sorted(r, key=lambda s: s["region"][0])]
