"""The inspector's job file and the gate for the model's own roof and top storey.

job   <check dir> <ingest dir> <inspect dir> --out <job.md>   the job file for the inspector (prompt_structure.md)
gate  <check dir> <ingest dir> <read dir>                     keep a fix (read/structure.json, put into the brief by check/structure.py)
      only when the model, built with it, matches the elevations and sections better than the model built with that one fix
      taken back. The same gate serves the fixes from the sections (read/section_fixes.json, inspect/section_fixes.py).
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from wenart2.check.sheetfiles import sheet_files
from wenart2.inspect.extras import GATE_MIN, Sides, compare, measured

HERE = Path(__file__).resolve().parent
PROMPT = HERE / "prompt_structure.md"
ROOF_SHOWN = ("form", "pitch", "top", "eaves", "ridge", "overhang", "end_overhang", "parapet", "rise", "break", "break_in")


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- the job file

def job_text(check_dir, ingest_dir, inspect_dir, answer) -> str:
    brief, check = _load(Path(check_dir) / "brief.json"), _load(Path(check_dir) / "check.json")
    ins = Path(inspect_dir).resolve()
    elev = _load(ins / "elevations.json")["sheets"]
    fits = (check.get("facade") or {}).get("sides", {})
    roof = brief.get("roof")
    now = ["## The model now", "", "Roof: " + (", ".join(f"{k} {roof.get(k)}" for k in ROOF_SHOWN) if roof else "none in the brief"), "",
           "Storeys (name, level, height, in metres):"]
    now += [f"- {s['name']}: level {s['level']}, height {s['height']}" for s in brief.get("storeys", [])]
    parts = [x for x in brief.get("extras") or [] if (x.get("cls", "roof") == "roof" or x["kind"] != "box") and x["kind"] != "void"]
    if parts:
        now += ["", "Roof parts added before (id, kind, from level to level, what):"]
        now += [f"- {x['id']}: {x['kind']}, {round(x['z0'], 2)} to {round(x['z1'], 2)}, {x.get('what') or ''}" for x in parts]
    blocks = []
    for sh in brief.get("sheets", []):
        sid = sh["id"]
        if sh.get("role") != "elevation" or sid not in fits or sid not in elev:
            continue
        e, sil = elev[sid], elev[sid]["silhouette"]
        f = sheet_files(ingest_dir, sid, sh.get("region"))
        lines = [f"### {sid}  ({sh.get('title') or 'elevation'}, side {e.get('title_side')})",
                 f"- plan side: {e.get('plan_side')}",
                 f"- overlay: {ins / (sid + '_overlay.png')}", f"- difference picture: {ins / (sid + '_diff.png')}"]
        if f is None:
            lines.append("- no picture, tiles or texts of this sheet in the ingest folder: say so in `unread`")
        else:
            lines += [f"- the sheet's own picture: {f.png.resolve()}", f"- zoom tiles in {f.tiles.resolve()}/ (the ticks on their margins are drawing units)",
                      f"- texts, dimensions, inserts: {f.json.resolve()}"]
        lines += [f"- zero_y: {e['zero_y']}", f"- unit_m: {e['unit_m']}",
                  f"- highest point: the model {sil.get('model_top_m')} m, the drawing {sil.get('drawing_top_m')} m"]
        blocks.append("\n".join(lines))
    body = "\n\n".join(blocks) if blocks else "No elevation sheet has a facade fit: answer `{\"fixes\": [], \"unread\": [\"no elevation fits\"]}`."
    return (f"# Job structure: the model's roof and top storey against the elevations, project {Path(ingest_dir).resolve().parent.name}\n\n"
            "Do this one job, then stop. Do not read other files than the ones named here.\n\n"
            f"## Read first\n1. {PROMPT}\n\n" + "\n".join(now) + f"\n\n## Elevation sheets\n\n{body}\n\n"
            f"## Answer\nYour whole answer is one JSON object and nothing else, as the prompt says. The caller saves it as {Path(answer).resolve()}.\n")


# ---------------------------------------------------------------- the gate

FILES = {"structure": ("structure.json", "", "structure_gate.json"), "sections": ("section_fixes.json", "s:", "section_fixes_gate.json")}
UNMEASURED = ()               # fix kinds the build does not read (none now): such a fix would stay unmeasured
ONE = ("roof", "site", "build")


def _target(rec):
    """(where, name, {field: old value}) of a `before` record (check/structure.py)."""
    for k in ONE:
        if k in rec:
            return k, None, rec[k]
    if "opening" in rec:                                        # an opening is found by its storey and its id
        return "opening", (rec["storey"], rec["opening"]), rec["values"]
    if "storey" in rec:
        return "storey", rec["storey"], {k: v for k, v in rec.items() if k != "storey"}
    k = next(k for k in ("extra", "plane", "flat") if k in rec)
    return k, rec[k], rec["values"]


def _item(b, where, name):
    if where in ONE:
        return b.get(where)
    if where == "opening":
        st = next((s for s in b.get("storeys") or [] if s["name"] == name[0]), None)
        return next((o for o in (st or {}).get("openings") or [] if o["id"] == name[1]), None)
    items = b.get("storeys") if where == "storey" else b.get("extras") if where == "extra" else (b.get("roof") or {}).get(where + "s")
    return next((x for x in items or [] if x.get("name" if where == "storey" else "id") == name), None)


def _without(brief, before, later):
    """The brief with one fix taken back: its `before` values return, except a field that a fix applied after it and still in
    (`later`, their before records) also sets: that fix's value is the one on top. A site or build object the fix made goes
    again, and a roof it made."""
    b = copy.deepcopy(brief)
    where, name, values = _target(before)
    if "dropped" in before:                                     # an extra the fix took out comes back where it stood
        if _item(b, "extra", name) is None:
            b.setdefault("extras", []).insert(before["index"], copy.deepcopy(before["dropped"]))
        return b
    x = _item(b, where, name)
    same = [_target(o)[2] for o in later if _target(o)[:2] == (where, name)]
    for k, v in values.items():
        if x is not None and not any(k in o for o in same):
            if v is None and where == "build":
                x.pop(k, None)
            else:
                x[k] = v
    if where == "roof" and b.get("roof") and b["roof"].get("form") is None:
        del b["roof"]                                           # the fix made the roof: without it there is none
    if where == "build" and not b.get("build"):
        b.pop("build", None)
    if where == "site" and before.get("made") and not same:
        del b["site"]
    return b


def _state(brief, before, removed):
    """The brief with the fixes of `removed` (keys) taken back, last applied first. `before`: every applied fix of both files,
    in the order the check applied them (check.json keeps it)."""
    order = list(before)
    for i in range(len(order) - 1, -1, -1):
        if order[i] in removed:
            brief = _without(brief, before[order[i]], [before[k] for k in order[i + 1:] if k not in removed])
    return brief


def gate(check_dir, ingest_dir, read_dir, which="structure") -> dict:
    """Backward elimination over the fixes of one file (FILES: read/structure.json or read/section_fixes.json): every fix not
    kept by the judges is measured against the model with the fixes still in; if some are dropped, only the one that loses
    most goes, and the rest are measured again without it, until none is dropped. A fix's verdict is the one of the last
    round it was measured in. The model is measured on the elevations and the sections (`Sides`)."""
    from wenart2.build import recipe          # looked up per call
    name, prefix, out_name = FILES[which]
    brief, check = _load(Path(check_dir) / "brief.json"), _load(Path(check_dir) / "check.json")
    read = Path(read_dir)
    f = read / name
    data = _load(f) if f.is_file() else {"fixes": []}
    before = check.get("structure") or {}
    keyed = [(prefix + str(x.get("id")), x) for x in data.get("fixes", []) if prefix + str(x.get("id")) in before and not x.get("dropped")]
    sides = Sides(brief, check, ingest_dir)
    res = {}
    for _, x in keyed:
        if x.get("judged") == "kept":              # two blind judges: their word stands over the outline measure
            res[x["id"]] = {"verdict": "kept", "why": "by the judges"}
        elif x.get("what") in UNMEASURED:
            res[x["id"]] = {"verdict": "unmeasured", "why": "the build does not use it yet"}
    removed = set()
    while True:
        todo = [(k, x) for k, x in keyed if x.get("judged") != "kept" and x.get("what") not in UNMEASURED and k not in removed]
        if not todo:
            break
        with_all = sides.scores(recipe.build(_state(brief, before, removed)))
        worst = None
        for key, x in todo:
            res[x["id"]] = row = compare(with_all, sides.scores(recipe.build(_state(brief, before, removed | {key}))))
            if row["verdict"] == "dropped" and (worst is None or row["iou_without"] - row["iou_with"] > worst[0]):
                worst = (row["iou_without"] - row["iou_with"], key)
        if worst is None:
            break
        removed.add(worst[1])
    for _, x in keyed:
        row = res[x["id"]]
        print(f"{x['id']} ({x.get('what')}): {row['verdict']}" + measured(row)
              + (f" ({row['why']})" if row.get("why") and row["verdict"] != "dropped" else ""))
    for it in data.get("fixes", []):
        r = res.get(it.get("id"))
        if r and r["verdict"] == "dropped":
            it["dropped"], it["dropped_why"] = True, r["why"]
    if f.is_file():
        f.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    out = {"gate_min": GATE_MIN, "fixes": {x["id"]: res[x["id"]] for _, x in keyed}}
    read.mkdir(parents=True, exist_ok=True)
    (read / out_name).write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    return out
