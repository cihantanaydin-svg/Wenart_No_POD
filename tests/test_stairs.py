"""Inside stairs built in their drawn form: straight, u (two flights and a half landing), l (a quarter landing)."""
import copy
import json
from pathlib import Path

import jsonschema
import pytest
from shapely.geometry import Point

from wenart2.build import recipe

FIX = Path(__file__).parent / "fixtures"
SCHEMA = json.loads((Path(__file__).parents[1] / "wenart2" / "brief.schema.json").read_text())
RISE = 3.0 / 17   # the fixture's storeys are 3.0 m apart: 17 risers


def rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def build(**kw):
    """The fixture house with one stair on the ground floor: box x -4.0..-1.6, y -3.0..2.0 in the model (m), up +y."""
    b = json.loads((FIX / "house.json").read_text())
    b["storeys"][0]["stairs"] = [{"outline": rect(100, 100, 340, 600), "up": [0, 1],
                                  "ev": {"sheet": "S1"}, "conf": 0.9, "by": "model", **kw}]
    jsonschema.Draft202012Validator(SCHEMA).validate(b)
    return recipe.build(b)


def pieces(m):
    s = [p for p in m.prisms if p["cls"] == "stair"]
    assert s and all(p["id"] == "ZEMİN KAT:stair0" for p in s)
    return s


def landing_of(s):
    """The landing: the one piece whose top is the same as no step's and that is as wide as the box (u) or a corner."""
    return max(s, key=lambda p: p["polygon"].area)


def c(p):
    return p["polygon"].centroid


def rises_along(ps, key):
    ps = sorted(ps, key=key)
    return all(b["z1"] > a["z1"] for a, b in zip(ps, ps[1:]))


def stair_at(m, x, y, z):
    return any(p["polygon"].contains(Point(x, y)) and p["z0"] - 1e-9 <= z <= p["z1"] + 1e-9 for p in pieces(m))


def test_u_stair_two_flights_a_half_landing_and_a_well():
    m = build(form="u")
    s = pieces(m)
    land = landing_of(s)
    fw = (2.4 - recipe.STAIR_WELL) / 2
    assert land["polygon"].area == pytest.approx(2.4 * fw)                 # across the whole box, a flight wide
    assert c(land).y == pytest.approx(2.0 - fw / 2)                        # at the far end
    assert abs(land["z1"] - 1.5) <= RISE and land["z1"] - land["z0"] == pytest.approx(recipe.STAIR_WAIST)
    steps = [p for p in s if p is not land]
    one = [p for p in steps if c(p).x > -2.8]                              # right of +y: the first flight by default
    two = [p for p in steps if c(p).x < -2.8]
    assert one and two and len(one) + len(two) == 16 - 1                   # 16 treads under the floor above, one is the landing
    assert all(p["z1"] < land["z1"] for p in one) and all(p["z1"] > land["z1"] for p in two)
    assert rises_along(one, lambda p: c(p).y) and rises_along(two, lambda p: -c(p).y)   # opposite directions
    assert max(p["z1"] for p in s) == pytest.approx(3.0 - RISE)            # the top step is one riser under the floor above
    assert all(not stair_at(m, -2.8, y, z) for y in (-2.5, -1.0, 0.5) for z in (0.1, 1.0, 2.0, 2.9))   # a clear well
    for p in one:                                                          # slabs, not blocks: open under the first flight
        assert p["z0"] == pytest.approx(max(0.0, p["z1"] - RISE - recipe.STAIR_WAIST))
    assert not stair_at(m, -2.0, 0.5, 0.5)                                 # under the upper end of the first flight
    floor = next(p for p in m.prisms if p["id"] == "1. KAT:floor")
    assert len(floor["polygon"].interiors) == 1                            # the slab above still has its hole


def test_first_left_mirrors_the_u():
    right, left = pieces(build(form="u")), pieces(build(form="u", first="left"))
    flip = lambda p: (round(-5.6 - c(p).x, 6), round(c(p).y, 6), round(p["z0"], 6), round(p["z1"], 6))   # mirror about x = -2.8
    keep = lambda p: (round(c(p).x, 6), round(c(p).y, 6), round(p["z0"], 6), round(p["z1"], 6))
    assert sorted(map(flip, right)) == pytest.approx(sorted(map(keep, left)))
    first = [p for p in left if p["z1"] < landing_of(left)["z1"]]
    assert first and all(c(p).x < -2.8 for p in first)


@pytest.mark.parametrize("first", ["right", "left"])
def test_l_stair_turns_at_a_corner_landing(first):
    s = pieces(build(form="l", first=first))
    land = landing_of(s)
    assert land["polygon"].area == pytest.approx(1.2 * 1.2)                # a square in the far corner
    assert c(land).y == pytest.approx(1.4)
    one = [p for p in s if p["z1"] < land["z1"]]
    two = [p for p in s if p["z1"] > land["z1"]]
    assert rises_along(one, lambda p: c(p).y) and all(c(p).y < 0.8 for p in one)   # first along up
    assert all(0.8 < c(p).y < 2.0 for p in two)                            # then across, beside the landing
    turn = 1 if first == "right" else -1                                   # right of +y is +x
    assert rises_along(two, lambda p: turn * c(p).x)
    assert all(turn * (c(p).x - c(land).x) > 0 for p in two)
    assert max(p["z1"] for p in s) == pytest.approx(3.0 - RISE)


def test_straight_is_one_flight_of_slabs():
    m = build(form="straight")
    s = pieces(m)
    assert len(s) == 16 and rises_along(s, lambda p: c(p).y)
    assert sum(p["polygon"].area for p in s) == pytest.approx(2.4 * 5.0)
    assert all(p["z0"] == pytest.approx(max(0.0, p["z1"] - RISE - recipe.STAIR_WAIST)) for p in s)
    assert not any("stair form" in n for n in m.notes)


@pytest.mark.parametrize("form", ["spiral", "winder"])
def test_other_forms_build_straight_with_a_note(form):
    m = build(form=form)
    straight = build(form="straight")
    assert [(p["polygon"].wkt, p["z0"], p["z1"]) for p in pieces(m)] == \
           [(p["polygon"].wkt, p["z0"], p["z1"]) for p in pieces(straight)]
    assert f"stair form {form} built as one straight flight: ZEMİN KAT:stair0" in m.notes


def test_outside_steps_stay_one_solid_run_whatever_the_form():
    straight = pieces(build(form="straight", base=-0.5, top=0.0))
    u = pieces(build(form="u", first="left", base=-0.5, top=0.0))
    assert [(p["polygon"].wkt, p["z0"], p["z1"]) for p in u] == [(p["polygon"].wkt, p["z0"], p["z1"]) for p in straight]
    assert all(p["z0"] == -0.5 for p in u) and max(p["z1"] for p in u) == 0.0
    assert sum(p["polygon"].area for p in u) == pytest.approx(2.4 * 5.0)


def test_the_floor_above_a_stair_is_open_over_it_even_where_no_room_is_drawn():
    b = json.loads((FIX / "house.json").read_text())
    b["storeys"][1]["rooms"][0]["outline"] = rect(360, 25, 975, 775)   # the plan above draws no room over the stairwell
    plain = recipe.build(copy.deepcopy(b))
    b["storeys"][0]["stairs"] = [{"outline": rect(100, 100, 340, 600), "up": [0, 1], "form": "u",
                                  "ev": {"sheet": "S1"}, "conf": 0.9, "by": "model"}]
    m = recipe.build(b)
    floor = next(p for p in m.prisms if p["id"] == "1. KAT:floor")
    assert len(floor["polygon"].interiors) == 1                            # the stairwell
    assert not floor["polygon"].contains(Point(-2.8, -0.5)) and floor["polygon"].contains(Point(2.0, 0.0))
    assert floor["polygon"].contains(Point(-4.85, -0.5))                   # the slab stays under the outer wall
    assert all(len(p["polygon"].interiors) == 0 for p in plain.prisms if p["cls"] in ("floor", "ceiling"))   # no stair: no hole
    assert pieces(m)                                                       # the stair itself is built as before


def test_a_stair_on_the_top_storey_opens_nothing():
    b = json.loads((FIX / "house.json").read_text())
    b["storeys"][1]["stairs"] = [{"outline": rect(100, 100, 340, 600), "up": [0, 1], "form": "u",
                                  "ev": {"sheet": "S1"}, "conf": 0.9, "by": "model"}]
    m = recipe.build(b)
    assert not [p for p in m.prisms if p["cls"] == "stair"] and "stair with no storey above, not built: 1. KAT:stair0" in m.notes
    assert all(len(p["polygon"].interiors) == 0 for p in m.prisms if p["cls"] in ("floor", "ceiling"))


def wall_at(m, storey, x, y):
    return any(p["cls"] == "wall" and p["storey"] == storey and p["polygon"].contains(Point(x, y)) for p in m.prisms)


def test_a_stair_and_its_stairwell_are_open_space_where_no_room_is_drawn():
    b = json.loads((FIX / "house.json").read_text())
    b["storeys"][0]["rooms"][0]["outline"] = rect(360, 25, 600, 775)   # no stair hall drawn: the stair's place is no room
    b["storeys"][1]["rooms"][0]["outline"] = rect(360, 25, 975, 775)   # and none above it
    plain = recipe.build(copy.deepcopy(b))
    assert wall_at(plain, "ZEMİN KAT", -2.8, -0.5) and wall_at(plain, "1. KAT", -2.8, -0.5)   # with no stair: wall fill
    b["storeys"][0]["stairs"] = [{"outline": rect(100, 100, 340, 600), "up": [0, 1], "form": "u",
                                  "ev": {"sheet": "S1"}, "conf": 0.9, "by": "model"}]
    m = recipe.build(b)
    for storey in ("ZEMİN KAT", "1. KAT"):                                 # the stair, and the stairwell above it
        assert not any(wall_at(m, storey, x, y) for x in (-3.9, -2.8, -1.7) for y in (-2.9, -0.5, 1.9))
        assert wall_at(m, storey, -4.9, -0.5)                              # the outer wall stays
        assert wall_at(m, storey, -1.5, -0.5)                              # so does the wall left between the stair and the room
    assert pieces(m)


def arriving(base, top, below=True):
    b = json.loads((FIX / "house.json").read_text())
    st = {"outline": rect(100, 100, 340, 600), "up": [0, 1], "form": "u", "ev": {"sheet": "S1"}, "conf": 0.9, "by": "model"}
    if below:
        b["storeys"][0]["stairs"] = [dict(st)]
    b["storeys"][1]["stairs"] = [{**st, "base": base, "top": top}]   # the upper plan draws the same stair, with the lower levels
    return recipe.build(b)


def test_a_stair_drawn_where_it_arrives_is_built_once():
    m = arriving(0.0, 3.0)
    assert not [p for p in m.prisms if p["cls"] == "stair" and p["storey"] == "1. KAT"]
    assert "stair that arrives from below, not built again: 1. KAT:stair0" in m.notes
    assert pieces(m) and max(p["z1"] for p in pieces(m)) == pytest.approx(3.0 - RISE)   # the lower one, as before


@pytest.mark.parametrize("base, top, below", [(0.0, 3.0, False),    # no stair below on that place: build as before
                                              (1.0, 3.0, True),     # climbs from above the floor below: not that stair
                                              (3.0, 3.5, True)])    # rises above this storey's level: steps of its own
def test_a_stair_with_levels_that_do_not_arrive_from_below_is_built_as_before(base, top, below):
    m = arriving(base, top, below)
    up = [p for p in m.prisms if p["cls"] == "stair" and p["storey"] == "1. KAT"]
    assert up and min(p["z0"] for p in up) == base and max(p["z1"] for p in up) == pytest.approx(top)
    assert not any("arrives from below" in n for n in m.notes)
