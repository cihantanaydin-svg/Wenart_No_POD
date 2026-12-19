"""The reader's furniture (read/furniture.json) as brief["furniture"]. The reader only says which numbered candidate is what
(read/furniture_candidates.json holds each candidate's footprint, from the DWG); the footprint is never the reader's."""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

from wenart2.check.merge import SCHEMA

KINDS = set(SCHEMA["$defs"]["furniture"]["properties"]["kind"]["enum"])
BACKS = {"up": (0, 1), "down": (0, -1), "left": (-1, 0), "right": (1, 0), "up-left": (-1, 1), "up-right": (1, 1),
         "down-left": (-1, -1), "down-right": (1, -1)}


def _back(word, outline):
    """The unit vector of the rectangle's side normal that is nearest to the direction `word` (up = +y of the sheet)."""
    v = BACKS.get(str(word or "").strip().lower())
    if v is None:
        return None
    v = np.array(v, float) / math.hypot(*v)
    p = np.array(outline, float)
    normals = []
    for a, b in ((p[0], p[1]), (p[1], p[2])):
        e = (b - a) / (np.linalg.norm(b - a) or 1.0)
        n = np.array([e[1], -e[0]])
        normals += [n, -n]
    n = max(normals, key=lambda n: float(n @ v))
    return [round(float(n[0]), 6) + 0.0, round(float(n[1]), 6) + 0.0]


def _one(room_id, storey, sheet, cand, it):
    kind = it["kind"]
    ev = f"candidate {cand['n']}" + (f" block {cand['block']}" if cand.get("block") else "")
    r = {"id": f"{room_id}_f{cand['n']}", "storey": storey, "room": room_id, "kind": kind, "outline": cand["outline"]}
    back = _back(it.get("back"), cand["outline"])
    if back:
        r["back"] = back
    if isinstance(it.get("round"), bool):
        r["round"] = it["round"]
    if isinstance(it.get("seats"), int) and not isinstance(it["seats"], bool):
        r["seats"] = it["seats"]
    if it.get("what"):
        r["what"] = str(it["what"])
    if isinstance(it.get("conf"), (int, float)) and not isinstance(it["conf"], bool):
        r["conf"] = it["conf"]
    return {**r, "by": "model", "ev": {"sheet": sheet, "text": ev}}


def convert(brief, read_dir):
    """(items, notes): the furniture of read/furniture.json. No answer file: ([], [])."""
    d = Path(read_dir)
    f, c = d / "furniture.json", d / "furniture_candidates.json"
    if not f.is_file():
        return [], []
    answer = json.loads(f.read_text(encoding="utf-8")).get("rooms") or {}
    cands = (json.loads(c.read_text(encoding="utf-8")).get("rooms") or {}) if c.is_file() else {}
    out, notes = [], []
    for key, row in answer.items():
        known = cands.get(key)
        if known is None:
            notes.append(f"{key}: the room is not in furniture_candidates.json")
            continue
        by_n = {x["n"]: x for x in known["candidates"]}
        storey, room_id = key.split("/", 1)
        seen = set()
        for it in (row or {}).get("items", []):
            n = it.get("n")
            if n not in by_n:
                notes.append(f"{key}: candidate {n} is unknown")
            elif it.get("kind") not in KINDS:
                notes.append(f"{key}: candidate {n} has the kind {it.get('kind')!r}, which the brief does not know")
            elif n in seen:
                notes.append(f"{key}: candidate {n} is named twice")
            else:
                seen.add(n)
                out.append(_one(room_id, storey, known["sheet"], by_n[n], it))
    return out, notes
