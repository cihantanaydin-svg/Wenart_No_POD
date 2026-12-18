"""Facade check on a synthetic box building: 12 m x 8 m, 2 storeys, north turned 30 degrees clockwise from sheet up.
Drawing units are 1 cm. The plan's top edge faces north, bottom south, right east, left west."""
import copy
import json
from pathlib import Path

import jsonschema
import pytest

from wenart2.check import facade

SCHEMA = json.loads((Path(__file__).parents[1] / "wenart2" / "brief.schema.json").read_text())
UNIT = 0.01
W, D = 1200, 800
# position along the facade in metres, as the elevation seen from outside counts it (south: left to right = plan x,
# north: plan -x, east: plan y, west: plan -y)
EDGE = {"south": (lambda p: (p * 100, 10)), "north": (lambda p: (W - p * 100, D - 10)),
        "east": (lambda p: (W - 10, p * 100)), "west": (lambda p: (10, D - p * 100))}


def item(**k):
    return {"ev": {"sheet": "p1"}, "conf": 0.9, "by": "model", **k}


def plan_opening(oid, side, pos, w, kind="window", height=None, sill=None, rooms=("r1", "out")):
    """An opening on the wall of `side`, its centre `pos` m along the facade (seen from outside, from the left)."""
    along = (lambda c, h: [c - h, c + h])
    if side in ("south", "north"):
        x0, x1 = along(EDGE[side](pos)[0], w * 50)
        y = EDGE[side](pos)[1]
        at = [[min(x0, x1), y], [max(x0, x1), y]]
    else:
        y0, y1 = along(EDGE[side](pos)[1], w * 50)
        x = EDGE[side](pos)[0]
        at = [[x, min(y0, y1)], [x, max(y0, y1)]]
    return item(id=oid, kind=kind, at=at, rooms=list(rooms), width=w, height=height, sill=sill)


def eop(storey, x, w, kind="window", height=1.5, sill=0.9, **k):
    return {"storey": storey, "kind": kind, "x": x, "width": w, "height": height, "sill": sill, **k}


def storey(name, level, openings, like=None):
    s = item(name=name, level=level, height=3.0, sheet="p1")
    if like:
        return {**s, "like": like}
    return {**s, "outline": [[0, 0], [W, 0], [W, D], [0, D]], "anchor": item(name="1/A", at=[0, 0]), "rooms": [], "openings": openings}


def brief_of(storeys, sides):
    return {"project": "box", "unit_m": UNIT, "storeys": storeys,
            "sheets": [item(id="p1", role="plan", region=[0, 0, W, D])] + [item(id=f"e{i}", role="elevation", region=[5000, 0, 7000, 700], zero_y=0.0) for i in range(len(sides))],
            "site": item(north=30, street_side="right", ground_level=0.0),
            "facade": {"sides": [item(side=s, sheet=f"e{i}", openings=o) for i, (s, o) in enumerate(sides)]}}


def box():
    g = [plan_opening("g-s1", "south", 2.0, 1.2), plan_opening("g-s2", "south", 5.0, 1.2, height=1.4),
         plan_opening("g-e1", "east", 4.0, 2.0, kind="glazed_door"),
         plan_opening("g-n1", "north", 3.0, 1.0), plan_opening("g-w1", "west", 3.0, 1.2),
         plan_opening("g-i1", "south", 5.0, 0.9, kind="door", rooms=("r1", "r2"))]
    g[-1]["at"] = [[600, 400], [690, 400]]                       # an inner door, not on the outline
    f = [plan_opening("f-s1", "south", 2.0, 1.2), plan_opening("f-s2", "south", 5.0, 1.2),
         plan_opening("f-e1", "east", 4.0, 2.0, kind="glazed_door"), plan_opening("f-e2", "east", 6.5, 1.2),
         plan_opening("f-n1", "north", 3.0, 1.0), plan_opening("f-n2", "north", 7.0, 1.0),     # f-n2: in the plan only
         plan_opening("f-w1", "west", 3.0, 1.2)]
    south_off = 3000           # the south elevation is drawn mirrored: x runs against the plan axis
    south = [eop("ZEMIN", south_off - 200, 1.2), eop("ZEMIN", south_off - 500, 1.2, height=1.8, sill=0.5, shape="arch", arch_rise=0.4),
             eop("1.KAT", south_off - 200, 1.2), eop("1.KAT", south_off - 500, 1.2)]
    east = [eop("ZEMIN", 8100 + 400, 2.0, kind="glazed_door", height=5.6, sill=0.0, spans=2),
            eop("1.KAT", 8100 + 650, 1.2)]
    north = [eop("ZEMIN", 9000 + 300, 1.0), eop("ZEMIN", 9000 + 900, 1.0),     # the second one is in the elevation only
             eop("1.KAT", 9000 + 300, 1.0)]
    west = [eop("ZEMIN", 7000 + 300, 1.2), eop("1.KAT", 7000 + 300, 1.2)]
    # elevation x is in drawing units (cm): the positions above are metres * 100 plus an arbitrary offset
    return brief_of([storey("ZEMIN", 0.0, g), storey("1.KAT", 3.0, f)],
                    [("south", south), ("east", east), ("north", north), ("west", west)])


@pytest.fixture
def done():
    b = box()
    rep, mism = facade.apply(b)
    return b, rep, mism


def ops(b, si):
    return {o["id"]: o for o in b["storeys"][si]["openings"]}


def test_rows_per_side_and_storey(done):
    b, rep, _ = done
    rows = {(s, st): (r["plan"], r["elevation"], r["matched"]) for s, v in rep["sides"].items() for st, r in v["storeys"].items()}
    assert rows == {("south", "ZEMIN"): (2, 2, 2), ("south", "1.KAT"): (2, 2, 2),
                    ("east", "ZEMIN"): (1, 1, 1), ("east", "1.KAT"): (2, 1, 1),
                    ("north", "ZEMIN"): (1, 2, 1), ("north", "1.KAT"): (2, 1, 1),
                    ("west", "ZEMIN"): (1, 1, 1), ("west", "1.KAT"): (1, 1, 1)}
    assert facade.totals(rep) == {"facade_plan": 12, "facade_elevation": 11, "facade_matched": 10}


def test_mirrored_elevation_and_offset_are_fitted(done):
    _, rep, _ = done
    assert rep["sides"]["south"]["direction"] == -1 and rep["sides"]["south"]["offset_m"] == pytest.approx(30.0, abs=0.01)
    assert rep["sides"]["north"]["direction"] == 1 and rep["sides"]["east"]["direction"] == 1


def test_arch_and_heights_are_copied(done):
    b, _, _ = done
    o = ops(b, 0)["g-s2"]
    assert (o["shape"], o["arch_rise"], o["height"], o["sill"], o["by"]) == ("arch", 0.4, 1.8, 0.5, "code")      # elevation arch wins
    assert "facade e0" in o["ev"]["text"]
    o = ops(b, 0)["g-s1"]
    assert (o["height"], o["sill"], "shape" in o) == (1.5, 0.9, False)                                         # null fields filled, rect not written
    assert ops(b, 1)["f-s1"]["height"] == 1.5
    assert ops(b, 0)["g-i1"]["by"] == "model" and ops(b, 0)["g-i1"]["height"] is None                           # the inner door is not touched
    jsonschema.Draft202012Validator(SCHEMA).validate(b)


def test_two_storey_panel_takes_full_height_and_removes_the_copy_above(done):
    b, rep, _ = done
    g = ops(b, 0)["g-e1"]
    assert (g["height"], g["sill"]) == (5.6, 0.0)
    assert "f-e1" not in ops(b, 1) and "f-e2" in ops(b, 1)
    assert rep["removed"] == [{"storey": "1.KAT", "opening": "f-e1", "side": "east", "panel_x": 8500}]
    assert rep["sides"]["east"]["storeys"]["1.KAT"]["removed"] == 1
    assert ops(b, 1)["f-e2"]["height"] == 1.5


def test_unmatched_lists_and_mismatches(done):
    b, rep, mism = done
    north = rep["sides"]["north"]["storeys"]
    assert [u["id"] for u in north["1.KAT"]["unmatched_plan"]] == ["f-n2"] and north["1.KAT"]["unmatched_elevation"] == []
    assert north["ZEMIN"]["unmatched_plan"] == [] and [u["x"] for u in north["ZEMIN"]["unmatched_elevation"]] == [9900]
    assert all(m["kind"] == "facade" and len(m["crop"]) == 4 for m in mism)
    assert sorted((m["where"], m["storey"]) for m in mism) == [("elevation", "ZEMIN"), ("plan", "1.KAT")]
    plan = next(m for m in mism if m["where"] == "plan")
    assert plan["path"] == "storeys[1].openings[%d]" % [o["id"] for o in b["storeys"][1]["openings"]].index("f-n2") and plan["sheet"] == "p1"
    el = next(m for m in mism if m["where"] == "elevation")
    assert el["path"] == "facade.sides[2].openings[1]" and el["sheet"] == "e2"


def test_front_and_back_sides_follow_street_side():
    site = {"north": None, "street_side": "right"}                                    # the street is on the right (east) of the plan
    assert facade.side_normal("front", site)[0] == pytest.approx((1.0, 0.0))
    assert facade.side_normal("left", site)[0] == pytest.approx((0.0, -1.0))          # seen from the street, left is south
    assert facade.side_normal("front", {})[0] is None
    assert facade.side_normal("north", {"north": 90})[0] == pytest.approx((1.0, 0.0))  # north turned to the right of the sheet


def test_like_storey_keeps_a_shared_plan_unless_all_its_storeys_are_covered():
    def tall(spans):
        g = [plan_opening("g-e1", "east", 4.0, 2.0, kind="glazed_door")]
        f = [plan_opening("f-e1", "east", 4.0, 2.0, kind="glazed_door")]
        east = [eop("G", 8500, 2.0, kind="glazed_door", height=8.0, sill=0.0, spans=spans)]
        b = brief_of([storey("G", 0.0, g), storey("1", 3.0, f), storey("2", 6.0, [], like="1")], [("east", east)])
        return b, facade.apply(b)[0]

    b, rep = tall(3)                                    # the panel runs through 1 and 2: the copy of storey 1 goes, storey 2 uses the same plan
    assert [o["id"] for o in b["storeys"][1]["openings"]] == [] and [r["opening"] for r in rep["removed"]] == ["f-e1"]
    b, rep = tall(2)                                    # it stops under storey 2, which still shows the opening: it stays
    assert [o["id"] for o in b["storeys"][1]["openings"]] == ["f-e1"] and rep["removed"] == []
    assert rep["sides"]["east"]["storeys"]["2"]["unmatched_plan"][0]["id"] == "f-e1"


def shared(east_g, east_1, east_2):
    """Storeys G, 1 and 2 (2 is `like` 1, so it shares storey 1's plan opening f-e1); each reads its own elevation opening."""
    g = [plan_opening("g-e1", "east", 4.0, 1.2)]
    f = [plan_opening("f-e1", "east", 4.0, 1.2)]
    east = [eop("G", 8500, 1.2, **east_g), eop("1", 8500, 1.2, **east_1), eop("2", 8500, 1.2, **east_2)]
    b = brief_of([storey("G", 0.0, g), storey("1", 3.0, f), storey("2", 6.0, [], like="1")], [("east", east)])
    rep, mism = facade.apply(b)
    return b, rep, mism


def test_like_storeys_sharing_a_plan_opening_do_not_overwrite_each_other():
    same = {"height": 1.5, "sill": 0.9}
    b, rep, mism = shared(same, same, {"height": 1.5, "sill": 0.95})             # within 0.10 m: the same opening
    assert mism == [] and (ops(b, 1)["f-e1"]["height"], ops(b, 1)["f-e1"]["sill"]) == (1.5, 0.9)
    b, rep, mism = shared(same, {"height": 1.5, "sill": 0.9}, {"height": 1.8, "sill": 0.5, "shape": "arch", "arch_rise": 0.4})
    o = ops(b, 1)["f-e1"]
    assert (o["height"], o["sill"], "shape" in o) == (1.5, 0.9, False)           # storey 1 filled it first; storey 2's arch changed nothing
    [m] = mism
    assert m["kind"] == "facade" and m["where"] == "elevation" and m["storey"] == "2" and m["path"] == "facade.sides[0].openings[2]"
    assert "'1'" in m["note"] and "'2'" in m["note"] and "f-e1" in m["note"] and len(m["crop"]) == 4
    b, rep, mism = shared(same, same, {"height": 1.5, "sill": 1.1})              # the sill differs by 0.20 m
    assert [m["storey"] for m in mism] == ["2"] and ops(b, 1)["f-e1"]["sill"] == 0.9
    jsonschema.Draft202012Validator(SCHEMA).validate(b)
