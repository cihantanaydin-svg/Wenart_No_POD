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


# ---------------------------------------------------------------- opening heights, a dropped extra, end_overhang

def brief_oe():
    b = brief()
    b["storeys"][1]["openings"] = [{"id": "w1", "kind": "window", "at": [[0, 0], [100, 0]], "width": 1.0, "height": 1.2, "sill": 0.9,
                                    "ev": EV, "conf": 0.7, "by": "code"}]
    b["extras"] = [{"id": "x1", "kind": "gable", "cls": "roof", "outline": [[0, 0], [100, 0], [100, 100], [0, 100]], "z0": 3.0, "z1": 5.0, "ev": EV, "conf": 0.7, "by": "model"},
                   {"id": "x2", "kind": "hip", "cls": "roof", "outline": [[0, 0], [100, 0], [100, 100], [0, 100]], "z0": 3.0, "z1": 5.0, "ev": EV, "conf": 0.7, "by": "model"}]
    return b


def ofix(fid, storey="T", name="w1", **s):
    return {**sfix(fid, "opening", name, **s), "storey": storey}


def test_opening_fix_sets_sill_and_height_and_keeps_before(tmp_path):
    write(tmp_path, section=[ofix("s1", sill=1.5, height=0.6), ofix("s2", name="w1", sill=1.4)])
    b = brief_oe()
    before, notes = st.apply_late(b, tmp_path)
    op = b["storeys"][1]["openings"][0]
    assert notes == [] and (op["sill"], op["height"], op["by"]) == (1.4, 0.6, "model") and "section fix s:s1: sill, height" in op["ev"]["text"]
    assert before == {"s:s1": {"opening": "w1", "storey": "T", "values": {"sill": 0.9, "height": 1.2}},
                      "s:s2": {"opening": "w1", "storey": "T", "values": {"sill": 1.5}}}
    back = structure._state(b, before, {"s:s1", "s:s2"})["storeys"][1]["openings"][0]
    assert (back["sill"], back["height"]) == (0.9, 1.2)
    only = structure._state(b, before, {"s:s1"})["storeys"][1]["openings"][0]
    assert (only["sill"], only["height"]) == (1.4, 1.2)                 # the later fix still sets the sill


def test_opening_fix_refused_when_it_cannot_be_applied(tmp_path):
    bad = [ofix("a", name="nope", sill=1.0), ofix("b", storey="NOPE", sill=1.0), ofix("c", sill=-0.1), ofix("d", height=0.0),
           ofix("e", width=2.0), ofix("f", sill="high"), {**ofix("g", sill=1.0), "storey": None}, sfix("h", "opening", "w1", sill=1.0)]
    write(tmp_path, section=bad)
    b = brief_oe()
    before, notes = st.apply_late(b, tmp_path)
    assert before == {} and b == brief_oe() and [n.split(":")[1] for n in notes] == list("abcdefgh") and all(n.endswith("not applied") for n in notes)
    assert "no opening with the id 'nope' on 'T'" in notes[0] and "no storey 'NOPE'" in notes[1]


def test_drop_an_extra_takes_it_out_and_the_gate_puts_it_back(tmp_path):
    write(tmp_path, section=[sfix("s1", "extra", "x1", z1=4.5), sfix("s2", "extra", "x1", drop=True), sfix("s3", "extra", "x1", z1=4.0)])
    b = brief_oe()
    before, notes = st.apply_late(b, tmp_path)
    assert [x["id"] for x in b["extras"]] == ["x2"] and len(notes) == 2
    assert "the extra x1 (gable) is not there in the sections; taken out" in notes[0] and "no extra with the id 'x1'" in notes[1]
    assert list(before) == ["s:s1", "s:s2"] and before["s:s2"]["index"] == 0 and before["s:s2"]["dropped"]["z1"] == 4.5
    back = structure._state(b, before, {"s:s2"})
    assert [(x["id"], x["z1"], x["kind"], x["z0"]) for x in back["extras"]] == [("x1", 4.5, "gable", 3.0), ("x2", 5.0, "hip", 3.0)]
    both = structure._state(b, before, {"s:s1", "s:s2"})
    assert [(x["id"], x["z1"]) for x in both["extras"]] == [("x1", 5.0), ("x2", 5.0)]
    assert [x["id"] for x in b["extras"]] == ["x2"]


def test_drop_stands_alone_and_needs_an_extra(tmp_path):
    write(tmp_path, section=[sfix("a", "extra", "x1", drop=True, z1=4.0), sfix("b", "extra", "x1", drop=False), sfix("c", "extra", "zz", drop=True),
                             sfix("d", "extra", "x1", drop=1)])
    b = brief_oe()
    before, notes = st.apply_late(b, tmp_path, replaced=["zz"])
    assert before == {} and len(b["extras"]) == 2 and [n.split(":")[1] for n in notes] == list("abcd")
    assert "stands alone" in notes[0] and "replaced by the roof plan" in notes[2]


def test_end_overhang_is_a_roof_key_of_zero_or_more(tmp_path):
    write(tmp_path, section=[sfix("a", "roof", end_overhang=0.5), sfix("b", "roof", end_overhang=0), sfix("c", "roof", end_overhang=-0.2),
                             sfix("d", "roof", end_overhang="long")])
    b = brief()
    b["roof"]["form"] = "gable"
    before, notes = st.apply(b, tmp_path)
    assert b["roof"]["end_overhang"] == 0 and list(before) == ["s:a", "s:b"] and before["s:b"] == {"roof": {"end_overhang": 0.5}}
    assert [n.split(":")[1] for n in notes] == ["c", "d"] and "below 0" in notes[0]
    jsonschema.Draft202012Validator({"$defs": SCHEMA["$defs"], **SCHEMA["properties"]["roof"]}).validate(b["roof"])
    bad = dict(b["roof"], end_overhang=-1)
    assert list(jsonschema.Draft202012Validator({"$defs": SCHEMA["$defs"], **SCHEMA["properties"]["roof"]}).iter_errors(bad))


def test_check_run_keeps_the_opening_fix_over_the_facade_and_over_a_second_run(tmp_path, monkeypatch):
    run_check(tmp_path)
    read = tmp_path / "read"
    write(read, section=[{**ofix("f1", "ZEMİN KAT", "o1", sill=1.5, height=0.6)}, sfix("f2", "extra", "none", drop=True)])
    orig = check_main.fac.apply

    def facade_writes(brief):                                   # the facade matching sets the heights from the elevation
        res = orig(brief)
        for s in brief["storeys"]:
            for o in s.get("openings", []):
                o["sill"], o["height"] = 0.9, 2.1
        return res
    monkeypatch.setattr(check_main.fac, "apply", facade_writes)
    seen = []
    for _ in range(2):                                         # the second run starts from the same files and ends the same
        totals, errors = check_main.run(tmp_path / "ingest", read, tmp_path / "out")
        b = json.loads((tmp_path / "out" / "brief.json").read_text())
        op = b["storeys"][0]["openings"][0]
        seen.append((op["sill"], op["height"], op["by"]))
        assert errors == [] and totals["valid"]
    assert seen == [(1.5, 0.6, "model")] * 2
    check = json.loads((tmp_path / "out" / "check.json").read_text())
    assert check["structure"]["s:f1"] == {"opening": "o1", "storey": "ZEMİN KAT", "values": {"sill": 0.9, "height": 2.1}}
    assert json.loads((tmp_path / "out" / "notes.json").read_text())["structure"] == ["s:f2: no extra with the id 'none'; not applied"]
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


def tall_extra(top):
    return {"id": "x1", "kind": "box", "cls": "wall", "outline": [[OX + 100, OY + 250], [OX + 900, OY + 250], [OX + 900, OY + 350], [OX + 100, OY + 350]],
            "z0": 0.0, "z1": top, "what": "a tower", **ITEM}


def gate_run(tmp_path, b, drawn_top, fixes, before, capsys):
    tmp_path.mkdir(exist_ok=True)
    b = section_project(tmp_path, b, drawn_top)
    (tmp_path / "check" / "check.json").write_text(json.dumps({"structure": before}))
    write(tmp_path / "read", section=fixes)
    assert cli.main(["sections-gate", str(tmp_path / "check"), str(tmp_path / "ingest"), str(tmp_path / "read")]) == 0
    capsys.readouterr()
    return json.loads((tmp_path / "read" / "section_fixes_gate.json").read_text())["fixes"]


def test_gate_keeps_a_drop_that_helps_and_drops_one_that_hurts(tmp_path, capsys):
    top = extent(recipe.to_json(recipe.build(section_brief()).prisms))[1]
    gone = {"extra": "x1", "values": {}, "dropped": tall_extra(top + 1.0), "index": 0}
    # the sheet draws no tower: the model without it (the drop applied) is closer
    g = gate_run(tmp_path / "a", section_brief(), top, [sfix("s1", "extra", "x1", drop=True)], {"s:s1": gone}, capsys)
    assert g["s1"]["verdict"] == "kept" and g["s1"]["sections"] == 1
    # the sheet draws the tower (to 6.0 m): dropping it loses
    g = gate_run(tmp_path / "b", section_brief(), top + 1.0, [sfix("s1", "extra", "x1", drop=True)], {"s:s1": gone}, capsys)
    assert g["s1"]["verdict"] == "dropped"
    fixes = json.loads((tmp_path / "b" / "read" / "section_fixes.json").read_text())["fixes"]
    assert fixes[0]["dropped"] is True


def test_gate_measures_an_opening_fix_and_leaves_end_overhang_unmeasured(tmp_path, capsys):
    b = section_brief()
    b["storeys"][0]["openings"] = [{"id": "w1", "kind": "window", "at": [[OX, OY + 450], [OX, OY + 550]], "width": 1.0, "height": 0.6, "sill": 1.5,
                                    **ITEM}]
    b["roof"]["end_overhang"] = 0.5
    top = extent(recipe.to_json(recipe.build(b).prisms))[1]
    before = {"s:s1": {"opening": "w1", "storey": "K", "values": {"sill": 0.9, "height": 1.2}}, "s:s2": {"roof": {"end_overhang": None}}}
    g = gate_run(tmp_path, b, top, [ofix("s1", "K", "w1", sill=1.5, height=0.6), sfix("s2", "roof", end_overhang=0.5)], before, capsys)
    assert g["s2"]["verdict"] == "unmeasured" and g["s2"]["sections"] == 1          # the build does not read end_overhang here
    assert "iou_with" in g["s1"] and g["s1"]["verdict"] in ("kept", "dropped", "unmeasured")     # an opening fix is measured like the rest


# ---------------------------------------------------------------- the job file

def job_project(tmp_path):
    b = section_brief()
    b["roof"] = {"form": "flat", "eaves": 3.0, "top": 6.0, "pitch": None, "planes_storey": "K", **ITEM,
                 "planes": [{"id": "r1", "outline": [[OX, OY], [OX + 1000, OY], [OX + 1000, OY + 600], [OX, OY + 600]], "fall": [0.0, 1.0],
                             "pitch": None, "low": None, "high": 5.0, **ITEM}],
                 "flats": [{"id": "t1", "kind": "tower", "outline": [[OX, OY], [OX + 100, OY], [OX + 100, OY + 100], [OX, OY + 100]], "level": 7.0, **ITEM}]}
    b["extras"] = [{"id": "x1", "kind": "box", "cls": "wall", "outline": [[OX, OY - 200], [OX + 100, OY - 200], [OX + 100, OY - 100], [OX, OY - 100]],
                    "z0": 0.0, "z1": 2.5, "what": "a porch", **ITEM}]
    wall = lambda i, kind, a, c, **k: {"id": i, "kind": kind, "at": [a, c], "width": 1.0, **ITEM, **k}      # noqa: E731
    b["storeys"][0]["openings"] = [
        wall("w1", "window", [OX, OY + 250], [OX, OY + 350], height=1.2, sill=0.9),                 # the west wall: the cut crosses it
        wall("d1", "door", [OX + 1000, OY + 250], [OX + 1000, OY + 350], height=2.1, sill=0.0),     # the east wall: crossed
        wall("w2", "window", [OX, OY + 450], [OX, OY + 550], height=1.2, sill=0.9),                 # the west wall, off the cut line
        wall("w3", "window", [OX + 450, OY], [OX + 550, OY], height=1.2, sill=0.9)]                 # the south wall: runs along the cut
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
    got = text.split("- openings the cut crosses")[1].split("\n\n")[0].splitlines()
    assert got[1:] == ["  - K, w1, window, x 2000, sill 0.9, head 2.1 (levels 0.9 to 2.1)", "  - K, d1, door, x 3000, sill 0, head 2.1 (levels 0 to 2.1)",
                       "- openings seen behind the cut: none", "- parts (extras) the cut goes through or shows behind it: none"]
    assert "w2" not in text.split("### K")[1] and "w3" not in text.split("### K")[1]
    assert "lines)" in capsys.readouterr().out


def test_openings_crossed_gives_sheet_x_and_heights_and_skips_what_the_cut_misses(tmp_path):
    from wenart2.inspect import section as sc
    b = job_project(tmp_path)
    model = recipe.build(b)
    rows = sc.openings_crossed(b, b["sections"][0], model)
    assert [(r["id"], r["kind"], r["x"], r["sill"], r["head"], r["width"]) for r in rows] == [("w1", "window", 2000.0, 0.9, 2.1, 1.0), ("d1", "door", 3000.0, 0.0, 2.1, 1.0)]
    assert rows[0]["storey"] == "K" and (rows[0]["z0"], rows[0]["z1"]) == (0.9, 2.1)
    moved = dict(b["sections"][0], line=[[OX - 100, OY + 500], [OX + 1100, OY + 500]],      # a cut at y = OY + 500 crosses w2 only
                 ties=[{"x": 2000.0, "plan": [OX, OY + 500]}, {"x": 3000.0, "plan": [OX + 1000, OY + 500]}], looks=[OX + 500, OY + 700])
    assert [r["id"] for r in sc.openings_crossed(b, moved, model)] == ["w2"]
    assert sc.openings_crossed(b, dict(b["sections"][0], ties=[]), model) == []             # no map: no list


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


def test_parts_shown_lists_what_the_cut_goes_through_and_what_stands_behind_it(tmp_path):
    from shapely.geometry import box
    from wenart2.inspect import section as sc
    b = job_project(tmp_path)
    b["extras"] = [{"id": "x1", "kind": "box"}, {"id": "x2", "kind": "gable"}, {"id": "x3", "kind": "box"}]
    model, sec = recipe.build({k: v for k, v in b.items() if k != "extras"}), b["sections"][0]
    m = sc.SectionMap(b, sec, model.origin)
    at = lambda along, d0, d1, w=1.0: box(*np.r_[m.anchor + m.t * along + m.n * min(d0, d1) - 0.0, m.anchor + m.t * (along + w) + m.n * max(d0, d1)]) \
        if abs(m.t[1]) < 1e-9 else None   # noqa: E731  (the fixture's cut runs along x)
    prism = lambda i, g, z0, z1: {"storey": "extras", "id": f"extra:{i}", "polygon": g, "z0": z0, "z1": z1, "cls": "wall"}   # noqa: E731
    model.prisms += [prism("x1", at(1.0, -0.5, 0.5), 3.0, 4.0),      # the cut plane goes through it
                     prism("x2", at(5.0, -3.0, -2.0), 3.0, 5.0),     # 2 m behind the cut, on the looks side
                     prism("x3", at(8.0, 1.0, 2.0), 0.0, 1.0)]       # in front of the cut: taken away
    rows = sc.parts_shown(b, sec, model)
    assert [(r["id"], r["kind"], r["where"]) for r in rows] == [("x1", "box", "cut"), ("x2", "gable", 2.0)]
    assert rows[0]["x1"] - rows[0]["x0"] == pytest.approx(100.0) and (rows[0]["z0"], rows[0]["z1"]) == (3.0, 4.0)


def test_openings_seen_lists_the_openings_in_walls_that_face_the_cut_from_behind(tmp_path):
    from wenart2.inspect import section as sc
    b = job_project(tmp_path)
    model, sec = recipe.build(b), b["sections"][0]
    m = sc.SectionMap(b, sec, model.origin)
    face = {"id": "f1", "kind": "window", "storey": "K", "mid": tuple(m.anchor + m.t * 4.0 - m.n * 3.0), "dir": tuple(m.t), "width": 2.0, "z0": 1.0, "z1": 2.5}
    front = {**face, "id": "f2", "mid": tuple(m.anchor + m.t * 4.0 + m.n * 3.0)}            # on the side the cut takes away
    far = {**face, "id": "f3", "mid": tuple(m.anchor + m.t * 4.0 - m.n * 30.0)}             # further back than the reach
    model.openings += [face, front, far]
    rows = sc.openings_seen(b, sec, model)
    assert [r["id"] for r in rows if r["id"].startswith("f")] == ["f1"]
    r = next(r for r in rows if r["id"] == "f1")
    assert r["x1"] - r["x0"] == pytest.approx(200.0) and (r["sill"], r["head"], r["behind"]) == (1.0, 2.5, 3.0)
