"""The inspector's job file and the gate for the model's own roof and top storey.

job   <check dir> <ingest dir> <inspect dir> --out <job.md>   the job file for the inspector (prompt_structure.md)
gate  <check dir> <ingest dir> <read dir>                     keep a fix (read/structure.json, put into the brief by check/structure.py)
      only when the model, built with it, matches the elevations better than the model built with that one fix taken back.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from wenart2.check.sheetfiles import sheet_files
from wenart2.inspect.extras import GATE_MIN, Sides, compare

HERE = Path(__file__).resolve().parent
PROMPT = HERE / "prompt_structure.md"
ROOF_SHOWN = ("form", "pitch", "top", "eaves", "ridge", "overhang", "parapet", "rise")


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
    parts = [x for x in brief.get("extras") or [] if x.get("cls", "roof") == "roof" or x["kind"] != "box"]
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

def _without(brief, fix_id, before, others):
    """The brief with one fix taken back: its `before` values return, except a field another applied fix also sets."""
    b = copy.deepcopy(brief)
    for k, v in (before.get("roof") or {}).items():
        if not any(k in o for o in others["roof"]):
            b["roof"][k] = v
    if b.get("roof") and b["roof"].get("form") is None:
        del b["roof"]                                           # the fix made the roof: without it there is none
    if "storey" in before and before["storey"] not in others["storey"]:
        next(s for s in b["storeys"] if s["name"] == before["storey"])["height"] = before["height"]
    if "extra" in before:
        x = next((e for e in b.get("extras") or [] if e["id"] == before["extra"]), None)
        for k, v in before["values"].items():
            if x is not None and not any(o["extra"] == before["extra"] and k in o["values"] for o in others.get("extra", [])):
                x[k] = v
    return b


def _state(brief, fixes, before, removed):
    """The brief with the fixes of `removed` (ids) taken back, last applied first; a field a fix that stays also sets is kept."""
    live = [before[x["id"]] for x in fixes if x["id"] not in removed]
    others = {"roof": [b["roof"] for b in live if "roof" in b], "storey": [b["storey"] for b in live if "storey" in b],
              "extra": [b for b in live if "extra" in b]}
    for x in reversed(fixes):
        if x["id"] in removed:
            brief = _without(brief, x["id"], before[x["id"]], others)
    return brief


def gate(check_dir, ingest_dir, read_dir) -> dict:
    """Backward elimination: every fix not kept by the judges is measured against the model with the fixes still in; if some are
    dropped, only the one that loses most goes, and the rest are measured again without it, until none is dropped. A fix's verdict
    is the one of the last round it was measured in."""
    from wenart2.build import recipe          # looked up per call
    brief, check = _load(Path(check_dir) / "brief.json"), _load(Path(check_dir) / "check.json")
    read = Path(read_dir)
    f = read / "structure.json"
    data = _load(f) if f.is_file() else {"fixes": []}
    before = check.get("structure") or {}
    fixes = [x for x in data.get("fixes", []) if x.get("id") in before and not x.get("dropped")]
    sides = Sides(brief, check, ingest_dir)
    res = {x["id"]: {"verdict": "kept", "why": "by the judges"} for x in fixes if x.get("judged") == "kept"}   # two blind judges: their word stands over the outline measure
    removed = set()
    while True:
        todo = [x["id"] for x in fixes if x.get("judged") != "kept" and x["id"] not in removed]
        if not todo:
            break
        with_all = sides.scores(recipe.build(_state(brief, fixes, before, removed)))
        worst = None
        for fid in todo:
            res[fid] = row = compare(with_all, sides.scores(recipe.build(_state(brief, fixes, before, removed | {fid}))))
            if row["verdict"] == "dropped" and (worst is None or row["iou_without"] - row["iou_with"] > worst[0]):
                worst = (row["iou_without"] - row["iou_with"], fid)
        if worst is None:
            break
        removed.add(worst[1])
    for x in fixes:
        row = res[x["id"]]
        print(f"{x['id']} ({x.get('what')}): {row['verdict']}"
              + (f", iou {row['iou_with']} with, {row['iou_without']} without" if "iou_with" in row else "")
              + (f" ({row['why']})" if row.get("why") and row["verdict"] != "dropped" else ""))
    for it in data.get("fixes", []):
        r = res.get(it.get("id"))
        if r and r["verdict"] == "dropped":
            it["dropped"], it["dropped_why"] = True, r["why"]
    if f.is_file():
        f.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    out = {"gate_min": GATE_MIN, "fixes": res}
    read.mkdir(parents=True, exist_ok=True)
    (read / "structure_gate.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    return out
