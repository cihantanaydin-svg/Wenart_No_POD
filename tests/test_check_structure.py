"""check.structure: the inspector's roof and storey fixes go into the brief; `before` keeps what was there."""
import json

import jsonschema

from test_check import run as run_check
from wenart2.check import __main__ as check_main
from wenart2.check import structure as st
from wenart2.check.merge import SCHEMA

EV = {"sheet": "s01"}


def brief():
    return {"storeys": [{"name": "ZEMİN KAT", "level": 0.0, "height": 3.0}, {"name": "TERAS KAT", "level": 3.0, "height": 3.0}],
            "roof": {"form": "gable", "pitch": 30, "top": 7.9, "eaves": 6.0, "overhang": None, "ev": EV, "conf": 0.7, "by": "model"}}


def fix(fid, **k):
    return {"id": fid, "what": "roof", "set": {"top": 8.2}, "ev": EV, "conf": 0.8, **k}


def apply(tmp_path, *fixes, b=None):
    (tmp_path / "structure.json").write_text(json.dumps({"fixes": list(fixes), "unread": []}))
    b = b or brief()
    return b, *st.apply(b, tmp_path)


def test_no_file_gives_nothing(tmp_path):
    b = brief()
    assert st.apply(b, tmp_path) == ({}, []) and b == brief()


def test_roof_keys_are_set_and_before_is_recorded(tmp_path):
    b, before, notes = apply(tmp_path, fix("f1", set={"top": 7.55, "overhang": 0.8, "ridge": "y", "form": "hip"}))
    assert notes == []
    assert (b["roof"]["top"], b["roof"]["overhang"], b["roof"]["ridge"], b["roof"]["form"]) == (7.55, 0.8, "y", "hip") and b["roof"]["eaves"] == 6.0
    assert before == {"f1": {"roof": {"top": 7.9, "overhang": None, "ridge": None, "form": "gable"}}}


def test_storey_height_is_set_by_name(tmp_path):
    b, before, notes = apply(tmp_path, {"id": "f2", "what": "storey", "name": "TERAS KAT", "set": {"height": 2.9}, "ev": EV, "conf": 0.7})
    assert notes == [] and b["storeys"][1]["height"] == 2.9 and b["storeys"][0]["height"] == 3.0
    assert before == {"f2": {"storey": "TERAS KAT", "height": 3.0}}


def test_a_roof_is_made_when_the_brief_has_none_and_the_fix_gives_a_form(tmp_path):
    b = brief()
    del b["roof"]
    b, before, notes = apply(tmp_path, fix("f1", set={"top": 7.0}), fix("f2", set={"form": "flat", "top": 7.0}), b=b)
    assert len(notes) == 1 and notes[0].startswith("f1:") and b["roof"]["form"] == "flat" and list(before) == ["f2"]


def test_bad_fixes_are_noted_and_not_applied(tmp_path):
    bad = [fix("a", set={"colour": "red"}), fix("b", set={"form": "dome"}), fix("c", set={"top": "high"}), fix("d", set={"top": True}),
           fix("e", set={"ridge": "z"}), {"id": "g", "what": "storey", "name": "NOPE", "set": {"height": 3.0}},
           {"id": "h", "what": "storey", "name": "TERAS KAT", "set": {"height": "tall"}},
           {"id": "i", "what": "storey", "name": "TERAS KAT", "set": {"level": 5.0}}, {"id": "j", "what": "wall", "set": {"x": 1}}, fix("k", set={})]
    b, before, notes = apply(tmp_path, *bad)
    assert before == {} and b == brief()
    assert [n.split(":")[0] for n in notes] == list("abcdeghijk") and all(n.endswith("not applied") for n in notes)


def test_a_dropped_fix_is_skipped(tmp_path):
    b, before, notes = apply(tmp_path, fix("f1", dropped=True, dropped_why="worse"), fix("f2", set={"top": 8.0}))
    assert list(before) == ["f2"] and b["roof"]["top"] == 8.0 and notes == []


def test_check_run_applies_the_fixes_and_stays_valid(tmp_path):
    run_check(tmp_path)                                         # makes the ingest and reader files
    read = tmp_path / "read"
    s = json.loads((read / "set.json").read_text())
    s["roof"] = {"form": "gable", "pitch": 30, "top": 7.9, "eaves": None, "overhang": None, "ev": EV, "conf": 0.7, "by": "model"}
    (read / "set.json").write_text(json.dumps(s))
    (read / "structure.json").write_text(json.dumps({"fixes": [
        fix("f1", set={"top": 8.3, "eaves": 6.5}), {"id": "f2", "what": "storey", "name": "ZEMİN KAT", "set": {"height": 2.8}, "ev": EV, "conf": 0.5},
        fix("f3", set={"form": "dome"})]}))
    totals, errors = check_main.run(tmp_path / "ingest", read, tmp_path / "out")
    load = lambda n: json.loads((tmp_path / "out" / n).read_text())  # noqa: E731
    assert errors == [] and totals["valid"]
    brief_out, check, notes = load("brief.json"), load("check.json"), load("notes.json")
    assert brief_out["roof"]["top"] == 8.3 and brief_out["roof"]["eaves"] == 6.5
    assert brief_out["storeys"][0]["height"] == 2.8
    assert check["structure"] == {"f1": {"roof": {"top": 7.9, "eaves": None}}, "f2": {"storey": "ZEMİN KAT", "height": 3.0}}
    assert len(notes["structure"]) == 1 and notes["structure"][0].startswith("f3:")
    jsonschema.Draft202012Validator(SCHEMA).validate(brief_out)


# ---------------------------------------------------------------- the fix to an extra

def with_extras():
    b = brief()
    b["extras"] = [{"id": "x6", "kind": "gable", "outline": [[0, 0], [100, 0], [100, 100], [0, 100]], "z0": 3.0, "z1": 5.0, "axis": [0.0, -1.0]},
                   {"id": "c1", "kind": "box", "outline": [[0, 0], [10, 0], [10, 10], [0, 10]], "z0": 3.0, "z1": 4.0}]
    return b


def efix(fid, name="x6", **s):
    return {"id": fid, "what": "extra", "name": name, "set": s, "ev": EV, "conf": 0.7}


def test_an_extra_fix_sets_kind_and_levels_and_keeps_the_old_ones(tmp_path):
    (tmp_path / "structure.json").write_text(json.dumps({"fixes": [efix("f1", kind="hip", z1=5.5), efix("f2", z0=2.5)]}))
    b = with_extras()
    before, notes = st.apply_extras(b, tmp_path)
    assert notes == [] and (b["extras"][0]["kind"], b["extras"][0]["z0"], b["extras"][0]["z1"]) == ("hip", 2.5, 5.5)
    assert before == {"f1": {"extra": "x6", "values": {"kind": "gable", "z1": 5.0}}, "f2": {"extra": "x6", "values": {"z0": 3.0}}}
    assert b["extras"][1] == with_extras()["extras"][1]
    assert not list(jsonschema.Draft202012Validator({"$defs": SCHEMA["$defs"], "$ref": "#/$defs/extra"}).iter_errors(b["extras"][0]))


def test_the_other_functions_leave_extra_fixes_alone_and_the_reverse(tmp_path):
    (tmp_path / "structure.json").write_text(json.dumps({"fixes": [efix("f1", kind="hip"), fix("f2")]}))
    b = with_extras()
    before, notes = st.apply(b, tmp_path)
    assert notes == [] and list(before) == ["f2"] and b["extras"] == with_extras()["extras"]
    assert list(st.apply_extras(b, tmp_path)[0]) == ["f1"] and b["roof"]["top"] == 8.2


def test_bad_extra_fixes_are_noted_and_not_applied(tmp_path):
    bad = [efix("a", name="nope", kind="hip"), efix("b", colour="red"), efix("c", kind="dome"), efix("d", z1="high"), efix("e", z1=2.0),
           efix("f", z0=9.0), efix("g", kind="lean_to", name="c1"), efix("h", z1=True), efix("i"), efix("j", kind="box"), efix("k", z0=3.0, z1=3.0)]
    (tmp_path / "structure.json").write_text(json.dumps({"fixes": bad + [{**efix("l", kind="hip"), "dropped": True}]}))
    b = with_extras()
    before, notes = st.apply_extras(b, tmp_path)
    assert before == {} and b == with_extras()
    assert [n.split(":")[0] for n in notes] == list("abcdefghijk") and all(n.endswith("not applied") for n in notes)


def test_no_file_gives_no_extra_fixes(tmp_path):
    assert st.apply_extras(with_extras(), tmp_path) == ({}, [])


def test_check_run_applies_an_extra_fix_after_the_extras_are_made(tmp_path, monkeypatch):
    run_check(tmp_path)
    read = tmp_path / "read"
    made = [{"id": "x6", "kind": "gable", "outline": [[0, 0], [100, 0], [100, 100], [0, 100]], "z0": 3.0, "z1": 5.0, "axis": [0.0, -1.0]}]
    monkeypatch.setattr(check_main.ext, "convert", lambda brief, report, rd: (made, ["a note"]))
    (read / "structure.json").write_text(json.dumps({"fixes": [efix("f1", kind="hip"), efix("f2", name="zz", kind="hip")]}))
    totals, errors = check_main.run(tmp_path / "ingest", read, tmp_path / "out")
    load = lambda n: json.loads((tmp_path / "out" / n).read_text())  # noqa: E731
    assert errors == [] and totals["valid"]
    assert load("brief.json")["extras"][0]["kind"] == "hip"
    assert load("check.json")["structure"] == {"f1": {"extra": "x6", "values": {"kind": "gable"}}}
    assert load("notes.json")["structure"] == ["f2: no extra with the id 'zz'; not applied"] and load("notes.json")["extras"] == ["a note"]
