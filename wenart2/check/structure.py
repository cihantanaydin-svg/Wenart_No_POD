"""The inspector's fixes to the model's own roof and top storey (read/structure.json) put into the brief.
A fix is `{"id", "what": "roof" | "storey" | "extra", "name" (storey, extra), "set": {...}, "ev", "conf"}`. A roof fix sets some of
ROOF_KEYS; a storey fix sets the `height` of the storey with that name; an extra fix sets some of EXTRA_KEYS of the brief's extra
with that id, which only exists once the check has made `brief["extras"]`: `apply_extras` runs after that. Both return what was
there before, per fix id, so that the gate (wenart2/inspect/structure.py) can take one fix back and measure the model without it."""
from __future__ import annotations

import json
from pathlib import Path

ROOF_NUMBERS = ("pitch", "top", "eaves", "overhang", "parapet", "rise")
ROOF_KEYS = ("form", "ridge") + ROOF_NUMBERS
FORMS = ("flat", "terrace", "gable", "hip", "shed", "mansard", "barrel")
RIDGES = ("x", "y")
EXTRA_KINDS = ("hip", "gable", "lean_to")
EXTRA_KEYS = ("kind", "z0", "z1")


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
    if what == "extra":
        for k, v in s.items():
            if k not in EXTRA_KEYS:
                return f"unknown extra key {k!r}"
            if k == "kind" and v not in EXTRA_KINDS:
                return f"kind {v!r} is not one of {', '.join(EXTRA_KINDS)}"
            if k != "kind" and not _number(v):
                return f"{k} {v!r} is not a number"
        return None
    return f"unknown fix kind {what!r}"


def _fixes(read_dir, extra):
    """The fixes of read/structure.json that are not dropped: the extra ones, or all the others."""
    f = Path(read_dir) / "structure.json"
    if not f.is_file():
        return []
    return [x for x in json.loads(f.read_text(encoding="utf-8")).get("fixes", []) if not x.get("dropped") and (x.get("what") == "extra") == extra]


def apply_extras(brief, read_dir, replaced=()):
    """(before, notes) for the extra fixes. Changes the extras of `brief` in place; call it once `brief["extras"]` is made.
    `before[id]` is `{"extra": <extra id>, "values": {key: old value}}`. `replaced`: ids of extras the roof's planes took over."""
    before, notes = {}, []
    for fix in _fixes(read_dir, True):
        fid = fix.get("id")
        why = _bad(fix)
        x = next((e for e in brief.get("extras") or [] if e.get("id") == fix.get("name")), None)
        if why is None and x is None:
            why = (f"the extra {fix.get('name')!r} is replaced by the roof plan's planes" if fix.get("name") in replaced
                   else f"no extra with the id {fix.get('name')!r}")
        if why is None:
            new = {**{k: x[k] for k in ("kind", "z0", "z1")}, **fix["set"]}
            if new["z1"] <= new["z0"]:
                why = f"z1 {new['z1']} is not above z0 {new['z0']}"
            elif new["kind"] == "lean_to" and not x.get("axis"):
                why = "a lean_to needs the axis the extra does not have"
        if why:
            notes.append(f"{fid}: {why}; not applied")
            continue
        before[fid] = {"extra": x["id"], "values": {k: x[k] for k in fix["set"]}}
        x.update(fix["set"])
    return before, notes


def apply(brief, read_dir):
    """(before, notes) for the roof and storey fixes. Changes `brief` in place. No file: ({}, [])."""
    before, notes = {}, []
    for fix in _fixes(read_dir, False):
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
