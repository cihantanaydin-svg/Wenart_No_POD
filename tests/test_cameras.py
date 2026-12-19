import json
import math
from pathlib import Path
from types import SimpleNamespace

import pytest
from shapely.geometry import Point, Polygon, box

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
    assert [c["id"] for c in cams] == ["ext_street_l", "ext_street_r", "ext_high", "ext_front"]
    corners = list(model.footprint.exterior.coords)
    for c in cams:
        for x, y in corners:
            for z in (model.ground_z, model.top_z):
                px, py, d = cameras.project(c, (x, y, z))
                assert abs(px) < 1 and abs(py) < 1
        assert c["position"][1] < model.footprint.bounds[1]  # street side is down: cameras stand south of the house
    assert cams[0]["position"][2] == pytest.approx(1.6) and cams[2]["position"][2] > model.top_z
    assert cams[0]["position"][0] * cams[1]["position"][0] < 0  # one at each street-side corner


def test_street_views_are_two_point_perspective(model):
    """Level camera at eye height, framed by lens shift: a vertical building edge stays vertical in the picture, and
    the building's box fills the tight axis of the frame (6 % free)."""
    street = [c for c in cameras.exterior_cameras(model) if c["id"].startswith("ext_street")]
    assert len(street) == 2
    for c in street:
        assert c["position"][2] == pytest.approx(c["target"][2]) and 24 <= c["lens"] <= 90
        assert abs(c["shift_y"]) > 0.01
        half_w = c["resolution"][0] / 2
        xs, ys = [], []
        for x, y in list(model.footprint.exterior.coords)[:-1]:
            lo = cameras.project(c, (x, y, model.ground_z))
            hi = cameras.project(c, (x, y, model.top_z))
            assert abs(lo[0] - hi[0]) * half_w < 1.0
            xs += [lo[0], hi[0]]
            ys += [lo[1], hi[1]]
        hx, hy = _box_extent(c, model)  # the whole building incl. roof and balconies
        assert 0.8 <= max(hx, hy) <= 0.95  # the tight axis is full, 6 % free (less only when the 90 mm lens runs out)
        assert max(map(abs, xs + ys)) < 0.95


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


# ------------------------------------------------------------------ interior scoring

def _l_room():
    """An L-shaped room 6.3 x 4.1 m with a 2.4 m glazed door in the south wall and a 2.2 m window in the west wall,
    plus a small window in the north wall of the arm. Eye 1.5 m above a floor at z = 0."""
    poly = Polygon([(0, 0), (6.3, 0), (6.3, 4.1), (2.0, 4.1), (2.0, 7.0), (0, 7.0)])
    ops = [{"id": "D", "kind": "glazed_door", "storey": "S", "mid": (3.6, -0.1), "width": 2.4, "z0": 0.0, "z1": 2.3, "dir": (1.0, 0.0)},
           {"id": "W", "kind": "window", "storey": "S", "mid": (-0.1, 2.0), "width": 2.2, "z0": 0.9, "z1": 2.4, "dir": (0.0, 1.0)},
           {"id": "w", "kind": "window", "storey": "S", "mid": (1.0, 7.1), "width": 0.7, "z0": 0.9, "z1": 2.4, "dir": (1.0, 0.0)}]
    room = {"id": "salon", "name": "salon", "type": "living", "flat": None, "storey": "S", "polygon": poly, "z": 0.0, "height": 2.75}
    return SimpleNamespace(rooms=[room], openings=ops), room


def test_l_room_camera_sees_door_and_window_whole_and_no_wall_close():
    m, room = _l_room()
    cams = cameras.interior_cameras(m, "salon")
    assert 1 <= len(cams) <= 2 and len(cams) == 2  # 33 m2: a second view, 60 degrees or more away
    first = cams[0]
    assert room["polygon"].contains(Point(first["position"][:2])) and first["position"][2] == pytest.approx(1.5)
    # the door and the window, every corner inside the picture (checked here with the plain projection)
    for o in m.openings[:2]:
        for q in cameras._opening_points(o):
            x, y, d = cameras.project(first, q)
            assert abs(x) <= 1 and abs(y) <= 1 and d > 0.3, o["id"]
    # no wall of the room within 0.8 m of the lens inside the picture (a finer fan than the scorer's)
    fan = cameras.view_fan(room["polygon"], first["position"][:2], cameras._yaw(first), n=181)
    assert min(d for _, d in fan) >= 0.8
    yaws = [cameras._yaw(c) for c in cams]
    assert abs((yaws[0] - yaws[1] + math.pi) % (2 * math.pi) - math.pi) >= math.radians(60)


def test_score_parts_say_why_and_a_bad_view_scores_lower():
    m, room = _l_room()
    best = cameras.interior_cameras(m, "salon")[0]
    s = best["score"]
    assert {"glazing", "seen", "floor", "near_wall_m", "near_wall", "cut", "total"} <= set(s)
    assert {"D", "W"} <= set(s["seen"]) and s["near_wall"] == 0 and s["cut"] == 0
    json.dumps(best)  # goes into cameras.json
    glazing = cameras.room_windows(m, room)
    facing_wall = {**best, "position": [3.0, 0.5, 1.5], "target": [3.0, -2.0, 1.5]}  # nose to the south wall
    bad = cameras.score_view(room, glazing, facing_wall)
    assert bad["near_wall"] > 0 and bad["total"] < s["total"]
    cut = cameras.score_view(room, glazing, {**best, "position": [5.0, 1.5, 1.5], "target": [0.0, 1.5, 1.5]})
    assert cut["cut"] > 0 and "D" not in cut["seen"]  # the big glazed door runs out of the picture on the left


def test_small_room_gets_one_view():
    poly = box(0, 0, 3.0, 4.0)
    room = {"id": "r", "name": "r", "type": "bed", "flat": None, "storey": "S", "polygon": poly, "z": 0.0, "height": 2.7}
    op = {"id": "W", "kind": "window", "storey": "S", "mid": (1.5, 4.1), "width": 1.2, "z0": 0.9, "z1": 2.1, "dir": (1.0, 0.0)}
    cams = cameras.interior_cameras(SimpleNamespace(rooms=[room], openings=[op]), "r")
    assert len(cams) == 1 and cams[0]["score"]["seen"] == ["W"]


# ------------------------------------------------------------------ exterior frames

def _block(w, d, h):
    fp = box(-w / 2, -d / 2, w / 2, d / 2)
    prisms = [{"cls": "wall", "polygon": fp, "z1": h, "mesh": None}]
    return SimpleNamespace(footprint=fp, ground_z=0.0, top_z=h, street_side="down", prisms=prisms)


def _box_extent(cam, model):
    pts = cameras._building_points(model)
    prs = [cameras.project(cam, p) for p in pts]
    return (max(p[0] for p in prs) - min(p[0] for p in prs)) / 2, (max(p[1] for p in prs) - min(p[1] for p in prs)) / 2


def test_tall_narrow_building_gets_a_portrait_frame_and_fills_it():
    m = _block(10, 10, 25)
    for c in cameras.exterior_cameras(m):
        assert c["resolution"] == [1152, 1440], c["id"]
        hx, hy = _box_extent(c, m)
        assert hy >= 0.8 and max(hx, hy) <= 0.955  # fills at least 80 % of the frame height, 6 % free on the tight axis
        assert c["aspect"] == pytest.approx(0.8)
    street = cameras.exterior_cameras(m)[0]
    assert street["position"][2] == pytest.approx(street["target"][2])  # still level


def test_wide_low_building_gets_a_landscape_frame_and_a_cube_a_square_one():
    low = _block(40, 12, 7)
    for c in cameras.exterior_cameras(low):
        assert c["resolution"] == [1536, 1024], c["id"]
        assert max(_box_extent(c, low)) >= 0.9
    assert cameras.exterior_cameras(_block(10, 10, 12))[0]["resolution"] == [1280, 1280]


def test_explicit_res_wins_over_the_automatic_frame():
    m = _block(10, 10, 25)
    for c in cameras.exterior_cameras(m, (1536, 1024)):
        assert c["resolution"] == [1536, 1024] and c["aspect"] == pytest.approx(1.5)
        assert max(_box_extent(c, m)) == pytest.approx(0.94, abs=0.015) or c["lens"] in (35.0, 90.0)
    assert all(c["resolution"] == [800, 600] for c in cameras.plan(m, [], True, (800, 600)))


def test_street_views_stand_back_and_the_lens_frames_a_tall_block():
    """An 18 x 9 x 21 m block: the street cameras stand 31 m or more from the nearest corner (1.5 x the height), level,
    with a 24 to 90 mm lens that still fills the tight axis; the high one is 2 x the height away and looks down gently."""
    m = _block(18, 9, 21)
    street = [c for c in cameras.exterior_cameras(m) if c["id"].startswith("ext_street")]
    assert len(street) == 2
    for c in street:
        px, py, _ = c["position"]
        assert min(math.hypot(px - x, py - y) for x, y in m.footprint.exterior.coords) >= 31.4
        assert c["distance"] >= 31.4 and 24 <= c["lens"] <= 90
        assert c["position"][2] == pytest.approx(c["target"][2]) and abs(c["shift_y"]) <= 0.45
        assert max(_box_extent(c, m)) >= 0.8
        json.dumps(c)
    high = cameras.exterior_cameras(m)[2]
    hx, hy, hz = high["position"]
    assert min(math.hypot(hx - x, hy - y) for x, y in m.footprint.exterior.coords) >= 42.0
    assert 35 <= high["lens"] <= 90 and hz == pytest.approx(21 + 7)
    f = [high["target"][i] - high["position"][i] for i in range(3)]
    assert high["target"][:2] == [0.0, 0.0] and high["target"][2] == pytest.approx(10.5)
    assert math.degrees(math.atan2(-f[2], math.hypot(f[0], f[1]))) < 35
    assert max(_box_extent(high, m)) >= 0.8


def test_a_huge_block_steps_back_until_24_mm_fits_and_the_shift_stays_small():
    m = _block(120, 10, 12)
    for c in cameras.exterior_cameras(m)[:2]:
        assert c["lens"] >= 24 and abs(c["shift_y"]) <= 0.45
        assert max(_box_extent(c, m)) == pytest.approx(0.94, abs=0.01)
        assert c["distance"] >= 1.2 * 120 * 0.5  # from the corner, at least the projected width


# ------------------------------------------------------------------ square-on street views

def test_old_exterior_cameras_are_unchanged_number_for_number(model):
    old = json.loads((FIX / "house_ext_cameras.json").read_text())   # made before the front views existed
    assert cameras.exterior_cameras(model)[:3] == old


def test_front_camera_looks_straight_at_the_street_side_with_a_long_lens(model):
    cams = cameras.exterior_cameras(model)
    front = cams[3]
    assert front["id"] == "ext_front" and len(cams) == 4
    f = [front["target"][i] - front["position"][i] for i in range(2)]
    assert math.degrees(math.atan2(f[1], f[0])) == pytest.approx(90.0, abs=1.0)   # street side down: looks north
    assert front["position"][2] == pytest.approx(front["target"][2]) == pytest.approx(model.ground_z + 1.6)
    assert 70 <= front["lens"] <= 90 and front["distance"] >= min(c["distance"] for c in cams[:2])
    assert front["position"][1] < model.footprint.bounds[1]
    xs, ys = [], []
    for p in cameras._building_points(model):
        px, py, d = cameras.project(front, tuple(p))
        assert d > 0 and abs(px) < 1 and abs(py) < 1
        xs.append(px)
        ys.append(py)
    assert max(max(xs) - min(xs), max(ys) - min(ys)) / 2 <= 0.96   # 5 % margin on the tight axis


def test_front_camera_per_street_side_stands_on_the_outward_normal():
    m = _block(18, 9, 12)
    m.footprint = box(-9, -4.5, 9, 4.5)
    cams = cameras.exterior_cameras(m, None, ["right", "up"])
    assert [c["id"] for c in cams[3:]] == ["ext_front", "ext_front_2"]
    right, up = cams[3:]
    assert right["position"][0] > 9 and abs(right["position"][1]) < 1e-9 and right["target"][:2] == [0.0, 0.0]
    assert up["position"][1] > 4.5 and abs(up["position"][0]) < 1e-9
    assert all(70 <= c["lens"] <= 90 for c in cams[3:])
    assert [c["id"] for c in cameras.exterior_cameras(m, None, ["down"])][3:] == ["ext_front"]
    m.street_side = "left"   # no streets: the model's street_side
    assert cameras.exterior_cameras(m)[3]["position"][0] < -9


def test_no_interior_camera_stands_on_a_stair(model):
    import copy
    r = next(x for x in model.rooms if x["id"] == "salon")
    first = cameras.interior_cameras(model, "salon")[0]
    m = copy.copy(model)
    x, y = first["position"][:2]                               # a flight of stairs right where the best camera stood
    m.prisms = list(model.prisms) + [{"cls": "stair", "z0": r["z"], "z1": r["z"] + 1.0,
                                      "ext": [[x - 0.6, y - 0.6], [x + 0.6, y - 0.6], [x + 0.6, y + 0.6], [x - 0.6, y + 0.6]], "holes": []}]
    steps = box(x - 0.6, y - 0.6, x + 0.6, y + 0.6)
    cams = cameras.interior_cameras(m, "salon")
    assert cams and all(not steps.contains(Point(c["position"][:2])) for c in cams)
    built = copy.copy(model)                                   # a built model's prisms carry `polygon`, not `ext`
    built.prisms = list(model.prisms) + [{"cls": "stair", "z0": r["z"], "z1": r["z"] + 1.0, "polygon": steps}]
    assert all(not steps.contains(Point(c["position"][:2])) for c in cameras.interior_cameras(built, "salon"))
    above = copy.copy(model)                                   # a stair of another storey does not matter
    above.prisms = list(model.prisms) + [{**m.prisms[-1], "z0": r["z"] + r["height"] + 0.5, "z1": r["z"] + r["height"] + 1.5}]
    assert cameras.interior_cameras(above, "salon")[0]["position"] == first["position"]


def test_buried_storeys_do_not_widen_the_exterior_frame(model):
    import copy
    deep = copy.copy(model)
    fp = model.footprint
    deep.prisms = list(model.prisms) + [{"cls": "wall", "polygon": fp, "z0": model.ground_z - 6.0, "z1": model.ground_z - 3.0},   # all below ground
                                        {"cls": "wall", "polygon": fp, "z0": model.ground_z - 3.0, "z1": model.ground_z + 0.5}]  # half buried
    a, b = cameras._building_points(model), cameras._building_points(deep)
    assert b[:, 2].min() == pytest.approx(model.ground_z - 3.0)          # the half-buried storey counts, the buried one does not
    assert b[:, 2].max() == a[:, 2].max()


def _with_piece(model, room, polygon, top):
    import copy
    m = copy.copy(model)
    m.furniture = [{"id": "f", "kind": "sofa", "storey": room["storey"], "polygon": polygon, "top": room["z"] + top}]
    return m


def test_no_interior_camera_stands_in_a_sofa(model):
    r = next(x for x in model.rooms if x["id"] == "salon")
    first = cameras.interior_cameras(model, "salon")[0]
    x, y = first["position"][:2]
    sofa = box(x - 0.8, y - 0.4, x + 0.8, y + 0.4)           # a sofa where the best camera stood
    cams = cameras.interior_cameras(_with_piece(model, r, sofa, 0.85), "salon")
    assert cams and all(not sofa.buffer(0.25).contains(Point(c["position"][:2])) for c in cams)
    assert cams[0]["position"] != first["position"]
    flat = cameras.interior_cameras(_with_piece(model, r, sofa, 0.012), "salon")   # a rug is walked over
    assert flat[0]["position"] == first["position"]
    other = copy_with_storey(_with_piece(model, r, sofa, 0.85), "ELSEWHERE")        # a piece of another storey does not matter
    assert cameras.interior_cameras(other, "salon")[0]["position"] == first["position"]


def copy_with_storey(m, name):
    m.furniture = [{**f, "storey": name} for f in m.furniture]
    return m


def test_no_camera_looks_into_a_tall_piece_right_beside_it(model):
    r = next(x for x in model.rooms if x["id"] == "salon")
    first = cameras.interior_cameras(model, "salon")[0]
    x, y = first["position"][:2]
    f = first["target"][0] - x, first["target"][1] - y
    n = math.hypot(*f)
    ahead = Point(x + f[0] / n * 0.5, y + f[1] / n * 0.5).buffer(0.1)   # a wardrobe 0.4 m in front of the camera
    wardrobe = Polygon(ahead.exterior.coords)
    cams = cameras.interior_cameras(_with_piece(model, r, wardrobe, 2.2), "salon")
    assert cams and not any(c["position"][:2] == first["position"][:2] and c["target"] == first["target"] for c in cams)
    low = cameras.interior_cameras(_with_piece(model, r, wardrobe, 0.5), "salon")   # a low piece is no hindrance outside its own footprint
    assert low[0]["position"] == first["position"] and low[0]["target"] == first["target"]
