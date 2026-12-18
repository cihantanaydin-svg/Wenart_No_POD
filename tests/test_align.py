import copy
import json
from pathlib import Path

import jsonschema
import pytest

from wenart2.build import recipe
from wenart2.check import align, merge
from wenart2.check import __main__ as check_main

FIX = Path(__file__).parent / "fixtures"
SCHEMA = json.loads((Path(__file__).parents[1] / "wenart2" / "brief.schema.json").read_text())
DX = 3000.0   # drawing units (cm): the second plan is drawn 30 m to the right


def txt(h, t, x, y):
    return {"handle": h, "layer": "YAZI", "text": t, "x": x, "y": y, "height": 10, "rotation": 0.0}


def labels(dx, with_c=True, up="3", across="C"):
    """An up axis `up` (bubbles at the bottom and the top of the sheet) and an across axis `across` (bubbles at both ends)."""
    t = [txt(f"U1_{dx}", up, 200 + dx, -50), txt(f"U2_{dx}", up, 200 + dx, 850),
         txt(f"X{dx}", "7", 500 + dx, 400)]                                    # a single 7: not an axis
    if with_c:
        t += [txt(f"A1_{dx}", across, -50 + dx, 300), txt(f"A2_{dx}", across, 1050 + dx, 300)]
    return t


def write_ingest(d, sheets):
    d.mkdir(exist_ok=True)
    for sid, region, texts in sheets:
        (d / f"{sid}.json").write_text(json.dumps({"id": sid, "region": region, "texts": texts}))
    (d / "index.json").write_text(json.dumps({"sheets": []}))


def rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def two_plan_brief():
    """A ground plan at x 0..1000 and a first floor drawn DX further right; the axes cross at (200, 300) on both."""
    it = {"ev": {"sheet": "p1"}, "conf": 0.9, "by": "model"}
    return {"project": "t", "unit_m": 0.01,
            "sheets": [{**it, "id": "p1", "role": "plan", "region": [-100, -100, 1100, 900]},
                       {**it, "id": "p2", "role": "plan", "region": [DX - 100, -100, DX + 1100, 900]}],
            "storeys": [{**it, "name": "ZEMIN", "level": 0.0, "height": 3.0, "sheet": "p1", "outline": rect(0, 0, 1000, 800)},
                        {**it, "name": "1. KAT", "level": 3.0, "height": 3.0, "sheet": "p2", "outline": rect(DX, 0, DX + 1000, 800)},
                        {**it, "name": "2. KAT", "level": 6.0, "height": 3.0, "like": "1. KAT"}]}


def storey_bounds(m, name):
    return next(s["footprint"] for s in m.storeys if s["name"] == name).bounds


def test_anchored_storeys_stack_and_unanchored_sit_side_by_side():
    b = two_plan_brief()
    m = recipe.build(copy.deepcopy(b))
    assert storey_bounds(m, "1. KAT")[0] - storey_bounds(m, "ZEMIN")[0] == pytest.approx(DX * 0.01)   # 30 m apart
    it = {"ev": {"sheet": "p1"}, "conf": 1.0, "by": "code"}
    b["storeys"][0]["anchor"] = {**it, "name": "3/C", "at": [200, 300]}
    b["storeys"][1]["anchor"] = {**it, "name": "3/C", "at": [200 + DX, 300]}
    jsonschema.Draft202012Validator(SCHEMA).validate(b)
    m = recipe.build(b)
    for name in ("ZEMIN", "1. KAT", "2. KAT"):          # the like storey takes its model's anchor
        assert storey_bounds(m, name) == pytest.approx(storey_bounds(m, "ZEMIN"), abs=1e-6)


def test_align_finds_the_common_crossing(tmp_path):
    b = two_plan_brief()
    # on sheet 2 the first axis label "1" exists only there, "2" is on both but ambiguous on sheet 1: "3" and "C" win
    t1 = labels(0) + [txt("E1", "2", 400, -50), txt("E2", "2", 400, 850), txt("E3", "2", 600, -50), txt("E4", "2", 600, 850)]
    t2 = labels(DX) + [txt("F1", "1", 100 + DX, -50), txt("F2", "1", 100 + DX, 850)]
    write_ingest(tmp_path, [("a", [-100, -100, 1100, 900], t1), ("b", [DX - 100, -100, DX + 1100, 900], t2)])
    notes = align.align(b, tmp_path)
    a0, a1 = b["storeys"][0]["anchor"], b["storeys"][1]["anchor"]
    assert (a0["name"], a0["at"], a0["by"]) == ("3/C", [200, 300], "code")
    assert a1["at"] == [200 + DX, 300] and set(a1["ev"]["handles"]) == {f"U1_{DX}", f"U2_{DX}", f"A1_{DX}", f"A2_{DX}"}
    assert "anchor" not in b["storeys"][2] and "3/C" in notes[0]
    m = recipe.build(b)
    assert storey_bounds(m, "1. KAT") == pytest.approx(storey_bounds(m, "ZEMIN"), abs=1e-6)


def test_reader_sheet_that_is_a_part_of_an_ingest_sheet(tmp_path):
    """Two reader sheets inside one ingest sheet: only the texts in each region count."""
    b = two_plan_brief()
    write_ingest(tmp_path, [("a", [-100, -100, DX + 1100, 900], labels(0) + labels(DX))])
    align.align(b, tmp_path)
    assert [s["anchor"]["at"] for s in b["storeys"][:2]] == [[200, 300], [200 + DX, 300]]
    assert {s["anchor"]["ev"]["sheet"] for s in b["storeys"][:2]} == {"a"}


def test_align_falls_back_without_a_common_pair(tmp_path):
    b = two_plan_brief()
    b["storeys"][1]["stairs"] = [{"outline": rect(DX + 100, 100, DX + 200, 400), "ev": {"sheet": "p2"}, "conf": 0.9, "by": "model"}]
    write_ingest(tmp_path, [("a", [-100, -100, 1100, 900], labels(0)), ("b", [DX - 100, -100, DX + 1100, 900], labels(DX, with_c=False))])
    notes = align.align(b, tmp_path)
    a0, a1 = b["storeys"][0]["anchor"], b["storeys"][1]["anchor"]
    assert a0["at"] == [500, 400] and a0["conf"] == 0.3 and a0["name"] == "outline centre"     # no stairs: the outline's centre
    assert a1["at"] == [DX + 150, 250] and a1["name"] == "stairs centre"
    assert len(notes) == 1 and "no up-axis and across-axis" in notes[0]
    jsonschema.Draft202012Validator(SCHEMA).validate(b)


def test_existing_anchor_is_kept(tmp_path):
    b = two_plan_brief()
    mine = {"name": "X/Y", "at": [1, 2], "ev": {}, "conf": 1.0, "by": "model"}
    b["storeys"][0]["anchor"] = mine
    write_ingest(tmp_path, [("a", [-100, -100, 1100, 900], labels(0)), ("b", [DX - 100, -100, DX + 1100, 900], labels(DX))])
    align.align(b, tmp_path)
    assert b["storeys"][0]["anchor"] == mine and b["storeys"][1]["anchor"]["name"] == "3/C"


def test_unknown_plan_keys_go_to_notes_not_to_the_brief(tmp_path):
    b = two_plan_brief()
    (tmp_path / "set.json").write_text(json.dumps({**b, "storeys": [{**b["storeys"][0], "outline": None}]}))
    (tmp_path / "plan_p1.json").write_text(json.dumps({"storey": "ZEMIN", "sheet": "p1", "outline": rect(0, 0, 1000, 800),
                                                       "outline_ev": {"text": "x"}, "anchor": {"name": "3/C", "at": [200, 300], "ev": {}, "conf": 1, "by": "model"}}))
    brief, notes = merge.merge(tmp_path)
    assert "outline_ev" not in brief["storeys"][0] and notes["extra"]["plan_p1"] == {"outline_ev": {"text": "x"}}
    assert brief["storeys"][0]["anchor"]["at"] == [200, 300]
    jsonschema.Draft202012Validator(SCHEMA).validate(brief)


def test_check_writes_anchors_and_the_fallback_line(tmp_path):
    b = two_plan_brief()
    rd, ing = tmp_path / "read", tmp_path / "ingest"
    rd.mkdir()
    (rd / "set.json").write_text(json.dumps({**b, "storeys": [{k: v for k, v in s.items() if k != "outline"} for s in b["storeys"]]}))
    for st, sh in zip(b["storeys"][:2], ("p1", "p2")):
        (rd / f"plan_{sh}.json").write_text(json.dumps({"storey": st["name"], "sheet": sh, "outline": st["outline"]}))
    write_ingest(ing, [("a", [-100, -100, 1100, 900], labels(0)), ("b", [DX - 100, -100, DX + 1100, 900], labels(DX))])
    totals, errors = check_main.run(ing, rd, tmp_path / "out")
    assert errors == []
    brief = json.loads((tmp_path / "out" / "brief.json").read_text())
    assert [s["anchor"]["name"] for s in brief["storeys"][:2]] == ["3/C", "3/C"]
    assert "3/C" in json.loads((tmp_path / "out" / "check.json").read_text())["align"][0]
