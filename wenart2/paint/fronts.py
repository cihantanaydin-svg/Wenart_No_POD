"""The building sides an exterior camera faces, and what the reader wrote about each (``facade.sides[].details``).

``fronts_facing(brief, check, cam, centre)`` -> [{"sheet", "details"}], most frontal first, at most two. A side faces the
camera by the rule of wenart2.inspect.drawn: its outward normal (``mapping.wall_directions``, from ``check.facade.sides[<sheet>]
.plan_side``) against the direction from the building's centre to the camera is at least ``drawn.MIN_DOT``; the dot itself
is ``drawn.side_facing`` (one rule, imported, not copied). ``front_pictures`` gives the elevation sheet picture of each front
(a derived sheet's own file when it has one, through ``check.sheetfiles``).
"""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from wenart2.check.facade import AXES
from wenart2.check.sheetfiles import sheet_files
from wenart2.inspect.drawn import MIN_DOT, side_facing
from wenart2.inspect.mapping import wall_directions

MAX_FRONTS = 2


def fronts_facing(brief: dict, check: dict, cam: dict, centre=None, limit: int = MAX_FRONTS) -> list[dict]:
    """The elevation sheets whose side faces ``cam``, most frontal first. ``centre``: the building's (x, y) in the camera's
    frame (default: the camera's target)."""
    centre = np.array((centre if centre is not None else cam["target"])[:2], float)
    sides = {s["sheet"]: s for s in (brief.get("facade") or {}).get("sides") or []}
    found = []
    for sheet, info in ((check.get("facade") or {}).get("sides") or {}).items():
        side, plan_side = sides.get(sheet), info.get("plan_side")
        if side is None or plan_side not in AXES:
            continue
        n, _ = wall_directions(brief, side, plan_side)
        dot = side_facing(SimpleNamespace(n=n), cam, centre)
        if dot >= MIN_DOT:
            found.append((-dot, sheet))
    return [{"sheet": sheet, "details": (sides[sheet].get("details") or "").strip() or None} for _, sheet in sorted(found)[:limit]]


def front_pictures(ingest_dir, brief: dict, fronts: list[dict]) -> list:
    """[(front, picture path)] for the fronts whose sheet picture exists, in the order of ``fronts``."""
    regions = {s["id"]: s.get("region") for s in brief.get("sheets", [])}
    out = []
    for f in fronts:
        files = sheet_files(ingest_dir, f["sheet"], regions.get(f["sheet"]))
        if files is not None and files.png.is_file():
            out.append((f, files.png))
    return out
