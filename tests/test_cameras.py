import json
import math
from pathlib import Path

import pytest
from shapely.geometry import Point

from wenart2.build import recipe
from wenart2.render import cameras

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def model():
    return recipe.build(json.loads((FIX / "house.json").read_text()))


@pytest.mark.parametrize("room", ["salon", "yatak"])
def test_interior_cameras_are_inside_and_see_a_window(model, room):
    r = next(x for x in model.rooms if x["id"] == room)
    cams = cameras.interior_cameras(model, room)
    assert 1 <= len(cams) <= 2
    wins = cameras.room_windows(model, r)
    assert wins
    for c in cams:
        assert r["polygon"].contains(Point(c["position"][:2]))
        assert r["polygon"].exterior.distance(Point(c["position"][:2])) >= 0.25
        assert c["position"][2] == pytest.approx(r["z"] + 1.5)
        assert c["lens"] <= 20
        assert cameras.sees_window(c, r, wins)
    if len(cams) == 2:
        assert math.dist(cams[0]["position"], cams[1]["position"]) >= 1.5


def test_room_without_windows_still_gets_a_camera_inside(model):
    r = next(x for x in model.rooms if x["id"] == "mutfak")
    cams = cameras.interior_cameras(model, "mutfak")
    assert cams and all(r["polygon"].contains(Point(c["position"][:2])) for c in cams)


def test_exterior_views_frame_the_whole_building(model):
    cams = cameras.exterior_cameras(model)
    assert [c["id"] for c in cams] == ["ext_street_l", "ext_street_r", "ext_high"]
    corners = list(model.footprint.exterior.coords)
    for c in cams:
        for x, y in corners:
            for z in (model.ground_z, model.top_z):
                px, py, d = cameras.project(c, (x, y, z))
                assert abs(px) < 1 and abs(py) < 1
        assert c["position"][1] < model.footprint.bounds[1]  # street side is down: cameras stand south of the house
    assert cams[0]["position"][2] == pytest.approx(1.6) and cams[2]["position"][2] > 8
    assert cams[0]["position"][0] * cams[1]["position"][0] < 0  # one at each street-side corner
