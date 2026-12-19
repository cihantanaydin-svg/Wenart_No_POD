"""The inspector's fixes to the model's structure put into the brief: read/structure.json (from the elevations,
prompt_structure.md) and read/section_fixes.json (from the sections, prompt_sections.md), the same shape and rules.
A fix is `{"id", "what", "name" (storey, extra, plane, flat), "set": {...}, "ev", "conf"}`:
  roof     some of ROOF_KEYS of the roof (a roof of one form)
  storey   `height` and `level` of the storey with that name
  site     `ground_level` of the site
  build    the sizes the build uses everywhere (BUILD_KEYS) in brief["build"]
  extra    some of EXTRA_KEYS of the brief's extra with that id
  plane    `low`, `high`, `pitch` of the roof plane with that id
  flat     `level` of the roof's flat part with that id
The extras and the planes only exist once the check has made them: `apply_late` runs after that, `apply` before.
Both return what was there before, per fix key (the id; `s:<id>` for a section fix, so the two files cannot clash), so
that the gate (wenart2/inspect/structure.py) can take one fix back and measure the model without it."""
from __future__ import annotations

import json
import math
from pathlib import Path

from wenart2.check.roof import _conf, _ev, ceiling, plane_levels

ROOF_NUMBERS = ("pitch", "top", "eaves", "overhang", "parapet", "rise", "break", "break_in")
ROOF_KEYS = ("form", "ridge") + ROOF_NUMBERS
FORMS = ("flat", "terrace", "gable", "hip", "shed", "mansard", "barrel")
RIDGES = ("x", "y")
EXTRA_KINDS = ("hip", "gable", "lean_to")
EXTRA_KEYS = ("kind", "z0", "z1")
STOREY_KEYS = ("height", "level")
PLANE_KEYS = ("low", "high", "pitch")
FLAT_KEYS = ("level",)
SITE_KEYS = ("ground_level",)
BUILD_KEYS = ("slab", "sill", "head", "door_head", "guard", "roof_slab")
BUILD_MAX = 3.0                      # m: a build size is a positive number below this
FILES = (("structure.json", ""), ("section_fixes.json", "s:"))     # (file, prefix of its fixes' keys), in the order they are applied
LATE = ("extra", "plane", "flat")    # kinds applied once the check has made the parts they fix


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
        return None
    if what == "storey":
        why = _keys(s, STOREY_KEYS, "storey")
        return why or (f"height {s['height']!r} is not a positive number" if "height" in s and s["height"] <= 0 else None)
    if what == "extra":
        for k, v in s.items():
            if k not in EXTRA_KEYS:
                return f"unknown extra key {k!r}"
            if k == "kind" and v not in EXTRA_KINDS:
                return f"kind {v!r} is not one of {', '.join(EXTRA_KINDS)}"
            if k != "kind" and not _number(v):
                return f"{k} {v!r} is not a number"
        return None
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
    """(before, notes) for the fixes to the extras and the roof's planes and flats. Changes `brief` in place; call it once
    `brief["extras"]` and `brief["roof"]["planes"]` are made. `before[key]` is `{"extra" | "plane" | "flat": <its id>,
    "values": {key: old value}}`. `replaced`: ids of extras the roof's planes took over."""
    before, notes = {}, []
    roof = brief.get("roof") or {}
    for key, fix in _fixes(read_dir, True):
        why, what = _bad(fix), fix["what"]
        x = _named(brief.get("extras") if what == "extra" else roof.get(f"{what}s"), fix)
        if why is None and x is None:
            why = (f"the extra {fix.get('name')!r} is replaced by the roof plan's planes" if what == "extra" and fix.get("name") in replaced
                   else f"no {what} with the id {fix.get('name')!r}")
        if why is None and what == "extra":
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
