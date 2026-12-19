"""The inspector's fixes to the model's structure put into the brief: read/structure.json (from the elevations,
prompt_structure.md) and read/section_fixes.json (from the sections, prompt_sections.md), the same shape and rules.
A fix is `{"id", "what", "name" (storey, extra, plane, flat), "set": {...}, "ev", "conf"}`:
  roof     some of ROOF_KEYS of the roof (a roof of one form)
  storey   `height` and `level` of the storey with that name
  site     `ground_level` of the site
  build    the sizes the build uses everywhere (BUILD_KEYS) in brief["build"]
  extra    some of EXTRA_KEYS of the brief's extra with that id; or `{"drop": true}`: the extra is not there, it leaves the brief
  opening  `sill` and `height` (m above the floor) of the opening with that id (`name`) on the storey `storey`; set after
           the facade matching, so it wins over what the elevations wrote
  plane    `low`, `high`, `pitch` of the roof plane with that id
  flat     `level` of the roof's flat part with that id
The extras and the planes only exist once the check has made them: `apply_late` runs after that, `apply` before.
Both return what was there before, per fix key (the id; `s:<id>` for a section fix, so the two files cannot clash), so
that the gate (wenart2/inspect/structure.py) can take one fix back and measure the model without it."""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path

from wenart2.check.roof import _conf, _ev, ceiling, plane_levels

ROOF_NUMBERS = ("pitch", "top", "eaves", "overhang", "end_overhang", "parapet", "rise", "break", "break_in")
ROOF_KEYS = ("form", "ridge") + ROOF_NUMBERS
FORMS = ("flat", "terrace", "gable", "hip", "shed", "mansard", "barrel")
RIDGES = ("x", "y")
EXTRA_KINDS = ("hip", "gable", "lean_to")
EXTRA_KEYS = ("kind", "z0", "z1")
STOREY_KEYS = ("height", "level")
OPENING_KEYS = ("sill", "height")
PLANE_KEYS = ("low", "high", "pitch")
FLAT_KEYS = ("level",)
SITE_KEYS = ("ground_level",)
BUILD_KEYS = ("slab", "sill", "head", "door_head", "guard", "roof_slab")
BUILD_MAX = 3.0                      # m: a build size is a positive number below this
FILES = (("structure.json", ""), ("section_fixes.json", "s:"))     # (file, prefix of its fixes' keys), in the order they are applied
LATE = ("extra", "plane", "flat", "opening")    # kinds applied once the check has made the parts they fix


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _keys(s, allowed, what):
    bad = next((k for k in s if k not in allowed), None)
    if bad is not None:
        return f"unknown {what} key {bad!r}"
    bad = next((k for k, v in s.items() if not _number(v)), None)
    return f"{bad} {s[bad]!r} is not a number" if bad is not None else None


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
            if k == "end_overhang" and v < 0:
                return f"end_overhang {v!r} is below 0"
        return None
    if what == "storey":
        why = _keys(s, STOREY_KEYS, "storey")
        return why or (f"height {s['height']!r} is not a positive number" if "height" in s and s["height"] <= 0 else None)
    if what == "extra":
        if "drop" in s:
            return None if len(s) == 1 and s["drop"] is True else "`drop` is true and stands alone"
        for k, v in s.items():
            if k not in EXTRA_KEYS:
                return f"unknown extra key {k!r}"
            if k == "kind" and v not in EXTRA_KINDS:
                return f"kind {v!r} is not one of {', '.join(EXTRA_KINDS)}"
            if k != "kind" and not _number(v):
                return f"{k} {v!r} is not a number"
        return None
    if what == "opening":
        why = _keys(s, OPENING_KEYS, "opening")
        if why is None and ("sill" in s and s["sill"] < 0 or "height" in s and s["height"] <= 0):
            why = "sill is 0 or more and height above 0"
        return why or (None if isinstance(fix.get("storey"), str) and isinstance(fix.get("name"), str) else "an opening fix needs `storey` and `name`")
    if what == "plane":
        why = _keys(s, PLANE_KEYS, "plane")
        return why or (f"pitch {s['pitch']!r} is not between 0 and 90 degrees" if "pitch" in s and not 0 < s["pitch"] < 90 else None)
    if what == "flat":
        return _keys(s, FLAT_KEYS, "flat")
    if what == "site":
        return _keys(s, SITE_KEYS, "site")
    if what == "build":
        why = _keys(s, BUILD_KEYS, "build")
        bad = next((k for k, v in s.items() if not 0 < v < BUILD_MAX), None) if why is None else None
        return why or (f"{bad} {s[bad]!r} is not a positive number below {BUILD_MAX:g}" if bad else None)
    return f"unknown fix kind {what!r}"


def _fixes(read_dir, late):
    """[(key, fix)] of both files, in order, that are not dropped: the LATE kinds, or all the others."""
    out = []
    for name, prefix in FILES:
        f = Path(read_dir) / name
        if f.is_file():
            out += [(prefix + str(x.get("id")), x) for x in json.loads(f.read_text(encoding="utf-8")).get("fixes", [])
                    if not x.get("dropped") and (x.get("what") in LATE) == late]
    return out


def _named(items, fix, key="id"):
    return next((x for x in items or [] if x.get(key) == fix.get("name")), None)


def apply_late(brief, read_dir, replaced=()):
    """(before, notes) for the fixes to the extras, the roof's planes and flats, and the openings. Changes `brief` in place; call
    it once `brief["extras"]`, `brief["roof"]["planes"]` are made and the facade matching has set the openings' heights.
    `before[key]` is `{"extra" | "plane" | "flat" | "opening": <its id>, "values": {key: old value}}`; an opening's also has its
    `storey`; a dropped extra's has the whole extra as `dropped` and its place in the list as `index`. `replaced`: ids of
    extras the roof's planes took over."""
    before, notes = {}, []
    roof = brief.get("roof") or {}
    for key, fix in _fixes(read_dir, True):
        why, what = _bad(fix), fix["what"]
        if why is None and what == "opening":
            st = _named(brief.get("storeys"), {"name": fix.get("storey")}, "name")
            x = _named((st or {}).get("openings"), fix)
            if x is None:
                why = f"no storey {fix.get('storey')!r}" if st is None else f"no opening with the id {fix.get('name')!r} on {st['name']!r}"
        else:
            x = _named(brief.get("extras") if what == "extra" else roof.get(f"{what}s"), fix) if why is None else None
        if why is None and x is None:
            why = (f"the extra {fix.get('name')!r} is replaced by the roof plan's planes" if what == "extra" and fix.get("name") in replaced
                   else f"no {what} with the id {fix.get('name')!r}")
        if why is None and what == "extra" and "drop" not in fix["set"] and x["kind"] == "void":
            why = "a void has no levels or kind to fix, only drop"
        elif why is None and what == "extra" and "drop" not in fix["set"]:
            new = {**{k: x[k] for k in EXTRA_KEYS}, **fix["set"]}
            if new["z1"] <= new["z0"]:
                why = f"z1 {new['z1']} is not above z0 {new['z0']}"
            elif new["kind"] == "lean_to" and not x.get("axis"):
                why = "a lean_to needs the axis the extra does not have"
        if why is None and what == "plane":
            why = plane_levels({**x, **fix["set"]}, roof, ceiling(brief), float(brief["unit_m"]))[2]
        if why:
            notes.append(f"{key}: {why}; not applied")
            continue
        if what == "extra" and "drop" in fix["set"]:
            i = brief["extras"].index(x)
            before[key] = {"extra": x["id"], "values": {}, "dropped": copy.deepcopy(x), "index": i}
            del brief["extras"][i]
            notes.append(f"{key}: the extra {x['id']} ({x['kind']}) is not there in the sections; taken out")
        elif what == "opening":
            before[key] = {"opening": x["id"], "storey": st["name"], "values": {k: x.get(k) for k in fix["set"]}}
            x.update(fix["set"])
            ev = x["ev"] = dict(x.get("ev") or {})
            ev["text"] = (ev.get("text", "") + " | " if ev.get("text") else "") + f"section fix {key}: {', '.join(fix['set'])}"
            x["by"] = "model"
        else:
            before[key] = {what: x["id"], "values": {k: x.get(k) for k in fix["set"]}}
            x.update(fix["set"])
    return before, notes


def apply(brief, read_dir):
    """(before, notes) for the roof, storey, site and build fixes. Changes `brief` in place. No file: ({}, [])."""
    before, notes = {}, []
    for key, fix in _fixes(read_dir, False):
        why, what = _bad(fix), fix.get("what")
        if why is None and what == "storey":
            st = _named(brief.get("storeys"), fix, "name")
            if st is None:
                why = f"no storey named {fix.get('name')!r}"
            else:
                before[key] = {"storey": st["name"], **{k: st[k] for k in fix["set"]}}
                st.update(fix["set"])
        elif why is None and what == "roof":
            roof = brief.get("roof")
            if roof is None and "form" not in fix["set"]:
                why = "the brief has no roof and the fix gives no form"
            else:
                if roof is None:
                    roof = brief["roof"] = {"ev": fix.get("ev") or {}, "conf": fix.get("conf", 0.5), "by": "model"}
                before[key] = {"roof": {k: roof.get(k) for k in fix["set"]}}
                roof.update(fix["set"])
        elif why is None:                                     # site, build: one object each, made when the brief has none
            made = what not in brief
            obj = brief.setdefault(what, {"ev": _ev(fix.get("ev"), None), "conf": _conf(fix.get("conf")), "by": "model"} if what == "site" else {})
            before[key] = {what: {k: obj.get(k) for k in fix["set"]}, **({"made": True} if made else {})}
            obj.update(fix["set"])
        if why:
            notes.append(f"{key}: {why}; not applied")
    return before, notes
