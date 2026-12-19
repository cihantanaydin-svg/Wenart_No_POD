"""The inspector's job file and the gate for what it found.

job   <check dir> <ingest dir> <inspect dir> --out <job.md>   the job file for the inspector (prompt_extras.md)
gate  <check dir> <ingest dir> <read dir>                     keep an extra only when the model, built with it, is closer to
      the drawing (silhouette IoU, `elevation.score`, summed over the elevations and the sections) than the model built without it.
      A void is measured on the plans; one they keep that the sides and sections draw closed gets `denied_by` (those sheets):
      the plan wins, and the check asks the client (check/needs.py).
"""
from __future__ import annotations

import json
from pathlib import Path

from wenart2.check.needs import sheet_names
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
    """The fitted elevation sheets, the sections and the plan sheets of a project: the score of a model on each (the sheets'
    lines are read once). A section is scored as `inspect sections` lays it: the model cut along its line, its silhouette
    against the sheet's; one section a sheet. A plan sheet is scored as `inspect plans` cuts it: the share of the storey's
    cut walls that lie on a drawn line (key `plan <sheet>`)."""

    def __init__(self, brief, check, ingest_dir):
        fits = (check.get("facade") or {}).get("sides", {})
        self.brief, self.check, self.ingest_dir, self.cache = brief, check, ingest_dir, {}
        self.fitted = [s["id"] for s in brief.get("sheets", [])
                       if s.get("role") == "elevation" and s["id"] in fits and s.get("zero_y") is not None]
        self.sections = []
        for s in brief.get("sections") or []:
            if all(s["sheet"] != x["sheet"] for x in self.sections):
                self.sections.append(s)

    def scores(self, model, sky=False) -> dict:
        """With `sky` only the plan rows, where the cut counts the roof beside the walls: the measure of a void (a section's
        outline takes the air over a terrace for building when the roof is seen beyond it)."""
        from wenart2.build import recipe          # looked up per call
        out, prisms = {}, recipe.to_json(model.prisms)
        for sid in [] if sky else self.fitted:
            m = SideMap(self.brief, self.check, sid, model.origin)
            if sid not in self.cache:
                self.cache[sid] = el.sheet_segments(self.ingest_dir, self.brief, m)
            out[sid] = {**el.score(prisms, m, self.cache[sid]), "kind": "side"}
        for sec in [] if sky else self.sections:
            out[sec["sheet"]] = {**self.section_score(prisms, sec, model.origin), "kind": "section"}
        from wenart2.inspect import plan as pl
        origin = tuple(round(float(v), 6) for v in model.origin)
        if self.cache.get("plans", (None,))[0] != origin:              # the frames of the first model scored (same origin: same frames)
            self.cache["plans"] = (origin, pl.gate_frames(self.brief, self.ingest_dir, prisms, model.origin))
        levels = {s["name"]: s["level"] for s in model.storeys}
        for sid, row in pl.wall_shares(self.cache["plans"][1], prisms, levels, ("wall", "roof") if sky else ("wall",)).items():
            out["plan " + sid] = {**row, "kind": "plan"}
        return out

    def section_score(self, prisms, sec, origin) -> dict:
        from wenart2.inspect import section as sc
        try:
            m = sc.SectionMap(self.brief, sec, origin)
        except sc.SectionError:
            return {"iou": 0.0, "usable": False}
        cut = sc.cut_prisms(prisms, m)
        solid = [p for p in cut if p["cls"] != "ground" and p["cls"] in el.COLOURS]
        if not solid:
            return {"iou": 0.0, "usable": False}
        m.ground = sc.foot(m, solid)                        # as `inspect sections`: the frame stands on the model's foot
        key = "section " + sec["sheet"]
        if key not in self.cache:
            self.cache[key] = el.sheet_segments(self.ingest_dir, self.brief, m, dims=False)   # as `inspect sections` measures
        return el.score(cut, m, self.cache[key])


def compare(with_, without) -> dict:
    """The verdict row of two score sets (Sides.scores): the match summed over every side, section and plan usable in both
    (a side's and a section's outline IoU, a plan's share of cut walls on a drawn line). Higher with = kept, lower = dropped,
    between = unmeasured (left to the judges)."""
    pairs = [(with_[k], without[k]) for k in with_ if k in without and with_[k]["usable"] and without[k]["usable"]]
    if not pairs:
        return {"verdict": "unmeasured", "why": "no side or section has a usable silhouette measure"}
    a, b = round(sum(q["iou"] for q, _ in pairs), 4), round(sum(q["iou"] for _, q in pairs), 4)
    n_sec, n_plan = (sum(q.get("kind") == k for q, _ in pairs) for k in ("section", "plan"))
    row = {"iou_with": a, "iou_without": b, "sides": len(pairs) - n_sec - n_plan, "sections": n_sec, "plans": n_plan}
    if a > b + GATE_MIN:
        row["verdict"] = "kept"
    elif a < b - GATE_MIN:
        row.update(verdict="dropped", why=f"{a} with against {b} without")
    else:
        row.update(verdict="unmeasured", why="the outline does not change: left to the judges")
    return row


def measured(row) -> str:
    """The printed part of a verdict row: the IoU with and without, and how many sides and sections were measured."""
    if "iou_with" not in row:
        return ""
    plans = f", {row['plans']} plans" if row.get("plans") else ""
    return f", iou {row['iou_with']} with, {row['iou_without']} without ({row['sides']} sides, {row['sections']} sections{plans})"


def denied(with_, without) -> list[str]:
    """The side and section sheets that draw a void closed: [] unless the whole sum (as `compare`) is lower with the void by
    more than GATE_MIN; then the sheets whose own outline match fell by more than GATE_MIN."""
    if compare(with_, without)["verdict"] != "dropped":
        return []
    return [k for k, q in with_.items() if q.get("kind") in ("side", "section") and k in without and q["usable"]
            and without[k]["usable"] and q["iou"] < without[k]["iou"] - GATE_MIN]


def closed(brief, sheets) -> str:
    return f"{sheet_names(brief, sheets)} draw{'s' if len(sheets) == 1 else ''} it closed"


def gate(check_dir, ingest_dir, read_dir) -> dict:
    from wenart2.build import recipe          # looked up per call
    brief, check = _load(Path(check_dir) / "brief.json"), _load(Path(check_dir) / "check.json")
    extras = brief.get("extras") or []
    sides = Sides(brief, check, ingest_dir)
    model = recipe.build(brief) if extras else None
    with_all = sides.scores(model) if extras else {}
    sky_all = sides.scores(model, sky=True) if any(x.get("kind") == "void" for x in extras) else {}   # a void: the plans alone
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
        without = recipe.build({**brief, "extras": [y for y in extras if y is not x]})
        void = x.get("kind") == "void"
        row.update(compare(sky_all if void else with_all, sides.scores(without, sky=void)))
        said = ""
        if void and row["verdict"] != "dropped":          # the plans keep it: do the sides and sections draw it closed?
            by = denied(with_all, sides.scores(without))
            if by:
                row["denied_by"], said = by, f" (kept on the plans; {closed(brief, by)})"
        res[x["id"]] = row
        print(f"{x['id']} ({x.get('kind')}, {x.get('sheet')}): {row['verdict']}"
              + measured(row) + (f" ({row['why']})" if row.get("why") and row["verdict"] != "dropped" else "") + said)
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
