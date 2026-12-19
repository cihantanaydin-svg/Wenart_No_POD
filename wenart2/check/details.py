"""The reader's detail sheets (read/details.json, prompt_details.md) as brief["details"]: per kind the fact with the highest
conf. Then the build's sizes the brief has no value for yet come from them (brief["build"] slab, sill, head, door_head, guard,
roof_slab; brief["roof"]["overhang"] from the eaves). Run before the inspector's typed fixes, so a fix still wins. The build
also takes the window surround (`details.surround`, wenart2/build/recipe.py)."""
from __future__ import annotations

import json
from pathlib import Path

from wenart2.check.roof import _conf, _ev, _num

NUMBERS = {"slab": ("thickness",), "sill": ("height",), "head": ("height",), "door_head": ("height",), "guard": ("height",),
           "parapet": ("height",), "eaves": ("overhang", "fascia"), "roof_slab": ("thickness",), "surround": ("width", "out"),
           "plinth": ("height", "out"), "garden_wall": ("height", "thickness"), "stair": ("risers", "rise", "tread"),
           "pool": ("depth",), "chimney": ("width", "depth", "above_roof")}
WORDS = {"guard": {"kind": ("glass", "bars", "solid")}, "eaves": {"boxed": (True, False)},
         "stair": {"form": ("straight", "two_flights", "l", "u", "spiral")}}
BUILD = {"slab": ("slab", "thickness"), "sill": ("sill", "height"), "head": ("head", "height"), "door_head": ("door_head", "height"),
         "guard": ("guard", "height"), "roof_slab": ("roof_slab", "thickness")}     # brief["build"] key <- (kind, its number)
BUILD_MAX = 3.0      # m: a size is a positive number below this (the schema's bounds of brief["build"])


def _fact(k, x, notes):
    """The fact as the brief keeps it, or None (with a note)."""
    if not isinstance(x, dict):
        notes.append(f"fact {k}: not an object; left out")
        return None
    what = x.get("what")
    if what not in NUMBERS:
        notes.append(f"fact {k}: unknown kind {what!r}; left out")
        return None
    out = {}
    for key, v in x.items():
        if key in ("what", "ev", "conf", "by"):
            continue
        if key in NUMBERS[what] and _num(v) and v >= 0:
            out[key] = float(v)
        elif v in WORDS.get(what, {}).get(key, ()) and (type(v) is bool) == (key == "boxed"):
            out[key] = v
        else:
            notes.append(f"fact {k} ({what}): {key} {v!r} left out")
    if not any(key in NUMBERS[what] for key in out):
        notes.append(f"fact {k} ({what}): no number; left out")
        return None
    return {**out, "ev": _ev(x.get("ev"), None), "conf": _conf(x.get("conf")), "by": "model"}


WRITTEN = 0.6    # a fact at least this sure counts as written on the sheet


def convert(brief, read_dir) -> list[str]:
    """brief["details"] from read_dir/details.json, and the build's sizes it fills. -> notes. No file: []."""
    f = Path(read_dir) / "details.json"
    if not f.is_file():
        return []
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except ValueError as e:
        return [f"details.json is no JSON ({e}); no details"]
    if not isinstance(data, dict):
        return ["details.json is not an object; no details"]
    notes, kept = [], {}
    for k, x in enumerate(data.get("facts") or []):
        fact = _fact(k, x, notes)
        if fact is not None and (x["what"] not in kept or fact["conf"] > kept[x["what"]]["conf"]):
            kept[x["what"]] = fact
    for s in data.get("sheets") or []:
        if isinstance(s, dict):
            notes.append(f"sheet {s.get('sheet')}: {s.get('what')}")
    for x in data.get("unread") or []:
        notes.append(f"unread: {x}")
    if not kept:
        return notes
    brief["details"] = kept
    for key, (kind, num) in BUILD.items():
        v = (kept.get(kind) or {}).get(num)
        if v is None or (brief.get("build") or {}).get(key) is not None:
            continue
        if not 0 < v < BUILD_MAX:
            notes.append(f"{kind} {num} {v} is not a positive number below {BUILD_MAX:g}; the build's {key} is left alone")
            continue
        brief.setdefault("build", {})[key] = v
        notes.append(f"build {key} = {v} from the details ({kind})")
    v, roof = (kept.get("eaves") or {}).get("overhang"), brief.get("roof")
    sure = (kept.get("eaves") or {}).get("conf", 0.0) >= WRITTEN       # a size the detail writes beats the first reader's estimate;
    if v is not None and isinstance(roof, dict) and (roof.get("overhang") is None or sure):   # an inspector's typed fix, applied later, still wins
        if 0 < v < BUILD_MAX:
            roof["overhang"] = v
            notes.append(f"roof overhang = {v} from the details (eaves)")
        else:
            notes.append(f"eaves overhang {v} is not a positive number below {BUILD_MAX:g}; the roof's overhang is left alone")
    return notes
