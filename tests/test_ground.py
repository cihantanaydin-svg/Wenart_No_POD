"""The ground round the building: the reader's points into the brief (check/ground.py), the job file (read/ground.py), the
sloped ground of the build (recipe.Ground), the cameras on it, and the row the elevation and section measures stand on.
The fixture house is 10 x 8 m (drawing units of 1 cm, plan y 0 is the south wall); here it gets a basement at -3.00 and
a hillside: the ground is at -3.00 on the south side and at 0.00 on the north side."""
import copy
import json
from pathlib import Path

import jsonschema
import numpy as np
import pytest
from shapely.geometry import Point

from wenart2.build import recipe
from wenart2.check import ground as gc
from wenart2.inspect.mapping import SideMap
from wenart2.read import ground as gr
from wenart2.render import cameras

FIX = Path(__file__).parent / "fixtures"
SCHEMA = json.loads((Path(__file__).parents[1] / "wenart2" / "brief.schema.json").read_text())
EV = {"ev": {"sheet": "S1"}, "conf": 0.9, "by": "model"}
SOUTH, NORTH = -3.0, 0.0
R = {"region": [0, 0, 100, 100]}


def house(basement=True):
    b = json.loads((FIX / "house.json").read_text())
    if basement:
        g = b["storeys"][0]
        b["storeys"].insert(0, {"name": "BODRUM", "level": -3.0, "height": 3.0, "sheet": "S0", "outline": copy.deepcopy(g["outline"]),
                                "rooms": [{"id": "b1", "name": "SALON", "type": "living", "outline": [[25, 25], [975, 25], [975, 775], [25, 775]], **EV}],
                                "openings": [], **EV})
        b["sheets"].append({"id": "S0", "role": "plan", "title": "BODRUM KAT PLANI", **R, **EV})
    return b


def points(south=SOUTH, north=NORTH, storey="ZEMİN KAT"):
    """Four points half a metre outside the corners, given on the ground floor's plan."""
    return [{"at": [x, y], "storey": storey, "level": lv, **EV}
            for (x, y), lv in (((-50, -50), south), ((1050, -50), south), ((-50, 850), north), ((1050, 850), north))]


def sloped(**k):
    b = house(**{kk: v for kk, v in k.items() if kk == "basement"})
    b["site"]["ground"] = points(**{kk: v for kk, v in k.items() if kk != "basement"})
    return b


def solid(m, cls, pt, z, storey=None):
    return any(p["cls"] == cls and p["polygon"] is not None and p["polygon"].contains(Point(pt))
               and recipe.z_at(p, *pt)[0] - 1e-9 <= z <= recipe.z_at(p, *pt)[1] + 1e-9 and storey in (None, p["storey"]) for p in m.prisms)


# ---------------------------------------------------------------- the check

def write(tmp_path, data):
    (tmp_path / "ground.json").write_text(json.dumps(data))
    return tmp_path


def test_the_check_keeps_good_points_and_leaves_out_bad_ones_with_notes(tmp_path):
    b = house()
    b["sheets"] += [{"id": "V1", "role": "site", **R, **EV}]
    pts = [{"at": [-50, -50], "sheet": "S1", "level": -3.0, "ev": {"sheet": "V1", "text": "spot level 40.00"}, "conf": 0.7},
           {"at": [-50, 850], "sheet": "S1", "level": 0.0, "ev": {"sheet": "V1"}, "conf": 2.0},
           {"at": [500, -50], "sheet": "S0", "level": -3.0, "ev": {}},
           {"at": [1, 1], "sheet": "X9", "level": 0.0},
           {"at": [1, 1], "sheet": "S1"},
           {"at": [1, 1], "sheet": "S1", "level": 40.0},
           {"sheet": "S1", "level": 0.0},
           "not a point"]
    notes = gc.convert(b, write(tmp_path, {"zero": 43.0, "points": pts, "unread": ["a spot level far away"]}))
    g = b["site"]["ground"]
    assert [(p["at"], p["storey"], p["level"]) for p in g] == [([-50.0, -50.0], "ZEMİN KAT", -3.0), ([-50.0, 850.0], "ZEMİN KAT", 0.0),
                                                               ([500.0, -50.0], "BODRUM", -3.0)]
    assert g[0]["ev"] == {"sheet": "V1", "text": "spot level 40.00"} and g[1]["conf"] == 1.0 and g[2]["ev"] == {"sheet": "S0"}
    assert all(p["by"] == "model" for p in g)
    jsonschema.Draft202012Validator(SCHEMA).validate(b)
    text = "\n".join(notes)
    assert "'X9' is no storey's sheet" in text and "no level" in text and "more than 15 m" in text and "no plan point" in text
    assert "not an object" in text and "43.0" in text and "unread: a spot level far away" in text


def test_no_answer_or_no_good_point_leaves_the_site_alone(tmp_path):
    b = house()
    assert gc.convert(b, tmp_path) == [] and "ground" not in b["site"]
    notes = gc.convert(b, write(tmp_path, {"zero": None, "points": [{"at": [0, 0], "sheet": "nope", "level": 0.0}]}))
    assert "ground" not in b["site"] and len(notes) == 1


# ---------------------------------------------------------------- the job file

def test_the_job_names_the_sheets_the_storeys_and_where_the_points_go(tmp_path):
    b = house()
    b["sheets"] += [{"id": "E1", "role": "elevation", "title": "ÖN GÖRÜNÜŞ", "zero_y": 900.0, **EV},
                    {"id": "K1", "role": "section", "title": "A-A", **EV}, {"id": "V1", "role": "site", "title": "VAZİYET", **EV},
                    {"id": "S9", "role": "plan", "title": "ÇATI", **EV}]
    (tmp_path / "brief.json").write_text(json.dumps(b))
    job = gr.write_job(tmp_path / "brief.json", tmp_path / "ingest", tmp_path / "read")
    text = job.read_text()
    assert job == tmp_path / "read" / "jobs" / "ground.md" and "prompt_ground.md" in text and "prompt_common.md" in text
    assert text.index("### V1  (site") < text.index("### K1  (section") < text.index("### E1  (elevation") and "zero_y (the sheet y of level 0.00): 900.0" in text
    assert "### S0  (BODRUM KAT PLANI): storey BODRUM, level -3.0" in text and "### S1" in text and "### S9" not in text
    assert "- 1. KAT: level 3.0, height 3.0" in text
    assert "Give every point on sheet S1 (the plan of storey ZEMİN KAT)" in text
    assert str((tmp_path / "read" / "ground.json").resolve()) in text


def test_no_site_section_or_elevation_sheet_means_no_job(tmp_path):
    (tmp_path / "brief.json").write_text(json.dumps(house()))
    assert gr.write_job(tmp_path / "brief.json", tmp_path / "ingest", tmp_path / "read") is None
    assert gr.main([str(tmp_path / "brief.json"), str(tmp_path / "ingest"), str(tmp_path / "read")]) == 0


# ---------------------------------------------------------------- the build

def test_no_points_build_as_before():
    b = house()
    m0 = recipe.build(b)
    b["site"]["ground"] = []
    m1 = recipe.build(b)
    g0, g1 = [p for p in m0.prisms if p["cls"] == "ground"], [p for p in m1.prisms if p["cls"] == "ground"]
    assert len(g0) == len(g1) == 1 and (g1[0]["z0"], g1[0]["z1"]) == (-0.3, 0.0) and "z1_plane" not in g1[0]
    assert g0[0]["polygon"].equals(g1[0]["polygon"]) and len(m0.prisms) == len(m1.prisms)
    assert m1.ground_at(3.0, -20.0) == 0.0 and m1.ground.flat


def test_one_point_is_a_flat_ground_at_its_level():
    b = house()
    b["site"]["ground"] = points()[:1]
    m = recipe.build(b)
    g = [p for p in m.prisms if p["cls"] == "ground"]
    assert len(g) == 1 and g[0]["z1"] == -3.0 and m.ground_z == -3.0 and m.ground_at(50.0, 50.0) == -3.0


def test_four_points_on_a_slope():
    m = recipe.build(sloped())
    assert not m.ground.flat and m.ground_z == SOUTH
    for x, y, lv in ((-5.5, -4.5, SOUTH), (5.5, -4.5, SOUTH), (-5.5, 4.5, NORTH), (5.5, 4.5, NORTH)):   # at the points
        assert m.ground_at(x, y) == pytest.approx(lv)
    assert m.ground_at(0.0, 0.0) == pytest.approx(-1.5) and m.ground_at(2.0, -2.25) == pytest.approx(-2.25)   # between them
    assert m.ground_at(0.0, -100.0) == pytest.approx(SOUTH, abs=0.05) and m.ground_at(0.0, 100.0) == pytest.approx(NORTH, abs=0.05)
    ground = [p for p in m.prisms if p["cls"] == "ground"]
    assert ground and any("z1_plane" in p for p in ground)
    for p in ground:                                                  # 0.3 m thick under the surface
        for x, y in list(p["polygon"].exterior.coords)[:3]:
            zb, zt = recipe.z_at(p, x, y)
            assert zt == pytest.approx(m.ground_at(x, y), abs=1e-6) and zt - zb == pytest.approx(recipe.GROUND_THICK)
    fp = m.storeys[0]["footprint"]
    assert not any(p["polygon"].intersection(fp.buffer(-0.01)).area > 1e-3 for p in ground)      # cut under the footprint
    # the basement's south wall stands above the ground, its north wall is under it
    assert solid(m, "wall", (0.0, -3.9), -1.0, "BODRUM") and m.ground_at(0.0, -4.1) < -1.0
    assert solid(m, "wall", (0.0, 3.9), -1.0, "BODRUM") and m.ground_at(0.0, 4.1) > -1.0


def test_the_plinth_reaches_the_lowest_ground_under_the_footprint():
    m = recipe.build(sloped(basement=False, south=-1.0, north=0.5))
    fp = m.storeys[0]["footprint"]
    low = m.ground.low_under(fp)
    assert low == pytest.approx(m.ground_at(-5.0, -4.0)) and low < -0.9
    plinth = [p for p in m.prisms if p["id"] == "ZEMİN KAT:plinth"]
    assert plinth and plinth[0]["z0"] == pytest.approx(low) and plinth[0]["z1"] == pytest.approx(-recipe.SLAB)
    ground = [p for p in m.prisms if p["cls"] == "ground"]
    under = lambda pt: [p for p in ground if p["polygon"].contains(Point(pt))]                # noqa: E731
    assert under((0.0, -3.5)) and not under((0.0, 3.5))   # under the floor: kept where the ground is below it, cut where it is above


def test_sloped_ground_prisms_reach_the_consumers():
    from wenart2.inspect import elevation as el
    m = recipe.build(sloped())
    js = [p for p in recipe.to_json(m.prisms) if p["cls"] == "ground" and "z1_plane" in p]
    assert js and all(p["ext"] and "z0_plane" in p for p in js)
    assert any(len(el.prism_triangles(p, (0.0, 1.0))) for p in js)                            # the slope faces the north viewer


# ---------------------------------------------------------------- the cameras

def test_an_exterior_camera_stands_on_the_ground_of_its_place():
    m = recipe.build(sloped())
    cams = {c["id"]: c for c in cameras.exterior_cameras(m)}
    assert "ext_high_2" in cams and "ext_high_2" not in {c["id"] for c in cameras.exterior_cameras(recipe.build(house()))}
    for cid in ("ext_street_l", "ext_street_r", "ext_front"):
        x, y, z = cams[cid]["position"]
        assert z == pytest.approx(m.ground_at(x, y) + cameras.EXTERIOR_EYE) and cams[cid]["target"][2] == pytest.approx(z)
    assert cams["ext_front"]["position"][2] < 0.0                     # the street side (south) is the low side here
    h1, h2 = cams["ext_high"]["position"], cams["ext_high_2"]["position"]
    assert h1[1] * h2[1] < 0 and h1[0] * h2[0] < 0                      # the opposite corner


def test_a_street_camera_sees_the_foot_of_the_building_over_a_step_in_the_ground():
    b = sloped(south=0.0, north=0.0)                                    # flat at 0.00 round the house, a bank down to a yard 3 m lower on the east
    b["site"]["ground"] += [{"at": [1300, y], "storey": "ZEMİN KAT", "level": -3.0, **EV} for y in (-50, 850)]
    b["site"]["street_side"] = "right"
    m = recipe.build(b)
    cams = {c["id"]: c for c in cameras.exterior_cameras(m)}
    x, y, z = cams["ext_street_l"]["position"]                          # it stands on the bank: the flat ground before the house is above its eye
    assert m.ground_at(x, y) + cameras.EXTERIOR_EYE < 0.0
    assert z == pytest.approx(0.0 + cameras.SEE_OVER, abs=0.05)         # raised just over that ground, no further
    x, y, z = cams["ext_front"]["position"]                             # square-on from the yard the bank hides nothing: eye height stays
    assert z == pytest.approx(m.ground_at(x, y) + cameras.EXTERIOR_EYE)


# ---------------------------------------------------------------- the elevation's row

def test_an_elevation_stands_on_the_lowest_ground_along_its_fronts():
    b = sloped()
    m = recipe.build(b)
    b["sheets"] += [{"id": "E1", "role": "elevation", "zero_y": 900.0, **EV}, {"id": "E2", "role": "elevation", "zero_y": 900.0, **EV}]
    b["facade"] = {"sides": [{"side": "south", "sheet": "E1", "openings": []}, {"side": "north", "sheet": "E2", "openings": []}]}
    check = {"facade": {"sides": {"E1": {"plan_side": "down", "direction": 1, "offset_m": 0.0},
                                  "E2": {"plan_side": "up", "direction": -1, "offset_m": 0.0}}}}
    south, north = SideMap(b, check, "E1", m.origin), SideMap(b, check, "E2", m.origin)
    assert south.ground == pytest.approx(m.ground_at(0.0, -4.5), abs=1e-6) and north.ground == pytest.approx(m.ground_at(0.0, 4.5), abs=1e-6)
    assert south.ground < -2.5 and north.ground > -0.5
    assert south.ground_profile is not None and np.ptp(south.ground_profile[:, 0]) > 9.0
    b.pop("facade")
    flat = house()
    flat["sheets"] += b["sheets"][-2:]
    flat["facade"] = {"sides": [{"side": "south", "sheet": "E1", "openings": []}]}
    f = SideMap(flat, check, "E1", recipe.build(flat).origin)
    assert f.ground == 0.0 and f.ground_profile is None


def test_a_section_stands_on_the_lowest_ground_along_its_cut_when_that_is_below_the_model():
    from wenart2.inspect import section as sc
    b = sloped(basement=False, south=-1.0)
    m = recipe.build(b)
    cut = {"sheet": "K1", "name": "A-A", "line": [[500, -100], [500, 900]], "plan_storey": "ZEMİN KAT", "looks": [700, 400],
           "ties": [{"x": 200.0, "plan": [500, 0]}, {"x": 1000.0, "plan": [500, 800]}], "zero_y": 900.0, "unit_m": 0.01, **EV}
    b["sheets"].append({"id": "K1", "role": "section", "zero_y": 900.0, **R, **EV})
    sm = sc.SectionMap(b, cut, m.origin)
    assert sm.ground_low == pytest.approx(-1.0, abs=1e-6) and sm.ground_profile is not None
    solid_ = [p for p in sc.cut_prisms(recipe.to_json(m.prisms), sm) if p["cls"] != "ground" and p["cls"] in sc.el.COLOURS]
    assert min(p["z0"] for p in solid_) > -0.99 and sc.foot(sm, solid_) == pytest.approx(-1.0)
    flat = house(basement=False)
    flat["sheets"].append(b["sheets"][-1])
    fm = sc.SectionMap(flat, cut, recipe.build(flat).origin)
    assert fm.ground_low is None and fm.ground_profile is None and sc.foot(fm, solid_) == min(p["z0"] for p in solid_)


def test_a_ground_whose_points_all_have_one_level_is_flat(tmp_path):
    for lv in (0.0, -1.5):
        b = sloped(south=lv, north=lv + 0.005)                   # four points within a centimetre: a level site
        m = recipe.build(b)
        assert m.ground.flat and not m.ground.tris and m.ground.level == pytest.approx(lv + 0.0025, abs=1e-3)
        assert not [c for c in cameras.plan(m, exterior=True) if c["id"] == "ext_high_2"]   # no second high view
    m = recipe.build(sloped())
    assert not m.ground.flat and [c for c in cameras.plan(m, exterior=True) if c["id"] == "ext_high_2"]
