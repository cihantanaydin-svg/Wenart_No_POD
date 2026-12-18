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


def test_street_views_are_two_point_perspective(model):
    """Level camera at eye height, framed by lens shift: a vertical building edge stays vertical in the picture."""
    street = [c for c in cameras.exterior_cameras(model) if c["id"].startswith("ext_street")]
    assert len(street) == 2
    for c in street:
        assert c["position"][2] == pytest.approx(c["target"][2]) and 28 <= c["lens"] <= 35
        assert abs(c["shift_y"]) > 0.01
        half_w = 1536 / 2
        ys = []
        for x, y in list(model.footprint.exterior.coords)[:-1]:
            lo = cameras.project(c, (x, y, model.ground_z))
            hi = cameras.project(c, (x, y, model.top_z))
            assert abs(lo[0] - hi[0]) * half_w < 1.0
            ys += [lo[1], hi[1]]
        assert max(ys) < 0.75 and min(ys) > -0.75  # about 15 % of the height left above and below
        assert max(ys) - min(ys) > 0.9


def test_project_honours_shift_y(model):
    c = dict(cameras.exterior_cameras(model)[0])
    p = (0.0, 0.0, 3.0)
    y0 = cameras.project({**c, "shift_y": 0.0}, p)[1]
    # shift is a share of the sensor width: 0.1 of 36 mm is 0.3 of the half height of a 24 mm tall frame
    assert cameras.project({**c, "shift_y": 0.1}, p)[1] == pytest.approx(y0 - 0.3)  # looks higher: things move down


def _two_storey_brief():
    """The fixture house with its upstairs bedroom also called `salon`."""
    brief = json.loads((FIX / "house.json").read_text())
    for s in brief["storeys"]:
        for r in s["rooms"]:
            if r["id"] == "yatak":
                r["id"] = "salon"
    return brief


def test_interior_takes_storey_and_room():
    model = recipe.build(_two_storey_brief())
    names = [s["name"] for s in model.storeys]
    low = cameras.interior_cameras(model, "salon")
    assert low[0]["storey"] == names[0] and low[0]["position"][2] == pytest.approx(model.storeys[0]["level"] + 1.5)
    up = cameras.interior_cameras(model, f"{names[1]}/salon")
    assert up[0]["storey"] == names[1] and up[0]["position"][2] == pytest.approx(model.storeys[1]["level"] + 1.5)
    assert up[0]["id"] != low[0]["id"]
    assert cameras.interior_cameras(model, f"{names[0]}/salon")[0]["storey"] == names[0]
    with pytest.raises(KeyError):
        cameras.interior_cameras(model, f"{names[0]}/mutfak2")
