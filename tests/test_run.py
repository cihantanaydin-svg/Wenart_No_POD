"""The runner on a temporary root with fake stage commands (run.call, run.pod, rooms.write_job): no Blender, no pod, no network."""
import json
import time
from pathlib import Path

import pytest
from PIL import Image

from wenart2 import run
from wenart2.inspect import pick
from wenart2.inspect import plan as plan_look
from wenart2.read import details, furniture, ground, roof, rooms, sections


def room(rid, side, type="living", flat=None):
    return {"id": rid, "type": type, "flat": flat, "outline": [[0, 0], [side, 0], [side, side], [0, side]]}


def brief(sides):
    b = {"unit_m": 1.0, "storeys": [{"name": "G", "sheet": "S1", "rooms": [room("r1", 6, flat="A"), room("r2", 4, flat="B"), room("k", 3, "kitchen", "A")]}]}
    if sides:
        b["facade"] = {"sides": [{"sheet": "E1"}]}
    return b


def put(path, text="{}"):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text)


def after(argv, flag):
    return argv[argv.index(flag) + 1:]


class Fake:
    """Stands in for the stage commands: every call is logged in `events` and writes the files the real one would."""

    def __init__(self, root, sides=False, packets=(1, 0), roof_plan=False, section_sheets=False, ground_sheets=False, plan_sheets=False,
                 detail_sheets=False, planfix_sheets=()):
        self.root, self.sides, self.packets, self.roof_plan, self.section_sheets = Path(root), sides, list(packets), roof_plan, section_sheets
        self.ground_sheets, self.plan_sheets, self.detail_sheets = ground_sheets, plan_sheets, detail_sheets
        self.planfix_sheets = list(planfix_sheets)     # the plan sheets whose look has a reading fault outside
        self.events, self.paint_error, self.fail = [], None, set()

    def log(self, *e):
        self.events.append(e)

    def kinds(self, key):
        return [e for e in self.events if e[0] == key]

    def calls(self, module, first=None):
        return [e for e in self.kinds(module) if first is None or e[1] == first]

    # -- the commands
    def call(self, module, argv):
        argv = [str(a) for a in argv]
        self.log(module, *argv)
        getattr(self, "m_" + module)(argv)
        return 0

    def m_ingest(self, argv):
        if argv[0] != "resheet":
            put(Path(argv[argv.index("--out") + 1]) / "index.json")

    def m_read(self, argv):
        read = Path(argv[2])
        rows = [("01_set", "set", [read / "set.json"])]
        if (read / "set.json").is_file():
            rows += [("plan_S1", "plan", [read / "plan_S1.json"]), ("vertical", "vertical", [read / "vertical.json"])]
        if "--packets" in argv:
            rows.append(("second_S1", "second", [Path(argv[argv.index("--packets") + 1]) / "a.answer.json"]))
        if "--overlays" in argv:
            rows.append(("complete_S1", "complete", [read / "complete_S1.json"]))
        out = []
        for name, kind, outs in rows:
            put(read / "jobs" / f"{name}.md", "job")
            out.append({"job": name, "pass": kind, "file": str(read / "jobs" / f"{name}.md"), "outputs": [str(o) for o in outs]})
        put(read / "jobs" / "jobs.json", json.dumps({"jobs": out}))

    def m_check(self, argv):
        if argv[0] == "packets":
            d = Path(argv[argv.index("--out") + 1])                       # r1, r2: how many packets each round finds
            put(d / "packets.json", json.dumps({"n_packets": self.packets[int(d.name[1:]) - 1]}))
        elif argv[0] == "overlay":
            put(Path(argv[argv.index("--out") + 1]) / "overlays.json")
        elif argv[0] not in ("apply", "apply-complete"):
            out = Path(argv[argv.index("--out") + 1])
            b = brief(self.sides)
            if (Path(argv[1]) / "sections.json").is_file():                     # the reader's cut lines: the brief has sections
                b["sections"] = [{"sheet": "K1"}]
            put(out / "brief.json", json.dumps(b))
            put(out / "check.json")

    def m_build(self, argv):
        out = Path(argv[argv.index("--out") + 1])
        if "--prisms-only" in argv:
            put(out / "prisms.json")
            return
        if "--blend" in argv:
            put(out / "model.blend", "blend")
            put(out / "model.glb", "glb")
            return
        ids = [f"r_{r.split('/')[-1]}_a" for r in (after(argv, "--interior") if "--interior" in argv else [])]
        ids = [i for i in ids if not i.startswith("--")]
        cams = [{"id": i, "kind": "exterior"} for i in ("ext_front", "ext_street_l")] + [{"id": i, "kind": "interior"} for i in ids]
        for c in cams:
            (out / "views" / c["id"]).mkdir(parents=True, exist_ok=True)
            Image.new("L", (8, 8), 120).save(out / "views" / c["id"] / "clay.png")
        put(out / "cameras.json", json.dumps(cams))

    def m_inspect(self, argv):
        if argv[0] == "elevations":
            put(Path(argv[argv.index("--out") + 1]) / "elevations.json")
        elif argv[0] == "job":
            put(Path(argv[argv.index("--out") + 1]), "extras job, answer: " + (str(Path(argv[argv.index("--answer") + 1]).resolve()) if "--answer" in argv else "?"))
        elif argv[0] == "sections":
            put(Path(argv[argv.index("--out") + 1]) / "sections.json")
        elif argv[0] == "sections-job":
            put(Path(argv[argv.index("--out") + 1]), "sections job, answer: " + str(Path(argv[argv.index("--answer") + 1]).resolve()))
        elif argv[0] == "plans":
            put(Path(argv[argv.index("--out") + 1]) / "plans.json", json.dumps({"sheets": {"S1": {}} if self.plan_sheets else {}}))
        elif argv[0] == "plans-job":
            put(Path(argv[argv.index("--out") + 1]), "plans job, answer: " + str(Path(argv[argv.index("--answer") + 1]).resolve()))
        elif argv[0] == "structure-job":
            put(Path(argv[argv.index("--out") + 1]), "structure job, answer: " + str(Path(argv[argv.index("--answer") + 1]).resolve()))
        elif argv[0] == "drawn":
            for c in json.loads((Path(argv[1]) / "cameras.json").read_text()):
                if c["kind"] == "exterior":
                    put(Path(argv[1]) / "views" / c["id"] / "lines_drawn.png")

    def m_paint(self, argv):
        if self.paint_error:
            raise self.paint_error
        tag = argv[argv.index("--tag") + 1]
        for i in after(argv, "--only"):
            Image.new("RGB", (8, 8), "gray").save(Path(argv[0]) / "views" / i / f"render_{tag}.png")
            for seed in (0, 1) if "--keep-seeds" in argv else ():
                Image.new("RGB", (8, 8), "gray").save(Path(argv[0]) / "views" / i / f"render_{tag}_s{seed}.png")

    def roof_job(self, brief_path, ingest, read):
        self.log("roof", str(brief_path))
        if not self.roof_plan:
            return None
        job = Path(read) / "jobs" / "roof.md"
        put(job, "job")
        return job

    def sections_job(self, brief_path, ingest, read):
        self.log("sections", str(brief_path))
        if not self.section_sheets:
            return None
        job = Path(read) / "jobs" / "sections.md"
        put(job, "job")
        return job

    def ground_job(self, brief_path, ingest, read):
        self.log("ground", str(brief_path))
        if not self.ground_sheets:
            return None
        job = Path(read) / "jobs" / "ground.md"
        put(job, "job")
        return job

    def details_job(self, brief_path, ingest, read):
        self.log("details", str(brief_path))
        if not self.detail_sheets:
            return None
        job = Path(read) / "jobs" / "details.md"
        put(job, "job")
        return job

    def planfix_jobs(self, check, ingest, inspect, read, notes=None):
        self.log("planfix-jobs", str(notes))
        out = []
        for s in self.planfix_sheets:
            put(Path(read) / "jobs" / f"planfix_{s}.md", "job")
            out.append((Path(read) / "jobs" / f"planfix_{s}.md", Path(read) / f"planfix_{s}.json"))
        return out

    def furniture_job(self, brief_path, ingest, read, rooms_dir, chosen):
        self.log("furniture", str(brief_path))
        put(Path(read) / "furniture_candidates.json", json.dumps({"rooms": {r: {"candidates": []} for r in chosen}}))
        job = Path(read) / "jobs" / "furniture.md"
        put(job, "job")
        return job

    def pick_job(self, build, check, ingest, rooms_dir, kind, out_job, answer, tag):
        self.log("pick-job", kind)
        if not list(Path(build).glob(f"views/*/render_{tag}_s*.png")):
            return None
        put(out_job, f"job, answer: {answer}")
        return Path(out_job)

    def pick_apply(self, build, answer, tag):
        self.log("pick-apply", tag)
        return []

    def pod(self, argv):
        argv = [str(a) for a in argv]
        self.log("pod", *argv)
        pod_json = self.root / "out" / "pod.json"
        if argv[0] == "up":
            put(pod_json)
        elif argv[0] == "down":
            pod_json.unlink(missing_ok=True)
        return 1 if argv[0] in self.fail else 0

    def write_job(self, brief_path, build, ingest, read, out):
        self.log("rooms", str(brief_path))
        if not any(c["kind"] == "interior" for c in json.loads((Path(build) / "cameras.json").read_text())):
            return None
        job = Path(read) / "jobs" / "room_words.md"
        put(job, "job")
        return job

    def ai(self, job, role):
        self.log("AI", role, Path(job).name)
        read = Path(job).parent.parent
        if job.name == "room_words.md":
            cams = json.loads((read.parent / "build" / "cameras.json").read_text())
            put(read / "room_words.json", json.dumps({"views": {c["id"]: {"words": "x"} for c in cams if c["kind"] == "interior"}}))
            return
        if job.name == "roof.md":
            put(read / "roof_planes.json")
            return
        if job.name == "plans.md":
            put(read / "plan_look.json")
            return
        if job.name in ("extras.md", "structure.md", "sections.md", "section_fixes.md", "ground.md", "details.md"):
            put(read / job.name.replace(".md", ".json"))
            return
        if job.name == "furniture.md":
            rooms_ = json.loads((read / "furniture_candidates.json").read_text())["rooms"]
            put(read / "furniture.json", json.dumps({"rooms": {r: {"items": []} for r in rooms_}}))
            return
        if job.name.startswith("pick_"):
            put(read / (job.stem + ".json"), json.dumps({"views": {}}))
            return
        for row in json.loads((read / "jobs" / "jobs.json").read_text())["jobs"]:
            if row["file"] == str(job):
                for o in row["outputs"]:
                    put(o)


@pytest.fixture
def make(tmp_path, monkeypatch):
    def make(*names, sides=False, **kw):
        f = Fake(tmp_path, sides, **kw)
        for n in names:
            put(tmp_path / "golden" / n / f"{n}.dwg", "dwg")
        monkeypatch.setattr(run, "call", f.call)
        monkeypatch.setattr(run, "pod", f.pod)
        monkeypatch.setattr(run, "POD_SCRIPT", tmp_path / "scripts" / "pod.py")        # the repository's out/pod.json is tmp_path/out/pod.json
        monkeypatch.setattr(rooms, "write_job", f.write_job)
        monkeypatch.setattr(furniture, "write_job", f.furniture_job)
        monkeypatch.setattr(roof, "write_job", f.roof_job)
        monkeypatch.setattr(sections, "write_job", f.sections_job)
        monkeypatch.setattr(ground, "write_job", f.ground_job)
        monkeypatch.setattr(details, "write_job", f.details_job)
        monkeypatch.setattr(plan_look, "planfix_jobs", f.planfix_jobs)
        monkeypatch.setattr(pick, "write_job", f.pick_job)
        monkeypatch.setattr(pick, "apply", f.pick_apply)
        monkeypatch.setattr(run, "AI", None)
        if sides:                                          # the real sheets stage needs real elevations: a stand-in writes the files
            monkeypatch.setattr(run, "s_sheets", lambda p: [put(f) for f in run._sheet_files(p)])
        return f
    return make


def go(root, *names, **kw):
    return run.run_projects(list(names), root, **kw)


def pod_up(root):
    put(Path(root) / "out" / "pod.json")


def steps(f):
    return [e[:2] if e[0] in ("check", "inspect", "ingest") and e[1] in ("packets", "apply", "overlay", "apply-complete", "elevations", "job", "gate", "roof-gate", "structure-job", "structure-gate", "sections", "sections-job", "sections-gate", "plans", "plans-job", "plans-merge", "drawn", "resheet") else e[:1] for e in f.events if e[0] != "AI"]


def test_the_stages_run_in_order_with_an_ai(tmp_path, make, monkeypatch):
    f = make("p1", sides=True, plan_sheets=True)
    monkeypatch.setattr(run, "AI", f.ai)
    pod_up(tmp_path)
    assert go(tmp_path, "p1") == 0
    s = steps(f)
    first = lambda *k: s.index(k)                                              # noqa: E731
    order = [("ingest",), ("read",), ("ingest", "resheet"), ("check",), ("check", "packets"), ("check", "apply"), ("check", "overlay"),
             ("check", "apply-complete"), ("build",), ("inspect", "elevations"), ("inspect", "job"), ("inspect", "gate"), ("inspect", "structure-job"),
             ("inspect", "structure-gate"), ("inspect", "plans"), ("inspect", "plans-job"), ("inspect", "plans-merge"), ("inspect", "gate"),
             ("build",), ("inspect", "drawn"), ("rooms",), ("paint",)]
    pos, at = [], 0
    for k in order:
        at = s.index(k, at)
        pos.append(at)
        at += 1
    assert pos == sorted(set(pos))
    assert [e[2] for e in f.events if e[:2] == ("AI", "inspector")] == ["extras.md", "structure.md", "plans.md", "pick_exterior.md", "pick_interior.md"]
    assert ("AI", "reader", "furniture.md") in f.events and f.kinds("pick-apply")
    assert {e[1] for e in f.events if e[0] == "AI"} == {"reader", "inspector"}
    assert len(f.calls("check", "packets")) == 2 and len(f.calls("paint")) == 2           # two rounds (the second finds none); outdoors and indoors
    assert (tmp_path / "results/run/p1/p1_exterior.png").is_file()
    assert (tmp_path / "results/run/p1/p1.blend").is_file() and (tmp_path / "results/run/p1/p1.glb").is_file()   # the 3D model
    assert [e for e in f.calls("build") if "--blend" in e]
    p = run.Project(tmp_path, "p1")
    assert all(p.stages[s]["state"] == "done" for s in run.STAGES)
    n = len(f.events)
    assert go(tmp_path, "p1") == 0 and len(f.events) == n                     # run again: nothing to do, nothing called
    assert not list((tmp_path / "out").glob("p1+*"))                          # one building: no sibling


def test_stops_at_the_first_ai_stage_and_goes_on_when_the_answer_is_there(tmp_path, make, capsys):
    f = make("p1")
    assert go(tmp_path, "p1") == run.EXIT_WAITING
    out = capsys.readouterr().out.splitlines()
    job = tmp_path / "out/p1/read/jobs/01_set.md"
    assert f"reader {job}" in out and "p1: waiting at read_set" in out
    assert [e[0] for e in f.events] == ["ingest", "read"]
    assert run.Project(tmp_path, "p1").stages["read_set"]["state"] == "waiting"
    put(tmp_path / "out/p1/read/set.json")                                    # the reader answers
    assert go(tmp_path, "p1") == run.EXIT_WAITING
    out = capsys.readouterr().out.splitlines()
    assert f"reader {tmp_path / 'out/p1/read/jobs/plan_S1.md'}" in out and f"reader {tmp_path / 'out/p1/read/jobs/vertical.md'}" in out
    assert len(f.calls("ingest")) == 2 and len(f.calls("ingest", "resheet")) == 1      # ingest was not run again
    assert run.Project(tmp_path, "p1").stages["resheet"]["state"] == "done"


def test_ai_is_called_instead_of_waiting(tmp_path, make, monkeypatch):
    f = make("p1")
    monkeypatch.setattr(run, "AI", f.ai)
    pod_up(tmp_path)
    assert go(tmp_path, "p1", until="read_sheets") == 0
    assert [e[1:] for e in f.events if e[0] == "AI"] == [("reader", "01_set.md"), ("reader", "plan_S1.md"), ("reader", "vertical.md")]


def test_until_stops_after_the_stage(tmp_path, make, monkeypatch):
    f = make("p1")
    monkeypatch.setattr(run, "AI", f.ai)
    assert go(tmp_path, "p1", until="check") == 0
    assert f.calls("check") and not f.calls("build") and not f.kinds("pod")
    st = run.Project(tmp_path, "p1").stages
    assert st["check"]["state"] == "done" and "second_look" not in st


def test_redo_forgets_the_stage_and_the_later_ones(tmp_path, make, monkeypatch):
    f = make("p1")
    monkeypatch.setattr(run, "AI", f.ai)
    pod_up(tmp_path)
    assert go(tmp_path, "p1") == 0
    f.events.clear()
    assert go(tmp_path, "p1", redo="model") == 0
    assert f.calls("build") and f.calls("paint") and not f.calls("ingest")
    # the reader's furniture answer still holds, and the room words too (no camera moved); the pictures are new: the picks are asked again
    assert [e[1:] for e in f.kinds("AI")] == [("inspector", "pick_exterior.md"), ("inspector", "pick_interior.md")]
    assert [e[1] for e in f.events if e[0] == "build"][0].endswith("brief.json")
    f.events.clear()
    assert go(tmp_path, "p1", redo="check") == 0
    assert f.calls("check") and f.calls("build") and not f.calls("ingest")


def test_all_rooms_go_after_one_interior_flag(tmp_path, make, monkeypatch):
    f = make("p1")
    monkeypatch.setattr(run, "AI", f.ai)
    pod_up(tmp_path)
    go(tmp_path, "p1", until="views")
    views = [e for e in f.calls("build") if "--prisms-only" not in e and "--blend" not in e]
    assert len(views) == 1
    e = views[0]
    assert e.count("--interior") == 1 and "--exterior" in e
    assert e[e.index("--interior") + 1:] == ("G/r1", "G/r2")


def test_status_has_one_line_per_stage(tmp_path, make, capsys):
    make("p1")
    go(tmp_path, "p1")
    capsys.readouterr()
    assert run.main(["status", "p1", "--root", str(tmp_path)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [ln.split()[1] for ln in lines] == run.STAGES
    assert lines[0].split()[2] == "done" and lines[1].split()[2] == "waiting"
    assert "waits for: reader" in lines[1] and "set.json" in lines[1]
    assert lines[2].split()[2] == "todo"
    put(tmp_path / "out/p1/read/set.json")
    run.main(["status", "p1", "--root", str(tmp_path)])
    assert capsys.readouterr().out.splitlines()[1].split()[2] == "done"


def test_two_projects_share_one_pod(tmp_path, make, monkeypatch):
    f = make("p1", "p2")
    monkeypatch.setattr(run, "AI", f.ai)
    assert go(tmp_path, "p1", "p2", use_pod=True, max_minutes=30, max_usd=2, min_vram=24) == 0
    pods = [e[1] for e in f.kinds("pod")]
    assert pods == ["up", "deploy", "down"]
    up = next(e for e in f.kinds("pod") if e[1] == "up")
    assert up[up.index("--max-minutes") + 1:up.index("--max-minutes") + 2] == ("30",) and "--min-vram" in up
    i_up, i_down = f.events.index(up), f.events.index(("pod", "down"))
    assert len([e for e in f.kinds("rooms")]) == 2 and all(f.events.index(e) < i_up for e in f.kinds("rooms"))
    paints = [i for i, e in enumerate(f.events) if e[0] == "paint"]
    assert len(paints) == 4 and all(i_up < i < i_down for i in paints)
    tags = [f.events[i][f.events[i].index("--tag") + 1] for i in paints]
    assert tags == [run.EXT_TAG, run.EXT_TAG, run.INT_TAG, run.INT_TAG]         # every exterior first: the server swaps its model once
    f.events.clear()                                                             # a forced repaint keeps that order and paints nothing twice
    assert go(tmp_path, "p1", "p2", redo="paint", use_pod=True) == 0
    tags = [e[e.index("--tag") + 1] for e in f.events if e[0] == "paint"]
    assert tags == [run.EXT_TAG, run.EXT_TAG, run.INT_TAG, run.INT_TAG]
    assert not (tmp_path / "out" / "pod.json").exists()
    for n in ("p1", "p2"):
        assert (tmp_path / f"results/run/{n}/{n}_exterior.png").is_file() and (tmp_path / f"results/run/{n}/{n}_interior_r_r1.png").is_file()
        assert run.Project(tmp_path, n).stages["paint"]["state"] == "done" and "pod_minutes" in run.Project(tmp_path, n).stages["paint"]


def test_pod_goes_down_when_painting_raises(tmp_path, make, monkeypatch):
    f = make("p1", "p2")
    monkeypatch.setattr(run, "AI", f.ai)
    f.paint_error = RuntimeError("the pod fell over")
    assert go(tmp_path, "p1", "p2", use_pod=True) == run.EXIT_FAILED
    assert [e[1] for e in f.kinds("pod")] == ["up", "deploy", "down"]
    st = run.Project(tmp_path, "p1").stages
    assert st["paint"]["state"] == "failed" and "fell over" in st["paint"]["error"] and "sheets" not in st
    f.paint_error = KeyboardInterrupt()                                       # even an interrupt ends the pod
    with pytest.raises(KeyboardInterrupt):
        go(tmp_path, "p1", "p2", use_pod=True)
    assert [e[1] for e in f.kinds("pod")][-3:] == ["up", "deploy", "down"]


def test_painting_without_a_pod_says_so(tmp_path, make, monkeypatch, capsys):
    f = make("p1")
    monkeypatch.setattr(run, "AI", f.ai)
    assert go(tmp_path, "p1") == run.EXIT_POD
    assert "needs a pod" in capsys.readouterr().out
    assert not f.kinds("pod") and not f.calls("paint")
    assert "paint" not in run.Project(tmp_path, "p1").stages or run.Project(tmp_path, "p1").stages["paint"].get("state") != "done"


def test_an_existing_pod_is_used_and_left_up(tmp_path, make, monkeypatch):
    f = make("p1")
    monkeypatch.setattr(run, "AI", f.ai)
    pod_up(tmp_path)
    assert go(tmp_path, "p1") == 0
    assert not f.kinds("pod") and (tmp_path / "out" / "pod.json").is_file()
    assert all("--pod" in e and e[e.index("--pod") + 1] == str(tmp_path / "out" / "pod.json") for e in f.calls("paint"))
    ext = next(e for e in f.calls("paint") if "zdrawn" in e)
    assert ext[ext.index("--only") + 1:] == ("ext_front", "ext_street_l")


def test_a_failed_stage_is_reported_and_the_other_project_goes_on(tmp_path, make, monkeypatch):
    f = make("p1", "p2")
    monkeypatch.setattr(run, "AI", f.ai)
    (tmp_path / "golden/p1/p1.dwg").unlink()
    assert go(tmp_path, "p1", "p2", until="check") == run.EXIT_FAILED
    assert run.Project(tmp_path, "p1").stages["ingest"]["state"] == "failed"
    assert run.Project(tmp_path, "p2").stages["check"]["state"] == "done"


def test_the_sheets_of_a_project_without_elevations(tmp_path, make):
    make("p1")
    p = run.Project(tmp_path, "p1")
    put(p.brief_file, json.dumps(brief(False)))
    for i, k in (("ext_front", "exterior"), ("ext_street_l", "exterior"), ("r_r1_a", "interior"), ("r_r1_b", "interior")):
        (p.build / "views" / i).mkdir(parents=True)
        Image.new("RGB", (30, 20), "gray").save(p.build / "views" / i / "render_zdrawn.png" if k == "exterior" else p.build / "views" / i / "render_qwords.png")
    put(p.build / "cameras.json", json.dumps([{"id": "ext_front", "kind": "exterior"}, {"id": "ext_street_l", "kind": "exterior"},
                                              {"id": "r_r1_a", "kind": "interior"}, {"id": "r_r1_b", "kind": "interior"}]))
    put(p.build / "model.blend", "blend")
    put(p.build / "model.glb", "glb")
    assert not run.PROOF["sheets"](p)
    run.s_sheets(p)
    assert sorted(f.name for f in p.results.iterdir()) == ["p1.blend", "p1.glb", "p1_exterior.png", "p1_interior_r_r1.png"]
    assert run.PROOF["sheets"](p)


# ---------------------------------------------------------------- the four review items

def readers_only(f, monkeypatch):
    monkeypatch.setattr(run, "AI", lambda job, role: f.ai(job, role) if role != "inspector" else None)


def test_the_extras_job_names_the_answer_the_stage_waits_for(tmp_path, make, monkeypatch):
    f = make("p1", sides=True)
    readers_only(f, monkeypatch)
    assert go(tmp_path, "p1", until="extras") == run.EXIT_WAITING
    p = run.Project(tmp_path, "p1")
    job = next(e for e in f.calls("inspect", "job"))
    assert job[job.index("--answer") + 1] == str(p.read / "extras.json")
    assert str((p.read / "extras.json").resolve()) in (p.read / "jobs" / "extras.md").read_text()
    put(p.read / "extras.json")                                                   # the answer where the job says
    assert go(tmp_path, "p1", until="extras") == 0
    assert run.Project(tmp_path, "p1").stages["extras"]["state"] == "done"
    assert len(f.calls("inspect", "job")) == 1


def test_an_extras_job_with_another_answer_path_is_written_again(tmp_path, make, monkeypatch):
    f = make("p1", sides=True)
    readers_only(f, monkeypatch)
    p = run.Project(tmp_path, "p1")
    put(p.read / "jobs" / "extras.md", "the answer goes to /elsewhere/extras.json")
    go(tmp_path, "p1", until="extras")
    assert len(f.calls("inspect", "job")) == 1 and str((p.read / "extras.json").resolve()) in (p.read / "jobs" / "extras.md").read_text()


def test_the_pod_file_is_the_repositorys_and_down_needs_a_successful_up(tmp_path, make, monkeypatch):
    f = make("p1")
    monkeypatch.setattr(run, "AI", f.ai)
    other = tmp_path / "elsewhere"
    put(other / "golden" / "p1" / "p1.dwg", "dwg")
    pod_up(tmp_path)                                                              # a pod the repository has, not this root
    assert go(other, "p1") == 0
    assert not f.kinds("pod") and (tmp_path / "out" / "pod.json").is_file()      # used, not taken down
    assert all(e[e.index("--pod") + 1] == str(tmp_path / "out" / "pod.json") for e in f.calls("paint"))
    assert not (other / "out" / "pod.json").exists()
    # up fails: nothing is taken down
    (tmp_path / "out" / "pod.json").unlink()
    f.fail, f.events = {"up"}, []
    run.Project(other, "p1").forget("paint")
    assert go(other, "p1", use_pod=True) == run.EXIT_FAILED
    assert [e[1] for e in f.kinds("pod")] == ["up"]


def test_a_failed_down_is_reported_with_exit_code_1(tmp_path, make, monkeypatch, capsys):
    f = make("p1")
    monkeypatch.setattr(run, "AI", f.ai)
    f.fail = {"down"}
    assert go(tmp_path, "p1", use_pod=True) == run.EXIT_FAILED
    assert "the pod is still up: run python3 scripts/pod.py down" in capsys.readouterr().out
    assert [e[1] for e in f.kinds("pod")] == ["up", "deploy", "down"]


def test_room_words_that_miss_a_view_make_the_stage_wait_again(tmp_path, make, monkeypatch):
    f = make("p1")
    monkeypatch.setattr(run, "AI", f.ai)
    pod_up(tmp_path)
    assert go(tmp_path, "p1", until="room_words") == 0
    p = run.Project(tmp_path, "p1")
    ids = [c["id"] for c in p.cameras() if c["kind"] == "interior"]
    assert len(ids) >= 2
    put(p.read / "room_words.json", json.dumps({"views": {i: {"words": "x"} for i in ids}}))
    assert run.PROOF["room_words"](p)
    put(p.read / "room_words.json", json.dumps({"views": {i: {"words": "x"} for i in ids[1:]}}))
    assert not run.PROOF["room_words"](p) and run.words_missing(p) == ids[:1]
    monkeypatch.setattr(run, "AI", None)
    p.forget("room_words")
    n = len(f.kinds("rooms"))
    assert go(tmp_path, "p1", until="room_words") == run.EXIT_WAITING
    assert len(f.kinds("rooms")) == n + 1 and not (p.read / "room_words.json").exists()
    put(p.read / "room_words.json", json.dumps({"views": {i: {"words": "x"} for i in ids}}))
    assert go(tmp_path, "p1", until="room_words") == 0


def test_a_render_older_than_its_clay_picture_is_painted_again(tmp_path, make):
    make("p1")
    p = run.Project(tmp_path, "p1")
    for i, k, tag in (("ext_front", "exterior", "zdrawn"), ("r_r1_a", "interior", "qwords")):
        (p.build / "views" / i).mkdir(parents=True)
        Image.new("L", (8, 8), 120).save(p.build / "views" / i / "clay.png")
        Image.new("RGB", (8, 8), "gray").save(p.build / "views" / i / f"render_{tag}.png")
    put(p.build / "cameras.json", json.dumps([{"id": "ext_front", "kind": "exterior"}, {"id": "r_r1_a", "kind": "interior"}]))
    now = (p.build / "views" / "ext_front" / "clay.png").stat().st_mtime
    assert run.paint_todo(p) == ([], [])
    import os
    os.utime(p.build / "views" / "r_r1_a" / "clay.png", (now + 100, now + 100))     # the clay picture is newer than its render
    assert run.paint_todo(p) == ([], ["r_r1_a"])
    assert not run.PROOF["paint"](p)


def test_the_structure_stage_waits_for_the_inspector_then_gates_and_builds_again(tmp_path, make, monkeypatch):
    f = make("p1", sides=True)
    readers_only(f, monkeypatch)
    p = run.Project(tmp_path, "p1")
    assert go(tmp_path, "p1", until="extras") == run.EXIT_WAITING
    put(p.read / "extras.json")
    assert go(tmp_path, "p1", until="structure") == run.EXIT_WAITING
    job = p.read / "jobs" / "structure.md"
    assert str((p.read / "structure.json").resolve()) in job.read_text() and not f.calls("inspect", "structure-gate")
    builds = len(f.calls("build"))
    put(p.read / "structure.json")
    assert go(tmp_path, "p1", until="structure") == 0
    assert run.Project(tmp_path, "p1").stages["structure"]["state"] == "done"
    assert len(f.calls("inspect", "structure-gate")) == 1 and len(f.calls("build")) >= builds + 2    # built with the fixes, and again after the gate


def test_the_roof_stage_asks_a_reader_for_the_planes_and_gates_them(tmp_path, make, monkeypatch):
    f = make("p1", sides=True, roof_plan=True)
    readers_only(f, monkeypatch)
    monkeypatch.setattr(run, "AI", lambda job, role: f.ai(job, role) if Path(job).name != "roof.md" and role != "inspector" else None)
    p = run.Project(tmp_path, "p1")
    assert go(tmp_path, "p1", until="roof") == run.EXIT_WAITING
    assert run.Project(tmp_path, "p1").stages["roof"]["waiting_for"][0]["role"] == "reader" and not f.calls("inspect", "roof-gate")
    put(p.read / "roof_planes.json")
    assert go(tmp_path, "p1", until="roof") == 0
    assert len(f.calls("inspect", "roof-gate")) == 1 and run.Project(tmp_path, "p1").stages["roof"]["state"] == "done"


def test_the_section_stages_cut_the_model_then_gate_the_inspectors_fixes(tmp_path, make, monkeypatch):
    f = make("p1", sides=True, section_sheets=True)
    readers_only(f, monkeypatch)
    monkeypatch.setattr(run, "AI", lambda job, role: f.ai(job, role) if Path(job).name not in ("sections.md", "section_fixes.md") else None)
    p = run.Project(tmp_path, "p1")
    assert go(tmp_path, "p1", until="sections") == run.EXIT_WAITING
    assert p.read / "jobs" / "sections.md" == Path(run.Project(tmp_path, "p1").stages["sections"]["waiting_for"][0]["job"])
    assert not f.calls("inspect", "sections")
    put(p.read / "sections.json")                                          # the reader's cut lines
    assert go(tmp_path, "p1", until="sections") == 0
    assert f.calls("inspect", "sections") and (p.inspect / "sections.json").is_file() and run.PROOF["model"](p)
    assert go(tmp_path, "p1", until="section_fixes") == run.EXIT_WAITING
    job = p.read / "jobs" / "section_fixes.md"
    assert str((p.read / "section_fixes.json").resolve()) in job.read_text() and not f.calls("inspect", "sections-gate")
    st = run.Project(tmp_path, "p1").stages["section_fixes"]["waiting_for"][0]
    assert st["role"] == "inspector" and st["outputs"] == [str(p.read / "section_fixes.json")]
    builds, cuts = len(f.calls("build")), len(f.calls("inspect", "sections"))
    put(p.read / "section_fixes.json")
    assert go(tmp_path, "p1", until="section_fixes") == 0
    assert run.Project(tmp_path, "p1").stages["section_fixes"]["state"] == "done" and len(f.calls("inspect", "sections-gate")) == 1
    assert len(f.calls("build")) >= builds + 2 and len(f.calls("inspect", "sections")) >= cuts + 2   # cut with the fixes, and again after the gate
    s = steps(f)
    assert s.index(("inspect", "sections-gate")) > s.index(("inspect", "structure-gate"))
    put(p.read / "section_fixes_gate.json")                                 # a gate file newer than the brief: the check is not done
    later = time.time() + 5
    import os
    os.utime(p.read / "section_fixes_gate.json", (later, later))
    assert not run.PROOF["check"](p)


def test_a_set_without_section_sheets_passes_both_section_stages(tmp_path, make, monkeypatch):
    f = make("p1", sides=True)
    readers_only(f, monkeypatch)
    put(tmp_path / "out/p1/read/extras.json")
    put(tmp_path / "out/p1/read/structure.json")
    assert go(tmp_path, "p1", until="section_fixes") == 0
    st = run.Project(tmp_path, "p1").stages
    assert st["sections"]["note"] == "no section sheet" and "no section in the brief" in st["section_fixes"]["note"]
    assert not f.calls("inspect", "sections") and not f.calls("inspect", "sections-job")


def test_a_set_without_a_roof_plan_passes_the_roof_stage(tmp_path, make, monkeypatch):
    f = make("p1", sides=True)
    readers_only(f, monkeypatch)
    assert go(tmp_path, "p1", until="roof") == 0
    assert "no roof plan" in run.Project(tmp_path, "p1").stages["roof"]["note"] and not f.calls("inspect", "roof-gate")


def test_room_words_stand_when_the_views_are_made_again_and_no_camera_moved(tmp_path, make, monkeypatch):
    f = make("p1")
    monkeypatch.setattr(run, "AI", f.ai)
    assert go(tmp_path, "p1", until="room_words") == 0
    p = run.Project(tmp_path, "p1")
    asked = len([e for e in f.events if e[:2] == ("AI", "reader") and e[2] == "room_words.md"])
    assert asked == 1 and (p.read / run.WORDS_CAMS).is_file()
    time.sleep(0.02)
    cams = p.build / "cameras.json"
    cams.write_text(cams.read_text())                                             # the same cameras, written again (the views were redone)
    assert not run.words_missing(run.Project(tmp_path, "p1"))
    moved = json.loads(cams.read_text())
    for c in moved:
        if c["kind"] == "interior":
            c["position"] = [9.0, 9.0, 1.5]
    time.sleep(0.02)
    cams.write_text(json.dumps(moved))
    assert run.words_missing(run.Project(tmp_path, "p1")) == [c["id"] for c in moved if c["kind"] == "interior"]


def test_the_ground_stage_asks_a_reader_for_the_ground_then_checks(tmp_path, make, monkeypatch):
    f = make("p1", sides=True, ground_sheets=True)
    readers_only(f, monkeypatch)
    monkeypatch.setattr(run, "AI", lambda job, role: f.ai(job, role) if Path(job).name != "ground.md" else None)
    p = run.Project(tmp_path, "p1")
    assert go(tmp_path, "p1", until="ground") == run.EXIT_WAITING
    st = run.Project(tmp_path, "p1").stages["ground"]["waiting_for"][0]
    assert st["job"] == str(p.read / "jobs" / "ground.md") and st["outputs"] == [str(p.read / "ground.json")]
    checks = len([e for e in f.calls("check") if e[1] not in ("packets", "apply", "overlay", "apply-complete")])
    put(p.read / "ground.json")
    assert go(tmp_path, "p1", until="ground") == 0
    assert len([e for e in f.calls("check") if e[1] not in ("packets", "apply", "overlay", "apply-complete")]) > checks     # the check puts the points in
    assert run.Project(tmp_path, "p1").stages["ground"]["state"] == "done"
    s = steps(f)
    assert s.index(("ground",)) > s.index(("check", "apply-complete")) and not f.calls("build")
    assert run.STAGES.index("ground") == run.STAGES.index("whole_plan") + 1


def test_a_set_without_site_section_or_elevation_sheets_passes_the_ground_stage(tmp_path, make, monkeypatch):
    f = make("p1", sides=True)
    readers_only(f, monkeypatch)
    assert go(tmp_path, "p1", until="ground") == 0
    assert run.Project(tmp_path, "p1").stages["ground"]["note"] == "no site, section or elevation sheet"


def test_the_details_stage_asks_a_reader_for_the_detail_sheets_then_checks(tmp_path, make, monkeypatch):
    f = make("p1", sides=True, detail_sheets=True)
    readers_only(f, monkeypatch)
    monkeypatch.setattr(run, "AI", lambda job, role: f.ai(job, role) if Path(job).name != "details.md" else None)
    p = run.Project(tmp_path, "p1")
    assert go(tmp_path, "p1", until="details") == run.EXIT_WAITING
    st = run.Project(tmp_path, "p1").stages["details"]["waiting_for"][0]
    assert st["job"] == str(p.read / "jobs" / "details.md") and st["outputs"] == [str(p.read / "details.json")] and st["role"] == "reader"
    checks = len([e for e in f.calls("check") if e[1] not in ("packets", "apply", "overlay", "apply-complete")])
    put(p.read / "details.json")
    assert go(tmp_path, "p1", until="details") == 0
    assert len([e for e in f.calls("check") if e[1] not in ("packets", "apply", "overlay", "apply-complete")]) > checks     # the check puts the facts in
    assert run.Project(tmp_path, "p1").stages["details"]["state"] == "done"
    s = steps(f)
    assert s.index(("details",)) > s.index(("ground",)) and not f.calls("build")
    assert run.STAGES.index("details") == run.STAGES.index("ground") + 1 == run.STAGES.index("model") - 1


def test_a_set_without_other_sheets_passes_the_details_stage(tmp_path, make, monkeypatch):
    f = make("p1", sides=True)
    readers_only(f, monkeypatch)
    assert go(tmp_path, "p1", until="details") == 0
    assert run.Project(tmp_path, "p1").stages["details"]["note"] == 'no sheet of the role "other"'


def test_the_plans_stage_waits_for_the_inspector_then_merges_gates_and_builds(tmp_path, make, monkeypatch):
    f = make("p1", sides=True, plan_sheets=True)
    readers_only(f, monkeypatch)
    p = run.Project(tmp_path, "p1")
    for name in ("extras", "structure"):
        put(p.read / f"{name}.json")
    assert go(tmp_path, "p1", until="plans") == run.EXIT_WAITING
    st = run.Project(tmp_path, "p1").stages["plans"]["waiting_for"][0]
    assert st["role"] == "inspector" and st["job"] == str(p.read / "jobs" / "plans.md") and st["outputs"] == [str(p.read / "plan_look.json")]
    assert str((p.read / "plan_look.json").resolve()) in (p.read / "jobs" / "plans.md").read_text() and not f.calls("inspect", "plans-merge")
    assert len(f.calls("inspect", "plans")) == 1
    f.events.clear()
    put(p.read / "plan_look.json")                                              # the inspector answers
    assert go(tmp_path, "p1", until="plans") == 0
    s = steps(f)
    assert not f.calls("inspect", "plans-job")                                 # the job still holds (a new answer makes the check run again first)
    at = s.index(("inspect", "plans-merge"))
    assert s[at:] == [("inspect", "plans-merge"), ("check",), ("build",), ("inspect", "elevations"), ("inspect", "gate"), ("check",), ("build",),
                      ("inspect", "elevations")]
    assert f.calls("inspect", "plans-merge")[0][2] == str(p.read) and run.Project(tmp_path, "p1").stages["plans"]["state"] == "done"
    assert run.STAGES.index("plans") == run.STAGES.index("section_fixes") + 1 == run.STAGES.index("furniture") - 1
    f.events.clear()
    assert go(tmp_path, "p1", until="plans", redo="plans") == 0                  # --redo plans: the model is new, cut again, merged again
    s = steps(f)
    assert s[0] == ("inspect", "plans") and ("inspect", "plans-merge") in s and ("inspect", "gate") in s and not f.calls("inspect", "plans-job")


def test_a_set_without_a_plan_picture_passes_the_plans_stage(tmp_path, make, monkeypatch):
    f = make("p1", sides=True)
    readers_only(f, monkeypatch)
    for name in ("extras", "structure"):
        put(tmp_path / "out/p1/read" / f"{name}.json")
    assert go(tmp_path, "p1", until="plans") == 0
    assert "no plan sheet" in run.Project(tmp_path, "p1").stages["plans"]["note"]
    assert f.calls("inspect", "plans") and not f.calls("inspect", "plans-job") and not f.calls("inspect", "plans-merge")


def no_planfix_answers(f, monkeypatch):
    """Every job but the planfix is answered."""
    monkeypatch.setattr(run, "AI", lambda job, role: f.ai(job, role) if not Path(job).name.startswith("planfix_") else None)


def test_a_reading_fault_outside_goes_to_the_reader_then_the_run_goes_again_from_check_once(tmp_path, make, monkeypatch):
    f = make("p1", sides=True, plan_sheets=True, planfix_sheets=["S1"])
    no_planfix_answers(f, monkeypatch)
    p = run.Project(tmp_path, "p1")
    assert go(tmp_path, "p1", until="plans") == run.EXIT_WAITING
    st = run.Project(tmp_path, "p1").stages["plans"]
    assert st["state"] == "waiting" and st["waiting_for"] == [{"job": str(p.read / "jobs" / "planfix_S1.md"), "role": "reader",
                                                              "outputs": [str(p.read / "planfix_S1.json")]}]
    assert not f.calls("inspect", "plans-merge") and len(f.kinds("planfix-jobs")) == 1
    f.events.clear()
    put(p.read / "planfix_S1.json", json.dumps({"sheet": "S1", "changed": [{"what": "outline", "id": None, "why": "a recessed porch"}], "kept": []}))
    assert go(tmp_path, "p1", until="plans") == 0
    s = steps(f)
    merge = s.index(("inspect", "plans-merge"))
    assert len(f.kinds("planfix-jobs")) == 1 and not f.calls("inspect", "plans-job")          # asked once; the look is not asked again
    assert not [e for e in f.kinds("AI") if e[2] in ("plans.md", "planfix_S1.md")]
    fix = s.index(("planfix-jobs",))                       # (a look newer than the brief makes the check run first, as before)
    assert s[fix + 1] == ("check",) and fix < merge                                             # from check on again
    assert ("inspect", "gate") in s[fix:merge] and s[fix:].count(("inspect", "plans")) == 1 and s.index(("inspect", "plans"), fix) < merge
    q = run.Project(tmp_path, "p1")
    assert q.stages["plans"]["state"] == "done" and "S1" in q.stages["plans"]["note"] and q.marks["planfix_look"]
    assert all(q.stages[x]["state"] == "done" for x in run.STAGES[run.STAGES.index("check"):run.STAGES.index("plans") + 1] if x in q.stages)
    rounds = [e[e.index("--out") + 1] for e in f.events if e[:2] == ("check", "packets")]      # the second look asks again in new rounds
    assert rounds == [str(p.second / "planfix1" / f"r{k}") for k in (1, 2)] and q.marks["planfixes"] == 1
    assert ("check", "apply", str(p.read), str(p.second / "planfix1" / "r1")) in f.events
    assert json.loads((p.dir / "run.json").read_text())["marks"]["planfix_look"] == (p.read / "plan_look.json").stat().st_mtime_ns
    n = len(f.events)
    assert go(tmp_path, "p1", until="plans") == 0 and len(f.events) == n                       # run again: nothing to do
    f.events.clear()
    assert go(tmp_path, "p1", until="plans", redo="plans") == 0                                 # the same look: no planfix again
    assert not f.kinds("planfix-jobs") and ("inspect", "plans-merge") in steps(f)


def test_a_planfix_that_changes_nothing_goes_straight_on(tmp_path, make, monkeypatch):
    f = make("p1", sides=True, plan_sheets=True, planfix_sheets=["S1", "S2"])
    no_planfix_answers(f, monkeypatch)
    p = run.Project(tmp_path, "p1")
    assert go(tmp_path, "p1", until="plans") == run.EXIT_WAITING
    assert [w["job"] for w in run.Project(tmp_path, "p1").stages["plans"]["waiting_for"]] == [str(p.read / "jobs" / f"planfix_{s}.md") for s in ("S1", "S2")]
    for s in ("S1", "S2"):
        put(p.read / f"planfix_{s}.json", json.dumps({"sheet": s, "changed": [], "kept": [{"difference": "x", "why": "the sheet agrees"}]}))
    f.events.clear()
    assert go(tmp_path, "p1", until="plans") == 0
    s = steps(f)
    fix = s.index(("planfix-jobs",))
    assert s[fix + 1] == ("inspect", "plans-merge") and s.count(("planfix-jobs",)) == 1
    assert "marks" not in json.loads((p.dir / "run.json").read_text())
    assert "note" not in run.Project(tmp_path, "p1").stages["plans"]


def test_a_planfix_answer_older_than_the_look_is_put_aside(tmp_path, make, monkeypatch):
    f = make("p1", sides=True, plan_sheets=True, planfix_sheets=["S1"])
    no_planfix_answers(f, monkeypatch)
    p = run.Project(tmp_path, "p1")
    put(p.read / "planfix_S1.json", json.dumps({"changed": [{"what": "outline"}]}))
    import os
    os.utime(p.read / "planfix_S1.json", (1, 1))
    assert go(tmp_path, "p1", until="plans") == run.EXIT_WAITING
    assert (p.read / "planfix_S1.json.old").is_file() and not (p.read / "planfix_S1.json").exists()


def test_the_client_notes_go_to_the_look_and_the_planfix_jobs(tmp_path, make, monkeypatch):
    f = make("p1", sides=True, plan_sheets=True, planfix_sheets=["S1"])
    no_planfix_answers(f, monkeypatch)
    put(tmp_path / "golden/p1/client_notes.md", "the upper plan is the first floor")
    go(tmp_path, "p1", until="plans")
    notes = tmp_path / "golden/p1/client_notes.md"
    job = f.calls("inspect", "plans-job")[0]
    assert job[job.index("--notes") + 1] == str(notes)
    assert f.kinds("planfix-jobs")[0][1] == str(notes)


# ---------------------------------------------------------------- a set with more than one building

def test_a_set_with_another_building_makes_a_sibling_that_runs_the_same_stages(tmp_path, make, monkeypatch, capsys):
    f = make("p1")
    put(tmp_path / "golden/p1/client_notes.md", "two blocks on two parcels")
    assert go(tmp_path, "p1") == run.EXIT_WAITING and not (tmp_path / "out/p1+2").exists()     # no set reading yet: no sibling
    p = run.Project(tmp_path, "p1")
    derived = {"id": "s03a", "files": {"png": "s03a.png", "json": "s03a.json", "segments": "s03a.segments.npz", "tiles": "s03a_tiles"}}
    put(p.ingest / "index.json", json.dumps({"sheets": [{"id": "s03"}], "derived": [derived]}))
    for n in ("s03.png", "s03a.png", "s03_tiles/r0c0.png"):
        put(p.ingest / n, "x")
    put(p.read / "set.json", json.dumps({"buildings": [{"name": "B BLOK", "sheets": ["s03"], "why": "its own outline"}]}))
    capsys.readouterr()
    f.events.clear()
    assert go(tmp_path, "p1") == run.EXIT_WAITING
    out = capsys.readouterr().out.splitlines()
    s = run.Project(tmp_path, "p1+2")
    assert f"reader {s.read / 'jobs' / '01_set.md'}" in out and "p1+2: waiting at read_set" in out and "p1: waiting at read_sheets" in out
    assert (s.ingest / "s03.png").is_symlink() and (s.ingest / "s03.png").resolve() == (p.ingest / "s03.png").resolve()
    assert (s.ingest / "s03_tiles").resolve() == (p.ingest / "s03_tiles").resolve() and not (s.ingest / "s03a.png").exists()
    assert json.loads((s.ingest / "index.json").read_text()) == {"sheets": [{"id": "s03"}]}          # the sibling's own derived sheets
    assert json.loads(s.building.read_text()) == {"of": "p1", "name": "B BLOK", "sheets": ["s03"], "why": "its own outline"}
    job = next(e for e in f.calls("read") if e[3] == str(s.read))
    assert after(job, "--building")[0] == str(s.building) and after(job, "--notes")[0] == str(tmp_path / "golden/p1/client_notes.md")
    assert not [e for e in f.calls("ingest") if str(s.ingest) in e]                          # never a second ingest
    put(s.read / "set.json", json.dumps({"buildings": [{"name": "A BLOK", "sheets": ["s01"]}]}))   # a sibling's own list is ignored
    monkeypatch.setattr(run, "AI", f.ai)
    pod_up(tmp_path)
    assert go(tmp_path, "p1") == 0
    assert not (tmp_path / "out/p1+3").exists() and not (tmp_path / "out/p1+2+2").exists()
    assert all(run.is_done(run.Project(tmp_path, n), x) for n in ("p1", "p1+2") for x in run.STAGES)
    assert len(f.calls("paint")) == 4 and run.Project(tmp_path, "p1+2").stages["views"]["state"] == "done"
    assert (tmp_path / "results/run/p1+2/p1+2.blend").is_file() and (tmp_path / "results/run/p1+2/p1+2_exterior.png").is_file()
    capsys.readouterr()
    assert run.main(["status", "p1", "--root", str(tmp_path)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [ln.split()[0] for ln in lines] == ["p1"] * len(run.STAGES) + ["p1+2"] * len(run.STAGES)


# ---------------------------------------------------------------- what the drawing does not say

NEEDS = [{"from": "set", "what": "storey count", "ask": "How many floors does the building have, and is there a basement?",
          "assumed": "one storey, 3.0 m high", "why": "the set has one typical floor plan, no section and no elevation"},
         {"from": "S1", "what": "windows", "ask": "Where are the windows?", "assumed": "one window per room on an outer wall, inferred."}]


def test_needs_writes_the_questions_for_the_client_and_removes_them_when_none_are_left(tmp_path, make, capsys):
    make("p1")
    p = run.Project(tmp_path, "p1")
    assert run.main(["needs", "p1", "--root", str(tmp_path)]) == 0 and not (p.results / "needs.md").exists()     # before the check
    put(p.check / "needs.json", json.dumps(NEEDS))
    assert run.main(["needs", "p1", "--root", str(tmp_path)]) == 0
    assert "p1: 2 needs" in capsys.readouterr().out
    text = (p.results / "needs.md").read_text()
    assert "1. How many floors does the building have, and is there a basement?" in text and "Assumed: one storey, 3.0 m high." in text
    assert "Why: the set has one typical floor plan" in text and "2. Where are the windows?" in text
    assert "Assumed: one window per room on an outer wall, inferred." in text and ".." not in text
    assert str(p.golden / "client_notes.md") in text
    put(p.check / "needs.json", "[]")                                     # the client's notes answered them
    assert run.main(["needs", "p1", "--root", str(tmp_path)]) == 0 and not (p.results / "needs.md").exists()


def test_status_shows_the_open_needs_on_the_check_line(tmp_path, make, capsys):
    make("p1")
    p = run.Project(tmp_path, "p1")
    run.main(["status", "p1", "--root", str(tmp_path)])
    assert "needs" not in capsys.readouterr().out                         # no check yet: no count
    put(p.check / "needs.json", json.dumps(NEEDS))
    run.main(["status", "p1", "--root", str(tmp_path)])
    lines = capsys.readouterr().out.splitlines()
    assert [ln.split()[1] for ln in lines] == run.STAGES
    assert lines[run.STAGES.index("check")].endswith("needs 2 open") and sum("needs" in ln for ln in lines) == 1


def test_the_sheets_stage_puts_the_needs_beside_the_model(tmp_path, make):
    make("p1")
    p = run.Project(tmp_path, "p1")
    put(p.brief_file, json.dumps(brief(False)))
    put(p.build / "model.blend", "blend")
    put(p.check / "needs.json", json.dumps(NEEDS[:1]))
    put(p.results / "needs.md", "old")
    run.s_sheets(p)
    assert (p.results / "p1.blend").is_file() and "storey count; from set" in (p.results / "needs.md").read_text()
    put(p.check / "needs.json", "[]")
    run.s_sheets(p)
    assert not (p.results / "needs.md").exists()
