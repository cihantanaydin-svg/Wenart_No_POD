"""The inspector's fixes from the sections: the new kinds applied by the check (check/structure.py) beside the fixes from the
elevations, taken back by the gate (inspect/structure.py), the job file (inspect/section_fixes.py) and `Sides` with a section."""
import json

import jsonschema
import numpy as np
import pytest
from PIL import Image

from test_check import run as run_check
from test_inspect_section import ITEM, OX, OY, ZERO_Y, U, extent, section
from test_inspect_section import make_brief as section_brief
from wenart2.build import recipe
from wenart2.check import __main__ as check_main
from wenart2.check import structure as st
from wenart2.check.merge import SCHEMA
from wenart2.inspect import __main__ as cli
from wenart2.inspect import extras, section_fixes, structure

EV = {"sheet": "K"}


def brief():
    return {"unit_m": 0.01, "storeys": [{"name": "Z", "level": 0.0, "height": 3.0}, {"name": "T", "level": 3.0, "height": 3.0}],
            "roof": {"form": "flat", "eaves": 6.0, "top": 9.0, "pitch": None, "ev": EV, "conf": 0.7, "by": "model", "planes_storey": "T",
                     "planes": [{"id": "r1", "outline": [[0, 0], [1000, 0], [1000, 600], [0, 600]], "fall": [0.0, 1.0],
                                 "pitch": None, "low": 6.0, "high": 8.0, "ev": EV, "conf": 0.7, "by": "model"}],
                     "flats": [{"id": "t1", "kind": "tower", "outline": [[0, 0], [100, 0], [100, 100], [0, 100]], "level": 9.0,
                                "ev": EV, "conf": 0.7, "by": "model"}]},
            "site": {"north": None, "ground_level": 0.0, "ev": EV, "conf": 0.7, "by": "model"}}


def sfix(fid, what, name=None, **s):
    return {"id": fid, "what": what, **({"name": name} if name else {}), "set": s, "ev": EV, "conf": 0.7}


def write(read, structure_fixes=(), section=()):
    read.mkdir(exist_ok=True)
    if structure_fixes:
        (read / "structure.json").write_text(json.dumps({"fixes": list(structure_fixes), "unread": []}))
    (read / "section_fixes.json").write_text(json.dumps({"fixes": list(section), "unread": []}))


# ---------------------------------------------------------------- the check applies the new kinds

def test_each_new_kind_is_applied_with_its_before(tmp_path):
    write(tmp_path, section=[sfix("s1", "storey", "T", level=3.1, height=2.9), sfix("s2", "site", ground_level=-0.4),
                             sfix("s3", "build", slab=0.15, guard=1.1), sfix("s4", "plane", "r1", low=6.2), sfix("s5", "flat", "t1", level=9.4)])
    b = brief()
    before, notes = st.apply(b, tmp_path)
    assert notes == [] and (b["storeys"][1]["level"], b["storeys"][1]["height"]) == (3.1, 2.9) and b["site"]["ground_level"] == -0.4
    assert b["build"] == {"slab": 0.15, "guard": 1.1} and b["roof"]["planes"][0]["low"] == 6.0          # the planes wait for apply_late
    assert before == {"s:s1": {"storey": "T", "level": 3.0, "height": 3.0}, "s:s2": {"site": {"ground_level": 0.0}},
                      "s:s3": {"build": {"slab": None, "guard": None}, "made": True}}
    late, notes = st.apply_late(b, tmp_path)
    assert notes == [] and b["roof"]["planes"][0]["low"] == 6.2 and b["roof"]["flats"][0]["level"] == 9.4
    assert late == {"s:s4": {"plane": "r1", "values": {"low": 6.0}}, "s:s5": {"flat": "t1", "values": {"level": 9.0}}}
    jsonschema.Draft202012Validator({"$defs": SCHEMA["$defs"], **SCHEMA["properties"]["build"]}).validate(b["build"])


def test_a_site_is_made_when_the_brief_has_none(tmp_path):
    write(tmp_path, section=[sfix("s1", "site", ground_level=-0.5)])
    b = brief()
    del b["site"]
    before, _ = st.apply(b, tmp_path)
    assert b["site"]["ground_level"] == -0.5 and b["site"]["by"] == "model" and before["s:s1"]["made"] is True
    assert "site" not in structure._without(b, before["s:s1"], [])


def test_bad_section_fixes_are_noted_and_not_applied(tmp_path):
    bad = [sfix("a", "storey", "T", level="high"), sfix("b", "storey", "T", width=2.0), sfix("c", "site", level=1.0), sfix("d", "build", slab=5.0),
           sfix("e", "build", slab=0.0), sfix("f", "build", beam=0.3), sfix("g", "build", slab=True), sfix("h", "storey", "NOPE", level=1.0),
           sfix("i", "plane", "r1", low=8.5), sfix("j", "plane", "zz", low=6.0), sfix("k", "plane", "r1", pitch=95), sfix("l", "plane", "r1", top=1.0),
           sfix("m", "flat", "zz", level=9.0), sfix("n", "flat", "t1", kind="terrace"), sfix("o", "site", ground_level=None)]
    write(tmp_path, section=bad + [{**sfix("p", "build", slab=0.2), "dropped": True}])
    b = brief()
    before, notes = st.apply(b, tmp_path)
    late, more = st.apply_late(b, tmp_path)
    assert before == {} == late and b == brief()
    assert [n.split(":")[1] for n in notes + more] == list("abcdefgho") + list("ijklmn") and all(n.startswith("s:") for n in notes + more)
    assert all(n.endswith("not applied") for n in notes + more) and "is not below high" in more[0]


def test_the_two_files_side_by_side_do_not_clash(tmp_path):
    # the same id in both files; both set the top storey's height: the section fix is applied last
    write(tmp_path, [sfix("f1", "storey", "T", height=3.5), sfix("f2", "roof", top=9.5)], [sfix("f1", "storey", "T", height=3.2)])
    b = brief()
    before, notes = st.apply(b, tmp_path)
    assert notes == [] and b["storeys"][1]["height"] == 3.2 and b["roof"]["top"] == 9.5
    assert before == {"f1": {"storey": "T", "height": 3.0}, "f2": {"roof": {"top": 9.0}}, "s:f1": {"storey": "T", "height": 3.5}}
    assert structure._state(b, before, {"f1"})["storeys"][1]["height"] == 3.2               # the section fix, applied later, still sets it
    assert structure._state(b, before, {"s:f1"})["storeys"][1]["height"] == 3.5             # back to the structure fix's value
    assert structure._state(b, before, {"f1", "f2"})["storeys"][1]["height"] == 3.2 and structure._state(b, before, {"f2"})["roof"]["top"] == 9.0


def test_check_run_applies_both_files_and_stays_valid(tmp_path):
    run_check(tmp_path)                                         # makes the ingest and reader files
    read = tmp_path / "read"
    write(read, [sfix("f1", "storey", "ZEMİN KAT", height=2.8)],
          [sfix("f1", "storey", "ZEMİN KAT", level=0.1), sfix("f2", "build", slab=0.15), sfix("f3", "site", ground_level=-0.3),
           sfix("f4", "plane", "r1", low=6.0)])
    totals, errors = check_main.run(tmp_path / "ingest", read, tmp_path / "out")
    load = lambda n: json.loads((tmp_path / "out" / n).read_text())  # noqa: E731
    assert errors == [] and totals["valid"]
    b, check, notes = load("brief.json"), load("check.json"), load("notes.json")
    assert (b["storeys"][0]["height"], b["storeys"][0]["level"], b["build"], b["site"]["ground_level"]) == (2.8, 0.1, {"slab": 0.15}, -0.3)
    assert set(check["structure"]) == {"f1", "s:f1", "s:f2", "s:f3"}
    assert notes["structure"] == ["s:f4: no plane with the id 'r1'; not applied"]
    jsonschema.Draft202012Validator(SCHEMA).validate(b)


# ---------------------------------------------------------------- the gate takes each new kind back

def test_without_takes_each_new_kind_back():
    b = brief()
    b["build"] = {"slab": 0.15}
    b["roof"]["planes"][0].update(low=6.2, pitch=25.0)
    got = structure._without(b, {"plane": "r1", "values": {"low": 6.0, "pitch": None}}, [])
    assert (got["roof"]["planes"][0]["low"], got["roof"]["planes"][0]["pitch"]) == (6.0, None) and b["roof"]["planes"][0]["low"] == 6.2
    assert structure._without(b, {"plane": "r1", "values": {"low": 6.0}}, [{"plane": "r1", "values": {"low": 5.0}}])["roof"]["planes"][0]["low"] == 6.2
    assert structure._without(b, {"flat": "t1", "values": {"level": 8.0}}, [])["roof"]["flats"][0]["level"] == 8.0
    assert "build" not in structure._without(b, {"build": {"slab": None}, "made": True}, [])
    assert structure._without(b, {"build": {"slab": 0.2}}, [])["build"] == {"slab": 0.2}
    assert structure._without(b, {"site": {"ground_level": 0.5}}, [])["site"]["ground_level"] == 0.5
    got = structure._without(b, {"storey": "T", "level": 2.5, "height": 3.5}, [{"storey": "T", "height": 2.0}])
    assert (got["storeys"][1]["level"], got["storeys"][1]["height"]) == (2.5, 3.0)            # height: another fix sets it


# ---------------------------------------------------------------- Sides and the gate, measured on a section

def section_project(tmp_path, b, drawn_top):
    """The section box of test_inspect_section (no elevation): the sheet K draws it from the model's foot to `drawn_top`."""
    for d in ("check", "ingest", "read"):
        (tmp_path / d).mkdir(exist_ok=True)
    b = dict(b, sections=[section()])
    (tmp_path / "check" / "brief.json").write_text(json.dumps(b))
    foot, _ = extent(recipe.to_json(recipe.build(b).prisms))
    y = lambda h: ZERO_Y + h / U                                          # noqa: E731
    segs = [(2000, y(foot), 3000, y(foot)), (3000, y(foot), 3000, y(drawn_top)), (3000, y(drawn_top), 2000, y(drawn_top)),
            (2000, y(drawn_top), 2000, y(foot)), (1800, y(0.0), 3200, y(0.0))]
    np.savez(tmp_path / "ingest" / "K.segments.npz", seg=np.array(segs, float))
    (tmp_path / "ingest" / "K.json").write_text(json.dumps({"id": "K", "texts": [{"text": "±0.00", "x": 1900.0, "y": ZERO_Y}]}))
    return b


def test_sides_score_a_section_and_compare_counts_it(tmp_path):
    b = section_brief()
    top = extent(recipe.to_json(recipe.build(b).prisms))[1]
    b = section_project(tmp_path, b, top)
    s = extras.Sides(b, {}, tmp_path / "ingest")
    assert s.fitted == [] and [x["sheet"] for x in s.sections] == ["K"]
    got = s.scores(recipe.build(b))
    assert got["K"]["kind"] == "section" and got["K"]["usable"] and got["K"]["iou"] > 0.95
    lower = s.scores(recipe.build(dict(b, storeys=[dict(b["storeys"][0], height=2.0)])))
    row = extras.compare(got, lower)
    assert row["verdict"] == "kept" and (row["sides"], row["sections"]) == (0, 1)
    assert extras.measured(row).endswith("(0 sides, 1 sections)")
    b2 = dict(b, sections=[section(), section(name="B-B")])                # a second section on the same sheet is not scored again
    assert len(extras.Sides(b2, {}, tmp_path / "ingest").sections) == 1


def test_sections_gate_keeps_a_good_fix_drops_a_bad_one_and_measures_a_build_fix(tmp_path, capsys):
    # drawn as the model with the storey 3.0 m high and the flat roof's own parapet. s1 raised the storey from 2.5 to 3.0 (good),
    # s2 sets the slab (measured like the others: the build reads it), s3 raised the parapet to 1.5 m (bad): with both the model is 1 m too high, and
    # without s1 too it is closer; s3 goes first, then s1 is measured again and kept
    good = section_brief()
    top = extent(recipe.to_json(recipe.build(good).prisms))[1]
    b = section_brief()
    b["roof"]["parapet"] = 1.5
    b["build"] = {"slab": 0.15}
    b = section_project(tmp_path, b, top)
    before = {"s:s1": {"storey": "K", "height": 2.5}, "s:s2": {"build": {"slab": None}, "made": True}, "s:s3": {"roof": {"parapet": None}}}
    (tmp_path / "check" / "check.json").write_text(json.dumps({"structure": before}))
    read = tmp_path / "read"
    write(read, section=[sfix("s1", "storey", "K", height=3.0), sfix("s2", "build", slab=0.15), sfix("s3", "roof", parapet=1.5)])
    assert cli.main(["sections-gate", str(tmp_path / "check"), str(tmp_path / "ingest"), str(read)]) == 0
    g = json.loads((read / "section_fixes_gate.json").read_text())["fixes"]
    assert g["s2"]["verdict"] in ("kept", "unmeasured", "dropped") and "iou_with" in g["s2"]      # measured, whatever it comes to
    assert g["s3"]["verdict"] == "dropped" and g["s3"]["sections"] == 1 and g["s1"]["verdict"] == "kept"
    fixes = {x["id"]: x for x in json.loads((read / "section_fixes.json").read_text())["fixes"]}
    assert fixes["s3"]["dropped"] is True and "dropped" not in fixes["s1"] and "dropped" not in fixes["s2"]
    out = capsys.readouterr().out.splitlines()
    assert [o.split(" ")[0] for o in out] == ["s1", "s2", "s3"] and "(0 sides, 1 sections)" in out[0]
    assert not (read / "structure_gate.json").exists()


# ---------------------------------------------------------------- the job file

def job_project(tmp_path):
    b = section_brief()
    b["roof"] = {"form": "flat", "eaves": 3.0, "top": 6.0, "pitch": None, "planes_storey": "K", **ITEM,
                 "planes": [{"id": "r1", "outline": [[OX, OY], [OX + 1000, OY], [OX + 1000, OY + 600], [OX, OY + 600]], "fall": [0.0, 1.0],
                             "pitch": None, "low": None, "high": 5.0, **ITEM}],
                 "flats": [{"id": "t1", "kind": "tower", "outline": [[OX, OY], [OX + 100, OY], [OX + 100, OY + 100], [OX, OY + 100]], "level": 7.0, **ITEM}]}
    b["extras"] = [{"id": "x1", "kind": "box", "cls": "wall", "outline": [[OX, OY - 200], [OX + 100, OY - 200], [OX + 100, OY - 100], [OX, OY - 100]],
                    "z0": 0.0, "z1": 2.5, "what": "a porch", **ITEM}]
    b = section_project(tmp_path, b, 3.5)
    from wenart2.inspect import section as sc
    prisms = recipe.to_json(recipe.build(b).prisms)
    (tmp_path / "build").mkdir(exist_ok=True)
    (tmp_path / "build" / "prisms.json").write_text(json.dumps(prisms))
    Image.new("RGB", (4, 4)).save(tmp_path / "ingest" / "K.png")
    (tmp_path / "ingest" / "K_tiles").mkdir()
    sc.run(tmp_path / "build", tmp_path / "check", tmp_path / "ingest", tmp_path / "inspect")
    return b


def test_job_file_gives_the_model_the_sizes_and_each_section(tmp_path, capsys):
    job_project(tmp_path)
    job = tmp_path / "read" / "jobs" / "section_fixes.md"
    assert cli.main(["sections-job", str(tmp_path / "check"), str(tmp_path / "ingest"), str(tmp_path / "inspect"), "--out", str(job)]) == 0
    text = job.read_text()
    sec = json.loads((tmp_path / "inspect" / "sections.json").read_text())["sections"]["K"]
    for want in ("prompt_sections.md", "- K: level 0.0, height 3.0", "Site: ground level 0.0", "- r1: low null (the build: 3.0), high 5.0, pitch null (the build: ",
                 "- t1: tower, 7.0", "- x1: box, 0.0 to 2.5, a porch",
                 f"- slab {recipe.SLAB}, window sill 0.9, window head 2.3, door head 2.1, guard 1.0, roof_slab {recipe.PLANE_THICK}",
                 "### K  (A-A)", "K_overlay.png", "K_diff.png", "K.png", "K_tiles", f"- zero_y: {ZERO_Y}", f"scale for heights: {sec['height_unit_m']}",
                 "the ties' worst residual: 0.0 m", f"  - K: {sec['levels'][0]['model_floor_m']}, 0.0,",
                 f"saves it as {(tmp_path / 'read' / 'section_fixes.json').resolve()}.", "JSON object and nothing else"):
        assert want in text, want
    assert text.index("prompt_sections.md") < text.index("Storeys") < text.index("### K")
    assert "lines)" in capsys.readouterr().out


def test_job_file_without_a_section_asks_for_an_empty_answer(tmp_path):
    (tmp_path / "check").mkdir()
    (tmp_path / "check" / "brief.json").write_text(json.dumps(section_brief()))
    (tmp_path / "inspect").mkdir()
    (tmp_path / "inspect" / "sections.json").write_text(json.dumps({"sections": {}, "skipped": [{"sheet": "K", "name": "A-A", "why": "no zero_y"}]}))
    text = section_fixes.job_text(tmp_path / "check", tmp_path / "ingest", tmp_path / "inspect", tmp_path / "a.json")
    assert section_fixes.NONE in text and "- K A-A: no zero_y" in text and "Roof: one form: form flat" in text


@pytest.mark.parametrize("what", ["structure", "sections"])
def test_one_gate_function_serves_both_files(what, tmp_path):
    (tmp_path / "check").mkdir()
    (tmp_path / "check" / "brief.json").write_text(json.dumps(section_brief()))
    (tmp_path / "check" / "check.json").write_text(json.dumps({"structure": {}}))
    out = structure.gate(tmp_path / "check", tmp_path / "ingest", tmp_path / "read", what)
    assert out["fixes"] == {} and (tmp_path / "read" / structure.FILES[what][2]).is_file()
