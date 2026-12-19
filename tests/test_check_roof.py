"""The reader's roof planes into the brief (check/roof.py), on the fixture house: 10 x 8 m (1000 x 800 drawing units of 1 cm),
storeys at 0.0 and 3.0, both 3 m high (the top storey's ceiling at 6.0)."""
import copy
import json
import math
from pathlib import Path

import jsonschema
import pytest

from wenart2.check import roof
from wenart2.check import structure as struct

FIX = Path(__file__).parent / "fixtures"
SCHEMA = json.loads((Path(__file__).parents[1] / "wenart2" / "brief.schema.json").read_text())
EV = {"sheet": "R"}


@pytest.fixture
def brief():
    b = json.loads((FIX / "house.json").read_text())
    b["roof"] = {**b["roof"], "eaves": 6.0, "top": 8.25}
    return b


def plane(pid, outline, fall, slope_pct=None, low=None, high=None):
    return {"id": pid, "outline": outline, "fall": fall, "slope_pct": slope_pct, "low": low, "high": high, "ev": EV, "conf": 0.8}


def gable(dx=0, dy=0, low=6.0, high=8.25):
    """Ridge along x at y = 400, eaves 50 units past the walls; moved by (dx, dy)."""
    m = lambda pts: [[x + dx, y + dy] for x, y in pts]   # noqa: E731
    return [plane("r1", m([[-50, -50], [1050, -50], [1050, 400], [-50, 400]]), m([[500, 400], [500, -50]]), 50, low, high),
            plane("r2", m([[-50, 400], [1050, 400], [1050, 850], [-50, 850]]), m([[500, 400], [500, 850]]), 50, low, high)]


def answer(tmp_path, planes, flat=(), anchor=None, **top):
    d = tmp_path / "read"
    d.mkdir(exist_ok=True)
    a = {"sheet": "R", "planes": planes, "flat": list(flat), "unread": [], **top}
    if anchor:
        a["anchor"] = anchor
    (d / "roof_planes.json").write_text(json.dumps(a))
    return d


def valid(b):
    jsonschema.Draft202012Validator(SCHEMA).validate(b)


def test_planes_go_into_the_roof_with_a_unit_fall_and_a_pitch(tmp_path, brief):
    notes = roof.convert(brief, answer(tmp_path, gable()))
    valid(brief)
    r = brief["roof"]
    assert r["planes_storey"] == "1. KAT" and r["flats"] == [] and [p["id"] for p in r["planes"]] == ["r1", "r2"]
    p = r["planes"][0]
    assert p["fall"] == [0.0, -1.0] and p["pitch"] == pytest.approx(math.degrees(math.atan(0.5)))
    assert (p["low"], p["high"], p["by"], p["ev"]) == (6.0, 8.25, "model", EV)
    assert notes[-1].startswith("roof planes: 2 planes and 0 flats")


def test_a_brief_without_a_roof_gets_one(tmp_path, brief):
    del brief["roof"]
    roof.convert(brief, answer(tmp_path, gable()))
    valid(brief)
    assert brief["roof"]["form"] == "flat" and len(brief["roof"]["planes"]) == 2


def test_no_file_or_a_dropped_answer_changes_nothing(tmp_path, brief):
    before = copy.deepcopy(brief)
    assert roof.convert(brief, tmp_path) == [] and brief == before
    notes = roof.convert(brief, answer(tmp_path, gable(), dropped=True, dropped_why="0.9 with against 1.2 without"))
    assert brief == before and "dropped by the gate" in notes[0]


def anchored(brief):
    for s in brief["storeys"]:
        s["anchor"] = {"name": "1/A", "at": [0, 0], "ev": EV, "conf": 0.9, "by": "model"}
    return brief


def test_the_anchor_moves_the_planes_into_the_storeys_plan(tmp_path, brief):
    anchored(brief)
    a = {"at": [5000, 3000], "same_as": [0, 0], "storey": "1. KAT", "ev": EV, "conf": 0.9}
    roof.convert(brief, answer(tmp_path, gable(5000, 3000), anchor=a))
    valid(brief)
    assert brief["roof"]["planes"][0]["outline"][0] == [-50, -50]


def test_no_anchor_when_the_storeys_have_one_or_an_unknown_storey_leaves_them_out(tmp_path, brief):
    anchored(brief)
    before = copy.deepcopy(brief)
    assert "no anchor" in roof.convert(brief, answer(tmp_path, gable()))[0] and brief == before
    a = {"at": [0, 0], "same_as": [0, 0], "storey": "ÇATI", "ev": EV, "conf": 0.9}
    assert "not a storey" in roof.convert(brief, answer(tmp_path, gable(), anchor=a))[0] and brief == before


def test_planes_beside_the_building_are_left_out(tmp_path, brief):
    before = copy.deepcopy(brief)
    notes = roof.convert(brief, answer(tmp_path, gable(3000, 0)))
    assert brief == before and "not over the building" in notes[-1]


def test_bad_planes_give_notes(tmp_path, brief):
    good = gable()
    bad = [plane("b1", [[0, 0], [100, 0]], [[0, 0], [0, 1]], 30),
           plane("b2", [[0, 0], [100, 0], [200, 0]], [[0, 0], [0, 1]], 30),
           plane("b3", good[0]["outline"], [[5, 5], [5, 5]], 30),
           plane("b4", good[0]["outline"], [[500, 400]], 30),
           plane("b5", good[0]["outline"], [[500, 400], [500, -50]], None, 8.0, 7.0),
           plane("b6", good[0]["outline"], [[500, 400], [500, -50]], None, 6.0, 20.0)]
    flats = [{"id": "f1", "kind": "chimney", "outline": good[0]["outline"], "level": 9.0},
             {"id": "f2", "kind": "tower", "outline": good[0]["outline"]}]
    notes = roof.convert(brief, answer(tmp_path, good + bad, flats))
    valid(brief)
    assert [p["id"] for p in brief["roof"]["planes"]] == ["r1", "r2"] and brief["roof"]["flats"] == []
    for pid, word in (("b1", "fewer than 3"), ("b2", "without area"), ("b3", "one"), ("b4", "no fall"), ("b5", "not below"),
                      ("b6", "steeper"), ("f1", "chimney"), ("f2", "no level")):
        assert any(n.startswith(("plane " if pid[0] == "b" else "flat ") + pid + ":") and word in n for n in notes), pid


def test_levels_from_high_and_the_pitch_and_from_high_and_the_eaves(tmp_path, brief):
    # case 2: high and its own slope, no low: low = high - s run; case 5: high only, the eaves well below it: from the eaves
    p2 = plane("c2", gable()[0]["outline"], [[500, 400], [500, -50]], 50, None, 8.25)
    p5 = plane("c5", gable()[1]["outline"], [[500, 400], [500, 850]], None, None, 8.25)
    roof.convert(brief, answer(tmp_path, [p2, p5]))
    r, ceil = brief["roof"], roof.ceiling(brief)
    assert roof.plane_levels(r["planes"][0], r, ceil, 0.01)[:2] == pytest.approx((8.25 - 0.5 * 4.5, 8.25))
    assert roof.plane_levels(r["planes"][1], r, ceil, 0.01)[:2] == pytest.approx((6.0, 8.25))


def test_a_plane_without_levels_must_lie_over_the_top_storey(tmp_path, brief):
    wing = plane("r14", [[1100, 0], [1600, 0], [1600, 800], [1100, 800]], [[1350, 400], [1600, 400]], 30)   # beside the building
    notes = roof.convert(brief, answer(tmp_path, gable(low=None, high=None) + [wing]))
    assert [p["id"] for p in brief["roof"]["planes"]] == ["r1", "r2"]
    assert "plane r14: no level and not over the top storey: left out" in notes


def extra(xid, kind, outline, z0, z1, **k):
    return {"id": xid, "kind": kind, "outline": outline, "z0": z0, "z1": z1, "ev": EV, "conf": 0.7, "by": "model", **k}


def test_extras_the_planes_draw_again_are_replaced_and_others_stay(tmp_path, brief):
    tower = {"id": "t1", "kind": "tower", "outline": [[100, 100], [300, 100], [300, 300], [100, 300]], "level": 9.2, "ev": EV}
    brief["extras"] = [extra("x1", "gable", [[100, -40], [300, -40], [300, 0], [100, 0]], 5.8, 6.6, axis=[1, 0]),  # a roof in the plane, ridge across its fall
                       extra("x2", "box", [[600, 500], [650, 500], [650, 550], [600, 550]], 6.5, 9.0),          # a chimney
                       extra("x3", "lean_to", [[100, -45], [300, -45], [300, -5], [100, -5]], 2.8, 3.4, axis=[0, -1]),  # far lower
                       extra("x4", "box", [[110, 110], [290, 110], [290, 290], [110, 290]], 6.0, 9.0,
                             posts=[[120, 120]])]                                                       # the tower
    roof.convert(brief, answer(tmp_path, gable(), [tower]))
    gone, notes = roof.replace_extras(brief)
    valid(brief)
    assert [x["id"] for x in gone] == ["x1", "x4"] and [x["id"] for x in brief["extras"]] == ["x2", "x3"]
    assert notes == ["extra x1: replaced by the roof plan's planes", "extra x4: replaced by the roof plan's planes"]
    assert gone[1]["posts"] == [[120, 120]]                                     # the posts go with it


def test_a_tower_stands_for_an_elevations_box_and_never_for_a_plan_part(tmp_path, brief):
    tower = {"id": "t1", "kind": "tower", "outline": [[100, 100], [300, 100], [300, 300], [100, 300]], "level": 16.0, "ev": EV}
    col = [[150, 150], [170, 150], [170, 170], [150, 170]]
    brief["extras"] = [extra("c1", "box", col, -2.8, 0.2, cls="wall", plan=True),     # columns under the tower: they stay
                       extra("c2", "box", col, 0.2, 3.5, cls="wall", plan=True),
                       extra("c3", "box", col, 3.0, 6.5, cls="wall", plan=True),      # a plan part up into the roof: stays too
                       extra("x4", "box", [[110, 110], [290, 110], [290, 290], [110, 290]], 5.5, 6.2)]    # the tower as an elevation gave it, hardly above the ceiling (6.0)
    roof.convert(brief, answer(tmp_path, gable(), [tower]))
    gone, _ = roof.replace_extras(brief)
    assert [x["id"] for x in gone] == ["x4"] and [x["id"] for x in brief["extras"]] == ["c1", "c2", "c3"]


def test_extras_stay_when_no_plane_covers_them_and_a_fix_to_a_replaced_one_is_skipped(tmp_path, brief):
    brief["extras"] = [extra("x1", "gable", [[100, -40], [300, -40], [300, 0], [100, 0]], 5.8, 6.6, axis=[1, 0])]
    assert roof.replace_extras(brief) == ([], [])                               # no planes yet
    roof.convert(brief, answer(tmp_path, gable()))
    gone, _ = roof.replace_extras(brief)
    assert [x["id"] for x in gone] == ["x1"] and "extras" not in brief
    (tmp_path / "read" / "structure.json").write_text(json.dumps({"fixes": [
        {"id": "s1", "what": "extra", "name": "x1", "set": {"z1": 7.0}, "ev": EV, "conf": 0.7}]}))
    before, notes = struct.apply_late(brief, tmp_path / "read", ["x1"])
    assert before == {} and notes == ["s1: the extra 'x1' is replaced by the roof plan's planes; not applied"]


def test_a_gable_part_whose_ridge_runs_along_the_planes_fall_is_a_dormer_and_stays(tmp_path, brief):
    brief["extras"] = [extra("d1", "gable", [[400, 100], [520, 100], [520, 300], [400, 300]], 6.6, 7.4, axis=[0, 1]),   # on the south plane, ridge along its fall
                       extra("g1", "gable", [[400, 100], [520, 100], [520, 300], [400, 300]], 6.6, 7.4, axis=[1, 0])]   # the same place, ridge across it
    roof.convert(brief, answer(tmp_path, gable()))
    gone, notes = roof.replace_extras(brief)
    assert [x["id"] for x in gone] == ["g1"] and [x["id"] for x in brief["extras"]] == ["d1"]
    assert notes[0].startswith("extra d1: its ridge runs along the fall of the plane under it")
