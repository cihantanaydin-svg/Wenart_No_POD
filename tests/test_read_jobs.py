"""Reader jobs on a small synthetic ingest: job files, tiles of a part of a sheet, status and lint."""
import json
from pathlib import Path

import ezdxf
import pytest

from wenart2.ingest import run
from wenart2.read import check, jobs
from wenart2.read.__main__ import main


def _cluster(msp, x, y, size, label):
    step = size / 10
    for i in range(11):
        msp.add_line((x, y + i * step), (x + size, y + i * step))
        msp.add_line((x + i * step, y), (x + i * step, y + size))
    msp.add_text(label, height=size * 0.05, dxfattribs={"insert": (x + size * 0.1, y + size * 0.55)})


@pytest.fixture(scope="module")
def ingest(tmp_path_factory):
    d = tmp_path_factory.mktemp("jobs")
    doc = ezdxf.new("R2018")
    _cluster(doc.modelspace(), 0, 0, 100, "SALON")
    _cluster(doc.modelspace(), 400, 0, 100, "BANYO")
    doc.saveas(d / "in.dxf")
    out = d / "ingest"
    idx = run.ingest(d / "in.dxf", out, log=lambda *_: None)
    assert [s["id"] for s in idx["sheets"]] == ["s01", "s02"]
    return out


def ev(sheet="s01"):
    return {"sheet": sheet, "text": "read"}


def item(**kw):
    return {"ev": ev(), "conf": 0.9, "by": "model", **kw}


SET = {
    "project": "t", "unit_m": 0.01,
    "sheets": [item(id="s01", role="plan", title="ZEMIN KAT PLANI", scale=50, region=[0, 0, 100, 100]),
               item(id="s02a", role="plan", title="1. KAT PLANI", scale=50, region=[400, 0, 450, 100], ev=ev("s02")),
               item(id="s02b", role="elevation", title="DOGU CEPHESI", scale=50, region=[450, 0, 500, 100], ev={"text": "no sheet named"},
                    side="east", zero_y=10.0)],
    "storeys": [item(name="ZEMIN KAT", level=0.0, height=3.0, sheet="s01"),
                item(name="1. KAT", level=3.0, height=3.0, sheet="s02a"),
                item(name="2. KAT", level=6.0, height=3.0, like="1. KAT")],
    "anchor_axes": {"up": "3", "across": "C", "ev": ev()},
}


def plan(sheet, storey, **kw):
    return {"storey": storey, "sheet": sheet,
            "rooms": [item(id="r1", name="SALON", type="living", area_text=12.0,
                           outline=[[0, 0], [10, 0], [10, 10], [0, 10]])],
            "openings": [item(id="o1", kind="door", at=[[0, 0], [1, 0]], width=1.0)], **kw}


@pytest.fixture()
def read(tmp_path):
    return tmp_path / "read"


def test_set_job_only(ingest, read):
    made = jobs.write_jobs(ingest, read)
    assert [m["job"] for m in made] == ["01_set"]
    text = (read / "jobs" / "01_set.md").read_text()
    for must in (ingest / "overview.png", ingest / "index.json", ingest / "s01.png", ingest / "s02.png",
                 jobs.PROMPT["common"], jobs.PROMPT["set"], jobs.CONVENTIONS, jobs.SCHEMA, read.resolve() / "set.json"):
        assert str(must) in text
    assert "at most 3 lines" in text
    assert not list((read / "jobs").glob("plan_*")) and not (read / "jobs" / "vertical.md").exists()


def test_plan_and_vertical_jobs_with_a_part_of_a_sheet(ingest, read):
    read.mkdir()
    (read / "set.json").write_text(json.dumps(SET))
    (read / "plan_s01.json").write_text(json.dumps(plan("s01", "ZEMIN KAT")))
    made = jobs.write_jobs(ingest, read)
    assert [m["job"] for m in made] == ["01_set", "plan_s01", "plan_s02a", "vertical"]
    # the part s02a is a derived sheet: its own picture, tiles, texts and segments beside the ingest files
    assert (ingest / "s02a.png").is_file() and (ingest / "s02b.png").is_file() and (ingest / "s02a.segments.npz").is_file()
    assert list((ingest / "s02a_tiles").glob("r*c*.png"))
    t = (read / "jobs" / "plan_s02a.md").read_text()
    assert str(ingest / "s02a.png") in t and str(ingest / "s02a_tiles") in t and str(ingest / "s02a.json") in t
    assert "use only" not in t and "s02.json" not in t
    assert [d["id"] for d in json.loads((ingest / "index.json").read_text())["derived"]] == ["s02a", "s02b"]
    assert '"1. KAT"' in t and "storey to write" in t and '"s02a"' in t
    assert '"anchor_axes"' not in t and '"up": "3"' in t and "0.01" in t
    assert "2. KAT" in t                                     # the typical floor that repeats this plan
    assert str(read.resolve() / "plan_s01.json") in t        # the storey below, already read
    assert str(read.resolve() / "plan_s02a.json") in t
    whole = (read / "jobs" / "plan_s01.md").read_text()
    assert str(ingest / "s01.png") in whole and str(ingest / "s01.json") in whole and "not read yet" not in whole
    v = (read / "jobs" / "vertical.md").read_text()
    assert str(ingest / "s02b.png") in v and "side east" in v and "level 0.00 at y 10.0" in v
    assert str(ingest / "s01.png") not in v                  # plans with a storey are not in pass 3
    assert str(read.resolve() / "vertical.json") in v
    assert not (read / "jobs" / "plan_s02b.md").exists()
    # the one-line promise: everything a reader needs is in the file, with absolute paths
    for n in ("plan_s01", "plan_s02a", "vertical"):
        assert str(jobs.PROMPT["common"]) in (read / "jobs" / f"{n}.md").read_text()
    assert all(Path(m["file"]).is_absolute() for m in made)


def test_status_and_lint(ingest, read):
    read.mkdir()
    (read / "set.json").write_text(json.dumps(SET))
    jobs.write_jobs(ingest, read)
    good = plan("s01", "ZEMIN KAT", anchor=item(name="3/C", at=[5, 5]), outline=[[0, 0], [10, 0], [10, 10]])
    (read / "plan_s01.json").write_text(json.dumps(good))
    bad = plan("s02a", "1. KAT", extra="x")
    bad["rooms"][0].pop("conf")
    bad["rooms"][0]["outline"][1] = ["10", 0]
    bad["openings"][0]["by"] = "guess"
    (read / "plan_s02a.json").write_text(json.dumps(bad))
    st = check.status(read)
    assert st[0].startswith("01_set: sheets 3, storeys 3")
    assert st[1] == "plan_s01: rooms 1, openings 1, stairs 0, balconies 0"
    assert st[2].startswith("plan_s02a: rooms 1")
    assert st[3].startswith("vertical: output missing")
    assert check.lint_file(read / "plan_s01.json", "plan", SET) == []
    assert check.lint_file(read / "set.json", "set") == []
    probs = check.lint(read)
    assert not any(p.startswith(("set.json", "plan_s01.json")) for p in probs)
    text = "\n".join(probs)
    assert "plan_s02a.json: key `extra` is not allowed" in text
    assert "conf" in text and "outline" in text and "by" in text
    assert not any(p.startswith("vertical") for p in probs)       # a missing output is status's business
    (read / "vertical.json").write_text("{not json")
    assert any("does not parse" in p for p in check.lint(read))
    assert "does not parse" in "\n".join(check.status(read))


def test_second_jobs_and_answers(ingest, read, tmp_path):
    read.mkdir()
    (read / "set.json").write_text(json.dumps(SET))
    pk = tmp_path / "packets"
    pk.mkdir()
    plist = [{"id": f"s02a_opening_1-KAT_o{i}", "type": "opening", "storey": "1. KAT", "item": f"o{i}", "mismatches": 1,
              "images": [f"s02a_opening_1-KAT_o{i}.png"]} for i in (1, 2)]
    (pk / "packets.json").write_text(json.dumps({"packets": {"s02a": plist}}))
    made = jobs.write_jobs(ingest, read, pk)
    assert made[-1]["job"] == "second_s02a" and len(made[-1]["outputs"]) == 2
    t = (read / "jobs" / "second_s02a.md").read_text()
    for p in plist:
        assert str(pk.resolve() / f"{p['id']}.answer.json") in t and str(pk.resolve() / f"{p['id']}.json") in t
    assert str(jobs.PROMPT["second"]) in t and str(ingest / "s02a.json") in t
    assert check.status(read)[-1].startswith("second_s02a: output missing (0 of 2")
    (pk / f"{plist[0]['id']}.answer.json").write_text(json.dumps({"id": plist[0]["id"], "verdict": "kept", "reason": "tag of one leaf"}))
    (pk / f"{plist[1]['id']}.answer.json").write_text(json.dumps({"id": plist[1]["id"], "verdict": "corrected", "reason": "x"}))
    assert check.status(read)[-1] == "second_s02a: answers 2 of 2 (corrected 1, kept 1)"
    probs = check.lint(read)
    assert len(probs) == 1 and "verdict corrected but no `item`" in probs[0]


def test_command_line(ingest, read, capsys):
    assert main(["jobs", str(ingest), str(read)]) == 0
    assert "01_set" in capsys.readouterr().out
    assert main(["status", str(read)]) == 0
    assert "01_set: output missing" in capsys.readouterr().out
    (read / "set.json").write_text(json.dumps({"project": "t", "unit_m": 0.01, "sheets": [], "storeys": [], "zzz": 1}))
    assert main(["lint", str(read)]) == 1
    assert "set.json: key `zzz` is not allowed" in capsys.readouterr().out


def test_client_notes(ingest, read, tmp_path):
    read.mkdir()
    (read / "set.json").write_text(json.dumps(SET))
    notes = tmp_path / "notes.md"
    notes.write_text("The plan without a title is the 2nd floor.\n")
    jobs.write_jobs(ingest, read)
    for f in (read / "jobs").glob("*.md"):
        assert str(notes) not in f.read_text() and "client's notes count" not in f.read_text()
    made = jobs.write_jobs(ingest, read, notes=notes)
    assert len(made) == 4
    for f in (read / "jobs").glob("*.md"):
        t = f.read_text()
        assert str(notes.resolve()) in t and jobs.NOTES_RULE in t
        assert t.index(str(jobs.SCHEMA)) < t.index(str(notes.resolve())) < t.index("## Inputs")
    assert main(["jobs", str(ingest), str(read), "--notes", str(notes)]) == 0
    assert " ".join(jobs.NOTES_RULE.split()) in " ".join(jobs.PROMPT["common"].read_text().split())


def test_ranges_keep_figures_on_small_sheets():
    from wenart2.read.jobs import _rng
    assert _rng([182769.173, 101812.052, 182769.316, 101812.202]) == "x 182769.173 to 182769.316, y 101812.052 to 101812.202"
    assert _rng([725363.4, 4489925.2, 726880.1, 4491106.9]) == "x 725363 to 726880, y 4489925 to 4491107"


def test_the_set_prompt_makes_a_roof_drawn_from_above_a_plan():
    text = " ".join(jobs.PROMPT["set"].read_text(encoding="utf-8").split())
    assert 'A sheet that draws the roof from above (ÇATI PLANI' in text and 'is role "plan" (the roof plan), never "other", also when it has no title' in text


def test_a_set_with_more_buildings_lists_them_and_a_bad_entry_is_refused(ingest, read):
    read.mkdir()
    more = {**SET, "buildings": [{"name": "B BLOK", "sheets": ["s02", [400.0, 0.0, 500.0, 100.0]], "why": "its own outline and stair core"}]}
    (read / "set.json").write_text(json.dumps(more))
    assert check.lint_file(read / "set.json", "set") == []
    for bad in ({"sheets": ["s02"]}, {"name": "B", "sheets": "s02"}, {"name": "B", "sheets": []}, {"name": "B", "sheets": ["s02"], "level": 3},
                "B BLOK"):
        (read / "set.json").write_text(json.dumps({**SET, "buildings": [bad]}))
        assert any(p.startswith(".buildings[0]") for p in check.lint_file(read / "set.json", "set")), bad
    assert "buildings" in jobs.PROMPT["set"].read_text() and "building" in json.loads(jobs.SCHEMA.read_text())["$defs"]


def test_the_set_job_of_one_building_names_it(ingest, read, tmp_path):
    jobs.write_jobs(ingest, read)
    assert "One building" not in (read / "jobs" / "01_set.md").read_text()
    b = tmp_path / "building.json"
    b.write_text(json.dumps({"of": "t", "name": "B BLOK, parcel 3406", "sheets": ["s02", [400, 0, 450, 100]], "why": "x"}))
    assert main(["jobs", str(ingest), str(read), "--building", str(b)]) == 0
    t = (read / "jobs" / "01_set.md").read_text()
    assert "This job reads one building of the set: B BLOK, parcel 3406, drawn on sheets s02, x 400 to 450, y 0 to 100." in t
    assert "do not list `buildings` again" in t


NEED = {"what": "storey count", "ask": "How many floors does the building have, and is there a basement?",
        "assumed": "one storey, 3.0 m high", "why": "the set has one typical floor plan, no section and no elevation"}


def test_needs_in_the_set_and_a_plan_are_accepted_and_bad_ones_refused(ingest, read):
    read.mkdir()
    (read / "set.json").write_text(json.dumps({**SET, "needs": [NEED]}))
    p = plan("s01", "ZEMIN KAT", needs=[{"what": "windows", "ask": "Where are the windows?", "assumed": "one per room, inferred"}])
    (read / "plan_s01.json").write_text(json.dumps(p))
    assert check.lint_file(read / "set.json", "set") == []
    assert check.lint_file(read / "plan_s01.json", "plan", SET) == []
    assert check.status(read)[0].endswith("needs 1") and check.status(read)[1].endswith("balconies 0, needs 1")
    bad = [{"what": "storey count", "ask": "How many floors?"},                     # no `assumed`
           {**NEED, "what": ""},                                                   # an empty fact
           {**NEED, "answer": "three"}]                                            # a key a need does not have
    (read / "set.json").write_text(json.dumps({**SET, "needs": bad}))
    probs = check.lint_file(read / "set.json", "set")
    assert any(".needs[0]" in x and "assumed" in x for x in probs)
    assert any(".needs[1].what" in x for x in probs) and any(".needs[2]" in x and "answer" in x for x in probs)
    (read / "set.json").write_text(json.dumps({**SET, "needs": "how many floors?"}))
    assert check.lint_file(read / "set.json", "set") == [".needs is not a list"]
