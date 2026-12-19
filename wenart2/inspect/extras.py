"""The inspector's job file and the gate for what it found.

job   <check dir> <ingest dir> <inspect dir> --out <job.md>   the job file for the inspector (prompt_extras.md)
gate  <check dir> <ingest dir> <read dir>                     keep an extra only when the model, built with it, is closer to
      the drawing on its sheet (silhouette IoU, `elevation.score`) than the model built without it.
"""
from __future__ import annotations

import json
from pathlib import Path

from wenart2.check.sheetfiles import sheet_files
from wenart2.inspect import elevation as el
from wenart2.inspect.mapping import SideMap

HERE = Path(__file__).resolve().parent
PROMPT = HERE / "prompt_extras.md"
GATE_MIN = 0.0005             # the sides' IoU summed: higher by more than this with the extra = kept, lower = dropped, between = for the judges


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- the job file

def job_text(check_dir, ingest_dir, inspect_dir, answer) -> str:
    brief, check = _load(Path(check_dir) / "brief.json"), _load(Path(check_dir) / "check.json")
    ins = Path(inspect_dir).resolve()
    elev = _load(ins / "elevations.json")["sheets"]
    fits = (check.get("facade") or {}).get("sides", {})
    blocks = []
    for sh in brief.get("sheets", []):
        sid = sh["id"]
        if sh.get("role") != "elevation" or sid not in fits or sid not in elev:
            continue
        e, sil = elev[sid], elev[sid]["silhouette"]
        f = sheet_files(ingest_dir, sid, sh.get("region"))
        lines = [f"### {sid}  ({sh.get('title') or 'elevation'}, side {e.get('title_side')})",
                 f"- overlay: {ins / (sid + '_overlay.png')}", f"- difference picture: {ins / (sid + '_diff.png')}"]
        if f is None:
            lines.append("- no picture, tiles or texts of this sheet in the ingest folder: say so in `unread`")
        else:
            lines += [f"- the sheet's own picture: {f.png.resolve()}", f"- zoom tiles in {f.tiles.resolve()}/ (the ticks on their margins are drawing units)",
                      f"- texts, dimensions, inserts: {f.json.resolve()}"]
        lines += [f"- zero_y: {e['zero_y']}", f"- unit_m: {e['unit_m']}",
                  f"- the model covers {sil['model_covers_drawing']} of the drawn silhouette; {sil['model_outside_drawing']} of the model is outside it"
                  + ("" if sil["measure_usable"] else f" (not usable: {sil.get('note', '')})")]
        blocks.append("\n".join(lines))
    body = "\n\n".join(blocks) if blocks else "No elevation sheet has a facade fit: answer `{\"extras\": [], \"unread\": [\"no elevation fits\"]}`."
    return (f"# Job extras: what the elevations show beyond the model, project {Path(ingest_dir).resolve().parent.name}\n\n"
            "Do this one job, then stop. Do not read other files than the ones named here.\n\n"
            f"## Read first\n1. {PROMPT}\n\n## Elevation sheets\n\n{body}\n\n"
            f"## Answer\nYour whole answer is one JSON object and nothing else, as the prompt says. The caller saves it as {Path(answer).resolve()}.\n")


# ---------------------------------------------------------------- the gate

class Sides:
    """The fitted elevation sheets of a project: the outline score of a model on each (the sheet's lines are read once)."""

    def __init__(self, brief, check, ingest_dir):
        fits = (check.get("facade") or {}).get("sides", {})
        self.brief, self.check, self.ingest_dir, self.cache = brief, check, ingest_dir, {}
        self.fitted = [s["id"] for s in brief.get("sheets", [])
                       if s.get("role") == "elevation" and s["id"] in fits and s.get("zero_y") is not None]

    def scores(self, model) -> dict:
        from wenart2.build import recipe          # looked up per call
        out = {}
        for sid in self.fitted:
            m = SideMap(self.brief, self.check, sid, model.origin)
            if sid not in self.cache:
                self.cache[sid] = el.sheet_segments(self.ingest_dir, self.brief, m)
            out[sid] = el.score(recipe.to_json(model.prisms), m, self.cache[sid])
        return out


def compare(with_, without) -> dict:
    """The verdict row of two score sets (Sides.scores): the IoU summed over every side usable in both. Higher with = kept,
    lower = dropped, between = unmeasured (left to the judges)."""
    pairs = [(with_[sid], without[sid]) for sid in with_ if with_[sid]["usable"] and without[sid]["usable"]]
    if not pairs:
        return {"verdict": "unmeasured", "why": "no side has a usable silhouette measure"}
    a, b = round(sum(q["iou"] for q, _ in pairs), 4), round(sum(q["iou"] for _, q in pairs), 4)
    row = {"iou_with": a, "iou_without": b, "sides": len(pairs)}
    if a > b + GATE_MIN:
        row["verdict"] = "kept"
    elif a < b - GATE_MIN:
        row.update(verdict="dropped", why=f"{a} with against {b} without")
    else:
        row.update(verdict="unmeasured", why="the outline does not change: left to the judges")
    return row


def gate(check_dir, ingest_dir, read_dir) -> dict:
    from wenart2.build import recipe          # looked up per call
    brief, check = _load(Path(check_dir) / "brief.json"), _load(Path(check_dir) / "check.json")
    extras = brief.get("extras") or []
    sides = Sides(brief, check, ingest_dir)
    with_all = sides.scores(recipe.build(brief)) if extras else {}
    read = Path(read_dir)
    f = read / "extras.json"
    judged = {it.get("id") for it in _load(f).get("extras", []) if it.get("judged") == "kept"} if f.is_file() else set()
    res = {}
    for x in extras:
        row = {"sheet": x.get("sheet")}
        if x["id"] in judged:                 # two blind judges took the model with this part: their word stands over the outline measure
            res[x["id"]] = dict(row, verdict="kept", why="by the judges")
            print(f"{x['id']} ({x.get('kind')}, {x.get('sheet')}): kept (by the judges)")
            continue
        row.update(compare(with_all, sides.scores(recipe.build({**brief, "extras": [y for y in extras if y is not x]}))))
        res[x["id"]] = row
        print(f"{x['id']} ({x.get('kind')}, {x.get('sheet')}): {row['verdict']}"
              + (f", iou {row['iou_with']} with, {row['iou_without']} without" if "iou_with" in row else "")
              + (f" ({row['why']})" if row.get("why") and row["verdict"] != "dropped" else ""))
    if f.is_file():
        data = _load(f)
        for it in data.get("extras", []):
            r = res.get(it.get("id"))
            if r and r["verdict"] == "dropped":
                it["dropped"], it["dropped_why"] = True, r["why"]
        f.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    out = {"gate_min": GATE_MIN, "extras": res}
    read.mkdir(parents=True, exist_ok=True)
    (read / "extras_gate.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    return out
