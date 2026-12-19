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
    assert rows == {("e0", "ZEMIN"): (2, 2, 2), ("e0", "1.KAT"): (2, 2, 2),
                    ("e1", "ZEMIN"): (1, 1, 1), ("e1", "1.KAT"): (2, 1, 1),
                    ("e2", "ZEMIN"): (1, 2, 1), ("e2", "1.KAT"): (2, 1, 1),
                    ("e3", "ZEMIN"): (1, 1, 1), ("e3", "1.KAT"): (1, 1, 1)}
    assert facade.totals(rep) == {"facade_plan": 12, "facade_elevation": 11, "facade_matched": 10}


def test_mirrored_elevation_and_offset_are_fitted(done):
    _, rep, _ = done
    assert rep["sides"]["e0"]["direction"] == -1 and rep["sides"]["e0"]["offset_m"] == pytest.approx(30.0, abs=0.01)
    assert rep["sides"]["e2"]["direction"] == 1 and rep["sides"]["e1"]["direction"] == 1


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
    assert rep["sides"]["e1"]["storeys"]["1.KAT"]["removed"] == 1
    assert ops(b, 1)["f-e2"]["height"] == 1.5


def test_unmatched_lists_and_mismatches(done):
    b, rep, mism = done
    north = rep["sides"]["e2"]["storeys"]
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
    assert rep["sides"]["e0"]["storeys"]["2"]["unmatched_plan"][0]["id"] == "f-e1"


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


def renamed(swap):
    """The box with some elevation names changed: swap = {sheet: new name}."""
    b = box()
    for sd in b["facade"]["sides"]:
        sd["side"] = swap.get(sd["sheet"], sd["side"])
    return b


def test_names_that_are_right_change_nothing(done):
    _, rep, _ = done
    assert rep["notes"] == []
    assert {v["side"]: (v["plan_side"], v["named_side_pairs"] == v["fit_pairs"]) for v in rep["sides"].values()} == {
        "south": ("down", True), "east": ("right", True), "north": ("up", True), "west": ("left", True)}
    assert set(rep["sides"]) == {"e0", "e1", "e2", "e3"}                 # keyed by sheet


def wall_brief(*sides, walls=None, **plan_extra):
    """One storey, north straight up. The north wall has openings of widths 0.9 1.2 1.5 1.0 at 1 3 5 8 m, the south wall 0.8 1.4 2.0 at 1 4 7 m.
    Each side is (title, wall, [positions in m]); its elevation draws that wall's openings, x = 100 * position + 4000 (not mirrored)."""
    walls = walls or {"north": [(1, 0.9), (3, 1.2), (5, 1.5), (8, 1.0)], "south": [(1, 0.8), (4, 1.4), (7, 2.0)]}
    plan = [plan_opening(f"{w}{i}", w, p, wd) for w, v in walls.items() for i, (p, wd) in enumerate(v)]
    b = brief_of([storey("ZEMIN", 0.0, plan)], [(t, [eop("ZEMIN", 4000 + 100 * p, wd) for p, wd in walls[w] if p in ps]) for t, w, ps in sides])
    b["site"]["north"] = 0
    return b


def filled_by(b):
    return {o["id"]: o["ev"]["text"] for o in b["storeys"][0]["openings"] if o.get("by") == "code"}


def test_an_elevation_named_south_that_only_fits_the_up_wall_is_matched_there():
    b = wall_brief(("south", "north", [1, 3, 5, 8]), ("north", "south", [1, 4, 7]))   # the titles are swapped: a swap pays for itself
    rep, _ = facade.apply(b)
    assert (rep["sides"]["e0"]["plan_side"], rep["sides"]["e0"]["fit_pairs"], rep["sides"]["e0"]["named_side_pairs"]) == ("up", 4, 2)
    assert rep["sides"]["e1"]["plan_side"] == "down" and len(rep["notes"]) == 2
    assert rep["notes"][0] == "e0 'south': fits the plan's up side (4 pairs) better than the named side (2)"
    assert facade.totals(rep)["facade_matched"] == 7 and all("facade e0" in t for i, t in filled_by(b).items() if i.startswith("north"))


def test_a_lone_elevation_may_not_move_to_a_wall_another_title_names():
    b = wall_brief(("south", "north", [1, 3, 5, 8]), ("north", "north", [1, 3, 5, 8]))   # "south" shows the north wall, which the "north" title names
    rep, _ = facade.apply(b)
    assert rep["notes"] == [] and rep["sides"]["e0"]["plan_side"] == "down" and rep["sides"]["e1"]["plan_side"] == "up"


def test_a_small_gain_does_not_move_an_elevation_off_its_named_wall():
    b = wall_brief(("south", "south", [1, 4, 7]))
    rep, _ = facade.apply(b)
    assert rep["sides"]["e0"]["plan_side"] == "down" and rep["notes"] == []
    b = wall_brief(("north", "north", [1, 3, 5, 8]))                    # names right: nothing noted
    rep, _ = facade.apply(b)
    assert rep["sides"]["e0"]["plan_side"] == "up" and rep["notes"] == []


def test_swapped_titles_are_matched_to_the_walls_they_fit(done):
    _, rep0, _ = done
    b = renamed({"e0": "north", "e2": "south"})                          # the south and north titles swapped
    rep, _ = facade.apply(b)
    assert facade.totals(rep) == facade.totals(rep0)
    assert rep["sides"]["e0"]["plan_side"] == "down" and rep["sides"]["e2"]["plan_side"] == "up"
    assert len(rep["notes"]) == 2 and all("better than the named side" in n for n in rep["notes"])


def test_two_sheets_with_one_title_share_the_named_wall_and_nobody_is_pushed_off():
    # a long south wall drawn on two sheets, both titled "south", and a correct "north" sheet
    south = [(1, 1.2), (3, 1.0), (5, 1.4), (7, 1.2), (9, 1.0), (11, 1.4), (13, 1.2), (15, 1.0)]
    north = [(1, 1.0), (3, 1.2), (5, 1.4), (7, 1.0)]
    walls = {"north": north, "south": south, "east": [(1, 1.2), (3, 1.0)], "west": [(2, 1.4)]}
    b = wall_brief(("south", "south", [1, 3, 5, 7]), ("south", "south", [9, 11, 13, 15]), ("north", "north", [1, 3, 5, 7]), walls=walls)
    rep, _ = facade.apply(b)
    assert rep["notes"] == [] and {k: v["plan_side"] for k, v in rep["sides"].items()} == {"e0": "down", "e1": "down", "e2": "up"}
    assert len(rep["sides"]) == 3 and facade.totals(rep)["facade_matched"] == 12      # both halves are counted
    assert {k: v for k, v in filled_by(b).items() if k.startswith("north")}.keys() == {"north0", "north1", "north2", "north3"}


def test_a_move_to_a_wall_no_title_names_needs_a_named_wall_with_no_plan_openings():
    sym = [(1, 1.2), (3, 1.2), (5, 1.0), (7, 1.2)]
    walls = {"north": [(1, 1.0), (3, 1.4), (6, 1.0)], "south": [(1, 1.6), (4, 1.0), (7, 2.0)], "east": sym[:1], "west": sym}   # the reader missed 3 of the 4 east openings
    sides = [("north", "north", [1, 3, 6]), ("south", "south", [1, 4, 7]), ("east", "west", [1, 3, 5, 7])]       # no west title; east shows the west wall
    rep, _ = facade.apply(wall_brief(*sides, walls=walls))
    assert rep["notes"] == [] and rep["sides"]["e2"]["plan_side"] == "right"      # the east wall has plan openings: they would be dropped
    walls["east"] = []                                                             # nothing on the named wall: nothing is dropped
    rep, _ = facade.apply(wall_brief(*sides, walls=walls))
    assert rep["sides"]["e2"]["plan_side"] == "left" and len(rep["notes"]) == 1


def test_look_alike_elevations_stay_on_their_named_walls():
    # the north and the south wall have the same openings, so each drawing fits either wall; the names decide, nobody is pushed away
    same = [(1, 0.9), (3, 1.2), (5, 1.5), (8, 1.0)]
    for mirror in (False, True):
        b = wall_brief(("north", "north", [1, 3, 5, 8]), ("south", "north", [1, 3, 5, 8]), walls={"north": same, "south": same})
        for o in b["facade"]["sides"][1]["openings"]:
            o["x"] = 8000 - o["x"] if mirror else o["x"]
        rep, _ = facade.apply(b)
        assert rep["notes"] == [] and (rep["sides"]["e0"]["plan_side"], rep["sides"]["e1"]["plan_side"]) == ("up", "down")
        assert facade.totals(rep)["facade_matched"] == 8


# ---------------------------------------------------------------- railings copied from the elevation side a balcony faces

def balcony(outline, **k):
    return item(kind="balcony", outline=outline, flat="B", **k)


def railing_brief(**side_kinds):
    b = box()
    b["storeys"][1]["like"] = None
    del b["storeys"][1]["like"]
    b["storeys"][0]["balconies"] = [balcony([[700, -150], [1100, -150], [1100, 0], [700, 0]])]                 # a terrace on the ground, south
    b["storeys"][1]["balconies"] = [balcony([[100, -150], [500, -150], [500, 0], [100, 0]]),                    # south
                                    balcony([[W, 100], [W + 150, 100], [W + 150, 400], [W, 400]]),             # east
                                    balcony([[600, D], [900, D], [900, D + 150], [600, D + 150]], railing="glass")]   # north, drawn in the plan
    for sd in b["facade"]["sides"]:
        sd.update(side_kinds.get(sd["side"], {}))
    jsonschema.Draft202012Validator(SCHEMA).validate(b)
    return b


def kinds(b):
    return [[x.get("railing") for x in s.get("balconies", [])] for s in b["storeys"]]


def test_a_sides_railing_reaches_the_balcony_facing_it_and_no_other():
    b = railing_brief(south={"railing": "balusters", "ground_railing": "bars"}, east={"railing": "glass"}, north={"railing": "solid"})
    facade.apply(b)
    assert kinds(b) == [["bars"], ["balusters", "glass", "glass"]]            # the plan's own kind is kept; ground terrace: ground_railing
    assert b["storeys"][1]["balconies"][0]["by"] == "code" and "railing" in b["storeys"][1]["balconies"][0]["ev"]["text"]
    assert b["storeys"][1]["balconies"][2]["by"] == "model"
    jsonschema.Draft202012Validator(SCHEMA).validate(b)
    again = copy.deepcopy(b)
    facade.apply(again)
    assert again == b                                                          # a second run changes nothing


def test_a_null_kind_changes_nothing_and_a_side_without_one_passes_to_the_next():
    b = railing_brief(south={"railing": "balusters", "ground_railing": None})
    facade.apply(b)
    assert kinds(b) == [[None], ["balusters", "balusters", "glass"]]            # east draws no kind, its short south edge takes the south's
    # the ground terrace stays empty: the build draws no railing
    assert "railing" not in b["storeys"][0]["balconies"][0]


def offset_brief(shift_cm):
    """The box, with the first south elevation opening of the ground storey drawn `shift_cm` cm further along than the plan has it."""
    b = box()
    b["facade"]["sides"][0]["openings"][0]["x"] += shift_cm
    return b


def offsets(mism):
    return [m for m in mism if m["kind"] == "facade_offset"]


def test_a_pair_45_cm_apart_stays_matched_and_raises_one_offset_mismatch():
    rep0, _ = facade.apply(box())
    b = offset_brief(45)
    rep, mism = facade.apply(b)
    assert facade.totals(rep) == facade.totals(rep0)                      # still matched: the counts do not change
    (m,) = offsets(mism)
    assert m["storey"] == "ZEMIN" and m["opening"] == "g-s1" and m["sheet"] == "p1" and m["elevation_sheet"] == "e0" and m["elevation_storey"] == "ZEMIN"
    assert m["path"] == "storeys[0].openings[%d]" % [o["id"] for o in b["storeys"][0]["openings"]].index("g-s1")
    assert m["elevation_path"] == "facade.sides[0].openings[0]" and m["elevation_opening"] == 0 and len(m["crop"]) == 4
    assert abs(m["drawn"] - m["measured"]) == pytest.approx(0.45, abs=0.01) and m["difference"] == pytest.approx(m["measured"] - m["drawn"])
    assert m["drawn"] == pytest.approx(b["facade"]["sides"][0]["openings"][0]["x"] * UNIT) and m["unit"] == "m"
    assert "facade e0" in ops(b, 0)["g-s1"]["ev"]["text"]                  # the pair was still used


def test_a_pair_10_cm_apart_raises_nothing():
    rep, mism = facade.apply(offset_brief(10))
    assert offsets(mism) == [] and facade.totals(rep)["facade_matched"] == 10


def test_a_like_storey_sharing_the_plan_opening_raises_the_offset_once(monkeypatch):
    b = box()
    b["storeys"][1] = storey("1.KAT", 3.0, [], like="ZEMIN")
    south = b["facade"]["sides"][0]["openings"]
    south[0]["x"] += 45                                        # ZEMIN
    south[2]["x"] += 45                                        # 1.KAT, the same plan opening
    shifted = {south[0]["x"], south[2]["x"]}
    real_fit = facade.fit

    def fit_without_the_shift(plan_by, elev_by):               # two shifted pairs of four would move the fitted offset; fit as if they were not
        return real_fit(plan_by, {si: [{**e, "pos": e["pos"] - 0.45 if round(e["pos"] / UNIT) in shifted else e["pos"]} for e in v]
                                  for si, v in elev_by.items()})
    monkeypatch.setattr(facade, "fit", fit_without_the_shift)
    _, mism = facade.apply(b)
    assert [(m["storey"], m["elevation_storey"]) for m in offsets(mism)] == [("ZEMIN", "ZEMIN")]


def test_a_settled_offset_is_not_raised_again(tmp_path):
    from wenart2.check import compare
    _, mism = facade.apply(offset_brief(45))
    key = compare.item_key(offsets(mism)[0])
    (tmp_path / "second_look.json").write_text(json.dumps([{"id": "pk", "key": key, "verdict": "kept", "reason": "a set-back wall"}]))
    open_, settled = compare.settle(offsets(mism), tmp_path)
    assert open_ == [] and settled[0]["verdict"] == "kept"
    open_, _ = compare.settle(offsets(mism), tmp_path / "nothing")        # no answer yet: still open
    assert len(open_) == 1


def test_where_the_drawing_disagrees_the_opening_moves_onto_the_elevations_place():
    b = offset_brief(45)
    _, mism = facade.apply(b)
    (m,) = offsets(mism)
    before = [list(q) for q in ops(b, 0)["g-s1"]["at"]]
    assert facade.follow_elevation(b, [{**m, "verdict": "kept"}]) == [] and ops(b, 0)["g-s1"]["at"] == before   # another thing: stays
    (row,) = facade.follow_elevation(b, [{**m, "verdict": "drawing_disagrees"}])
    assert row["opening"] == "g-s1" and row["by_m"] == pytest.approx(0.45, abs=0.01)
    after = ops(b, 0)["g-s1"]["at"]
    step = [after[0][0] - before[0][0], after[0][1] - before[0][1]]
    assert max(abs(v) for v in step) * UNIT == pytest.approx(0.45, abs=0.01) and min(abs(v) for v in step) == pytest.approx(0, abs=1e-6)
    assert "moved 0.45 m" in ops(b, 0)["g-s1"]["ev"]["text"] and ops(b, 0)["g-s1"]["by"] == "code"
    _, again = facade.apply(b)                                              # on its new place the pair agrees
    assert offsets(again) == []


def test_a_plan_opening_the_fitted_elevation_leaves_out_is_marked_not_drawn():
    """Under a roof such an opening gets no dormer. A piece of a wider drawn opening counts as drawn; a weak fit marks nothing."""
    b = box()
    top = b["storeys"][1]["openings"]
    top += [plan_opening("f-s9", "south", 3.5, 0.8),                                        # the south elevation draws nothing at 3.5 m
            plan_opening("f-sa", "south", 8.3, 0.6), plan_opening("f-sb", "south", 9.0, 0.8), plan_opening("f-sc", "south", 9.7, 0.6)]
    south = b["facade"]["sides"][0]["openings"]
    south.append(eop("1.KAT", 3000 - 900, 2.0, kind="glazed_door", height=2.2, sill=0.0))   # one 2 m opening where the plan has 60 + 80 + 60
    rep, _ = facade.apply(b)
    jsonschema.validate(b, SCHEMA)
    got = ops(b, 1)
    assert rep["sides"]["e0"]["fit_pairs"] >= facade.DRAWN_FIT_PAIRS
    assert got["f-s9"]["drawn"] is False
    assert all("drawn" not in got[k] for k in ("f-s1", "f-s2", "f-sa", "f-sb", "f-sc"))
    assert "drawn" not in got["f-n2"]                                                      # the north elevation fitted two openings only: it marks nothing
    facade.apply(b)                                                                        # a second run does not pile up or lose the mark
    assert ops(b, 1)["f-s9"]["drawn"] is False and "drawn" not in ops(b, 1)["f-sa"]
