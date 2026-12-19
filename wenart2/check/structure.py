"""The inspector's fixes to the model's own roof and top storey (read/structure.json) put into the brief.
A fix is `{"id", "what": "roof" | "storey", "name" (storey), "set": {...}, "ev", "conf"}`. A roof fix sets some of ROOF_KEYS;
a storey fix sets the `height` of the storey with that name. `apply` returns what was there before, per fix id, so that the
gate (wenart2/inspect/structure.py) can take one fix back and measure the model without it."""
from __future__ import annotations

import json
from pathlib import Path

ROOF_NUMBERS = ("pitch", "top", "eaves", "overhang", "parapet", "rise")
ROOF_KEYS = ("form", "ridge") + ROOF_NUMBERS
FORMS = ("flat", "terrace", "gable", "hip", "shed", "mansard", "barrel")
RIDGES = ("x", "y")


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _bad(fix):
    """Why the fix cannot be applied, or None."""
    what, s = fix.get("what"), fix.get("set")
    if not isinstance(s, dict) or not s:
        return "no `set`"
    if what == "roof":
        for k, v in s.items():
            if k not in ROOF_KEYS:
                return f"unknown roof key {k!r}"
            if k == "form" and v not in FORMS:
                return f"form {v!r} is not one of {', '.join(FORMS)}"
            if k == "ridge" and v not in RIDGES:
                return f"ridge {v!r} is not x or y"
            if k in ROOF_NUMBERS and not _number(v):
                return f"{k} {v!r} is not a number"
        return None
    if what == "storey":
        if set(s) != {"height"}:
            return "a storey fix sets only `height`"
        if not _number(s["height"]) or s["height"] <= 0:
            return f"height {s['height']!r} is not a positive number"
        return None
    return f"unknown fix kind {what!r}"


def apply(brief, read_dir):
    """(before, notes). Changes `brief` in place. No file: ({}, [])."""
    f = Path(read_dir) / "structure.json"
    if not f.is_file():
        return {}, []
    before, notes = {}, []
    for fix in json.loads(f.read_text(encoding="utf-8")).get("fixes", []):
        if fix.get("dropped"):
            continue
        fid = fix.get("id")
        why = _bad(fix)
        if why is None and fix["what"] == "storey":
            st = next((s for s in brief.get("storeys", []) if s.get("name") == fix.get("name")), None)
            if st is None:
                why = f"no storey named {fix.get('name')!r}"
            else:
                before[fid] = {"storey": st["name"], "height": st["height"]}
                st["height"] = fix["set"]["height"]
        elif why is None:
            roof = brief.get("roof")
            if roof is None and "form" not in fix["set"]:
                why = "the brief has no roof and the fix gives no form"
            else:
                if roof is None:
                    roof = brief["roof"] = {"ev": fix.get("ev") or {}, "conf": fix.get("conf", 0.5), "by": "model"}
                before[fid] = {"roof": {k: roof.get(k) for k in fix["set"]}}
                roof.update(fix["set"])
        if why:
            notes.append(f"{fid}: {why}; not applied")
    return before, notes
