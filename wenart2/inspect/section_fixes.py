"""The inspector's job file for the model cut along the sections (prompt_sections.md) and the gate for its fixes.

job   <check dir> <ingest dir> <inspect dir> --out <job.md>   the job file; the answer is read/section_fixes.json, which the
      check applies beside read/structure.json (check/structure.py)
gate  <check dir> <ingest dir> <read dir>                     the structure gate (inspect/structure.py) over those fixes;
      writes read/section_fixes_gate.json
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from wenart2.check.roof import ceiling, plane_levels, run_m
from wenart2.check.sheetfiles import sheet_files
from wenart2.inspect import section as section_mod
from wenart2.inspect import structure

HERE = Path(__file__).resolve().parent
PROMPT = HERE / "prompt_sections.md"
NONE = '{"fixes": [], "unread": ["no section could be laid over the model"]}'


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _r(v):
    return round(v, 2) if isinstance(v, (int, float)) and not isinstance(v, bool) else v


def _plane_line(p, roof, ceil, u):
    """One plane as the brief has it, and where a field is null, what the build makes of it."""
    low, high, why = plane_levels(p, roof, ceil, u)
    if why:
        return f"- {p['id']}: low {_r(p.get('low'))}, high {_r(p.get('high'))}, pitch {_r(p.get('pitch'))} (the build leaves it out: {why})"
    run = run_m(p, u)
    pitch = math.degrees(math.atan((high - low) / run)) if run > 0 else None
    shown = []
    for k, built in (("low", low), ("high", high), ("pitch", pitch)):
        v = p.get(k)
        shown.append(f"{k} {_r(v)}" if v is not None else f"{k} null (the build: {_r(built)})")
    line = f"- {p['id']}: " + ", ".join(shown) + f"; run {_r(run)} m from its low edge to its high edge"
    own = next((v for v in (p.get("pitch"), roof.get("pitch")) if v is not None), None)
    top = roof.get("top")
    if p.get("high") is None and own is not None and top is not None and low + math.tan(math.radians(own)) * run > top + 0.05:
        line += (f" (it has no high, so it is cut flat at the roof's top {_r(top)}; its slope would reach "
                 f"{_r(low + math.tan(math.radians(own)) * run)} at its high edge)")
    return line


def model_now(brief) -> list[str]:
    from wenart2.build import recipe          # looked up per call
    roof = brief.get("roof")
    out = ["## The model now", "", "Storeys (name, level, height, in metres):"]
    out += [f"- {s['name']}: level {s['level']}, height {s['height']}" for s in brief.get("storeys", [])]
    out += ["", f"Site: ground level {_r((brief.get('site') or {}).get('ground_level'))}", ""]
    if not roof:
        out.append("Roof: none in the brief")
    elif roof.get("planes"):
        u, ceil = float(brief["unit_m"]), ceiling(brief)
        out += [f"Roof: planes read off the roof plan (on storey {roof.get('planes_storey')}; the roof's eaves {roof.get('eaves')}, "
                f"top {roof.get('top')}, pitch {roof.get('pitch')}). Each plane: id, low, high, pitch (degrees):"]
        out += [_plane_line(p, roof, ceil, u) for p in roof["planes"]]
    else:
        out.append("Roof: one form: " + ", ".join(f"{k} {roof.get(k)}" for k in structure.ROOF_SHOWN))
    flats = (roof or {}).get("flats") or []
    if flats:
        out += ["", "The roof's flat parts (id, kind, level):"] + [f"- {f['id']}: {f['kind']}, {f['level']}" for f in flats]
    extras = brief.get("extras") or []
    if extras:
        out += ["", "Parts added before (extras: id, kind, from level to level, what):"]
        out += [f"- {x['id']}: {x['kind']}, " + ("open to the sky" if x["kind"] == "void" else f"{_r(x['z0'])} to {_r(x['z1'])}")
                + f", {x.get('what') or ''}" for x in extras]
    sill, h = recipe.DEFAULTS["window"]
    out += ["", "Sizes the build uses everywhere (metres):",
            f"- slab {recipe.SLAB}, window sill {sill}, window head {round(sill + h, 2)}, door head {recipe.DEFAULTS['door'][1]}, "
            f"guard {recipe.GUARD}, roof_slab {recipe.ROOF_SLAB}"]
    if brief.get("build"):
        out.append("- of these the brief already sets: " + ", ".join(f"{k} {v}" for k, v in brief["build"].items()))
    return out


def _x(v) -> str:
    """A sheet x as written in the job file: all the decimals it has, none when it has none."""
    t = repr(float(v))
    return t[:-2] if t.endswith(".0") else t


def opening_lines(brief, model, section) -> list[str]:
    """The openings the section's cut line crosses, for the job file (inspect/section.py:openings_crossed)."""
    rows = section_mod.openings_crossed(brief, section, model)
    if not rows:
        return ["- openings the cut crosses: none"]
    out = ["- openings the cut crosses (storey, id, kind, x on the sheet, sill and head above that storey's floor, the same as levels, in metres):"]
    return out + [f"  - {r['storey']}, {r['id']}, {r['kind']}, x {_x(r['x'])}, sill {r['sill']:g}, head {r['head']:g} (levels {r['z0']:g} to {r['z1']:g})"
                  for r in rows]


def seen_lines(brief, model, section) -> list[str]:
    """The openings the section shows in elevation behind the cut, for the job file (inspect/section.py:openings_seen)."""
    rows = section_mod.openings_seen(brief, section, model)
    if not rows:
        return ["- openings seen behind the cut: none"]
    out = ["- openings seen behind the cut, in walls that face it (storey, id, kind, x on the sheet from - to, sill and head above that "
           "storey's floor, levels, how far behind the cut; one far behind may be hidden by a nearer wall):"]
    return out + [f"  - {r['storey']}, {r['id']}, {r['kind']}, x {_x(r['x0'])} to {_x(r['x1'])}, sill {r['sill']:g}, head {r['head']:g} "
                  f"(levels {r['z0']:g} to {r['z1']:g}), {r['behind']:g} m behind" for r in rows]


def part_lines(brief, model, section) -> list[str]:
    """The parts (extras) the section shows, for the job file (inspect/section.py:parts_shown)."""
    rows = section_mod.parts_shown(brief, section, model)
    if not rows:
        return ["- parts (extras) the cut goes through or shows behind it: none"]
    out = ["- parts (extras) on this sheet (id, kind, x on the sheet from - to, levels, and whether the cut goes through it or how far behind the cut it stands):"]
    return out + [f"  - {r['id']}, {r['kind']}, x {_x(r['x0'])} to {_x(r['x1'])}, levels {r['z0']:g} to {r['z1']:g}, "
                  + ("the cut goes through it" if r["where"] == "cut" else f"{r['where']:g} m behind the cut") for r in rows]


def job_text(check_dir, ingest_dir, inspect_dir, answer) -> str:
    brief = _load(Path(check_dir) / "brief.json")
    ins = Path(inspect_dir).resolve()
    f = ins / "sections.json"
    data = _load(f) if f.is_file() else {"sections": {}, "skipped": []}
    regions = {s["id"]: s.get("region") for s in brief.get("sheets", [])}
    blocks = []
    cuts = {c["sheet"]: c for c in reversed(brief.get("sections") or [])}       # the first section of a sheet is the one laid over it
    model = None
    for sid, r in data.get("sections", {}).items():
        sil, files = r["silhouette"], sheet_files(ingest_dir, sid, regions.get(sid))
        lines = [f"### {sid}  ({r.get('name')})", f"- overlay: {ins / (sid + '_overlay.png')}",
                 f"- difference picture: {ins / (sid + '_diff.png')}" + ("" if sil.get("measure_usable") else f" ({r.get('diff')})")]
        if files is None:
            lines.append("- no picture, tiles or texts of this sheet in the ingest folder: say so in `unread`")
        else:
            lines += [f"- the sheet's own picture: {files.png.resolve()}", f"- zoom tiles in {files.tiles.resolve()}/ (the ticks on their margins are drawing units)",
                      f"- texts, dimensions, level marks: {files.json.resolve()}"]
        worst = max((abs(t["residual_m"]) for t in r.get("ties") or []), default=None)
        lines += [f"- zero_y: {r['zero_y']}", f"- scale for heights: {r['height_unit_m']} m per sheet unit (along the cut: {r['unit_m']})",
                  f"- the ties' worst residual: {worst} m",
                  f"- silhouette: the model covers {sil.get('model_covers_drawing')} of the drawn cut; {sil.get('model_outside_drawing')} of the model is outside it; "
                  f"highest point: the model {sil.get('model_top_m')} m, the drawing {sil.get('drawing_top_m')} m",
                  "- levels (storey: the model's floor, the nearest level mark of the sheet, the difference):"]
        lines += [f"  - {x['storey']}: {x['model_floor_m']}, {x['mark_m']}, {x['diff_m']}" for x in r.get("levels") or []]
        if sid in cuts:
            from wenart2.build import recipe          # looked up per call
            model = model or recipe.build(brief)
            lines += opening_lines(brief, model, cuts[sid]) + seen_lines(brief, model, cuts[sid]) + part_lines(brief, model, cuts[sid])
        lines += [f"- note: {n}" for n in r.get("notes") or []]
        blocks.append("\n".join(lines))
    skipped = [f"- {k['sheet']} {k.get('name')}: {k['why']}" for k in data.get("skipped") or []]
    body = "\n\n".join(blocks) if blocks else f"No section could be laid over the model: answer `{NONE}`."
    if skipped:
        body += "\n\nSections not laid over the model:\n" + "\n".join(skipped)
    return (f"# Job sections: the model cut along each section, against the section sheets, project {Path(ingest_dir).resolve().parent.name}\n\n"
            "Do this one job, then stop. Do not read other files than the ones named here.\n\n"
            f"## Read first\n1. {PROMPT}\n\n" + "\n".join(model_now(brief)) + f"\n\n## Section sheets\n\n{body}\n\n"
            f"## Answer\nYour whole answer is one JSON object and nothing else, as the prompt says. The caller saves it as {Path(answer).resolve()}.\n")


def gate(check_dir, ingest_dir, read_dir) -> dict:
    return structure.gate(check_dir, ingest_dir, read_dir, "sections")
