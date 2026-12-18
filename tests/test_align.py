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


def stairs(x0, y0, x1, y1):
    return [{"outline": rect(x0, y0, x1, y1), "ev": {"sheet": "p1"}, "conf": 0.9, "by": "model"}]


def test_align_falls_back_without_a_common_pair(tmp_path):
    b = two_plan_brief()
    b["storeys"][1]["stairs"] = stairs(DX + 100, 100, DX + 200, 400)
    write_ingest(tmp_path, [("a", [-100, -100, 1100, 900], labels(0)), ("b", [DX - 100, -100, DX + 1100, 900], labels(DX, with_c=False))])
    notes = align.align(b, tmp_path)
    a0, a1 = b["storeys"][0]["anchor"], b["storeys"][1]["anchor"]
    # the ground plan has no stairs: every storey takes the outline's centre, not a stairs centre on one and an outline centre on another
    assert (a0["at"], a0["name"], a0["conf"]) == ([500, 400], "outline centre", 0.3)
    assert (a1["at"], a1["name"]) == ([DX + 500, 400], "outline centre")
    assert "no up-axis and across-axis" in notes[0] and "outline centre" in notes[1] and "ZEMIN" in notes[1] and "1. KAT" in notes[1]
    b["storeys"][0]["anchor"] = None
    b["storeys"][0]["stairs"] = stairs(100, 100, 200, 400)
    b["storeys"][1]["anchor"] = None
    align.align(b, tmp_path)
    assert [s["anchor"]["name"] for s in b["storeys"][:2]] == ["stairs centre"] * 2
    jsonschema.Draft202012Validator(SCHEMA).validate(b)


def test_existing_anchor_is_kept(tmp_path):
    b = two_plan_brief()
    mine = {"name": "3/C", "at": [200, 300], "ev": {}, "conf": 1.0, "by": "model"}
    b["storeys"][0]["anchor"] = mine
    write_ingest(tmp_path, [("a", [-100, -100, 1100, 900], labels(0)), ("b", [DX - 100, -100, DX + 1100, 900], labels(DX))])
    notes = align.align(b, tmp_path)
    assert b["storeys"][0]["anchor"] == mine and b["storeys"][1]["anchor"]["name"] == "3/C" and b["storeys"][1]["anchor"]["at"] == [200 + DX, 300]
    assert "ZEMIN" in notes[0] and "1. KAT" in notes[0]            # the line names who was stacked how


def test_reader_anchor_is_carried_to_a_sheet_without_it_by_the_offset_to_the_stairs(tmp_path):
    """The reader's crossing "9/Z" is not drawn on the second plan: its point is carried over from the stairs' centre."""
    b = two_plan_brief()
    mine = {"name": "9/Z", "at": [250, 350], "ev": {}, "conf": 1.0, "by": "model"}
    b["storeys"][0]["anchor"] = mine
    b["storeys"][0]["stairs"] = stairs(100, 100, 200, 400)               # centre (150, 250): the point is (+100, +100) from it
    b["storeys"][1]["stairs"] = stairs(DX + 100, 100, DX + 200, 400)
    write_ingest(tmp_path, [("a", [-100, -100, 1100, 900], labels(0)), ("b", [DX - 100, -100, DX + 1100, 900], labels(DX))])
    notes = align.align(b, tmp_path)
    a0, a1 = b["storeys"][0]["anchor"], b["storeys"][1]["anchor"]
    assert a0 == mine and (a1["name"], a1["at"], a1["by"]) == ("9/Z", [DX + 250, 350], "code")
    assert "carried" in notes[0] and "1. KAT" in notes[0]
    m = recipe.build(b)                                                   # the stairs stand on each other: so do the storeys
    assert storey_bounds(m, "1. KAT") == pytest.approx(storey_bounds(m, "ZEMIN"), abs=1e-6)


def test_without_a_storey_that_has_both_every_storey_stacks_on_the_stairs_and_the_readers_anchor_is_overwritten(tmp_path):
    b = two_plan_brief()
    b["storeys"][0]["anchor"] = {"name": "9/Z", "at": [250, 350], "ev": {}, "conf": 1.0, "by": "model"}      # no stairs on that storey
    b["storeys"][1]["stairs"] = stairs(DX + 100, 100, DX + 200, 400)
    write_ingest(tmp_path, [("a", [-100, -100, 1100, 900], labels(0)), ("b", [DX - 100, -100, DX + 1100, 900], labels(DX))])
    notes = align.align(b, tmp_path)
    assert [(s["anchor"]["name"], s["anchor"]["by"]) for s in b["storeys"][:2]] == [("outline centre", "code")] * 2     # one kind for both
    assert b["storeys"][0]["anchor"]["at"] == [500, 400] and "overwritten" in notes[0]
    b["storeys"][0]["stairs"] = stairs(100, 100, 200, 400)
    b["storeys"][0]["anchor"] = {"name": "9/Z", "at": [250, 350], "ev": {}, "conf": 1.0, "by": "model"}
    b["storeys"][1]["anchor"] = None
    b["storeys"][1]["stairs"] = []
    align.align(b, tmp_path)
    assert [s["anchor"]["name"] for s in b["storeys"][:2]] == ["outline centre"] * 2           # the second has no stairs now


def test_a_label_is_any_short_text_on_two_places_of_one_line_whatever_it_says(tmp_path):
    b = two_plan_brief()
    def sheet(dx):
        return labels(dx, up="AB1", across="x") + [txt(f"L{dx}", "LONG", 700 + dx, -50), txt(f"M{dx}", "LONG", 700 + dx, 850)]   # 4 characters: not a label
    write_ingest(tmp_path, [("a", [-100, -100, 1100, 900], sheet(0)), ("b", [DX - 100, -100, DX + 1100, 900], sheet(DX))])
    notes = align.align(b, tmp_path)
    assert b["storeys"][0]["anchor"]["name"] == "AB1/x" and "AB1/x" in notes[0]
    assert set(align.axes(sheet(0))["up"]) == {"AB1"}


def test_the_sets_anchor_axes_win(tmp_path):
    b = two_plan_brief()
    both = lambda dx: labels(dx) + [txt(f"P{dx}", "5", 600 + dx, -50), txt(f"Q{dx}", "5", 600 + dx, 850),            # noqa: E731
                                    txt(f"V{dx}", "D", -50 + dx, 500), txt(f"W{dx}", "D", 1050 + dx, 500)]
    write_ingest(tmp_path, [("a", [-100, -100, 1100, 900], both(0)), ("b", [DX - 100, -100, DX + 1100, 900], both(DX))])
    b2 = copy.deepcopy(b)
    align.align(b2, tmp_path)
    assert b2["storeys"][0]["anchor"]["name"] == "3/D"                                 # reading order, without a say
    align.align(b, tmp_path, {"up": "5", "across": "D", "ev": "x"})
    assert [s["anchor"]["name"] for s in b["storeys"][:2]] == ["5/D", "5/D"] and b["storeys"][1]["anchor"]["at"] == [600 + DX, 500]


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


def test_strays_and_derived_sheets_are_no_ingest_sheets_for_the_axis_labels(tmp_path):
    """strays.json (its region covers all of model space) and the derived jsons must not win the overlap and hide the labels."""
    b = two_plan_brief()
    write_ingest(tmp_path, [("a", [-100, -100, 1100, 900], labels(0)), ("b", [DX - 100, -100, DX + 1100, 900], labels(DX)),
                            ("strays", [-5000, -5000, 9000, 5000], [txt("S1", "ZEMIN KAT PLANI", 400, -300)]),
                            ("a_r", [-100, -100, 1100, 900], [])])
    (tmp_path / "index.json").write_text(json.dumps({"sheets": [], "derived": [
        {"id": "a", "region": [-100, -100, 1100, 900], "files": {"png": "a_r.png", "json": "a_r.json", "segments": "a_r.segments.npz", "tiles": "a_r_tiles"}}]}))
    assert [d["id"] for d in align._ingest_sheets(tmp_path)] == ["a", "b"]
    align.align(b, tmp_path)
    assert [s["anchor"]["at"] for s in b["storeys"][:2]] == [[200, 300], [200 + DX, 300]]


def test_a_reader_sheet_takes_its_own_derived_texts(tmp_path):
    """The reader's sheet p1 is a derived sheet (several pieces joined): its own labels are the ones that count."""
    b = two_plan_brief()
    write_ingest(tmp_path, [("p1", [-100, -100, 1100, 900], []), ("p1_r", [-100, -100, 1100, 900], labels(0)),
                            ("p2", [DX - 100, -100, DX + 1100, 900], labels(DX))])
    (tmp_path / "p1_r.segments.npz").write_bytes(b"")
    (tmp_path / "index.json").write_text(json.dumps({"sheets": [], "derived": [
        {"id": "p1", "region": [-100, -100, 1100, 900], "files": {"png": "p1_r.png", "json": "p1_r.json", "segments": "p1_r.segments.npz", "tiles": "p1_r_tiles"}}]}))
    align.align(b, tmp_path)
    assert b["storeys"][0]["anchor"]["at"] == [200, 300] and b["storeys"][0]["anchor"]["ev"]["sheet"] == "p1"
