"""The runner: `python -m wenart2 run <project> ...` takes a project from its DWG to its sheets, stage by stage.

    python -m wenart2 run real06 real10 [--root .] [--until STAGE] [--redo STAGE] [--pod [--max-minutes 120] [--max-usd 5] [--min-vram 44]]
    python -m wenart2 status real06 [--root .]
    python -m wenart2 needs real06 [--root .]

Folders under --root: golden/<p>/ (the one *.dwg, optional client_notes.md), out/<p>/{ingest,read,check,second,overlay,inspect,build,rooms},
results/run/<p>/. A stage whose outputs are there is skipped, so the command can be run again at any time. out/<p>/run.json keeps per
stage: state (done, waiting, failed), seconds, for paint the pod minutes, and what a waiting stage waits for.

An AI stage (a reader or the inspector) needs a job file answered. When `run.AI` is a function it is called as AI(job_file, role)
for each waiting job; when it is None and a Claude API key is set (wenart2/ai.py) the API answers them; otherwise the job files are printed (role, path) and the project stops with "waiting". Run the command
again after the answers are written. Exit codes: 0 all done, 1 a stage failed, 3 a project waits, 4 painting needs a pod.
Painting uses the pod of the repository's out/pod.json (where scripts/pod.py keeps it, whatever --root is) when it exists; with --pod one is started (scripts/pod.py up, deploy) and always taken
down again. Several projects share one pod: stages 1 to 11 of all of them first, then the pod, then the sheets.
Stages: ingest, read_set, resheet, read_sheets, check, second_look, whole_plan, ground, details, model, roof, extras, structure, sections, section_fixes,
plans, furniture, views, room_words, paint, pick, sheets. ground: a reader gives the ground's level at points round the building (site plan, sections,
elevations), and the model stands on a sloped ground through them. details: a reader reads the detail sheets (the set's "other" sheets: wall
sections, eaves, guards, windows, stairs) as typed facts; they fill the build's sizes the brief has no value for and give window surrounds. roof: a reader writes each slope of the roof plan as a plane; the roof is built from them when the
model then matches the elevations at least as well. structure: the inspector's fixes to the model's own roof and top storey, each kept only when the
model then matches the elevations better. sections: a reader says where each section sheet cuts the plans, and the model is cut along
each line and laid over its sheet. section_fixes: the inspector's fixes from those cuts (levels, heights, roof planes, sizes), each kept only
when the model then matches the elevations and sections better. plans: the model is cut through each storey and laid over its plan
sheet; the inspector names the solids the plans draw and the model lacks (columns, canopies, steps), and they go through the extras gate; the
look's reading faults outside go back to each sheet's reader (planfix), and a corrected reading sends the run back to check once. furniture: a reader says what each drawn thing in the chosen rooms is, and the model gets them as plain solids.
pick: every seed of a painted view is kept and an inspector says which one stays.
needs: what the model depends on and no sheet gives (the readers' `needs`, collected by the check into check/needs.json) goes beside
the model as results/run/<p>/needs.md, one question for the client per need with what the model assumed (no needs: no file). The
client's answers go into golden/<p>/client_notes.md, and the readers use them on the next run. `status` shows the count on the check line.

A set that draws more than one building: the set reader of <p> reads one and lists the others in set.json `buildings`.
Each becomes a sibling project <p>+2, <p>+3, ... (out/<p>+2/, results/run/<p>+2/): its ingest folder links to <p>'s
files (nothing is ingested twice), its golden folder and client notes are <p>'s, its set job names its building
(out/<p>+2/building.json), and it runs the same stages right after <p>. A sibling makes no siblings.
"""
from __future__ import annotations

import argparse
import importlib
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from wenart2 import ai
from wenart2.read import rooms

AI = None                     # a function (job_file: Path, role: str), or None: print the waiting jobs and stop

EXT_STYLE = "light render and warm stone, clear glass, late afternoon sun, a quiet street, photographed with a full-frame camera"
INT_STYLE = "oak floor, white walls, soft daylight from the windows, photographed with a full-frame camera"
EXT_TAG, INT_TAG = "zdrawn", "qwords"
MODEL_FILES = ("blend", "glb")   # the 3D model a person can open: out/<p>/build/model.*, copied to results/run/<p>/<p>.*
INT_SEEDS = 3                 # pictures of one interior view for the inspector to pick from (the edit model is slow: 80 to 120 s each)

STAGES = ["ingest", "read_set", "resheet", "read_sheets", "check", "second_look", "whole_plan", "ground", "details", "model", "roof", "extras", "structure",
          "sections", "section_fixes", "plans", "furniture", "views", "room_words", "paint", "pick", "sheets"]
EXIT_FAILED, EXIT_WAITING, EXIT_POD = 1, 3, 4
POD_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "pod.py"
POD_FILE = lambda: POD_SCRIPT.parents[1] / "out" / "pod.json"      # noqa: E731 scripts/pod.py keeps its pod file here, whatever --root is
MODULES = {"ingest": "wenart2.ingest.__main__", "read": "wenart2.read.__main__", "check": "wenart2.check.__main__",
           "build": "wenart2.build.__main__", "inspect": "wenart2.inspect.__main__", "paint": "wenart2.paint.views"}
ROLE = {"set": "reader", "plan": "reader", "vertical": "reader", "second": "reader", "complete": "reader"}
SIBLING = re.compile(r"^(.+)\+(\d+)$")       # <p>+2: one more building of <p>'s drawing set


class Waiting(Exception):
    """An AI stage whose job outputs are missing: jobs = [(job file, role, missing outputs)]."""

    def __init__(self, jobs):
        super().__init__("waiting")
        self.jobs = jobs


# ---------------------------------------------------------------- calls out (the tests replace these two)

def call(module: str, argv) -> int:
    """Run `python -m wenart2.<module> <argv>` in this process through its main(argv); returns its exit code."""
    try:
        rc = importlib.import_module(MODULES[module]).main([str(a) for a in argv])
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else (0 if e.code is None else 2)
    return rc or 0


def pod(argv) -> int:
    """scripts/pod.py <argv> as a subprocess."""
    return subprocess.run([sys.executable, str(POD_SCRIPT), *map(str, argv)]).returncode


def ok(rc: int, what: str) -> None:
    if rc != 0:
        raise RuntimeError(f"{what} ended with exit code {rc}")


# ---------------------------------------------------------------- one project

class Project:
    def __init__(self, root, name: str):
        self.root, self.name = Path(root), name
        m = SIBLING.match(name)
        self.of = m.group(1) if m else None           # a sibling: the project whose drawing set it shares
        self.golden = self.root / "golden" / (self.of or name)
        self.dir = self.root / "out" / name
        self.building = self.dir / "building.json"     # a sibling's building: {of, name, sheets, why}
        self.ingest, self.read, self.check = (self.dir / n for n in ("ingest", "read", "check"))
        self.second, self.overlay, self.inspect, self.build = (self.dir / n for n in ("second", "overlay", "inspect", "build"))
        self.results = self.root / "results" / "run" / name
        f = self.dir / "run.json"
        data = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
        self.stages: dict = data.get("stages", {})
        self.marks: dict = data.get("marks", {})      # what a forgotten stage must not do twice (the planfix's look)

    def rec(self, stage: str) -> dict:
        return self.stages.setdefault(stage, {})

    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        data = {"project": self.name, "stages": self.stages, **({"marks": self.marks} if self.marks else {})}
        (self.dir / "run.json").write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")

    @property
    def brief_file(self) -> Path:
        return self.check / "brief.json"

    def brief(self) -> dict:
        return json.loads(self.brief_file.read_text(encoding="utf-8"))

    def sides(self) -> bool:
        return bool(((self.brief().get("facade") or {}).get("sides")))

    def sections(self) -> bool:
        return bool(self.brief().get("sections"))

    def cameras(self) -> list[dict]:
        f = self.build / "cameras.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else []

    def forget(self, stage: str) -> None:
        for s in STAGES[STAGES.index(stage):]:
            self.stages[s] = {"state": "redo"}
        self.save()


def fresh(path: Path, ref: Path) -> bool:
    return path.is_file() and ref.is_file() and path.stat().st_mtime >= ref.stat().st_mtime


# ---------------------------------------------------------------- jobs

def write_jobs(p: Project, *extra) -> None:
    argv = ["jobs", p.ingest, p.read, *extra]
    if (p.golden / "client_notes.md").is_file():
        argv += ["--notes", p.golden / "client_notes.md"]
    if p.of and p.building.is_file():
        argv += ["--building", p.building]
    ok(call("read", argv), "wenart2.read jobs")


def jobs_of(p: Project, *kinds: str) -> list[tuple]:
    """[(job file, outputs, role)] of the jobs of these passes in read/jobs/jobs.json."""
    f = p.read / "jobs" / "jobs.json"
    rows = json.loads(f.read_text(encoding="utf-8"))["jobs"] if f.is_file() else []
    return [(Path(j["file"]), [Path(o) for o in j["outputs"]], ROLE.get(j["pass"], "reader")) for j in rows if j["pass"] in kinds]


def need(jobs: list[tuple]) -> None:
    """Return when every job's outputs are there. Missing ones go to AI when it is set, else raise Waiting."""
    def missing():
        return [(f, role, [o for o in outs if not o.is_file()]) for f, outs, role in jobs if not all(o.is_file() for o in outs)]
    todo = missing()
    if todo and (AI is not None or ai.available()):          # AI first; else the Claude API when a key is set
        for f, role, outs in todo:
            AI(Path(f), role) if AI is not None else ai.run_job(Path(f), role, outs)
        todo = missing()
    if todo:
        raise Waiting(todo)


# ---------------------------------------------------------------- stages 1 to 11

def run_check(p: Project) -> None:
    ok(call("check", [p.ingest, p.read, "--out", p.check]), "wenart2.check (see check/check.json)")


def build_model(p: Project) -> None:
    ok(call("build", [p.brief_file, "--out", p.build, "--prisms-only", "--exterior"]), "wenart2.build --prisms-only")
    if p.sides():
        ok(call("inspect", ["elevations", p.build, p.check, p.ingest, "--out", p.inspect]), "wenart2.inspect elevations")
    if p.sections():
        ok(call("inspect", ["sections", p.build, p.check, p.ingest, "--out", p.inspect]), "wenart2.inspect sections")


def s_ingest(p: Project) -> None:
    if p.of:
        raise RuntimeError(f"{p.name} shares the ingest of {p.of}: run {p.of} first")
    dwgs = sorted(f for f in p.golden.glob("*") if f.suffix.lower() == ".dwg")
    if len(dwgs) != 1:
        raise RuntimeError(f"{p.golden} must hold exactly one .dwg, found {len(dwgs)}")
    ok(call("ingest", [dwgs[0], "--out", p.ingest]), "wenart2.ingest")


def s_read_set(p: Project) -> None:
    write_jobs(p)
    need(jobs_of(p, "set"))


def s_resheet(p: Project) -> None:
    ok(call("ingest", ["resheet", p.ingest, p.read / "set.json"]), "wenart2.ingest resheet")
    write_jobs(p)


def s_read_sheets(p: Project) -> None:
    need(jobs_of(p, "plan", "vertical"))


def s_check(p: Project) -> None:
    run_check(p)


def s_second_look(p: Project) -> None:
    """Two rounds of packets and answers (second/r1, r2). After a planfix changed the plan readings, two new rounds in
    second/planfix<n>/: the earlier answers are applied already (their verdicts no longer settle a changed item)."""
    applied = p.rec("second_look").setdefault("applied", [])
    n = p.marks.get("planfixes", 0)
    for k in (1, 2):
        d = (p.second / f"planfix{n}" if n else p.second) / f"r{k}"
        if k in applied:
            continue
        if not (d / "packets.json").is_file():
            ok(call("check", ["packets", p.ingest, p.check, "--out", d]), "wenart2.check packets")
        if not json.loads((d / "packets.json").read_text(encoding="utf-8")).get("n_packets"):
            return
        write_jobs(p, "--packets", d)
        need(jobs_of(p, "second"))
        if call("check", ["apply", p.read, d]) not in (0, 1):      # 1: an answer ended with a note, it is printed
            raise RuntimeError("wenart2.check apply failed")
        run_check(p)
        applied.append(k)
        p.save()


def s_whole_plan(p: Project) -> None:
    drawn = p.overlay / "overlays.json"
    if not drawn.is_file() or drawn.stat().st_mtime < p.brief_file.stat().st_mtime:   # the brief changed: its picture is stale
        ok(call("check", ["overlay", p.ingest, p.check, "--out", p.overlay]), "wenart2.check overlay")
    write_jobs(p, "--overlays", p.overlay)
    jobs = jobs_of(p, "complete")
    if not jobs:
        return
    need(jobs)
    ok(call("check", ["apply-complete", p.read]), "wenart2.check apply-complete")
    run_check(p)


def s_ground(p: Project) -> None:
    """The ground's levels round the building (reader pass 10); the check puts them into the brief, the model is built on them."""
    from wenart2.read import ground
    job = ground.write_job(p.brief_file, p.ingest, p.read)
    if job is None:
        p.rec("ground")["note"] = "no site, section or elevation sheet"
        return
    need([(job, [p.read / "ground.json"], "reader")])
    run_check(p)                                                 # the check puts the points into the brief


def s_details(p: Project) -> None:
    """The detail sheets (reader pass 11); the check puts their facts into the brief and fills the build's sizes it has no value for."""
    from wenart2.read import details
    job = details.write_job(p.brief_file, p.ingest, p.read)
    if job is None:
        p.rec("details")["note"] = "no sheet of the role \"other\""
        return
    need([(job, [p.read / "details.json"], "reader")])
    run_check(p)                                                 # the check puts the facts into the brief


def s_model(p: Project) -> None:
    build_model(p)


def s_roof(p: Project) -> None:
    """The roof's planes from the roof plan (reader pass 8); a gate keeps them only when the model does not match the elevations worse."""
    from wenart2.read import roof
    job = roof.write_job(p.brief_file, p.ingest, p.read)
    if job is None:
        p.rec("roof")["note"] = "no plan sheet beyond the storeys' own: no roof plan"
        return
    need([(job, [p.read / "roof_planes.json"], "reader")])
    run_check(p)                                                 # the check puts the planes into the brief
    build_model(p)
    if p.sides():
        ok(call("inspect", ["roof-gate", p.check, p.ingest, p.read]), "wenart2.inspect roof-gate")
        run_check(p)
        build_model(p)


def s_extras(p: Project) -> None:
    if not p.sides():
        p.rec("extras")["note"] = "no facade sides: nothing to look at"
        return
    job, answer = p.read / "jobs" / "extras.md", p.read / "extras.json"
    if not job.is_file() or str(answer.resolve()) not in job.read_text(encoding="utf-8"):       # a job that names another answer file is written again
        ok(call("inspect", ["job", p.check, p.ingest, p.inspect, "--out", job, "--answer", answer]), "wenart2.inspect job")
    need([(job, [answer], "inspector")])
    run_check(p)
    build_model(p)
    ok(call("inspect", ["gate", p.check, p.ingest, p.read]), "wenart2.inspect gate")
    run_check(p)
    build_model(p)


def s_structure(p: Project) -> None:
    """The model's own roof and top storey against the elevations: the inspector's fixes, then the gate keeps the ones that help."""
    if not p.sides():
        p.rec("structure")["note"] = "no facade sides: nothing to look at"
        return
    job, answer = p.read / "jobs" / "structure.md", p.read / "structure.json"
    if not job.is_file() or str(answer.resolve()) not in job.read_text(encoding="utf-8"):
        ok(call("inspect", ["structure-job", p.check, p.ingest, p.inspect, "--out", job, "--answer", answer]), "wenart2.inspect structure-job")
    need([(job, [answer], "inspector")])
    run_check(p)
    build_model(p)
    ok(call("inspect", ["structure-gate", p.check, p.ingest, p.read]), "wenart2.inspect structure-gate")
    run_check(p)
    build_model(p)


def s_sections(p: Project) -> None:
    """Where each section sheet cuts the plans (reader pass 9); the model is then cut along each line and laid over its sheet."""
    from wenart2.read import sections
    job = sections.write_job(p.brief_file, p.ingest, p.read)
    if job is None:
        p.rec("sections")["note"] = "no section sheet"
        return
    need([(job, [p.read / "sections.json"], "reader")])
    run_check(p)                                                 # the check puts the cut lines into the brief
    build_model(p)                                               # and inspect sections lays the cuts over the sheets


def s_section_fixes(p: Project) -> None:
    """The model cut along the sections: the inspector's fixes, then the gate keeps the ones that help."""
    if not p.sections():
        p.rec("section_fixes")["note"] = "no section in the brief: nothing to look at"
        return
    job, answer = p.read / "jobs" / "section_fixes.md", p.read / "section_fixes.json"
    if not job.is_file() or str(answer.resolve()) not in job.read_text(encoding="utf-8"):
        ok(call("inspect", ["sections-job", p.check, p.ingest, p.inspect, "--out", job, "--answer", answer]), "wenart2.inspect sections-job")
    need([(job, [answer], "inspector")])
    run_check(p)
    build_model(p)
    ok(call("inspect", ["sections-gate", p.check, p.ingest, p.read]), "wenart2.inspect sections-gate")
    run_check(p)
    build_model(p)


def s_plans(p: Project) -> None:
    """The model cut through each storey against its plan sheet: the inspector's parts become extras, then the extras gate keeps the
    ones that help."""
    if not fresh(p.inspect / "plans.json", p.build / "prisms.json"):
        ok(call("inspect", ["plans", p.build, p.check, p.ingest, "--out", p.inspect]), "wenart2.inspect plans")
    if not json.loads((p.inspect / "plans.json").read_text(encoding="utf-8")).get("sheets"):
        p.rec("plans")["note"] = "no plan sheet with a cut picture: nothing to look at"
        return
    job, answer, notes = p.read / "jobs" / "plans.md", p.read / "plan_look.json", p.golden / "client_notes.md"
    notes = notes if notes.is_file() else None
    text = job.read_text(encoding="utf-8") if job.is_file() else ""
    # a look still to come is written afresh, so it lists the plan parts the model has now
    if not answer.is_file() or str(answer.resolve()) not in text or (notes is not None and str(notes.resolve()) not in text):
        ok(call("inspect", ["plans-job", p.check, p.ingest, p.inspect, "--out", job, "--answer", answer] + (["--notes", notes] if notes else [])),
           "wenart2.inspect plans-job")
    need([(job, [answer], "inspector")])
    if planfix(p, answer, notes):                                 # readings corrected: the run goes back to check
        return
    ok(call("inspect", ["plans-merge", p.read]), "wenart2.inspect plans-merge")
    run_check(p)
    build_model(p)
    ok(call("inspect", ["gate", p.check, p.ingest, p.read]), "wenart2.inspect gate")
    run_check(p)
    build_model(p)


def planfix(p: Project, look: Path, notes) -> bool:
    """The look's reading faults outside (side "outside", cause "reading" or "unsure") go back to the reader of each plan
    sheet (read/jobs/planfix_<sheet>.md). True when an answer changed a reading: the stages from check on are forgotten and
    the run goes on from check. run.json keeps which look that was (`marks.planfix_look`): after it, no planfix again."""
    from wenart2.inspect import plan
    stamp = look.stat().st_mtime_ns
    if p.marks.get("planfix_look") == stamp:                     # the readings were corrected after this very look
        return False
    jobs = plan.planfix_jobs(p.check, p.ingest, p.inspect, p.read, notes)
    for _, a in jobs:
        if a.is_file() and not fresh(a, look):                   # an answer to an earlier look
            a.replace(a.with_name(a.name + ".old"))
    if not jobs:
        return False
    need([(j, [a], "reader") for j, a in jobs])
    changed = [a.stem.removeprefix("planfix_") for _, a in jobs if json.loads(a.read_text(encoding="utf-8")).get("changed")]
    if not changed:
        return False
    p.marks["planfix_look"] = stamp
    p.marks["planfixes"] = p.marks.get("planfixes", 0) + 1         # the second look's new rounds (s_second_look)
    p.forget("check")
    p.rec("plans")["note"] = f"plan readings corrected ({', '.join(changed)}): run again from check"
    print(f"{p.name}: plan readings corrected ({', '.join(changed)}): from check again")
    return True


def s_furniture(p: Project) -> None:
    from wenart2.read import furniture
    chosen = rooms.choose_rooms(p.brief())
    listed = p.read / "furniture_candidates.json"
    before = listed.read_text(encoding="utf-8") if listed.is_file() else None
    job = furniture.write_job(p.brief_file, p.ingest, p.read, p.dir / "rooms", chosen) if chosen else None
    if job is None:
        p.rec("furniture")["note"] = "the plan draws nothing inside the chosen rooms"
        return
    answer = p.read / "furniture.json"
    after = listed.read_text(encoding="utf-8")
    wanted = set(json.loads(after).get("rooms") or {})
    try:
        have = set(json.loads(answer.read_text(encoding="utf-8")).get("rooms") or {}) if answer.is_file() else set()
    except ValueError:
        have = set()
    if answer.is_file() and (not wanted <= have or (before is not None and before != after)):
        answer.replace(answer.with_name("furniture.json.old"))   # other rooms, or other numbers on the cards: the reader marks them again
    need([(job, [answer], "reader")])
    run_check(p)                                                 # the check puts the reader's kinds on the drawn pieces: brief["furniture"]
    build_model(p)


def s_views(p: Project) -> None:
    chosen = rooms.choose_rooms(p.brief())
    argv = [p.brief_file, "--out", p.build, "--exterior", "--reuse-exteriors"] + (["--interior", *chosen] if chosen else [])
    ok(call("build", argv), "wenart2.build")
    if p.sides():
        ok(call("inspect", ["drawn", p.build, p.check, p.ingest]), "wenart2.inspect drawn")
    ok(call("build", [p.brief_file, "--out", p.build, "--blend"]), "wenart2.build --blend (the 3D model file)")
    save_model_files(p)


def save_model_files(p: Project) -> None:
    """The 3D model, as Blender and glTF files, beside the sheets: results/run/<p>/<p>.blend and <p>.glb, with the client's questions."""
    p.results.mkdir(parents=True, exist_ok=True)
    for ext in MODEL_FILES:
        if (p.build / f"model.{ext}").is_file():
            shutil.copyfile(p.build / f"model.{ext}", p.results / f"{p.name}.{ext}")
    write_needs(p)


def open_needs(p: Project) -> list[dict] | None:
    """check/needs.json: what the model depends on and no sheet gives; None before the check wrote it."""
    f = p.check / "needs.json"
    try:
        rows = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else None
    except ValueError:
        return None
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else None


def write_needs(p: Project) -> Path | None:
    """results/run/<p>/needs.md: one question for the client per need, with what the model assumed. No needs: no file."""
    rows, f = open_needs(p) or [], p.results / "needs.md"
    if not rows:
        f.unlink(missing_ok=True)
        return None
    lines = [f"# {p.name}: questions for the client", "",
             "The drawings do not say these things, so the 3D model was built with the assumption under each question.",
             f"Answer them in the client notes ({p.golden / 'client_notes.md'}) and run the project again.", ""]
    end = lambda s: str(s or "").strip().rstrip(".") + "."                                          # noqa: E731
    for i, r in enumerate(rows, 1):
        lines += [f"{i}. {r.get('ask') or r.get('what')}", f"   Assumed: {end(r.get('assumed'))}"]
        lines += [f"   Why: {end(r['why'])}"] if r.get("why") else []
        lines += [f"   ({r.get('what')}; from {r.get('from') or 'the reader'})", ""]
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("\n".join(lines), encoding="utf-8")
    return f


def words_missing(p: Project) -> list[str]:
    """The interior views with a clay picture (not black) that have no entry in read/room_words.json["views"]."""
    from wenart2.paint.views import blind
    f = p.read / "room_words.json"
    try:
        have = json.loads(f.read_text(encoding="utf-8")).get("views") or {} if f.is_file() else {}
    except ValueError:
        have = {}
    if f.is_file() and not fresh(f, p.build / "cameras.json"):   # the views were made again: a camera may stand elsewhere now
        try:
            seen = json.loads((p.read / WORDS_CAMS).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            seen = {}
        now = _poses(p)
        have = {k: v for k, v in have.items() if k in seen and seen[k] == now.get(k)}   # the words of a camera that did not move stand
    return [c["id"] for c in p.cameras() if c["kind"] == "interior" and not blind(p.build / "views" / c["id"]) and c["id"] not in have]


WORDS_CAMS = "room_words.cams.json"       # where each interior camera stood when its words were written


def _poses(p: Project) -> dict:
    return {c["id"]: [[round(float(v), 3) for v in c.get("position") or []], [round(float(v), 3) for v in c.get("target") or []],
                      round(float(c.get("lens") or 0), 2)] for c in p.cameras() if c["kind"] == "interior"}


def stamp_words(p: Project) -> None:
    (p.read / WORDS_CAMS).write_text(json.dumps(_poses(p), indent=1), encoding="utf-8")


def s_room_words(p: Project) -> None:
    if not words_missing(p):
        stamp_words(p)
        return
    words = p.read / "room_words.json"
    if words.is_file():                                          # words that miss a view: the reader writes them all again
        words.replace(words.with_name("room_words.json.old"))
    job = rooms.write_job(p.brief_file, p.build, p.ingest, p.read, p.dir / "rooms")
    if job is not None:
        need([(job, [words], "reader")])
        stamp_words(p)


# ---------------------------------------------------------------- stage 12: paint (needs a pod)

def paint_todo(p: Project, force: bool = False) -> tuple[list[str], list[str]]:
    """The exterior and the interior view ids that have a clay picture (not black) and no render, or one older than the clay picture."""
    from wenart2.paint.views import blind
    ext, inn = [], []
    for c in p.cameras():
        g = p.build / "views" / c["id"]
        exterior = c["kind"] == "exterior"
        if (g / "clay.png").is_file() and not blind(g) and (force or not fresh(g / f"render_{EXT_TAG if exterior else INT_TAG}.png", g / "clay.png")):
            (ext if exterior else inn).append(c["id"])
    return ext, inn


def s_paint(p: Project, pod_file: Path, exteriors_only: bool = False) -> None:
    rec = p.rec("paint")
    ext, inn = paint_todo(p, force=rec.get("state") == "redo")
    if rec.pop("exteriors_painted", False):                     # the first pass over all the projects painted them
        ext = []
    base = [p.build, "--brief", p.brief_file, "--pod", pod_file]
    if ext:
        ok(call("paint", base + ["--style", EXT_STYLE, "--model", "zimage", "--seeds", 3, "--refine", "--keep-seeds", "--lines", "lines_drawn",
                                 "--check", p.check, "--ingest", p.ingest, "--tag", EXT_TAG, "--only", *ext]), "paint exteriors")
    if exteriors_only:
        rec["exteriors_painted"] = True
        return
    if inn:
        ok(call("paint", base + ["--style", INT_STYLE, "--model", "qwen", "--seeds", INT_SEEDS, "--keep-seeds", "--input", "clay",
                                 "--words", p.read / "room_words.json", "--tag", INT_TAG, "--only", *inn]), "paint interiors")
    left = sum(paint_todo(p), [])
    if left:
        raise RuntimeError("not painted: " + ", ".join(left))


# ---------------------------------------------------------------- stage: pick (the inspector says which seed of a view stays)

def seed_pictures(p: Project, kind: str, tag: str) -> list[Path]:
    return [f for c in p.cameras() if c["kind"] == kind for f in sorted((p.build / "views" / c["id"]).glob(f"render_{tag}_s*.png"))]


def s_pick(p: Project) -> None:
    from wenart2.inspect import pick
    jobs, answers = [], []
    for kind, tag in (("exterior", EXT_TAG), ("interior", INT_TAG)):
        pictures = seed_pictures(p, kind, tag)
        answer = p.read / f"pick_{kind}.json"
        if answer.is_file() and any(not fresh(answer, f) for f in pictures):     # an answer about earlier pictures
            answer.replace(answer.with_name(answer.name + ".old"))
        if not pictures:
            continue
        job = pick.write_job(p.build, p.check, p.ingest, p.dir / "rooms", kind, p.read / "jobs" / f"pick_{kind}.md", answer, tag)
        if job is not None:
            answers.append((answer, tag))
            jobs.append((job, [answer], "inspector"))
    if not jobs:
        p.rec("pick")["note"] = "one picture a view: nothing to pick"
        return
    need(jobs)
    notes = [n for answer, tag in answers for n in pick.apply(p.build, answer, tag)]
    p.rec("pick").pop("note", None)
    if notes:
        p.rec("pick")["notes"] = notes


# ---------------------------------------------------------------- the last stage: sheets

def _groups(p: Project) -> dict[str, list[str]]:
    """Interior view ids by room: r_salon_a and r_salon_b make the group r_salon."""
    g: dict[str, list[str]] = {}
    for c in p.cameras():
        if c["kind"] == "interior":
            g.setdefault(re.sub(r"_[a-z]$", "", c["id"]), []).append(c["id"])
    return g


def _sheet_files(p: Project) -> list[Path]:
    files = [p.results / f"{p.name}_exterior.png"] if any(c["kind"] == "exterior" for c in p.cameras()) else []
    return files + [p.results / f"{p.name}_interior_{g}.png" for g in _groups(p)] + [p.results / f"{p.name}.{ext}" for ext in MODEL_FILES]


def s_sheets(p: Project) -> None:
    from wenart2 import sheet
    from wenart2.check.sheetfiles import sheet_files
    brief, cams = p.brief(), {c["id"]: c for c in p.cameras()}
    p.results.mkdir(parents=True, exist_ok=True)
    save_model_files(p)
    view = lambda vid, name: p.build / "views" / vid / name                                     # noqa: E731
    if any(c["kind"] == "exterior" for c in cams.values()):
        panels = []
        if p.sides() and "ext_front" in cams:
            from wenart2.paint.fronts import front_pictures, fronts_facing
            from wenart2.paint.prompts import make_model
            check = json.loads((p.check / "check.json").read_text(encoding="utf-8"))
            front = fronts_facing(brief, check, cams["ext_front"], make_model(brief).footprint.centroid.coords[0])[:1]
            pic = front_pictures(p.ingest, brief, front)
            sid = front[0]["sheet"] if front else ""
            panels += [("the architect's street elevation", pic[0][1] if pic else None),
                       ("3D model (orange) over the elevation (blue)", p.inspect / f"{sid}_overlay.png"),
                       ("guide: the elevation's lines through the camera", view("ext_front", "lines_drawn.png"))]
        else:                                                       # no elevations: the plan and the guide
            plan = next((s for s in brief["storeys"] if s.get("sheet") and not s.get("like")), None)
            f = sheet_files(p.ingest, plan["sheet"]) if plan else None
            panels += [("the plan", f.png if f else None), ("guide: clay lines", view("ext_front", "lines.png"))]
        panels += [("front render", view("ext_front", f"render_{EXT_TAG}.png")), ("corner render", view("ext_street_l", f"render_{EXT_TAG}.png"))]
        sheet.make_sheet(f"{p.name}: exterior", [(a, str(b) if b else None) for a, b in panels],
                         str(p.results / f"{p.name}_exterior.png"),
                         "painted over the drawing's own lines, seen through the camera" if p.sides()
                         else "this set has no elevation the check could place: painted over the model's own lines",
                         rows=2 if len(panels) > 3 else 1)
    cards = {c["view"]: c["card"] for c in json.loads((p.dir / "rooms" / "rooms.json").read_text(encoding="utf-8"))} \
        if (p.dir / "rooms" / "rooms.json").is_file() else {}
    for g, ids in _groups(p).items():
        panels = [x for vid in ids for x in (("the plan with the camera (red)", cards.get(vid)), ("render", view(vid, f"render_{INT_TAG}.png")))]
        sheet.make_sheet(f"{p.name}: interior {g}", [(a, str(b) if b else None) for a, b in panels],
                         str(p.results / f"{p.name}_interior_{g}.png"), "furnished from the reader's words about what the plan draws", rows=2 if len(panels) > 3 else 1)


# ---------------------------------------------------------------- what proves a stage is done

def _jobs_done(p: Project, *kinds) -> bool:
    jobs = jobs_of(p, *kinds)
    return bool(jobs) and all(o.is_file() for _, outs, _ in jobs for o in outs)


def _checked(p: Project) -> bool:
    reads = [f for f in p.read.glob("*.json") if not f.name.startswith(("room_words", "pick_", "planfix_"))]   # those come after the brief
    return p.brief_file.is_file() and all(p.brief_file.stat().st_mtime >= f.stat().st_mtime for f in reads)


def _modelled(p: Project) -> bool:
    return fresh(p.build / "prisms.json", p.brief_file) and (not p.sides() or fresh(p.inspect / "elevations.json", p.brief_file)) \
        and (not p.sections() or fresh(p.inspect / "sections.json", p.brief_file))


def _viewed(p: Project) -> bool:
    cams = p.cameras()
    return bool(cams) and fresh(p.build / "cameras.json", p.brief_file) and fresh(p.build / "model.blend", p.brief_file) \
        and all((p.build / "views" / c["id"] / "clay.png").is_file() for c in cams) \
        and (not p.sides() or any((p.build / "views" / c["id"] / "lines_drawn.png").is_file() for c in cams if c["kind"] == "exterior"))


PROOF = {
    "ingest": lambda p: (p.ingest / "index.json").is_file(),
    "read_set": lambda p: (p.read / "set.json").is_file(),
    "read_sheets": lambda p: (p.read / "set.json").is_file() and _jobs_done(p, "plan", "vertical"),
    "check": _checked,
    "model": _modelled,
    "views": _viewed,
    "room_words": lambda p: bool(p.cameras()) and not words_missing(p),
    "paint": lambda p: bool(p.cameras()) and not sum(paint_todo(p), []),
    "sheets": lambda p: bool(p.cameras()) and all(f.is_file() for f in _sheet_files(p)),
}                      # a stage without a proof (resheet, second_look, whole_plan, ground, details, roof, extras, structure, sections, section_fixes, plans, furniture, pick) is done when run.json says so
RUN = {"ingest": s_ingest, "read_set": s_read_set, "resheet": s_resheet, "read_sheets": s_read_sheets, "check": s_check,
       "second_look": s_second_look, "whole_plan": s_whole_plan, "ground": s_ground, "details": s_details, "model": s_model, "roof": s_roof, "extras": s_extras, "structure": s_structure,
       "sections": s_sections, "section_fixes": s_section_fixes, "plans": s_plans, "furniture": s_furniture,
       "views": s_views,
       "room_words": s_room_words, "sheets": s_sheets}


def is_done(p: Project, stage: str) -> bool:
    r = p.rec(stage)
    if r.get("state") == "redo":
        return False
    try:
        return PROOF[stage](p) if stage in PROOF else r.get("state") == "done"
    except (OSError, ValueError, KeyError):
        return False


def execute(p: Project, stage: str, fn, *args) -> str:
    """Run one stage and write its state into run.json: done, waiting or failed."""
    r, t0 = p.rec(stage), time.time()
    try:
        fn(p, *args)
        r.update(state="done")
        r.pop("waiting_for", None), r.pop("error", None)
    except Waiting as w:
        r.update(state="waiting", waiting_for=[{"job": str(f), "role": role, "outputs": [str(o) for o in outs]} for f, role, outs in w.jobs])
        r.pop("error", None)
        for f, role, _ in w.jobs:
            print(f"{role} {f}")
        print(f"{p.name}: waiting at {stage}")
    except Exception as e:                                     # noqa: BLE001 a failed stage is reported, the other projects go on
        r.update(state="failed", error=f"{type(e).__name__}: {e}"[:500])
        print(f"{p.name}: {stage} failed: {r['error']}")
    r["seconds"] = round(r.get("seconds", 0) + time.time() - t0, 1)
    p.save()
    return r["state"]


# ---------------------------------------------------------------- more than one building: sibling projects

def buildings(p: Project) -> list[dict]:
    """The other buildings the set reader of `p` listed (set.json `buildings`); none for a sibling."""
    f = p.read / "set.json"
    if p.of or not f.is_file():
        return []
    try:
        rows = json.loads(f.read_text(encoding="utf-8")).get("buildings") or []
    except (ValueError, AttributeError):
        return []
    return [b for b in rows if isinstance(b, dict) and b.get("name") and isinstance(b.get("sheets"), list)] if isinstance(rows, list) else []


def share_ingest(src: Path, dst: Path) -> None:
    """dst: links to every file of the ingest folder src and its own index.json without src's derived sheets, so the
    sibling's reader can name its own parts of sheets (`ingest resheet` replaces the derived sheets of its folder)."""
    if (dst / "index.json").is_file() or not (src / "index.json").is_file():
        return
    index = json.loads((src / "index.json").read_text(encoding="utf-8"))
    theirs = {n for d in index.pop("derived", None) or [] for n in (d.get("files") or {}).values()}
    dst.mkdir(parents=True, exist_ok=True)
    for f in sorted(src.iterdir()):
        if f.name != "index.json" and f.name not in theirs and not (dst / f.name).exists():
            (dst / f.name).symlink_to(f.resolve(), target_is_directory=f.is_dir())
    (dst / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")


def siblings(p: Project) -> list[Project]:
    """One project <p>+2, <p>+3, ... per building of `buildings(p)`, made when missing: the shared ingest and the
    building file its set job names (written again only when the set reader changed the entry)."""
    out = []
    for k, b in enumerate(buildings(p), 2):
        s = Project(p.root, f"{p.name}+{k}")
        share_ingest(p.ingest, s.ingest)
        text = json.dumps({"of": p.name, **{x: b[x] for x in ("name", "sheets", "why") if x in b}}, ensure_ascii=False, indent=1)
        if not s.building.is_file() or s.building.read_text(encoding="utf-8") != text:
            s.dir.mkdir(parents=True, exist_ok=True)
            s.building.write_text(text, encoding="utf-8")
        out.append(s)
    return out


# ---------------------------------------------------------------- the command

def advance(p: Project, last: str) -> str:
    """Stages 1 to 11 (up to `last`) of one project: 'done', 'waiting' or 'failed'. A stage that forgets itself and earlier
    stages (the planfix in `plans`) sends the run back to the first stage that is not done."""
    again = True
    while again:
        again = False
        for stage in STAGES[:STAGES.index("paint")]:
            if not is_done(p, stage):
                if execute(p, stage, RUN[stage]) != "done":
                    return p.rec(stage)["state"]
                if p.rec(stage).get("state") == "redo":
                    again = True
                    break
            if stage == last:
                break
    return "done"


def run_projects(names, root=".", until=None, redo=None, use_pod=False, max_minutes=120, max_usd=5.0, min_vram=44) -> int:
    last = until or STAGES[-1]
    found: dict[str, Project] = {}
    states: dict[str, str] = {}

    def one(p: Project) -> None:
        if p.name in found:
            return
        found[p.name] = p
        if redo:
            p.forget(redo)
        states[p.name] = advance(p, last)

    for n in names:                                          # each project, then its siblings (the other buildings of its set)
        p = Project(root, n)
        one(p)
        for s in siblings(p):
            one(s)
    projects = list(found.values())
    code = EXIT_FAILED if "failed" in states.values() else EXIT_WAITING if "waiting" in states.values() else 0
    if STAGES.index(last) < STAGES.index("paint"):
        return code
    ready = [p for p in projects if states[p.name] == "done"]
    todo = [p for p in ready if not is_done(p, "paint")]
    pod_file, started, down_failed, t0 = POD_FILE(), False, False, time.time()
    if todo and not pod_file.is_file() and not use_pod:
        print(f"needs a pod: {', '.join(p.name for p in todo)} wait at paint; start one (scripts/pod.py up) or add --pod")
        return code or EXIT_POD
    if todo:
        try:
            if not pod_file.is_file():
                ok(pod(["up", "--purpose", f"paint {' '.join(p.name for p in todo)}", "--max-minutes", max_minutes,
                        "--max-usd", max_usd, "--min-vram", min_vram]), "pod up")
                started = True                                  # this run's own pod: from here `down` always runs
                ok(pod(["deploy"]), "pod deploy")
            for p in todo if len(todo) > 1 else []:             # every exterior first: the server swaps its model once, not once a project
                try:
                    s_paint(p, pod_file, exteriors_only=True)
                except RuntimeError as e:
                    print(f"{p.name}: exteriors: {e} (the paint stage tries again)")
            for p in todo:
                t1 = time.time()
                if execute(p, "paint", s_paint, pod_file) == "failed":
                    code = EXIT_FAILED
                else:
                    p.forget("pick")                            # new pictures: the pick and the sheets are made again
                p.rec("paint")["pod_minutes"] = round((time.time() - (t0 if started else t1)) / 60, 1)   # a shared pod: minutes since it was started
                p.save()
        except RuntimeError as e:                               # pod up or deploy failed
            print(f"{e}")
            code = EXIT_FAILED
        finally:
            if started and pod(["down"]) != 0:
                down_failed = True
                print("the pod is still up: run python3 scripts/pod.py down")
    if down_failed:
        code = EXIT_FAILED
    for p in ready if last in ("pick", "sheets") else []:
        if is_done(p, "paint") and not is_done(p, "pick"):
            state = execute(p, "pick", s_pick)
            code = EXIT_FAILED if state == "failed" else (code or EXIT_WAITING) if state == "waiting" else code
    if last == "sheets":
        for p in ready:
            if is_done(p, "paint") and is_done(p, "pick") and not is_done(p, "sheets") and execute(p, "sheets", s_sheets) == "failed":
                code = EXIT_FAILED
    return code


def status_lines(p: Project) -> list[str]:
    lines = []
    for stage in STAGES:
        r = p.rec(stage)
        state = "done" if is_done(p, stage) else "redo" if r.get("state") == "redo" else r.get("state", "todo")
        more = ""
        if state == "waiting":
            waits = [(w["role"], w["job"], [o for o in w["outputs"] if not Path(o).is_file()]) for w in r.get("waiting_for", [])]
            waits = [w for w in waits if w[2]]
            state = "waiting" if waits else "todo"
            more = "  waits for: " + "; ".join(f"{role} {job} -> {', '.join(outs)}" for role, job, outs in waits) if waits else ""
        elif state == "failed":
            more = f"  {r.get('error', '')}"
        if stage == "check" and open_needs(p) is not None:
            more += f"  needs {len(open_needs(p))} open"
        pm = f", pod {r['pod_minutes']} min" if "pod_minutes" in r else ""
        lines.append(f"{p.name} {stage:<12} {state:<8} {r.get('seconds', 0):>7} s{pm}{more}")
    return lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m wenart2", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="take projects from the DWG to the sheets")
    s = sub.add_parser("status", help="one line per stage")
    nd = sub.add_parser("needs", help="write results/run/<p>/needs.md: the questions for the client, from check/needs.json")
    for x in (r, s, nd):
        x.add_argument("projects", nargs="+")
        x.add_argument("--root", default=".", help="where golden/, out/ and results/ live")
    r.add_argument("--until", choices=STAGES, help="stop after this stage")
    r.add_argument("--redo", choices=STAGES, help="forget this stage and the later ones (run.json only, not the reader's files)")
    r.add_argument("--pod", action="store_true", help="start a pod for the paint stage when none is up (always taken down again)")
    r.add_argument("--max-minutes", type=int, default=120)
    r.add_argument("--max-usd", type=float, default=5.0)
    r.add_argument("--min-vram", type=int, default=44)
    a = ap.parse_args(argv)
    if a.cmd == "status":
        for n in a.projects:
            p = Project(a.root, n)
            for q in [p] + [Project(a.root, f"{n}+{k}") for k in range(2, len(buildings(p)) + 2)]:
                print("\n".join(status_lines(q)))
        return 0
    if a.cmd == "needs":
        for n in a.projects:
            p = Project(a.root, n)
            for q in [p] + [Project(a.root, f"{n}+{k}") for k in range(2, len(buildings(p)) + 2)]:
                f = write_needs(q)
                print(f"{q.name}: {len(open_needs(q) or [])} needs" + (f" -> {f}" if f else ", no file"))
        return 0
    return run_projects(a.projects, a.root, a.until, a.redo, a.pod, a.max_minutes, a.max_usd, a.min_vram)
