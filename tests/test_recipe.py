import copy
import hashlib
import math
import json
from collections import Counter
from pathlib import Path

import jsonschema
import pytest
from shapely import wkt
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

from wenart2.build import recipe

FIX = Path(__file__).parent / "fixtures"
SCHEMA = json.loads((Path(__file__).parents[1] / "wenart2" / "brief.schema.json").read_text())


@pytest.fixture
def brief():
    return json.loads((FIX / "house.json").read_text())


def validate(b):
    jsonschema.Draft202012Validator(SCHEMA).validate(b)


def solid_at(model, cls, pt, z, storey=None):
    def inside(p):
        zb, zt = recipe.z_at(p, *pt)   # prisms with a sloped bottom or top (the wall around an arch)
        return zb - 1e-9 <= z <= zt + 1e-9

    return any(p["cls"] == cls and p["polygon"] is not None and p["polygon"].contains(Point(pt)) and inside(p)
               and (storey is None or p["storey"] == storey) for p in model.prisms)


def test_fixture_is_valid_and_centred(brief):
    validate(brief)
    m = recipe.build(brief)
    x0, y0, x1, y1 = m.footprint.bounds
    assert (x1 - x0, y1 - y0) == pytest.approx((10.0, 8.0), abs=0.3)  # unit_m 0.01 applied (outline 1000 x 800)
    assert m.footprint.centroid.coords[0] == pytest.approx((0, 0), abs=0.05)
    assert {p["cls"] for p in m.prisms} >= {"wall", "floor", "ceiling", "roof", "glass", "frame", "door", "balcony",
                                             "railing", "ground"}


def test_window_is_a_hole_in_its_wall_band_and_solid_below_the_sill(brief):
    m = recipe.build(brief)
    w = next(o for o in m.openings if o["id"] == "W1")
    assert (w["z0"], w["z1"]) == (0.9, 2.3)
    mid = w["mid"]
    assert not solid_at(m, "wall", mid, 1.5)            # open in the glass band
    assert solid_at(m, "wall", mid, 0.5)                # solid below the sill
    assert solid_at(m, "wall", mid, 2.5)                # solid above the head
    assert not solid_at(m, "wall", (mid[0] + 0.5, mid[1]), 1.5)
    assert solid_at(m, "wall", (mid[0] + 0.8, mid[1]), 1.5)  # the next piece of wall is still there
    assert solid_at(m, "glass", mid, 1.5) and solid_at(m, "frame", (mid[0] + 0.58, mid[1]), 1.5)


def test_door_is_open_to_the_floor(brief):
    m = recipe.build(brief)
    d = next(o for o in m.openings if o["id"] == "D1")
    assert not solid_at(m, "wall", d["mid"], 0.05) and not solid_at(m, "wall", d["mid"], 2.0)
    assert solid_at(m, "wall", d["mid"], 2.4)
    assert solid_at(m, "door", d["mid"], 1.0)


def test_storeys_sit_at_their_levels(brief):
    m = recipe.build(brief)
    for name, level in (("ZEMİN KAT", 0.0), ("1. KAT", 3.0)):
        walls = [p for p in m.prisms if p["cls"] == "wall" and p["storey"] == name and p["id"].endswith(":walls")]
        assert min(p["z0"] for p in walls) == level
        floor = next(p for p in m.prisms if p["cls"] == "floor" and p["storey"] == name)
        assert floor["z1"] == level and floor["z0"] == pytest.approx(level - recipe.SLAB)
    assert m.top_z == 6.0
    roof = roof_top(m)
    assert roof["z0"] == pytest.approx(6.0) and roof["z1"] > 6.5
    ground = next(p for p in m.prisms if p["cls"] == "ground")
    assert ground["z1"] == 0.0


def test_like_copies_the_plan(brief):
    b = copy.deepcopy(brief)
    s1 = b["storeys"][1]
    b["storeys"].append({"name": "2. KAT", "level": 6.0, "height": 3.0, "like": "1. KAT", "ev": s1["ev"],
                         "conf": 0.8, "by": "inferred"})
    validate(b)
    m = recipe.build(b)

    def sig(name):
        walls = [p for p in m.prisms if p["cls"] == "wall" and p["storey"] == name and p["id"].endswith(":walls")]
        return sorted((round(p["polygon"].area, 3), round(p["z1"] - p["z0"], 3)) for p in walls)

    assert sig("2. KAT") == sig("1. KAT") != []
    assert Counter(r["id"] for r in m.rooms)["yatak"] == 2
    assert Counter(o["id"] for o in m.openings)["W2"] == 2
    assert m.top_z == 9.0
    assert min(p["z0"] for p in m.prisms if p["storey"] == "2. KAT" and p["id"].endswith(":walls")) == 6.0


def test_missing_heights_get_defaults_and_are_flagged(brief):
    b = copy.deepcopy(brief)
    w = b["storeys"][0]["openings"][1]
    w["height"], w["sill"] = None, None
    m = recipe.build(b)
    rec = next(o for o in m.openings if o["id"] == "W1")
    assert (rec["z0"], rec["z1"]) == (0.9, 2.3) and rec["inferred"]
    assert any(p["cls"] == "glass" and p["inferred"] for p in m.prisms)
    assert not next(o for o in m.openings if o["id"] == "D1")["inferred"]


def test_ground_level_and_no_roof_rooms_shell(brief):
    b = copy.deepcopy(brief)
    b["site"]["ground_level"] = 1.5
    b["storeys"][1].pop("rooms")
    b["storeys"][1].pop("openings")
    b.pop("roof")
    m = recipe.build(b)
    assert next(p for p in m.prisms if p["cls"] == "ground")["z1"] == 1.5
    shell = [p for p in m.prisms if p["cls"] == "wall" and p["storey"] == "1. KAT" and p["id"].endswith(":walls")]
    assert shell and shell[0]["polygon"].area == pytest.approx(2 * (10 + 8) * 0.25 - 4 * 0.25 ** 2, abs=0.2)
    assert any(p["id"] == "roof:deck" for p in m.prisms)  # no roof in the brief: flat


def test_rooms_without_outline_are_grown_by_a_shell(brief):
    b = copy.deepcopy(brief)
    b["storeys"][0].pop("outline")
    m = recipe.build(b)
    x0, y0, x1, y1 = next(s for s in m.storeys if s["name"] == "ZEMİN KAT")["footprint"].bounds
    assert x1 - x0 == pytest.approx(9.5 + 0.5, abs=0.01)


@pytest.mark.parametrize("form", ["gable", "hip", "shed", "flat", "terrace", "barrel"])
def test_roof_forms(brief, form):
    b = copy.deepcopy(brief)
    b["roof"] = {**b["roof"], "form": form, "rise": 1.2, "parapet": None}
    validate(b)
    m = recipe.build(b)
    roof = [p for p in m.prisms if p["cls"] == "roof" and p["storey"] == "1. KAT" and p["z0"] >= 6.0 - 1e-9]
    assert roof
    top = max(p["z1"] for p in roof)
    assert top > 6.05
    if form == "barrel":
        assert top == pytest.approx(6.0 + 0.2 + 1.2, abs=1e-6)   # eave fascia + the rise of the arc
        slabs = roof_slabs(m)                                    # a slab under each segment of the arc, the overhang boxed
        assert len({tuple(p["z1_plane"]) for p in slabs}) == recipe.BARREL_SEGMENTS
        assert unary_union([p["polygon"] for p in slabs]).area == pytest.approx(10.8 * 9.0)


def block(brief, outlines, roof, rooms=None):
    """The fixture house cut down to plain blocks: one outline (cm) per storey, no openings."""
    b = copy.deepcopy(brief)
    b["storeys"] = b["storeys"][:1] * len(outlines)
    b["storeys"] = [copy.deepcopy(s) for s in b["storeys"]]
    for k, (s, o) in enumerate(zip(b["storeys"], outlines)):
        s.update({"name": f"S{k}", "level": 3.0 * k, "outline": o, "rooms": (rooms or {}).get(k, []), "openings": []})
    b["roof"] = {**b["roof"], "parapet": None, **roof}
    return b


def rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def roof_bounds(m):
    v = roof_top(m)["verts"]
    return min(q[0] for q in v), max(q[0] for q in v), min(q[1] for q in v), max(q[1] for q in v)


@pytest.mark.parametrize("form", ["barrel", "gable", "shed"])
def test_ridge_axis_decides_and_the_ridge_ends_project_little(brief, form):
    b = block(brief, [rect(0, 0, 600, 1000)], {"form": form, "ridge": "y", "overhang": 3.0, "rise": 1.0})
    x0, x1, y0, y1 = roof_bounds(recipe.build(b))
    assert x1 - x0 == pytest.approx(12.0, abs=1e-6)             # the eaves overhang across the ridge
    assert y1 - y0 == pytest.approx(10.8, abs=1e-6)             # the ends project min(overhang, 0.40)
    b = block(brief, [rect(0, 0, 600, 1000)], {"form": form, "ridge": "x", "overhang": 3.0, "rise": 1.0})
    x0, x1, y0, y1 = roof_bounds(recipe.build(b))               # the brief's axis wins over the longer side
    assert (x1 - x0, y1 - y0) == pytest.approx((6.8, 16.0), abs=1e-6)


def test_hip_keeps_the_overhang_all_round(brief):
    b = block(brief, [rect(0, 0, 600, 1000)], {"form": "hip", "ridge": "y", "overhang": 1.0})
    x0, x1, y0, y1 = roof_bounds(recipe.build(b))
    assert (x1 - x0, y1 - y0) == pytest.approx((8.0, 12.0), abs=1e-6)


def test_roof_stays_within_the_storey_below_grown_by_60cm(brief):
    b = block(brief, [rect(0, 0, 800, 1000), rect(100, 0, 700, 1000)],
              {"form": "barrel", "ridge": "y", "overhang": 3.0, "rise": 1.0})
    x0, x1, y0, y1 = roof_bounds(recipe.build(b))
    assert x1 - x0 == pytest.approx(8.0 + 2 * 0.6, abs=1e-6)    # 9.2, not 12
    assert y1 - y0 == pytest.approx(10.8, abs=1e-6)


def test_terrace_slab_has_no_hole_over_a_lower_stair(brief):
    stair = {"outline": rect(700, 100, 900, 500), "up": [0, 1]}
    room = {"id": "r", "name": "r", "type": "bedroom", "outline": rect(25, 25, 475, 775), "ev": {"sheet": "S1"},
            "conf": 0.9, "by": "model"}
    for at, holes in ((rect(700, 100, 900, 500), 0), (rect(100, 100, 300, 500), 1)):  # under the terrace, under the rooms
        b = block(brief, [rect(0, 0, 1000, 800), rect(0, 0, 500, 800)], {"form": "flat"}, {1: [room]})
        b["storeys"][0]["stairs"] = [{**stair, "outline": at}]
        m = recipe.build(b)
        floor = next(p for p in m.prisms if p["id"] == "S1:floor")
        assert len(floor["polygon"].interiors) == holes
        terrace = [p for p in m.prisms if p["id"] == "S0:terrace"]
        assert terrace and all(len(p["polygon"].interiors) == 0 for p in terrace)


# ---------------------------------------------------------------- opening shapes, tall panels, railings

def shaped(brief, **kw):
    """The fixture house with W1 (ground floor, street wall) changed; returns (model, W1's record)."""
    b = copy.deepcopy(brief)
    b["storeys"][0]["openings"][1].update(kw)
    validate(b)
    m = recipe.build(b)
    return m, next(o for o in m.openings if o["id"] == "W1")


def beside(w, s):
    """the plan point s metres along the opening's wall from its middle"""
    return (w["mid"][0] + w["dir"][0] * s, w["mid"][1] + w["dir"][1] * s)


def parts(m, cls, oid="W1"):
    return [p for p in m.prisms if p["cls"] == cls and p["id"].endswith(f":{oid}")]


def closed_with_outward_faces(mesh):
    edges, vol, V = Counter(), 0.0, mesh["verts"]
    for f in mesh["faces"]:
        for i in range(len(f)):
            edges[(f[i], f[(i + 1) % len(f)])] += 1
        for i in range(1, len(f) - 1):
            a, b, c = V[f[0]], V[f[i]], V[f[i + 1]]
            vol += (a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0]) + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6
    return all(edges[(a, b)] == 1 and edges[(b, a)] == 1 for a, b in edges) and vol > 0


def test_arch_opening_is_open_under_the_crown_and_wall_in_the_spandrel(brief):
    m, w = shaped(brief, shape="arch", width=1.2, height=1.6, sill=0.9, arch_rise=0.6)   # springs at 1.9, crown 2.5
    assert (w["z0"], w["z1"]) == (0.9, 2.5)
    assert not solid_at(m, "wall", w["mid"], 2.45)                    # just under the crown
    assert solid_at(m, "wall", beside(w, 0.5), 2.45)                  # the spandrel, same height beside the crown
    assert solid_at(m, "wall", w["mid"], 2.55)                        # wall above the crown
    assert not solid_at(m, "wall", beside(w, 0.5), 2.1)               # lower the curve is wider: open at 0.5 ...
    assert solid_at(m, "wall", beside(w, 0.58), 2.1)                  # ... and wall at 0.58
    assert not solid_at(m, "wall", beside(w, 0.55), 1.5) and solid_at(m, "wall", beside(w, 0.65), 1.5)
    assert solid_at(m, "wall", w["mid"], 0.5)                         # below the sill


def test_arch_glass_and_frame_follow_the_curve(brief):
    m, w = shaped(brief, shape="arch", width=1.2, height=1.6, sill=0.9, arch_rise=0.6)
    (glass,), (frame,) = parts(m, "glass"), parts(m, "frame")
    for p in (glass, frame):
        assert p["polygon"] is None and closed_with_outward_faces(p["mesh"])
    d = w["dir"]

    def corner_z(p):  # highest vertex further than 0.5 m from the middle
        return max((v[2] for v in p["mesh"]["verts"] if abs((v[0] - w["mid"][0]) * d[0] + (v[1] - w["mid"][1]) * d[1]) > 0.5), default=0)

    assert glass["z1"] == pytest.approx(2.5 - recipe.FRAME_W, abs=0.01)        # up to the crown, inside the frame
    assert corner_z(glass) < 2.2 and corner_z(frame) < 2.2                      # the corners are cut off
    assert frame["z1"] == pytest.approx(2.5, abs=0.01) and frame["z0"] == pytest.approx(0.9, abs=0.01)


def test_default_rise_of_an_arch_is_half_the_width(brief):
    m, w = shaped(brief, shape="arch", width=1.2, height=1.6, sill=0.9, arch_rise=None)
    assert not solid_at(m, "wall", beside(w, 0.55), 1.85) and solid_at(m, "wall", beside(w, 0.45), 2.45)
    m2, w2 = shaped(brief, shape="arch", width=1.2, height=1.6, sill=0.9, arch_rise=0.3)   # a flat segmental arch
    assert not solid_at(m2, "wall", beside(w2, 0.5), 2.15) and solid_at(m2, "wall", beside(w2, 0.5), 2.45)


def test_pointed_arch(brief):
    m, w = shaped(brief, shape="pointed_arch", width=1.2, height=1.6, sill=0.9, arch_rise=None)   # rise 0.72, springs 1.78
    assert not solid_at(m, "wall", w["mid"], 2.45)                     # the point reaches 2.5
    assert solid_at(m, "wall", beside(w, 0.4), 2.45)                    # spandrel; the curve is at 2.28 there
    assert not solid_at(m, "wall", beside(w, 0.4), 2.2)
    m2, w2 = shaped(brief, shape="arch", width=1.2, height=1.6, sill=0.9, arch_rise=0.72)
    assert not solid_at(m2, "wall", beside(w2, 0.4), 2.3) and solid_at(m, "wall", beside(w, 0.4), 2.35)  # pointed is narrower
    (glass,) = parts(m, "glass")
    assert closed_with_outward_faces(glass["mesh"]) and glass["z1"] == pytest.approx(2.5 - 0.05 * 1.2, abs=0.1)


def test_round_opening(brief):
    m, w = shaped(brief, shape="round", width=1.0, height=1.4, sill=0.9)   # circle of diameter 1.0 centred at 1.6
    assert (w["z0"], w["z1"]) == (pytest.approx(1.1), pytest.approx(2.1))
    assert not solid_at(m, "wall", w["mid"], 2.05) and not solid_at(m, "wall", w["mid"], 1.15)
    assert not solid_at(m, "wall", beside(w, 0.4), 1.6)
    assert solid_at(m, "wall", beside(w, 0.4), 2.0) and solid_at(m, "wall", beside(w, 0.4), 1.2)   # the corners of the box
    assert solid_at(m, "wall", w["mid"], 2.2) and solid_at(m, "wall", w["mid"], 1.0)
    (glass,), (frame,) = parts(m, "glass"), parts(m, "frame")
    assert closed_with_outward_faces(glass["mesh"]) and closed_with_outward_faces(frame["mesh"])
    assert glass["z0"] > 1.1 and glass["z1"] < 2.1 and frame["z0"] == pytest.approx(1.1, abs=0.01)


def test_rectangular_openings_are_unchanged(brief):
    b = copy.deepcopy(brief)
    b["storeys"][0]["openings"][2].pop("shape")           # the fixture's arched W3
    m, w = shaped(b, shape="rect")
    assert len(parts(m, "frame")) == 4 and all(p["polygon"] is not None for p in parts(m, "frame") + parts(m, "glass"))
    assert not any("z0_plane" in p or "z1_plane" in p for p in m.prisms
                   if not p["id"].startswith("roof:") and not p["id"].endswith(":gable"))   # the roof slabs and gable walls slope


def tall(brief, **kw):
    b = copy.deepcopy(brief)
    b["storeys"][0]["height"] = 2.7
    b["storeys"][1].update(level=2.7, height=2.7)
    b["storeys"][0]["openings"][1].update(kw)
    validate(b)
    m = recipe.build(b)
    return m, next(o for o in m.openings if o["id"] == "W1")


def test_tall_panel_runs_through_the_storey_above(brief):
    m, w = tall(brief, kind="glazed_door", width=2.0, height=5.4, sill=0.0)
    assert w["z0"] == 0.0 and w["z1"] == pytest.approx(5.15)           # to the top storey's ceiling
    face = lambda s: (beside(w, s)[0], beside(w, s)[1] - 0.115)       # the slab edge is the outer 2 cm of the footprint
    for z in (0.5, 3.5, 5.0):
        assert not solid_at(m, "wall", w["mid"], z) and not solid_at(m, "wall", beside(w, 0.9), z), z
    for z in (2.5, 2.65):                                              # 2.45 to 2.7 is the slab edge
        assert not solid_at(m, "wall", face(0), z) and not solid_at(m, "wall", face(0.9), z), z
        assert solid_at(m, "wall", face(1.3), z), z                    # the edge goes on beyond the panel
    for z in (3.5, 5.0):                                               # the wall is there beyond the panel
        assert solid_at(m, "wall", beside(w, 1.3), z), z
    (glass,), frame = parts(m, "glass"), parts(m, "frame")
    assert glass["z0"] == 0.0 and glass["z1"] == pytest.approx(5.1)    # one pane, the whole height
    assert max(p["z1"] for p in frame) == pytest.approx(5.15)
    assert not any(p["cls"] == "wall" and p["storey"] == "1. KAT" and p["polygon"].contains(Point(w["mid"]))
                   for p in m.prisms if p["z0"] < w["z1"])                       # the gable wall above the ceiling may


def test_a_panel_that_fits_its_storey_leaves_the_storey_above_alone(brief):
    m, w = tall(brief, width=1.2, height=1.4, sill=0.9)
    assert solid_at(m, "wall", (w["mid"][0], w["mid"][1] - 0.115), 2.5) and solid_at(m, "wall", w["mid"], 3.5)


def test_null_sill_is_lowered_until_the_head_fits(brief):
    m, w = tall(brief, sill=None, height=2.7, kind="glazed_door")
    assert w["z0"] == 0.0 and w["inferred"]
    m, w = tall(brief, sill=None, height=2.0, kind="window")           # 0.9 + 2.0 would pass the ceiling at 2.45
    assert w["z0"] == pytest.approx(0.45) and w["z1"] == pytest.approx(2.45) and w["inferred"]
    m, w = tall(brief, sill=None, height=1.4, kind="window")           # fits: the default stays
    assert w["z0"] == 0.9
    m, w = tall(brief, sill=0.9, height=2.0, kind="window")            # a drawn sill is left alone
    assert w["z0"] == 0.9


def railing(brief, **kw):
    b = copy.deepcopy(brief)
    b["storeys"][1]["balconies"][0].update(kw)
    validate(b)
    return [p for p in recipe.build(b).prisms if p["id"] == "1. KAT:railing0"]


def test_railing_kinds(brief):
    solid = railing(brief, railing="solid")
    assert [p["cls"] for p in solid] == ["railing"] and (solid[0]["z0"], solid[0]["z1"]) == (3.0, 4.0)
    assert railing(brief, railing="solid", railing_height=1.2)[0]["z1"] == pytest.approx(4.2)
    assert railing(brief, railing="none") == []
    glass = railing(brief, railing="glass", railing_height=1.1)
    panel = [p for p in glass if p["cls"] == "glass"]
    rail = [p for p in glass if p["cls"] == "railing"]
    assert len(panel) == 1 and len(rail) == 1
    assert panel[0]["z0"] == 3.0 and rail[0]["z1"] == pytest.approx(4.1) and rail[0]["z0"] > panel[0]["z0"] + 0.9
    assert panel[0]["polygon"].area < 0.2 and rail[0]["polygon"].area < 0.5     # thin, not a slab
    bars = railing(brief, railing="bars")
    posts = [p for p in bars if p["z0"] == 3.0]
    assert {p["cls"] for p in bars} == {"railing"} and len(bars) == len(posts) + 1
    assert all(p["polygon"].area < 0.001 and p["z1"] > 3.9 for p in posts)
    assert 30 <= len(posts) <= 60                                               # about every 11 cm round 4 x 1.2 m, wall side open
    assert max(p["z1"] for p in bars) == pytest.approx(4.0)


def test_a_room_that_reaches_the_outline_still_gets_a_continuous_outer_wall(brief):
    b = block(brief, [rect(0, 0, 1000, 800)], {}, rooms={0: [{**brief["storeys"][0]["rooms"][0], "outline": rect(0, 0, 1000, 800)}]})
    m = recipe.build(b)
    walls = unary_union([p["polygon"] for p in m.prisms if p["cls"] == "wall" and p["storey"] == "S0"])
    assert walls.area == pytest.approx(10 * 8 - 9.6 * 7.6, abs=0.01)           # a 0.20 m ring all round
    assert len(walls.interiors) == 1 and walls.interiors[0].bounds == pytest.approx((-4.8, -3.8, 4.8, 3.8), abs=1e-6)
    room = next(r for r in m.rooms if r["storey"] == "S0")
    assert room["polygon"].area == pytest.approx(9.6 * 7.6, abs=0.01)           # cameras get the clipped room


def test_an_opening_where_two_rooms_touch_has_no_glass_or_frame_and_a_note(brief):
    b = copy.deepcopy(brief)
    st = b["storeys"][0]
    st["rooms"][1]["outline"] = [[600, 25], [975, 25], [975, 775], [600, 775]]   # the salon's and the kitchen's outlines touch
    st["openings"][0]["at"] = [[600, 300], [600, 390]]                              # D1 sits in no wall
    m = recipe.build(b)
    assert not [p for p in m.prisms if p["id"] == "ZEMİN KAT:D1" or str(p["id"]).endswith(":D1")]
    assert any("opening without a wall" in n and "D1" in n for n in m.notes)
    assert not any("W1" in n for n in m.notes)                                      # a window in a real wall is built
    assert [p for p in m.prisms if str(p["id"]).endswith(":W1")]


# ---------------------------------------------------------------- plinth and outside steps

def plinths(m):
    return [p for p in m.prisms if p["id"].endswith(("plinth", "plinth_balcony"))]


def test_plinth_only_when_the_lowest_floor_is_above_the_ground(brief):
    assert not plinths(recipe.build(brief))                       # floor 0.00 on ground 0.00
    b = copy.deepcopy(brief)
    b["site"]["ground_level"] = 1.0                               # a basement: the floor is below the ground
    assert not plinths(recipe.build(b))
    b = copy.deepcopy(brief)
    b["storeys"][0]["level"], b["storeys"][1]["level"] = 0.5, 3.5   # ground floor at +0.50, ground at 0.00
    m = recipe.build(b)
    (p,) = plinths(m)
    assert (p["z0"], p["z1"]) == (0.0, 0.5 - recipe.SLAB) and p["cls"] == "wall"
    assert p["polygon"].equals(m.storeys[0]["footprint"])        # the footprint, nothing wider
    assert p["z1"] == next(q for q in m.prisms if q["id"] == "ZEMİN KAT:floor_edge")["z0"]   # the slab sits on it
    b["site"]["ground_level"] = -0.4
    assert plinths(recipe.build(b))[0]["z0"] == -0.4


def test_plinth_carries_the_lowest_storeys_balconies_down_too(brief):
    b = copy.deepcopy(brief)
    b["storeys"][0]["level"], b["storeys"][1]["level"] = 0.5, 3.5
    ver = {"kind": "balcony", "outline": rect(1000, 100, 1300, 500), "railing": "bars",
           "ev": {"sheet": "S1"}, "conf": 0.9, "by": "model"}
    b["storeys"][0]["balconies"] = [ver]
    validate(b)
    m = recipe.build(b)
    pl = {p["id"]: p for p in plinths(m)}
    v = pl["ZEMİN KAT:plinth_balcony"]
    assert (v["z0"], v["z1"]) == (0.0, 0.5 - 0.15)               # up to the underside of the veranda floor
    assert v["polygon"].area == pytest.approx(3.0 * 4.0)
    assert not v["polygon"].intersects(pl["ZEMİN KAT:plinth"]["polygon"].buffer(-1e-6))


def steps_brief(brief, **kw):
    b = copy.deepcopy(brief)
    b["storeys"][0]["level"], b["storeys"][1]["level"] = 0.5, 3.5
    b["storeys"][0]["stairs"] = [{"outline": rect(1000, 200, 1150, 600), "form": "straight", "up": [-1, 0],
                                  "ev": {"sheet": "S1"}, "conf": 0.9, "by": "model", **kw}]
    validate(b)
    return recipe.build(b)


def stair_pieces(m):
    return [p for p in m.prisms if p["cls"] == "stair"]


def test_outside_steps_span_base_to_top_and_cut_no_slab(brief):
    m = steps_brief(brief, base=0.0, top=0.5)
    s = stair_pieces(m)
    assert min(p["z0"] for p in s) == 0.0 and max(p["z1"] for p in s) == 0.5
    assert all(p["z0"] == 0.0 for p in s)
    floor = next(p for p in m.prisms if p["id"] == "1. KAT:floor")
    assert not floor["polygon"].interiors and floor["polygon"].area > 70   # the slab above is whole
    bare = copy.deepcopy(brief)
    bare["storeys"][0]["level"], bare["storeys"][1]["level"] = 0.5, 3.5
    walls = lambda mm: sum(p["polygon"].area for p in mm.prisms if p["cls"] == "wall" and p["id"].endswith(":walls"))
    assert walls(m) == pytest.approx(walls(recipe.build(bare)))   # and no wall is cut either


def test_stair_without_base_and_top_still_climbs_the_whole_storey(brief):
    s = stair_pieces(steps_brief(brief))
    assert min(p["z0"] for p in s) == 0.5 and 3.0 < max(p["z1"] for p in s) < 3.5     # level 0.5 up to just below 3.5
    b = copy.deepcopy(brief)                                      # and still opens the slab above
    b["storeys"][0]["stairs"] = [{"outline": rect(100, 100, 300, 500), "up": [0, 1], "ev": {"sheet": "S1"}, "conf": 0.9, "by": "model"}]
    floor = next(p for p in recipe.build(b).prisms if p["id"] == "1. KAT:floor")
    assert len(floor["polygon"].interiors) == 1


def test_a_whole_storey_stair_on_the_top_storey_is_not_built(brief):
    """The top storey's plan draws where the flight from below arrives; a flight up from there would stand through the roof."""
    b = copy.deepcopy(brief)
    b["storeys"][-1]["stairs"] = [{"outline": rect(100, 100, 300, 500), "up": [0, 1], "ev": {"sheet": "S1"}, "conf": 0.9, "by": "model"}]
    m = recipe.build(b)
    top = b["storeys"][-1]["name"]
    assert not [p for p in m.prisms if p["cls"] == "stair" and p["storey"] == top]
    assert f"stair with no storey above, not built: {top}:stair0" in m.notes
    roof_top = max(p["z1"] for p in m.prisms if p["cls"] == "roof")
    assert all(p["z1"] <= roof_top for p in m.prisms if p["cls"] == "stair")


def test_stair_with_only_one_of_base_and_top_is_a_whole_storey_stair(brief):
    s = stair_pieces(steps_brief(brief, base=0.0))
    assert max(p["z1"] for p in s) > 3.0


def test_steps_do_not_overlap_each_other(brief):
    """Stacked, overlapping step prisms share coplanar side faces; the renderer paints those black."""
    for kw in ({}, {"base": 0.0, "top": 0.5}):
        s = stair_pieces(steps_brief(brief, **kw))
        assert sum(p["polygon"].area for p in s) == pytest.approx(unary_union([p["polygon"] for p in s]).area)
        assert len(s) >= 3 and sum(p["polygon"].area for p in s) == pytest.approx(1.5 * 4.0)


# ---------------------------------------------------------------- roof top and eaves, railing kinds on the ground

def roof_slabs(m):
    """The slabs of a pitched roof of one form (`roof:<form>`): one or more per slope."""
    return [p for p in m.prisms if p["cls"] == "roof" and p["id"].startswith("roof:") and p["id"] != "roof:deck"
            and not p["id"].startswith(("roof:plane:", "roof:tower:", "roof:flat_roof:"))]


def roof_top(m):
    """The roof of one form in short: its id, lowest and highest point, and the corners of its top surface (x, y, z)."""
    slabs = roof_slabs(m)
    assert slabs
    tops = [(x, y, recipe.z_at(p, x, y)[1]) for p in slabs for x, y in p["polygon"].exterior.coords]
    return {"id": slabs[0]["id"], "inferred": slabs[0]["inferred"], "z0": min(p["z0"] for p in slabs),
            "z1": max(p["z1"] for p in slabs), "verts": tops}


def sig(p):
    d = {k: p[k] for k in ("id", "cls", "storey", "inferred")}
    d["z0"], d["z1"] = round(p["z0"], 6), round(p["z1"], 6)
    if p.get("polygon") is not None:
        d["wkt"] = wkt.dumps(p["polygon"], rounding_precision=5)
    if p.get("mesh"):
        d["mesh"] = [[round(c, 6) for c in v] for v in p["mesh"]["verts"]]
    return d


def test_a_brief_without_the_new_fields_builds_as_before(brief):
    want = json.loads((FIX / "house_prisms.json").read_text())      # made with the build before roof.top and the ground rule
    assert [sig(p) for p in recipe.build(brief).prisms] == want


@pytest.mark.parametrize("form", ["gable", "hip", "shed", "barrel"])
def test_roof_never_rises_above_top(brief, form):
    roof = {"form": form, "ridge": "y", "pitch": 40.0, "overhang": 0.5, "rise": 2.5}
    free = recipe.build(block(brief, [rect(0, 0, 600, 1000)], roof))
    assert max(v[2] for v in roof_top(free)["verts"]) > 5.0 + 1e-6           # steep: well above +5.00
    m = recipe.build(block(brief, [rect(0, 0, 600, 1000)], {**roof, "top": 5.0}))
    r = roof_top(m)
    assert max(v[2] for v in r["verts"]) == pytest.approx(5.0) and r["z1"] == pytest.approx(5.0)


def test_top_lowers_the_pitch_only_and_fills_a_missing_one(brief):
    gentle = {"form": "gable", "ridge": "y", "pitch": 5.0, "overhang": 0.5}
    free = recipe.build(block(brief, [rect(0, 0, 600, 1000)], gentle))
    high = recipe.build(block(brief, [rect(0, 0, 600, 1000)], {**gentle, "top": 9.0}))
    assert roof_top(high)["z1"] == pytest.approx(roof_top(free)["z1"]) and roof_top(high)["z1"] < 9.0   # a lower roof stays
    none = recipe.build(block(brief, [rect(0, 0, 600, 1000)], {"form": "gable", "ridge": "y", "pitch": None, "top": 7.0}))
    assert roof_top(none)["z1"] == pytest.approx(7.0) and not roof_top(none)["inferred"]


def test_eaves_is_where_the_roof_starts(brief):
    roof = {"form": "gable", "ridge": "y", "pitch": 30.0, "overhang": 0.5}
    plain = roof_top(recipe.build(block(brief, [rect(0, 0, 600, 1000)], roof)))
    assert plain["z0"] == pytest.approx(3.0)                                         # the eaves edge: fascia and slab are both 0.2
    low = roof_top(recipe.build(block(brief, [rect(0, 0, 600, 1000)], {**roof, "eaves": 2.75, "top": 4.0})))
    assert low["z0"] == pytest.approx(2.75) and low["z1"] == pytest.approx(4.0)
    m = recipe.build(block(brief, [rect(0, 0, 600, 1000)], {**roof, "eaves": 3.5}))
    assert roof_top(m)["z0"] == pytest.approx(3.5)
    assert not any(p["id"] == "roof:eaves_wall" for p in m.prisms)                  # no solid block up to the eaves
    for x in (-2.9, 2.9):                                                           # the knee walls: no gap between the walls and the roof
        assert solid_at(m, "wall", (x, 0.0), 3.4) and solid_at(m, "wall", (x, 0.0), 3.6)
    assert not solid_at(m, "wall", (0.0, 0.0), 3.4)


def test_balusters_build_like_bars(brief):
    bars, bal = railing(brief, railing="bars"), railing(brief, railing="balusters")
    assert bal and [sig(p) for p in bal] == [sig(p) for p in bars]


def ground_brief(brief, **kw):
    b = copy.deepcopy(brief)
    t = {"kind": "balcony", "outline": rect(1000, 100, 1300, 500), "flat": "T", "ev": {"sheet": "S1"}, "conf": 0.9, "by": "model", **kw}
    b["storeys"][0]["balconies"] = [t]
    validate(b)
    return b


def test_a_ground_terrace_without_a_kind_has_no_railing(brief):
    m = recipe.build(ground_brief(brief))
    assert not [p for p in m.prisms if p["id"] == "ZEMİN KAT:railing0"] and any(p["id"] == "ZEMİN KAT:balcony0" for p in m.prisms)
    m = recipe.build(ground_brief(brief, railing=None))
    assert not [p for p in m.prisms if p["id"] == "ZEMİN KAT:railing0"]
    m = recipe.build(ground_brief(brief, railing="glass"))                        # a kind that is drawn is built
    assert [p for p in m.prisms if p["id"] == "ZEMİN KAT:railing0"]


def test_a_balcony_above_ground_without_a_kind_keeps_the_solid_default(brief):
    assert [p["cls"] for p in railing(brief, railing=None)] == ["railing"]          # one solid parapet, 1.0 m
    b = copy.deepcopy(brief)
    del b["storeys"][1]["balconies"][0]["railing"]
    (p,) = [p for p in recipe.build(b).prisms if p["id"] == "1. KAT:railing0"]
    assert (p["z0"], p["z1"]) == (3.0, 4.0)


def test_a_barrel_roof_with_eaves_and_top_fills_the_height_between_them(brief):
    roof = {"form": "barrel", "ridge": "y", "overhang": 0.5, "rise": 0.65}          # the reader's small rise, read before the levels
    low = roof_top(recipe.build(block(brief, [rect(0, 0, 600, 1000)], {**roof, "top": 6.0})))
    assert low["z1"] < 6.0 - 0.5                                                     # only a top: the rise as read stays
    full = roof_top(recipe.build(block(brief, [rect(0, 0, 600, 1000)], {**roof, "eaves": 3.2, "top": 6.0})))
    assert full["z0"] == pytest.approx(3.2) and full["z1"] == pytest.approx(6.0)


# ---------------------------------------------------------------- extras (chimney, cross gable, porch roof)

def with_extras(brief, *extras):
    b = copy.deepcopy(brief)
    b["extras"] = [{"outline": rect(200, 200, 600, 400), "z0": 4.0, "z1": 6.0, **x} for x in extras]
    validate(b)
    return b


def extra_prisms(m, id_):
    return [p for p in m.prisms if p["id"] == f"extra:{id_}"]


def assert_closed_solid(mesh):
    """every edge is used once each way, and the faces enclose a positive volume"""
    edges = Counter((f[i], f[(i + 1) % len(f)]) for f in mesh["faces"] for i in range(len(f)))
    assert all(n == 1 and (b, a) in edges for (a, b), n in edges.items())
    v, vol = mesh["verts"], 0.0
    for f in mesh["faces"]:
        for k in range(1, len(f) - 1):
            a, b, c = v[f[0]], v[f[k]], v[f[k + 1]]
            vol += (a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0]) + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6
    assert vol > 0


def test_a_box_is_a_prism_of_its_outline(brief):
    m = recipe.build(with_extras(brief, {"id": "chim", "kind": "box", "outline": rect(100, 100, 300, 200), "z0": 3.0, "z1": 7.5}))
    (p,) = extra_prisms(m, "chim")
    assert (p["cls"], p["storey"], p["z0"], p["z1"]) == ("wall", "extras", 3.0, 7.5)
    assert p["polygon"].bounds == pytest.approx((-4.0, -3.0, -2.0, -2.0))      # cm * 0.01 minus the centre (5, 4)
    c = recipe.build(with_extras(brief, {"id": "c", "kind": "box", "cls": "roof"}))
    assert extra_prisms(c, "c")[0]["cls"] == "roof"


def test_a_gable_has_its_ridge_through_the_middle_and_its_eaves_low(brief):
    m = recipe.build(with_extras(brief, {"id": "g", "kind": "gable", "axis": [1, 0]}))
    (p,) = extra_prisms(m, "g")
    v = p["mesh"]["verts"]
    assert (p["cls"], p["storey"], p["z0"], p["z1"]) == ("roof", "extras", 4.0, 6.0)
    assert sorted(q[2] for q in v) == [4.0] * 4 + [6.0] * 2
    ridge = sorted((q[0], q[1]) for q in v if q[2] == 6.0)
    assert ridge == pytest.approx([(-3.0, -1.0), (1.0, -1.0)])                  # plan y 200..400 cm: the middle is -1.0
    assert sorted(round(q[1], 6) for q in v if q[2] == 4.0) == [-2.0, -2.0, 0.0, 0.0]
    assert_closed_solid(p["mesh"])


def test_a_gable_without_an_axis_runs_along_the_longer_side_and_an_axis_can_turn_it(brief):
    long_ = extra_prisms(recipe.build(with_extras(brief, {"id": "g", "kind": "gable"})), "g")[0]["mesh"]["verts"]
    assert sorted(q[1] for q in long_ if q[2] == 6.0) == pytest.approx([-1.0, -1.0])   # the 4 m side is along x
    turned = extra_prisms(recipe.build(with_extras(brief, {"id": "g", "kind": "gable", "axis": [0, 1]})), "g")[0]["mesh"]
    assert sorted(q[0] for q in turned["verts"] if q[2] == 6.0) == pytest.approx([-1.0, -1.0])
    assert sorted(q[1] for q in turned["verts"] if q[2] == 6.0) == pytest.approx([-2.0, 0.0])
    assert_closed_solid(turned)


def hip_height(mesh, x, y):
    """the roof's height at a plan point: the highest face looking up that covers it"""
    best = None
    for f in mesh["faces"]:
        p = [mesh["verts"][i] for i in f]
        n = [0.0, 0.0, 0.0]
        for i in range(len(p)):
            q, r = p[i], p[(i + 1) % len(p)]
            n[0] += (q[1] - r[1]) * (q[2] + r[2])
            n[1] += (q[2] - r[2]) * (q[0] + r[0])
            n[2] += (q[0] - r[0]) * (q[1] + r[1])
        if n[2] <= 1e-9:                     # only faces that look up
            continue
        z = p[0][2] - (n[0] * (x - p[0][0]) + n[1] * (y - p[0][1])) / n[2]
        if Polygon([(q[0], q[1]) for q in p]).buffer(1e-9).covers(Point(x, y)):
            best = z if best is None else max(best, z)
    return best


def test_a_hip_with_a_long_depth_runs_its_ridge_from_the_wall_and_stops_short_of_the_front(brief):
    m = recipe.build(with_extras(brief, {"id": "h", "kind": "hip", "axis": [1, 0]}))   # 4 m out along x, 2 m across: W/2 = 1 <= D
    (p,) = extra_prisms(m, "h")
    v = p["mesh"]["verts"]
    assert (p["cls"], p["storey"], p["z0"], p["z1"]) == ("roof", "extras", 4.0, 6.0)
    assert sorted(q[2] for q in v) == [4.0] * 4 + [6.0] * 2
    assert sorted((q[0], q[1]) for q in v if q[2] == 6.0) == pytest.approx([(-3.0, -1.0), (0.0, -1.0)])   # ends 1 m = W/2 short of the front at x = 1
    mesh = p["mesh"]
    assert_closed_solid(mesh)
    assert hip_height(mesh, 1.0, -1.0) == pytest.approx(4.0)                                # the front edge is at the eaves
    assert hip_height(mesh, -1.0, -2.0) == pytest.approx(4.0) and hip_height(mesh, -1.0, 0.0) == pytest.approx(4.0)   # both ends
    assert hip_height(mesh, -2.0, -1.0) == pytest.approx(6.0)                               # on the ridge
    assert hip_height(mesh, 0.5, -1.0) == pytest.approx(5.0)                                # half way up the hipped front
    assert hip_height(mesh, -3.0, -1.5) == pytest.approx(5.0)                               # the upright back still rises
    assert max(q[2] for q in v if q[0] == -3.0) == 6.0 and all(q[2] == 4.0 for q in v if q[0] == 1.0)   # back face upright, front low


def test_a_hip_with_a_short_depth_has_its_ridge_along_the_wall_and_a_triangle_at_each_end(brief):
    b = with_extras(brief, {"id": "h", "kind": "hip", "axis": [0, 1], "outline": rect(200, 200, 600, 300)})   # 1 m out along y, 4 m across: r = D = 1
    (p,) = extra_prisms(recipe.build(b), "h")
    v, mesh = p["mesh"]["verts"], p["mesh"]
    assert sorted(q[2] for q in v) == [4.0] * 4 + [6.0] * 2
    assert sorted((q[0], q[1]) for q in v if q[2] == 6.0) == pytest.approx([(-2.0, -2.0), (0.0, -2.0)])   # the wall is y = 200 cm; length W - 2D = 2 m
    assert_closed_solid(mesh)
    assert hip_height(mesh, -1.0, -1.0) == pytest.approx(4.0)                              # front edge
    assert hip_height(mesh, -3.0, -1.5) == pytest.approx(4.0) and hip_height(mesh, 1.0, -1.5) == pytest.approx(4.0)   # both ends
    assert hip_height(mesh, -1.0, -1.5) == pytest.approx(5.0)                              # half way up the front slope
    assert hip_height(mesh, -2.5, -2.0) == pytest.approx(5.0)                              # on the back edge, half way up an end


def test_a_hip_with_W_over_2_equal_D_is_a_half_pyramid_and_without_an_axis_all_four_sides_slope(brief):
    (p,) = extra_prisms(recipe.build(with_extras(brief, {"id": "h", "kind": "hip", "axis": [0, 1]})), "h")   # 4 m across, 2 m out: W/2 = D
    assert len(p["mesh"]["verts"]) == 5 and sorted(q[2] for q in p["mesh"]["verts"]).count(6.0) == 1
    assert [q for q in p["mesh"]["verts"] if q[2] == 6.0][0][:2] == pytest.approx([-1.0, -2.0])   # the top is on the wall, in the middle
    assert_closed_solid(p["mesh"])
    (n,) = extra_prisms(recipe.build(with_extras(brief, {"id": "h", "kind": "hip"})), "h")        # 4 m by 2 m, no axis
    v, mesh = n["mesh"]["verts"], n["mesh"]
    assert sorted((q[0], q[1]) for q in v if q[2] == 6.0) == pytest.approx([(-2.0, -1.0), (0.0, -1.0)])   # ridge along the long side, r = 1
    assert_closed_solid(mesh)
    for x, y in ((-3.0, -1.0), (1.0, -1.0), (-1.0, -2.0), (-1.0, 0.0)):
        assert hip_height(mesh, x, y) == pytest.approx(4.0)                                # all four edges at the eaves
    assert hip_height(mesh, -1.0, -1.0) == pytest.approx(6.0)
    (sqn,) = extra_prisms(recipe.build(with_extras(brief, {"id": "h", "kind": "hip", "outline": rect(200, 200, 400, 400)})), "h")
    assert len(sqn["mesh"]["verts"]) == 5 and max(q[2] for q in sqn["mesh"]["verts"]) == 6.0   # a square: a pyramid
    assert_closed_solid(sqn["mesh"])


def test_a_hip_takes_posts_and_follows_a_turned_axis(brief):
    b = with_extras(brief, {"id": "h", "kind": "hip", "axis": [-1, 0], "posts": [[250, 300]]})   # points to -x: the wall is at x = 600 cm
    (p,) = extra_prisms(recipe.build(b), "h")
    assert sorted((q[0], q[1]) for q in p["mesh"]["verts"] if q[2] == 6.0) == pytest.approx([(-2.0, -1.0), (1.0, -1.0)])
    (post,) = (q for q in recipe.build(b).prisms if q["id"] == "extra:h:post0")
    assert post["z1"] == 4.0


def test_a_lean_to_falls_along_its_axis(brief):
    m = recipe.build(with_extras(brief, {"id": "porch", "kind": "lean_to", "axis": [1, 0]}))
    (p,) = extra_prisms(m, "porch")
    v = p["mesh"]["verts"]
    tops = {(q[0], q[1]): q[2] for q in v if q[2] in (6.0, 4.0)}
    assert tops[(-3.0, -2.0)] == tops[(-3.0, 0.0)] == 6.0                       # the high edge, x = 200 cm
    assert tops[(1.0, -2.0)] == tops[(1.0, 0.0)] == 4.0                         # the low edge, x = 600 cm
    assert sorted({round(q[2], 6) for q in v}) == [3.88, 4.0, 5.88, 6.0]        # the underside is 0.12 lower
    assert (p["cls"], p["z0"], p["z1"]) == ("roof", pytest.approx(3.88), 6.0)
    assert_closed_solid(p["mesh"])
    down = extra_prisms(recipe.build(with_extras(brief, {"id": "porch", "kind": "lean_to", "axis": [0, -1]})), "porch")[0]
    assert sorted({round(q[2], 6) for q in down["mesh"]["verts"] if q[1] == 0.0}) == [5.88, 6.0]   # y = 400 cm is where it starts


def test_a_post_stands_on_what_is_under_it_and_reaches_the_underside(brief):
    b = with_extras(brief, {"id": "porch", "kind": "lean_to", "axis": [1, 0], "posts": [[250, 300], [600, 300]]})
    b["site"]["ground_level"] = 0.3
    m = recipe.build(b)
    a, c = (p for p in m.prisms if p["id"].startswith("extra:porch:post"))
    assert (a["id"], c["id"]) == ("extra:porch:post0", "extra:porch:post1")
    assert (a["cls"], a["storey"], a["z0"]) == ("wall", "extras", 3.0)          # over the storey: on its top, not on the ground
    beside = with_extras(brief, {"id": "porch", "kind": "lean_to", "axis": [1, 0], "outline": rect(-500, 200, -100, 400),
                                 "posts": [[-450, 300]]})
    beside["site"]["ground_level"] = 0.3
    (g,) = (p for p in recipe.build(beside).prisms if p["id"].startswith("extra:porch:post"))
    assert g["z0"] == 0.3                                                       # beside the building: from the ground
    assert a["polygon"].bounds == pytest.approx((-2.6, -1.1, -2.4, -0.9))       # 0.2 m square round (-2.5, -1.0)
    assert a["z1"] == pytest.approx(6.0 - 2.0 * 0.125 - 0.12)                   # the fall at 1/8 of the way, less the slab
    assert c["z1"] == pytest.approx(4.0 - 0.12)                                 # on the low edge
    box_ = recipe.build(with_extras(brief, {"id": "b", "kind": "box", "posts": [[300, 300]]}))
    assert next(p for p in box_.prisms if p["id"] == "extra:b:post0")["z1"] == 4.0   # a box: up to its z0


@pytest.mark.parametrize("bad", [{"outline": [[0, 0], [100, 0]]}, {"z1": 4.0}, {"z1": 3.0}])
def test_a_bad_extra_is_skipped_with_a_note(brief, bad):
    b = copy.deepcopy(brief)
    b["extras"] = [{"id": "bad", "kind": "box", "outline": rect(200, 200, 600, 400), "z0": 4.0, "z1": 6.0, **bad},
                   {"id": "ok", "kind": "box", "outline": rect(200, 200, 600, 400), "z0": 4.0, "z1": 6.0}]
    m = recipe.build(b)
    assert not extra_prisms(m, "bad") and extra_prisms(m, "ok")
    assert [n for n in m.notes if "bad" in n]
    m = recipe.build(with_extras(brief, {"id": "l", "kind": "lean_to"}))              # a lean_to needs its axis
    assert not extra_prisms(m, "l") and [n for n in m.notes if "extra" in n]


def test_no_extras_changes_nothing(brief):
    plain = [sig(p) for p in recipe.build(brief).prisms]
    for e in ([], None):
        b = copy.deepcopy(brief)
        b["extras"] = e
        assert [sig(p) for p in recipe.build(b).prisms] == plain
    assert not any(p["storey"] == "extras" for p in recipe.build(brief).prisms)


# ---------------------------------------------------------------- furniture

def item(kind, x0, y0, x1, y1, id_="f1", **kw):   # drawing units: 100 = 1 m; the salon of ZEMİN KAT is 25..600 x 25..775
    return {"id": id_, "storey": "ZEMİN KAT", "room": "salon", "kind": kind,
            "outline": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], **kw}


def furn(brief, *items, check=True):
    b = copy.deepcopy(brief)
    b["furniture"] = list(items)
    if check:
        validate(b)   # a brief the schema refuses can still reach the build: the bad-item test turns this off
    return recipe.build(b)


def levels(m, id_="f1"):
    """{part: (z0 - floor, z1 - floor)} of the item's prisms, in metres"""
    return {p["id"].split(":")[2]: (round(p["z0"], 3), round(p["z1"], 3)) for p in m.prisms if p["id"].startswith(f"furn:{id_}:")}


def test_class_is_in_the_pass_index():
    from wenart2.build.classes import CLASSES, MASK_COLOURS, PASS_INDEX
    assert "furniture" in CLASSES and MASK_COLOURS["furniture"] == (150, 60, 200)
    assert len(set(PASS_INDEX.values())) == len(CLASSES) and PASS_INDEX["ground"] == 11   # the old indices did not move


@pytest.mark.parametrize("kind, want", [
    ("sofa", {"seat": (0, 0.42), "back": (0.42, 0.85), "arm_l": (0.42, 0.62), "arm_r": (0.42, 0.62)}),
    ("armchair", {"seat": (0, 0.42), "back": (0.42, 0.85), "arm_l": (0.42, 0.62), "arm_r": (0.42, 0.62)}),
    ("chair", {"seat": (0.41, 0.46), "leg0": (0, 0.41), "leg3": (0, 0.41), "back": (0.46, 0.90)}),
    ("stool", {"seat": (0.41, 0.46), "leg0": (0, 0.41), "leg3": (0, 0.41)}),
    ("table", {"top": (0.71, 0.75), "leg0": (0, 0.71), "leg3": (0, 0.71)}),
    ("coffee_table", {"top": (0.36, 0.40), "leg0": (0, 0.36), "leg3": (0, 0.36)}),
    ("bed", {"box": (0, 0.5), "headboard": (0.5, 1.0)}),
    ("wardrobe", {"box": (0, 2.2)}), ("cabinet", {"box": (0, 0.9)}), ("counter", {"box": (0, 0.9)}),
    ("tv_unit", {"box": (0, 0.5)}), ("other", {"box": (0, 0.45)}), ("rug", {"box": (0, 0.012)}),
    ("plant", {"pot": (0, 0.4), "leaves": (0.4, 1.3)}),
])
def test_furniture_parts_and_levels(brief, kind, want):
    m = furn(brief, item(kind, 200, 300, 400, 380))
    got = levels(m)
    assert {k: got[k] for k in want} == pytest.approx(want) and set(got) == set(want) | {k for k in got if k.startswith("leg")}
    assert all(p["cls"] == "furniture" and p["storey"] == "ZEMİN KAT" and not p["inferred"] for p in m.prisms if p["id"].startswith("furn:f1:"))
    assert m.furniture[0]["kind"] == kind and m.furniture[0]["top"] == pytest.approx(max(z1 for _, z1 in want.values()))


def test_furniture_stands_on_its_storeys_level_and_takes_the_plan_transform(brief):
    m = furn(brief, {**item("cabinet", 100, 100, 300, 160), "storey": "1. KAT", "room": "yatak"})
    p = next(p for p in m.prisms if p["id"] == "furn:f1:box")
    assert (p["z0"], p["z1"]) == pytest.approx((3.0, 3.9)) and p["storey"] == "1. KAT"
    assert p["polygon"].bounds == pytest.approx((1.0 - 5.0, 1.0 - 4.0, 3.0 - 5.0, 1.6 - 4.0))   # unit_m 0.01, the building's centre as origin


def sofa_parts(m):
    return {p["id"].split(":")[2]: p["polygon"] for p in m.prisms if p["id"].startswith("furn:f1:")}


@pytest.mark.parametrize("back", [(0, 1), (0, -1)])
def test_back_follows_the_back_vector(brief, back):
    m = furn(brief, item("sofa", 200, 300, 400, 380, back=list(back)))
    parts = sofa_parts(m)
    cy = parts["seat"].centroid.y
    assert (parts["back"].centroid.y - cy) * back[1] > 0.25 and parts["back"].area == pytest.approx(0.18 * 2.0)
    assert parts["arm_l"].area == pytest.approx(0.14 * (0.8 - 0.18))                 # an arm ends at the backrest
    assert parts["arm_l"].intersection(parts["back"]).area == pytest.approx(0.0, abs=1e-9)   # two solids in one place render black


def test_back_across_the_short_side_when_the_vector_says_so(brief):
    parts = sofa_parts(furn(brief, item("sofa", 200, 300, 400, 380, back=[1, 0])))
    assert parts["back"].bounds[2] == pytest.approx(parts["seat"].bounds[2]) and parts["back"].area == pytest.approx(0.18 * 0.8)


def test_without_back_a_sofa_stands_against_the_nearest_wall(brief):
    # the salon's wall is at x = 0.25 m: a long side along it, the back there
    m = furn(brief, item("sofa", 40, 300, 120, 500))
    parts = sofa_parts(m)
    assert parts["back"].centroid.x < parts["seat"].centroid.x - 0.25
    m = furn(brief, item("sofa", 500, 300, 585, 500))   # near the east wall
    assert sofa_parts(m)["back"].centroid.x > sofa_parts(m)["seat"].centroid.x + 0.25


def test_a_chair_turns_its_back_away_from_the_table(brief):
    table = item("table", 300, 300, 400, 400, id_="t")
    for x0, sign in ((150, -1), (450, 1)):   # a chair west and east of the table
        m = furn(brief, item("chair", x0, 330, x0 + 45, 375, id_="c"), table)
        parts = {p["id"].split(":")[2]: p["polygon"] for p in m.prisms if p["id"].startswith("furn:c:")}
        assert (parts["back"].centroid.x - parts["seat"].centroid.x) * (-sign) < 0 and abs(parts["back"].centroid.x - parts["seat"].centroid.x) > 0.15
    assert levels(furn(brief, item("chair", 150, 330, 195, 375)))["back"] == (0.46, 0.90)   # no table: any side


def test_round_table_is_a_circle_on_one_leg(brief):
    m = furn(brief, item("table", 300, 300, 400, 400, round=True))
    got = {p["id"].split(":")[2]: p["polygon"] for p in m.prisms if p["id"].startswith("furn:f1:")}
    assert set(got) == {"top", "leg0"}
    assert got["top"].area == pytest.approx(3.14159 * 0.25, rel=0.03) and got["leg0"].area == pytest.approx(0.12 * 0.12)
    assert got["top"].bounds[2] - got["top"].bounds[0] == pytest.approx(1.0, rel=0.02)
    square = furn(brief, item("table", 300, 300, 400, 400))
    assert max(p["polygon"].area for p in square.prisms if p["id"].startswith("furn:f1:")) == pytest.approx(1.0)


def test_plant_pot_and_leaves(brief):
    m = furn(brief, item("plant", 300, 300, 380, 360))   # 0.8 x 0.6 m
    got = {p["id"].split(":")[2]: p["polygon"] for p in m.prisms if p["id"].startswith("furn:f1:")}
    assert got["pot"].area == pytest.approx(3.14159 * 0.2 ** 2, rel=0.05) and got["leaves"].area == pytest.approx(3.14159 * 0.3 ** 2, rel=0.05)


def test_bad_furniture_is_left_out_with_a_note(brief):
    bad = [{**item("sofa", 0, 0, 1, 1, id_="few"), "outline": [[100, 100], [200, 100]]},
           item("sofa", 100, 100, 200, 100, id_="flat"),
           {**item("sofa", 100, 100, 200, 200, id_="nostorey"), "storey": "ATTIC"}]
    m = furn(brief, *bad, item("sofa", 200, 300, 400, 380, id_="ok"), check=False)
    assert [f["id"] for f in m.furniture] == ["ok"] and not any(p["id"].startswith(("furn:few", "furn:flat", "furn:nostorey")) for p in m.prisms)
    assert [n for n in m.notes if n.startswith("furniture left out")] == [
        "furniture left out: few: fewer than 3 outline points", "furniture left out: flat: outline has no area",
        "furniture left out: nostorey: a storey the brief does not have"]


def test_the_build_without_furniture_is_unchanged(brief):
    assert not any(p["cls"] == "furniture" for p in recipe.build(brief).prisms) and recipe.build(brief).furniture == []


def test_furniture_goes_to_json_for_blender(brief):
    js = recipe.to_json(furn(brief, item("table", 300, 300, 400, 400)).prisms)
    assert any(p["cls"] == "furniture" and len(p["ext"]) >= 4 for p in js)


# ---------------------------------------------------------------- a top storey inside a pitched roof

def attic(brief, form, window=None, **roof):
    """The fixture house with its roof eaves 2 m under the top storey's ceiling; `window` is a plan wall for one more window."""
    b = copy.deepcopy(brief)
    b["roof"] = {**b["roof"], "form": form, "pitch": 30.0, "ridge": "x", "eaves": 4.0, **roof}
    if window:
        b["storeys"][1]["openings"].append({"id": "W9", "kind": "window", "at": window, "width": 1.2, "height": 1.4, "sill": 0.9,
                                            "ev": {"sheet": "S1"}, "conf": 0.9, "by": "model"})
    validate(b)
    return b


def roof_of(brief):
    return recipe.roof_surface(brief["roof"], recipe.build(brief).storeys[-1]["footprint"], 6.0,
                               recipe.build(brief).storeys[0]["footprint"])


def attic_walls(m):
    return [p for p in m.prisms if p["cls"] == "wall" and p["storey"] == "1. KAT" and p["id"].endswith(":walls")]


@pytest.mark.parametrize("form", ["gable", "hip"])
def test_a_top_storey_in_the_roof_ends_under_the_roof_and_has_no_ceiling(brief, form):
    b = attic(brief, form)
    m, surf = recipe.build(b), roof_of(b)
    assert m.notes[-1] == "in the roof: 1. KAT"
    assert not any(p["id"] == "1. KAT:ceiling" for p in m.prisms)
    assert any(p["id"] == "1. KAT:floor" for p in m.prisms)
    walls = attic_walls(m)
    assert walls and any("z1_plane" in p for p in walls)
    for p in walls:                                    # no corner of any piece is above the slab's underside
        for x, y in p["polygon"].exterior.coords:
            assert recipe.z_at(p, x, y)[1] <= surf.z(x, y) - recipe.ROOF_SLAB + 1e-6
    ridge = max(v[2] for v in roof_top(m)["verts"])
    assert max(p["z1"] for p in walls) < ridge          # it stands inside the roof, not up to the old ceiling


def test_the_roof_surface_matches_the_roof_slabs(brief):
    for form in ("gable", "hip"):
        b = attic(brief, form)
        m, surf = recipe.build(b), roof_of(b)
        assert surf.gap == recipe.ROOF_SLAB
        tops = roof_top(m)["verts"]
        assert max(v[2] for v in tops) == pytest.approx(surf.z(0.0, 0.0))              # the ridge
        for v in tops:                                                                  # every slab corner lies on its slope
            assert surf.z(v[0], v[1]) == pytest.approx(v[2], abs=1e-6)


def test_a_window_whose_head_is_above_the_roof_gets_a_dormer_with_four_parts(brief):
    m = recipe.build(attic(brief, "gable"))
    ids = {p["id"] for p in m.prisms if ":dormer" in p["id"]}
    assert ids == {f"1. KAT:dormer0:{k}" for k in ("front", "cheek_l", "cheek_r", "roof")}       # W2, on the low wall
    top = max(p["z1"] for p in m.prisms if p["id"] == "1. KAT:dormer0:front")
    w2 = next(o for o in m.openings if o["id"] == "W2")
    assert top == pytest.approx(w2["z1"] + recipe.DORMER_HEAD)
    front = [p for p in m.prisms if p["id"] == "1. KAT:dormer0:front"]
    assert all(p["polygon"].intersects(Point(w2["mid"]).buffer(w2["width"] / 2 + recipe.DORMER_SIDE + 0.01)) for p in front)
    for k in ("cheek_l", "cheek_r"):
        c = [p for p in m.prisms if p["id"] == f"1. KAT:dormer0:{k}"]
        assert c and all(p["cls"] == "wall" and "z0_plane" in p and p["z1"] == pytest.approx(top) for p in c)
    (slab,) = [p for p in m.prisms if p["id"] == "1. KAT:dormer0:roof"]
    assert slab["cls"] == "roof" and (slab["z0"], slab["z1"]) == pytest.approx((top, top + recipe.DORMER_ROOF))
    assert any(p["cls"] == "glass" and p["id"] == "1. KAT:W2" for p in m.prisms)                 # the glass stays


def test_dormers_of_windows_side_by_side_are_one_solid(brief):
    """A window drawn in pieces gets a dormer a piece; their parts overlap and are joined (two solids in one place render black)."""
    (a, b_) = next(o for o in brief["storeys"][1]["openings"] if o["id"] == "W2")["at"]
    step = (b_[0] - a[0], b_[1] - a[1])
    beside = [[b_[0], b_[1]], [b_[0] + step[0], b_[1] + step[1]]]                              # starts where W2 ends
    m = recipe.build(attic(brief, "gable", window=beside))
    parts = [p for p in m.prisms if ":dormer" in p["id"]]
    w2, w9 = (next(o for o in m.openings if o["id"] == k) for k in ("W2", "W9"))
    slabs = [p for p in parts if p["cls"] == "roof"]
    assert len(slabs) == 1 and slabs[0]["polygon"].contains(Point(w2["mid"])) and slabs[0]["polygon"].contains(Point(w9["mid"]))
    for i, p in enumerate(parts):                              # no two parts of one class and one level in one place
        for q in parts[i + 1:]:
            same = p["cls"] == q["cls"] and abs(p["z1"] - q["z1"]) < 1e-6 and p.get("z0_plane") == q.get("z0_plane") and abs(p["z0"] - q["z0"]) < 1e-6
            assert not same or p["polygon"].intersection(q["polygon"]).area < 1e-6
    alone = [p for p in recipe.build(attic(brief, "gable")).prisms if ":dormer" in p["id"] and p["cls"] == "roof"]
    assert slabs[0]["polygon"].area > alone[0]["polygon"].area + 0.5       # one slab over both windows


def test_a_dormers_cheeks_end_where_the_roof_first_reaches_its_top(brief):
    """Past the ridge the roof is low again; a cheek there would be a wall across the far slope."""
    m = recipe.build(attic(brief, "gable"))
    w2 = next(o for o in m.openings if o["id"] == "W2")
    cheeks = [p for p in m.prisms if ":dormer0:cheek" in p["id"]]
    assert cheeks
    ridge = sum(m.storeys[-1]["footprint"].bounds[1::2]) / 2             # ridge x: it runs along x through the middle
    side = 1 if w2["mid"][1] > ridge else -1
    for p in cheeks:
        y0, y1 = p["polygon"].bounds[1], p["polygon"].bounds[3]
        assert side * (y0 - ridge) >= -0.05 and side * (y1 - ridge) >= -0.05
    (slab,) = [p for p in m.prisms if p["id"] == "1. KAT:dormer0:roof"]
    depth = m.storeys[-1]["footprint"].bounds[3] - m.storeys[-1]["footprint"].bounds[1]
    assert slab["polygon"].bounds[3] - slab["polygon"].bounds[1] < depth / 2 + 0.5


def test_an_attic_opening_that_no_elevation_draws_gets_no_dormer_and_is_not_built(brief):
    b = attic(brief, "gable")
    next(o for o in b["storeys"][1]["openings"] if o["id"] == "W2")["drawn"] = False
    validate(b)
    m = recipe.build(b)
    assert not [p for p in m.prisms if ":dormer" in p["id"]] and not [p for p in m.prisms if p["id"] == "1. KAT:W2"]
    assert "opening under the roof that no elevation draws, not built: 1. KAT:W2" in m.notes
    low = copy.deepcopy(brief)                                           # the same mark on a storey that is not in the roof changes nothing
    next(o for o in low["storeys"][1]["openings"] if o["id"] == "W2")["drawn"] = False
    assert [p for p in recipe.build(low).prisms if p["id"] == "1. KAT:W2"]


def test_a_window_in_a_gable_end_needs_no_dormer(brief):
    # the fixture footprint is 10 x 8 m; the ridge runs along x, so the wall at x = +5 is a gable end
    b = attic(brief, "gable", window=[[987.5, 300], [987.5, 420]])
    b["storeys"][1]["openings"] = [o for o in b["storeys"][1]["openings"] if o["id"] != "W2"]
    m = recipe.build(b)
    assert any(o["id"] == "W9" for o in m.openings) and "opening without a wall: 1. KAT:W9" not in m.notes
    assert not [p for p in m.prisms if ":dormer" in p["id"]]
    assert any(p["cls"] == "glass" and p["id"] == "1. KAT:W9" for p in m.prisms)


def in_slope(b, rooms=None, **shape):
    """W2 drawn 0.8 m inside the outline (its wall line is y = 12.5, the outline y = 0), in the roof slope, high in the room."""
    w2 = next(o for o in b["storeys"][1]["openings"] if o["id"] == "W2")
    w2.update(at=[[350, 80], [470, 80]], sill=1.9, height=0.8, **({"rooms": rooms} if rooms else {}), **shape)
    validate(b)
    return b


@pytest.mark.parametrize("planes", [False, True])
def test_a_window_drawn_in_the_roof_slope_gets_a_dormer_where_it_is_drawn(brief, planes):
    b = attic(brief, "gable")
    b = in_slope(with_planes(b, gable_planes(low=4.0, high=6.6)) if planes else b)
    m = recipe.build(b)
    w2 = next(o for o in m.openings if o["id"] == "W2")
    assert w2["slope"] and w2["mid"][1] == pytest.approx(-3.2) and "opening without a wall: 1. KAT:W2" not in m.notes
    ids = {p["id"] for p in m.prisms if ":dormer" in p["id"]}
    assert ids == {f"1. KAT:dormer0:{k}" for k in ("front", "cheek_l", "cheek_r", "roof")}
    front = [p for p in m.prisms if p["id"] == "1. KAT:dormer0:front"]
    x, zmid = w2["mid"][0], (w2["z0"] + w2["z1"]) / 2
    for p in front:                                          # on the opening's own line, as wide as it, from the roof's underside to its sill
        x0, y0, x1, y1 = p["polygon"].bounds
        assert y0 >= -3.2 - recipe.CUT_HALF_DEPTH - 1e-6 and y1 <= -3.2 + recipe.CUT_HALF_DEPTH + 1e-6
        assert x0 >= x - 0.6 - 1e-6 and x1 <= x + 0.6 + 1e-6
        assert p["z1"] <= w2["z0"] + 1e-6 and p["z0"] >= 3.0 - 1e-6
    assert not solid_at(m, "wall", (x, -3.2), zmid) and not solid_at(m, "wall", (x + 0.75, -3.2), zmid)   # the hole, no wall beside it
    assert solid_at(m, "wall", (x, -3.2), w2["z0"] - 0.02)                                          # under the sill, above the roof
    assert any(p["cls"] == "glass" and p["id"] == "1. KAT:W2" for p in m.prisms)
    for k in ("cheek_l", "cheek_r"):                         # the cheeks run back into the slope, away from the eaves
        c = [p for p in m.prisms if p["id"] == f"1. KAT:dormer0:{k}"]
        assert c and all(p["polygon"].bounds[1] >= -3.2 - 1e-6 and p["polygon"].bounds[3] < 0.0 for p in c)
    (slab,) = [p for p in m.prisms if p["id"] == "1. KAT:dormer0:roof"]    # a flat lid as wide as the window, no overhang
    assert (slab["z0"], slab["z1"]) == pytest.approx((w2["z1"], w2["z1"] + recipe.DORMER_ROOF))
    assert slab["polygon"].bounds[0] == pytest.approx(x - 0.6) and slab["polygon"].bounds[2] == pytest.approx(x + 0.6)
    assert slab["polygon"].bounds[1] == pytest.approx(-3.2 - recipe.CUT_HALF_DEPTH)
    main = [p for p in m.prisms if p["cls"] == "roof" and p["id"].startswith("roof:")]
    over = lambda pt: any(p["polygon"].contains(Point(pt)) for p in main)   # noqa: E731
    assert over((x, -3.75)) and over((x, -4.2))              # the slope stays between the dormer and the eaves
    assert not over((x, -3.2)) and not over((x, -2.6))       # and is open over the dormer


@pytest.mark.parametrize("planes", [False, True])
def test_a_pointed_window_in_the_roof_slope_gets_a_gabled_dormer(brief, planes):
    b = attic(brief, "gable")
    b = in_slope(with_planes(b, gable_planes(low=4.0, high=6.6)) if planes else b, shape="pointed_arch", arch_rise=0.7)
    next(o for o in b["storeys"][1]["openings"] if o["id"] == "W2")["height"] = 0.85   # apex at the ceiling
    m = recipe.build(b)
    w2 = next(o for o in m.openings if o["id"] == "W2")
    x, apex, spring = w2["mid"][0], w2["z1"], w2["z1"] - 0.7
    assert apex == pytest.approx(m.storeys[-1]["z1"])
    dorm = [p for p in m.prisms if ":dormer0" in p["id"]]
    cheeks = {"cheek_l", "cheek_r"} if planes else set()     # the gable's slope is above the springing line behind the front
    assert {p["id"].split(":")[-1] for p in dorm} == {"front", "roof_l", "roof_r"} | cheeks   # no flat lid
    for p in dorm:                                           # no wider than the window
        x0, _, x1, _ = p["polygon"].bounds
        assert x0 >= x - 0.6 - 1e-6 and x1 <= x + 0.6 + 1e-6
    assert all(p["z1"] <= spring + 1e-6 for p in dorm if ":cheek" in p["id"])    # the cheeks end at the springing line
    assert all(p["z1"] <= w2["z0"] + 1e-6 for p in dorm if p["id"].endswith(":front"))   # nothing of the front over the head
    for side, sgn in (("l", -1), ("r", 1)):                  # each face rises towards the apex and runs back level
        faces = [p for p in dorm if p["id"].endswith(f":roof_{side}")]
        assert faces and all(p["cls"] == "roof" and "z0_plane" in p for p in faces)
        assert all(sgn * p["z0_plane"][1] < 0 and p["z0_plane"][2] == pytest.approx(0.0) for p in faces)
        assert min(p["polygon"].bounds[1] for p in faces) == pytest.approx(-3.2 + recipe.FRAME_HALF_DEPTH)   # behind the frame
        assert max(p["polygon"].bounds[3] for p in faces) > -3.2 + 0.5
    top = max(recipe.z_at(p, x, -3.0)[1] for p in dorm if p["polygon"].buffer(1e-6).contains(Point(x, -3.0)) and ":roof" in p["id"])
    assert top == pytest.approx(apex, abs=0.01)              # the faces' top on the window's head: the ridge at the apex
    assert recipe.z_at(next(p for p in dorm if p["id"].endswith(":roof_l")), x - 0.6, -3.0)[1] == pytest.approx(spring, abs=0.01)
    main = [p for p in m.prisms if p["cls"] == "roof" and p["id"].startswith("roof:")]
    over = lambda pt: any(p["polygon"].contains(Point(pt)) for p in main)   # noqa: E731
    assert over((x, -3.75)) and not over((x, -3.0))          # the slope stays in front of it and is open over it


def test_a_window_between_two_rooms_inside_the_outline_gets_no_dormer(brief):
    m = recipe.build(in_slope(attic(brief, "gable"), rooms=["yatak", "banyo"]))
    assert not [p for p in m.prisms if ":dormer" in p["id"]] and not [p for p in m.prisms if p["id"] == "1. KAT:W2"]
    assert next(o for o in m.openings if o["id"] == "W2")["inner"]


def test_windows_at_the_footprints_edge_build_as_before(brief):
    """Digests of the attic builds made before windows in the roof slope got dormers (the code at the parent commit)."""
    cases = {"gable": attic(brief, "gable"), "hip": attic(brief, "hip"),
             "mansard": attic(brief, "mansard", **{"break": 5.6, "break_in": 0.8, "top": 7.0}),
             "planes": with_planes(attic(brief, "gable"), gable_planes(low=4.0, high=6.6))}
    want = {"gable": "7c594f2684995f5c", "hip": "46c2f0e30c151d36", "mansard": "a203d265abbc977e", "planes": "72a97970021e9fec"}
    for k, b in cases.items():
        sigs = json.loads(json.dumps([sig(p) for p in recipe.build(b).prisms], ensure_ascii=False))
        got = hashlib.sha256(json.dumps(sigs, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
        assert got == want[k], k


def test_eaves_at_the_ceiling_leave_the_build_as_it_was(brief):
    plain = recipe.build(attic(brief, "gable", eaves=5.9))        # 0.1 m under the ceiling: not an attic
    free = copy.deepcopy(brief)
    free["roof"] = {**free["roof"], "form": "gable", "pitch": 30.0, "ridge": "x"}
    keep = lambda mm: [sig(p) for p in mm.prisms if p["cls"] != "roof" and not p["id"].endswith(":gable")]   # the gable walls follow the roof
    assert keep(plain) == keep(recipe.build(free))
    assert not any("z1_plane" in p for p in plain.prisms if p["cls"] != "roof" and not p["id"].endswith(":gable"))
    assert not any("in the roof" in n for n in plain.notes)
    assert any(p["id"] == "1. KAT:ceiling" for p in plain.prisms)
    noeaves = recipe.build(attic(brief, "gable", eaves=None))
    assert not any("in the roof" in n for n in noeaves.notes)
    flat = recipe.build(attic(brief, "flat"))
    assert not any("in the roof" in n for n in flat.notes) and any(p["id"] == "1. KAT:ceiling" for p in flat.prisms)


# ---------------------------------------------------------------- a roof built from the roof plan's planes

def plane(pid, outline, fall, pitch=None, low=None, high=None):
    return {"id": pid, "outline": outline, "fall": fall, "pitch": pitch, "low": low, "high": high,
            "ev": {"sheet": "S1"}, "conf": 0.8, "by": "model"}


def with_planes(brief, planes, flats=(), **roof):
    """The fixture house (10 x 8 m, ceiling of the top storey at 6.0) with a roof of planes in its own plan units (no anchors)."""
    b = copy.deepcopy(brief)
    b["roof"] = {**b["roof"], "eaves": None, "top": None, **roof, "planes": planes, "flats": list(flats), "planes_storey": "1. KAT"}
    validate(b)
    return b


def gable_planes(low=6.0, high=8.25, pitch=None):
    """Ridge along x at y = 400 (model y 0), eaves 0.5 m past the walls (model y = -4.5 and 4.5): a run of 4.5 m each side."""
    return [plane("s", [[-50, -50], [1050, -50], [1050, 400], [-50, 400]], [0.0, -1.0], pitch, low, high),
            plane("n", [[-50, 400], [1050, 400], [1050, 850], [-50, 850]], [0.0, 1.0], pitch, low, high)]


def top_of(m, pt, prefix="roof:plane:"):
    """The highest roof-plane top over a model point."""
    return max(recipe.z_at(p, *pt)[1] for p in m.prisms if p["id"].startswith(prefix) and p["polygon"].buffer(1e-6).contains(Point(pt)))


def plane_P(m):
    return lambda q: (q[0] * 0.01 - m.origin[0], q[1] * 0.01 - m.origin[1])


def test_a_gable_of_two_planes_has_its_eaves_and_ridge_where_the_levels_say(brief):
    m = recipe.build(with_planes(brief, gable_planes()))
    assert not any(p["id"].startswith("roof:gable") for p in m.prisms)            # the single-form roof is not built
    assert {p["id"] for p in m.prisms if p["id"].startswith("roof:plane:")} == {"roof:plane:s", "roof:plane:n"}
    assert top_of(m, (0.0, -4.5)) == pytest.approx(6.0) and top_of(m, (0.0, 4.5)) == pytest.approx(6.0)
    assert top_of(m, (2.0, 0.0)) == pytest.approx(8.25) and top_of(m, (0.0, -2.25)) == pytest.approx(7.125)
    for p in m.prisms:
        if p["id"].startswith("roof:plane:"):
            assert p["cls"] == "roof" and p["z0"] == pytest.approx(6.0 - recipe.ROOF_SLAB) and "z1_plane" in p
            assert p["storey"] == "1. KAT"
            assert [a - b for a, b in zip(p["z1_plane"], p["z0_plane"])] == pytest.approx([recipe.ROOF_SLAB, 0, 0])   # a slab
    assert any(p["id"] == "1. KAT:ceiling" for p in m.prisms)                     # the planes start at the ceiling: not an attic


def test_a_hip_of_four_planes_meets_at_the_ridge(brief):
    hip = [plane("s", [[0, 0], [1000, 0], [600, 400], [400, 400]], [0, -1], 26.565),
           plane("n", [[0, 800], [400, 400], [600, 400], [1000, 800]], [0, 1], 26.565),
           plane("w", [[0, 0], [400, 400], [0, 800]], [-1, 0], 26.565),
           plane("e", [[1000, 0], [1000, 800], [600, 400]], [1, 0], 26.565)]
    m = recipe.build(with_planes(brief, hip))
    for pt in ((-5.0, -4.0), (5.0, 4.0), (0.0, -4.0), (-5.0, 0.0)):              # the eaves: the ceiling, no eaves in the brief
        assert top_of(m, pt) == pytest.approx(6.0, abs=1e-6)
    for pt in ((-1.0, 0.0), (1.0, 0.0), (0.0, 0.0)):                              # the ridge: 4 m run at tan 26.565 = 0.5
        assert top_of(m, pt) == pytest.approx(8.0, abs=1e-3)
    assert top_of(m, (-3.0, 0.0)) == pytest.approx(7.0, abs=1e-3)                 # halfway up the west hip


def test_high_wins_over_the_pitch(brief):
    m = recipe.build(with_planes(brief, gable_planes(low=6.0, high=7.0, pitch=45.0)))
    assert top_of(m, (0.0, 0.0)) == pytest.approx(7.0)


@pytest.mark.parametrize("low,high,pitch,eaves,want", [
    (None, 8.0, 45.0, 6.0, (3.5, 1.0)),          # 2: high and its own pitch: low = high - s run (4.5 m at tan 45)
    (None, 8.0, None, 6.0, (6.0, 2.0 / 4.5)),    # 5: high only, the eaves 2 m below it: from the eaves to high
    (None, 6.2, None, 6.0, (6.2 - 4.5 * math.tan(math.radians(30)), math.tan(math.radians(30)))),   # 5: eaves too close: the roof's pitch
    (6.5, None, 45.0, 6.0, (6.5, 1.0)),          # 3: low only
    (None, None, None, 5.0, (5.0, math.tan(math.radians(30)))),   # 4: neither: the eaves, the roof's pitch
])
def test_the_levels_of_a_plane(low, high, pitch, eaves, want):
    got = recipe.plane_levels({"low": low, "high": high, "pitch": pitch}, {"pitch": 30.0, "eaves": eaves}, 6.0, 4.5)
    assert got[2] is None and got[:2] == pytest.approx(want)


def test_bad_levels_leave_a_plane_out(brief):
    assert recipe.plane_levels({"low": 7.0, "high": 6.0, "pitch": None}, {}, 6.0, 4.5)[2].startswith("low")
    assert "steeper" in recipe.plane_levels({"low": 6.0, "high": 16.0, "pitch": None}, {}, 6.0, 4.5)[2]
    m = recipe.build(with_planes(brief, [gable_planes()[0], plane("x", gable_planes()[1]["outline"], [0, 1], None, 6.0, 30.0)]))
    assert {p["id"] for p in m.prisms if p["id"].startswith("roof:plane:")} == {"roof:plane:s"}
    assert any("roof planes left out" in n and "x" in n for n in m.notes)


def test_a_plane_without_high_stops_at_the_roofs_top(brief):
    m = recipe.build(with_planes(brief, gable_planes(low=6.0, high=None, pitch=45.0), top=7.5))
    assert top_of(m, (0.0, 0.0)) == pytest.approx(7.5) and top_of(m, (0.0, -3.0)) == pytest.approx(7.5)
    assert top_of(m, (0.0, -4.0)) == pytest.approx(6.5)                            # below the cap the slope holds
    assert max(p["z1"] for p in m.prisms if p["id"].startswith("roof:plane:")) == pytest.approx(7.5)
    assert any(p["id"] == "roof:plane:s" and "z1_plane" not in p for p in m.prisms)   # the capped part is flat


def test_a_tower_stands_from_the_ceiling_or_the_eaves_and_a_terrace_builds_nothing(brief):
    flats = [{"id": "t1", "kind": "tower", "outline": [[100, 100], [300, 100], [300, 300], [100, 300]], "level": 9.0,
              "ev": {"sheet": "S1"}, "conf": 0.8, "by": "model"},
             {"id": "f1", "kind": "flat_roof", "outline": [[700, 100], [900, 100], [900, 300], [700, 300]], "level": 7.0,
              "ev": {"sheet": "S1"}, "conf": 0.8, "by": "model"},
             {"id": "e1", "kind": "terrace", "outline": [[700, 500], [900, 500], [900, 700], [700, 700]], "level": 6.0,
              "ev": {"sheet": "S1"}, "conf": 0.8, "by": "model"}]
    m = recipe.build(with_planes(brief, gable_planes(), flats))
    (w,), (slab,) = ([p for p in m.prisms if p["id"] == "roof:tower:t1" and p["cls"] == c] for c in ("wall", "roof"))
    assert (w["z0"], w["z1"]) == pytest.approx((6.0, 9.0 - recipe.PLANE_THICK))
    assert (slab["z0"], slab["z1"]) == pytest.approx((9.0 - recipe.PLANE_THICK, 9.0))
    (fr,) = [p for p in m.prisms if p["id"] == "roof:flat_roof:f1"]
    assert (fr["z0"], fr["z1"]) == pytest.approx((7.0 - recipe.PLANE_THICK, 7.0))
    assert not any("e1" in p["id"] for p in m.prisms if p["id"].startswith("roof:"))
    low = recipe.build(with_planes(brief, gable_planes(low=4.0), flats, eaves=4.0))
    (w,) = [p for p in low.prisms if p["id"] == "roof:tower:t1" and p["cls"] == "wall"]
    assert w["z0"] == pytest.approx(4.0)
    P = plane_P(m)
    assert not inside_any(m, P((200, 200)), 7.5)                           # the tower is hollow: a stair goes up inside
    assert inside_any(m, P((110, 200)), 7.5, "wall") and inside_any(m, P((200, 290)), 7.5, "wall")
    assert len(w["polygon"].interiors) == 1 and w["polygon"].area == pytest.approx(4.0 - 1.6 ** 2)


def test_a_top_storey_in_a_roof_of_planes_ends_under_them(brief):
    b = with_planes(brief, gable_planes(low=4.0, high=7.0))
    m = recipe.build(b)
    assert m.notes[-1] == "in the roof: 1. KAT"
    assert not any(p["id"] == "1. KAT:ceiling" for p in m.prisms)
    surf = recipe.roof_surface(b["roof"], m.storeys[-1]["footprint"], 6.0, P=plane_P(m))
    assert surf.form == "planes" and surf.zb == pytest.approx(4.0)
    walls = attic_walls(m)
    assert walls and any("z1_plane" in p for p in walls)
    for p in walls:
        for x, y in p["polygon"].exterior.coords:
            assert recipe.z_at(p, x, y)[1] <= surf.under(x, y) + 1e-6
    assert surf.z(0.0, 0.0) == pytest.approx(7.0) and surf.z(50.0, 50.0) == math.inf
    assert surf.under(0.0, 0.0) == pytest.approx(7.0 - recipe.ROOF_SLAB)


def test_a_part_no_plane_covers_keeps_its_ceiling_and_full_walls(brief):
    west = [plane("w", [[-50, -50], [500, -50], [500, 850], [-50, 850]], [-1, 0], 30.0, 4.0)]   # over the west half only
    m = recipe.build(with_planes(brief, west))
    assert m.notes[-1] == "in the roof: 1. KAT"
    assert solid_at(m, "ceiling", (2.5, 0.0), 5.9) and not solid_at(m, "ceiling", (-2.5, 0.0), 5.9)
    assert solid_at(m, "wall", (4.95, 0.0), 5.6, "1. KAT")                           # the east wall: full height
    assert not solid_at(m, "wall", (-4.95, 0.0), 5.6, "1. KAT")                      # the west wall ends under the plane
    assert solid_at(m, "wall", (-4.95, 0.0), 3.5, "1. KAT")


def test_a_roof_of_planes_reaches_every_consumer_of_prisms(brief):
    from wenart2.inspect import elevation as el
    m = recipe.build(with_planes(brief, gable_planes()))
    js = [p for p in recipe.to_json(m.prisms) if p["id"].startswith("roof:plane:")]
    assert js and all("z1_plane" in p and p["ext"] for p in js)
    tris = el.prism_triangles(js[0], (0.0, -1.0))                                    # seen from the south: the south slope faces it
    assert len(tris) and tris[..., 2].max() == pytest.approx(8.25)


# ---------------------------------------------------------------- a roof of planes is a slab, the walls rise to it

def inside_any(m, pt, z, cls=None):
    """The prisms (of a class) that hold the point (x, y, z)."""
    return [p for p in m.prisms if p["polygon"] is not None and (cls is None or p["cls"] == cls)
            and p["polygon"].contains(Point(pt)) and recipe.z_at(p, *pt)[0] - 1e-9 <= z <= recipe.z_at(p, *pt)[1] + 1e-9]


def test_a_gable_of_two_slabs_over_a_ceiling_gets_gable_walls_and_open_space(brief):
    # eaves 5.85 at 0.5 m past the walls, slope 0.5: the underside is at the eaves walls' top (6.0) on their inner face,
    # so they get nothing
    b = with_planes(brief, gable_planes(low=5.85, high=8.1))
    m = recipe.build(b)
    surf = recipe.roof_surface(b["roof"], m.storeys[-1]["footprint"], 6.0, P=plane_P(m))
    slabs = [p for p in m.prisms if p["id"].startswith("roof:plane:")]
    assert len(slabs) == 2
    for p in slabs:
        for x, y in p["polygon"].exterior.coords:
            zb, zt = recipe.z_at(p, x, y)
            assert zt - zb == pytest.approx(recipe.ROOF_SLAB) and zt == pytest.approx(surf.z(x, y))
    gables = [p for p in m.prisms if p["id"] == "1. KAT:gable"]
    assert gables and all(p["cls"] == "wall" and p["z0"] == pytest.approx(6.0) for p in gables)
    for x in (-4.9, 4.9):                                                  # the two gable ends: triangles up to the underside
        assert recipe.z_at(next(p for p in gables if p["polygon"].contains(Point(x, 0.01))), x, 0.01)[1] == pytest.approx(surf.under(x, 0.01))
        assert inside_any(m, (x, -1.0), surf.under(x, -1.0) - 0.05, "wall") and not inside_any(m, (x, -1.0), surf.under(x, -1.0) + 0.05, "wall")
    assert all(p["polygon"].bounds[0] > 4.7 or p["polygon"].bounds[2] < -4.7 for p in gables)    # the eaves walls get nothing
    assert not inside_any(m, (0.0, -1.0), 7.0) and not inside_any(m, (2.0, 1.5), 6.5)       # under the slopes, over the ceiling: empty
    assert inside_any(m, (0.0, -1.0), 5.9, "ceiling")                                       # the storey keeps its ceiling


def test_a_storey_in_a_roof_of_planes_reaches_the_underside_and_its_rooms_stay_open(brief):
    b = with_planes(brief, gable_planes(low=4.0, high=7.0))
    m = recipe.build(b)
    surf = recipe.roof_surface(b["roof"], m.storeys[-1]["footprint"], 6.0, P=plane_P(m))
    sloped = [p for p in attic_walls(m) if "z1_plane" in p]
    assert sloped
    for p in sloped:                                                       # the walls end at the underside, no gap
        for x, y in p["polygon"].exterior.coords:
            assert recipe.z_at(p, x, y)[1] == pytest.approx(surf.under(x, y))
    for x in (-4.9, 4.9):                                                  # the gable ends go on above the storey's top to the underside
        assert inside_any(m, (x, 0.5), surf.under(x, 0.5) - 0.05, "wall") and not inside_any(m, (x, 0.5), surf.under(x, 0.5) + 0.05, "wall")
    assert any(p["id"] == "1. KAT:gable" and p["z0"] == pytest.approx(5.75) for p in m.prisms)
    for pt in ((0.0, -2.0), (1.0, 2.5)):                                   # inside the room, below the underside: no roof
        assert not inside_any(m, pt, surf.under(*pt) - 0.02, "roof")
    assert not inside_any(m, (0.0, -0.05), 6.5)                            # over the storey's top, under the ridge: empty
    assert inside_any(m, (0.0, -0.05), 6.85, "roof")


def test_the_cap_at_the_roofs_top_is_a_flat_slab(brief):
    m = recipe.build(with_planes(brief, gable_planes(low=6.0, high=None, pitch=45.0), top=7.5))
    flat = [p for p in m.prisms if p["id"] == "roof:plane:s" and "z1_plane" not in p]
    assert flat and all((p["z0"], p["z1"]) == pytest.approx((7.5 - recipe.ROOF_SLAB, 7.5)) and "z0_plane" not in p for p in flat)
    assert not inside_any(m, (0.0, -0.5), 7.2) and inside_any(m, (0.0, -0.5), 7.4, "roof")
    assert inside_any(m, (4.9, -0.5), 7.2, "wall")                         # the gable wall reaches the flat underside


def test_a_lower_wing_under_a_lower_plane_gets_its_own_gable_wall(brief):
    b = copy.deepcopy(brief)
    g = b["storeys"][0]
    g["outline"] = [[0, 0], [1400, 0], [1400, 800], [0, 800]]
    g["rooms"].append({**copy.deepcopy(g["rooms"][1]), "id": "kiler", "outline": [[1025, 25], [1375, 25], [1375, 775], [1025, 775]]})
    main = [{**p, "outline": [[min(x, 1000), y] for x, y in p["outline"]]} for p in gable_planes()]
    wing = plane("w", [[1000, -50], [1450, -50], [1450, 850], [1000, 850]], [1.0, 0.0], None, 3.0, 4.5)
    b = with_planes(b, main + [wing])
    m = recipe.build(b)
    P = plane_P(m)
    walls = [p for p in m.prisms if p["id"] == "ZEMİN KAT:gable"]
    assert walls and all(p["z0"] == pytest.approx(3.0) for p in walls)
    x, y = P((1100, 10))                                                   # the wing's south wall, 1 m out from the main block
    under = 3.0 + 1.5 / 4.5 * (P((1450, 0))[0] - x) - recipe.ROOF_SLAB
    assert inside_any(m, (x, y), under - 0.05, "wall") and not inside_any(m, (x, y), under + 0.05, "wall")
    up = m.storeys[1]["footprint"]
    assert all(p["polygon"].intersection(up).area < 1e-6 for p in walls)   # none inside the block above
    assert {p["storey"] for p in m.prisms if p["id"].endswith(":gable")} == {"ZEMİN KAT", "1. KAT"}


def test_a_dormer_in_a_roof_of_planes_still_stands_and_the_slab_is_open_behind_it(brief):
    b = with_planes(brief, gable_planes(low=4.0, high=7.0))
    m = recipe.build(b)
    ids = {p["id"] for p in m.prisms if ":dormer" in p["id"]}
    assert ids == {f"1. KAT:dormer0:{k}" for k in ("front", "cheek_l", "cheek_r", "roof")}
    w2 = next(o for o in m.openings if o["id"] == "W2")
    assert max(p["z1"] for p in m.prisms if p["id"] == "1. KAT:dormer0:front") == pytest.approx(w2["z1"] + recipe.DORMER_HEAD)
    surf = recipe.roof_surface(b["roof"], m.storeys[-1]["footprint"], 6.0, P=plane_P(m))
    for p in m.prisms:
        if ":cheek_" in p["id"]:                                           # the cheeks start at the slab's underside
            x, y = p["polygon"].exterior.coords[0]
            assert recipe.z_at(p, x, y)[0] == pytest.approx(surf.under(x, y))
    inside = (w2["mid"][0], w2["mid"][1] + 0.6)                            # behind the window, below the dormer's roof: open
    assert not inside_any(m, inside, w2["z1"] - 0.1)


def test_sizes_read_off_the_sections_replace_the_builds_own_for_one_build(brief):
    base = copy.deepcopy(brief)
    w = next(o for st in base["storeys"] for o in st.get("openings", []) if o["kind"] == "window")
    w["sill"], w["height"] = None, None                                                 # a window whose sizes the drawing does not give
    plain = recipe.build(base)
    b = copy.deepcopy(base)
    b["build"] = {"slab": 0.15, "sill": 1.0, "head": 2.3, "door_head": 2.0}
    m = recipe.build(b)
    thick = lambda mm: {round(p["z1"] - p["z0"], 3) for p in mm.prisms if p["id"].endswith(":floor")}   # noqa: E731
    assert thick(plain) == {recipe.SLAB} and thick(m) == {0.15}
    assert recipe.SLAB == 0.25 and recipe.DEFAULTS["window"] == (0.90, 1.40)            # the module's own sizes are back
    rec = lambda mm: next(o for o in mm.openings if o["id"] == w["id"])                 # noqa: E731
    assert round(rec(m)["z1"] - rec(m)["z0"], 3) == 1.3 and round(rec(plain)["z1"] - rec(plain)["z0"], 3) == 1.4
    with pytest.raises(KeyError):                                                       # a failed build puts them back too
        recipe.build({"build": {"slab": 0.1}})
    assert recipe.SLAB == 0.25


# ---------------------------------------------------------------- a mansard: steep lower slopes to the break, a hip above

def mansard_box(brief, **roof):
    """A 12 x 8 m box (one storey, 3 m), its mansard on a 13 x 9 m rectangle: eaves 6.0, break 8.0 one metre in, top 9.0."""
    want = {"form": "mansard", "ridge": "x", "pitch": None, "overhang": 0.5, "eaves": 6.0, "break": 8.0, "break_in": 1.0,
            "top": 9.0, **roof}
    b = block(brief, [rect(0, 0, 1200, 800)], want)
    validate(b)
    return b


def surface_of(b):
    m = recipe.build(b)
    return m, recipe.roof_surface(b["roof"], m.storeys[-1]["footprint"], m.top_z)


def test_a_mansard_rises_steeply_to_its_break_then_gently_to_its_ridge(brief):
    m, surf = surface_of(mansard_box(brief))
    r = roof_top(m)
    assert r["id"] == "roof:mansard" and not r["inferred"] and (r["z0"], r["z1"]) == pytest.approx((6.0, 9.0))
    assert surf.form == "mansard" and len(surf.regions) == 8
    assert unary_union([p["polygon"] for p in roof_slabs(m)]).area == pytest.approx(13.0 * 9.0)   # slabs over the whole rectangle
    for (x, y), z in (((6.5, 0.0), 6.0), ((-6.5, 1.0), 6.0), ((2.0, 4.5), 6.0), ((6.5, 4.5), 6.0),     # the eaves edge
                      ((5.5, 0.0), 8.0), ((0.0, -3.5), 8.0), ((5.5, 3.5), 8.0), ((-1.0, 3.5), 8.0),    # the break ring
                      ((0.0, 0.0), 9.0), ((2.0, 0.0), 9.0), ((-2.0, 0.0), 9.0),                         # the ridge
                      ((6.0, 0.0), 7.0), ((0.0, 4.0), 7.0), ((-6.0, 1.0), 7.0)):                        # 0.5 m in: half way up
        assert surf.z(x, y) == pytest.approx(z, abs=1e-6), (x, y)
    assert surf.z(3.75, 0.0) == pytest.approx(8.5)                                  # the end hip: 1 m up over 3.5 m from the ring
    assert m.footprint.bounds == pytest.approx((-6.0, -4.0, 6.0, 4.0))


def test_a_mansards_slopes_cover_its_rectangle_once(brief):
    _, surf = surface_of(mansard_box(brief))
    polys = [g for g, _ in surf.regions]
    assert sum(g.area for g in polys) == pytest.approx(13.0 * 9.0)
    assert unary_union(polys).area == pytest.approx(13.0 * 9.0)
    assert unary_union(polys).symmetric_difference(Polygon(rect(-6.5, -4.5, 6.5, 4.5))).area < 1e-9
    steep = [pl for g, pl in surf.regions if math.hypot(pl[1], pl[2]) > 1.9]      # the four lower slopes rise 2 m per metre
    assert len(steep) == 4


def test_a_mansard_with_a_square_ring_has_a_pyramid_on_top(brief):
    b = block(brief, [rect(0, 0, 800, 800)], {"form": "mansard", "overhang": 0.0, "eaves": 3.0, "break": 4.0, "break_in": 1.0, "top": 5.0})
    m, surf = surface_of(b)
    assert len(surf.regions) == 8 and unary_union([p["polygon"] for p in roof_slabs(m)]).area == pytest.approx(64.0)
    assert surf.z(0.0, 0.0) == pytest.approx(5.0) and surf.z(1.5, 0.0) == pytest.approx(4.5)


def test_a_top_storey_in_a_mansard_ends_under_it_and_gets_its_dormers(brief):
    b = attic(brief, "mansard", **{"break": 5.6, "break_in": 0.8, "top": 7.0})
    m, surf = recipe.build(b), roof_of(b)
    assert surf.form == "mansard" and roof_top(m)["id"] == "roof:mansard"
    assert m.notes[-1] == "in the roof: 1. KAT" and not any(p["id"] == "1. KAT:ceiling" for p in m.prisms)
    walls = attic_walls(m)
    assert walls and any("z1_plane" in p for p in walls)
    for p in walls:
        for x, y in p["polygon"].exterior.coords:
            assert recipe.z_at(p, x, y)[1] <= surf.z(x, y) - recipe.ROOF_SLAB + 1e-6
    tops = roof_top(m)["verts"]
    for v in tops:                                                                  # the slabs' top is the surface
        assert surf.z(v[0], v[1]) == pytest.approx(v[2], abs=1e-6)
    assert max(v[2] for v in tops) == pytest.approx(7.0)
    ids = {p["id"] for p in m.prisms if ":dormer" in p["id"]}
    # W2's head (5.3) is above the steep slope's underside at its wall (4.95): a dormer; the slope rises 2 m a metre and
    # passes its top (5.55) inside the wall, so it needs no cheeks
    assert ids == {"1. KAT:dormer0:front", "1. KAT:dormer0:roof"}
    w2 = next(o for o in m.openings if o["id"] == "W2")
    assert surf.under(*w2["mid"]) < w2["z1"]


@pytest.mark.parametrize("roof, why", [
    ({"break": None, "break_in": None}, None),
    ({"break": 8.0, "break_in": None}, "no break_in"),
    ({"break": 9.5}, "break 9.5 is not below the top 9.0"),
    ({"break": 5.5}, "break 5.5 is not above the eaves 6.0"),
    ({"break_in": 4.5}, "break_in 4.5 leaves no ring"),
    ({"break_in": 0.0}, "break_in 0.0 leaves no ring"),
])
def test_a_mansard_whose_break_cannot_be_used_is_a_hip(brief, roof, why):
    b = mansard_box(brief, **roof)
    m = recipe.build(b)
    r = roof_top(m)
    assert r["id"] == "roof:hip"
    hip = copy.deepcopy(b)
    hip["roof"]["form"] = "hip"
    assert [sig(p) for p in roof_slabs(m)] == [sig(p) for p in roof_slabs(recipe.build(hip))]   # just as the hip
    notes = [n for n in m.notes if n.startswith("mansard built as a hip")]
    assert (notes == []) if why is None else (len(notes) == 1 and why in notes[0])


def test_the_schema_and_a_roof_fix_take_the_break(brief, tmp_path):
    from wenart2.check import structure as st
    b = mansard_box(brief)
    b["roof"].update({"break": None, "break_in": None})
    validate(b)
    with pytest.raises(jsonschema.ValidationError):
        validate({**b, "roof": {**b["roof"], "break": "high"}})
    fix = {"id": "f1", "what": "roof", "set": {"break": 7.5, "break_in": 1.2}, "ev": {"sheet": "S1"}, "conf": 0.8}
    (tmp_path / "structure.json").write_text(json.dumps({"fixes": [fix], "unread": []}))
    before, notes = st.apply(b, tmp_path)
    assert notes == [] and (b["roof"]["break"], b["roof"]["break_in"]) == (7.5, 1.2)
    assert before["f1"]["roof"] == {"break": None, "break_in": None}
    bad = {**fix, "set": {"break": "x"}}
    (tmp_path / "structure.json").write_text(json.dumps({"fixes": [bad], "unread": []}))
    assert st.apply(b, tmp_path)[1] == ["f1: break 'x' is not a number; not applied"]


def test_a_mansard_over_a_smaller_attic_stands_on_the_storey_below(brief):
    """The attic is inside the mansard: the roof's eaves belong to the walls of the storey under it."""
    b = copy.deepcopy(brief)
    top = b["storeys"][-1]
    xs, ys = [q[0] for q in top["outline"]], [q[1] for q in top["outline"]]
    inset = 150.0                                                        # the attic 1.5 m inside the storey below, all round
    shrink = lambda q: [q[0] + (inset if q[0] == min(xs) else -inset if q[0] == max(xs) else 0), q[1] + (inset if q[1] == min(ys) else -inset if q[1] == max(ys) else 0)]   # noqa: E731
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    top["outline"] = [shrink(q) for q in top["outline"]]
    top["rooms"], top["openings"] = [], []
    b["roof"] = {**b["roof"], "form": "mansard", "eaves": 4.0, "top": 7.5, "break": 6.0, "break_in": 1.0, "overhang": 0.5, "pitch": None}
    m = recipe.build(b)
    assert "the mansard stands on the storey below its attic" in m.notes
    rx = [v[0] for v in roof_top(m)["verts"]]
    below = m.storeys[-2]["footprint"].bounds
    assert min(rx) == pytest.approx(below[0] - 0.5, abs=0.02) and max(rx) == pytest.approx(below[2] + 0.5, abs=0.02)
    hip = {**b, "roof": {**b["roof"], "form": "hip", "break": None, "break_in": None}}     # another form keeps the attic's own footprint
    assert "the mansard stands on the storey below its attic" not in recipe.build(hip).notes


def mansard_attic(brief, attic_cm):
    """A 12 x 8 m storey (x -6..6, y -4..4) and an attic (`attic_cm`, a rect in cm from the storey's corner) in a mansard
    with its ridge along x: eaves 4.0, break 5.6 one metre in, top 7.0. -> (brief, model, the surface the build uses)."""
    b = block(brief, [rect(0, 0, 1200, 800), attic_cm], {"form": "mansard", "ridge": "x", "pitch": None, "overhang": 0.5,
                                                          "eaves": 4.0, "break": 5.6, "break_in": 1.0, "top": 7.0})
    validate(b)
    m = recipe.build(b)
    under, top = m.storeys[0]["footprint"], m.storeys[1]["footprint"]
    surf = recipe.roof_surface(b["roof"], under.union(top), 6.0, under, attic=top)
    for x, y, z in roof_top(m)["verts"]:                                            # the slabs' top is this surface
        assert surf.z(x, y) == pytest.approx(z, abs=1e-6)
    return b, m, surf


def steep(surf):
    return [pl for _, pl in surf.regions if math.hypot(pl[1], pl[2]) > 1.5]        # the lower slopes rise 1.6 m per metre


def test_a_mansard_whose_attic_stands_on_both_end_facades_is_a_gambrel(brief):
    """The attic stands back 1.5 m on the long sides and stands on both ends: two gable ends, the ridge from end to end."""
    _, m, surf = mansard_attic(brief, rect(0, 150, 1200, 650))
    assert "the mansard stands on the storey below its attic" in m.notes
    assert len(surf.regions) == 4 and roof_top(m)["z1"] == pytest.approx(7.0)
    for x in (-6.0, -1.5, 0.0, 1.5, 6.0):                                           # the ridge at full height to both ends
        assert surf.z(x, 0.0) == pytest.approx(7.0)
    assert surf.z(-5.9, 3.5) == pytest.approx(5.6) and surf.z(5.9, -4.5) == pytest.approx(4.0)   # the break and the eaves at the ends
    assert len(steep(surf)) == 2 and all(abs(pl[1]) < 1e-9 for pl in steep(surf))  # no steep slope at the ends
    for x in (-5.9, 5.9):
        for y in (0.1, 2.0):                                                        # the attic's end wall up to the underside
            assert solid_at(m, "wall", (x, y), surf.under(x, y) - 0.02)
            assert not solid_at(m, "wall", (x, y), surf.under(x, y) + 0.02)
        assert solid_at(m, "wall", (x, 3.2), surf.under(x, 3.2) - 0.02, "S0")    # beside it the storey below closes the gable


def test_a_mansard_whose_attic_stands_on_one_end_has_a_gable_there_and_a_hip_at_the_other(brief):
    _, m, surf = mansard_attic(brief, rect(150, 150, 1200, 650))
    assert len(surf.regions) == 6 and len(steep(surf)) == 3
    assert [pl[1] > 0 for pl in steep(surf) if abs(pl[1]) > 1e-9] == [True]       # one steep slope at the west end, none at the east
    assert surf.z(6.0, 0.0) == pytest.approx(7.0) and surf.z(-2.0, 0.0) == pytest.approx(7.0)   # the ridge from the hip to the gable
    assert surf.z(-5.5, 0.0) == pytest.approx(5.6) and surf.z(-3.75, 0.0) == pytest.approx(6.3)  # the west end: the break, then the hip
    assert solid_at(m, "wall", (5.9, 0.1), surf.under(5.9, 0.1) - 0.02)


def test_a_mansard_whose_attic_stands_back_everywhere_is_as_before(brief):
    b, _, surf = mansard_attic(brief, rect(150, 150, 1050, 650))
    m = recipe.build(b)
    plain = recipe.roof_surface(b["roof"], m.storeys[0]["footprint"], 6.0, m.storeys[0]["footprint"])
    assert [c for v in surf.verts for c in v] == pytest.approx([c for v in plain.verts for c in v])
    assert len(surf.regions) == 8 and len(steep(surf)) == 4


def test_a_mansard_ring_wider_than_long_keeps_a_ridge_across(brief):
    """The ridge is read along the short side: the hip on the ring runs its ridge along the long side, not to one apex."""
    m, surf = surface_of(mansard_box(brief, ridge="y"))
    assert len(surf.regions) == 8 and roof_top(m)["z1"] == pytest.approx(9.0)
    for x in (-2.0, 0.0, 2.0):
        assert surf.z(x, 0.0) == pytest.approx(9.0)
    assert surf.z(3.75, 0.0) == pytest.approx(8.5)                                  # the ends: 1 m up over 3.5 m from the ring


# ---------------------------------------------------------------- a terrace cut into a roof of planes

def cut_in(brief):
    """One plane over the house up to 0.5 m inside the east wall, low (4.0) there and rising west; east of it a terrace at
    the top storey's floor (3.0): the east wall stands inside the terrace's outline."""
    west = [plane("w", [[-50, -50], [950, -50], [950, 850], [-50, 850]], [1, 0], 30.0, 4.0)]
    terrace = [{"id": "e1", "kind": "terrace", "outline": [[950, -50], [1050, -50], [1050, 850], [950, 850]], "level": 3.0,
                "ev": {"sheet": "S1"}, "conf": 0.8, "by": "model"}]
    return with_planes(brief, west, terrace)


def test_a_wall_beside_a_terrace_cut_into_the_roof_ends_under_the_slope_next_to_it(brief):
    b = cut_in(brief)
    m = recipe.build(b)
    surf = recipe.roof_surface(b["roof"], m.storeys[-1]["footprint"], 6.0, P=plane_P(m))
    s = math.tan(math.radians(30.0))
    assert surf.z(4.9, 0.0) == pytest.approx(4.0 - s * 0.4)                 # the plane goes on over the wall, 0.4 m past its edge
    assert surf.z(5.3, 0.0) == math.inf                                     # further out than NEAR_PLANE: no roof
    assert solid_at(m, "wall", (4.9, 0.0), 3.3, "1. KAT")
    assert not solid_at(m, "wall", (4.9, 0.0), 4.2, "1. KAT")               # it stood to the ceiling (6.0) before
    assert not solid_at(m, "ceiling", (4.9, 0.0), 5.9)                      # an open terrace has no ceiling
    high = copy.deepcopy(b)
    high["roof"]["flats"][0]["level"] = 6.0                                 # a terrace on top of the storey is not cut in
    m2 = recipe.build(high)
    assert solid_at(m2, "ceiling", (4.9, 0.0), 5.9) and solid_at(m2, "wall", (4.9, 0.0), 5.6, "1. KAT")


def test_a_door_in_a_terrace_wall_under_the_slope_stands_in_a_dormer_as_long_as_the_wall(brief):
    b = cut_in(brief)
    top = b["storeys"][-1]
    door = {**copy.deepcopy(next(o for o in top["openings"] if o["kind"] == "window")), "id": "TD", "kind": "door",
            "at": [[1000, 350], [1000, 450]], "sill": 0.0, "height": 2.1}
    top["openings"].append(door)
    validate(b)
    m = recipe.build(b)
    td = next(o for o in m.openings if o["id"] == "TD")
    k = next(p["id"].split(":")[1] for p in m.prisms if ":dormer" in p["id"] and p["polygon"].buffer(0.01).contains(Point(td["mid"])))
    front = [p for p in m.prisms if p["id"] == f"1. KAT:{k}:front"]
    ys = [y for p in front for _, y in p["polygon"].exterior.coords]
    assert max(ys) - min(ys) > 7.5                                          # the whole east wall, not the door and two sides
    assert max(p["z1"] for p in front) == pytest.approx(td["z1"] + recipe.DORMER_HEAD)
    cheeks = [p for p in m.prisms if p["id"].startswith(f"1. KAT:{k}:cheek_")]
    assert cheeks and min(x for p in cheeks for x, _ in p["polygon"].exterior.coords) > 4.5 - (5.1 - 3.8) / math.tan(math.radians(30.0)) - 0.6


def test_a_dormer_that_looks_along_the_slope_is_not_endless(brief):
    b = with_planes(brief, [plane("w", [[-50, -50], [1050, -50], [1050, 850], [-50, 850]], [1, 0], 30.0, 4.0)])   # falls east
    m = recipe.build(b)
    for k in {p["id"].split(":")[1] for p in m.prisms if ":dormer" in p["id"]}:
        (roof,) = [p for p in m.prisms if p["id"] == f"1. KAT:{k}:roof"]
        x0, y0, x1, y1 = roof["polygon"].bounds
        front = [p for p in m.prisms if p["id"] == f"1. KAT:{k}:front"][0]["polygon"].bounds
        along_y = front[2] - front[0] > front[3] - front[1]                 # a front in a south or north wall looks along the contour
        if along_y:
            assert y1 - y0 <= recipe.DORMER_DEEP + 2 * recipe.CUT_HALF_DEPTH + 2 * recipe.DORMER_OVERHANG + 1e-6


# ---------------------------------------------------------------- a roof of one form is a slab, the walls rise to it

def under_top(m, pt):
    """(underside, top) of the one-form roof's slab over a plan point."""
    zs = [recipe.z_at(p, *pt) for p in roof_slabs(m) if p["polygon"].buffer(1e-6).contains(Point(pt))]
    return min(z[0] for z in zs), max(z[1] for z in zs)


def test_a_gable_roof_is_a_slab_with_open_space_under_its_ridge(brief):
    m = recipe.build(brief)                    # 10 x 8 m, ceiling at 6.0, gable along x, pitch 30, overhang 0.5
    t = math.tan(math.radians(30.0))
    slabs = roof_slabs(m)
    assert slabs and all(p["id"] == "roof:gable" and p["polygon"] is not None and not p.get("mesh") for p in slabs)
    for y, z in ((-4.5, 6.2), (4.5, 6.2), (0.0, 6.2 + 4.5 * t), (2.0, 6.2 + 2.5 * t)):   # the top: as the solid had it
        assert under_top(m, (1.0, y))[1] == pytest.approx(z, abs=1e-6)
        assert under_top(m, (1.0, y))[0] == pytest.approx(z - recipe.ROOF_SLAB, abs=1e-6)
    assert under_top(m, (5.4, 4.5))[0] == pytest.approx(6.0)             # the eaves edge: the fascia's bottom
    assert under_top(m, (2.0, 4.3))[0] == pytest.approx(6.0)             # the overhang past the walls is boxed down to the eaves
    assert roof_bounds(m) == pytest.approx((-5.4, 5.4, -4.5, 4.5))
    for pt in ((0.0, 0.05), (2.0, -1.0), (-3.0, 2.0)):                    # over the ceiling, under the slab: empty
        assert not inside_any(m, pt, 6.3) and not inside_any(m, pt, under_top(m, pt)[0] - 0.05)
    assert inside_any(m, (0.0, 0.05), 5.9, "ceiling")
    for x in (-4.9, 4.9):                                                 # the gable ends reach the slab's underside
        for y in (-3.0, 0.05, 2.0):
            u = under_top(m, (x, y))[0]
            assert inside_any(m, (x, y), u - 0.03, "wall") and not inside_any(m, (x, y), u + 0.03, "wall")
    for y in (-3.9, 3.9):                                                 # the eaves walls: up to the underside too
        u = under_top(m, (0.0, y))[0]
        assert u > 6.0 + recipe.GABLE_MIN and inside_any(m, (0.0, y), u - 0.03, "wall")
    js = recipe.to_json(slabs)                                            # it reaches Blender and the elevations as sloped prisms
    assert all("z1_plane" in p and p["ext"] for p in js) and any("z0_plane" in p for p in js)


def test_a_barrel_roof_is_a_slab_over_open_space(brief):
    b = copy.deepcopy(brief)
    b["roof"] = {**b["roof"], "form": "barrel", "rise": 1.2}
    m = recipe.build(b)
    assert len({tuple(p["z1_plane"]) for p in roof_slabs(m)}) == recipe.BARREL_SEGMENTS
    assert under_top(m, (0.0, 0.0))[1] == pytest.approx(6.0 + 0.2 + 1.2)   # the crown as before
    assert under_top(m, (0.0, 4.5))[1] == pytest.approx(6.2)
    assert not inside_any(m, (0.0, 0.0), 7.0)
    u = under_top(m, (4.9, 0.3))[0]
    assert inside_any(m, (4.9, 0.3), u - 0.03, "wall") and not inside_any(m, (4.9, 0.3), u + 0.03, "wall")


def test_a_mansard_is_a_slab_that_never_hangs_below_its_eaves(brief):
    m, surf = surface_of(mansard_box(brief))
    for pt in ((6.5, 0.0), (6.0, 0.0), (5.5, 0.0), (3.75, 0.0), (0.0, 0.0), (0.0, 4.0)):   # the top is the surface
        assert under_top(m, pt)[1] == pytest.approx(surf.z(*pt), abs=1e-6)
    assert min(p["z0"] for p in roof_slabs(m)) == pytest.approx(6.0)
    assert under_top(m, (5.9, 0.0))[0] == pytest.approx(7.2 - recipe.ROOF_SLAB)
    assert under_top(m, (6.2, 0.0))[0] == pytest.approx(6.0)                 # the overhang is boxed down to the eaves
    assert not inside_any(m, (0.0, 0.0), 7.5) and not inside_any(m, (3.0, 1.0), 5.0)
    u = under_top(m, (5.9, 0.0))[0]                                       # the outer wall rises under the steep slope
    assert inside_any(m, (5.9, 0.0), u - 0.03, "wall") and not inside_any(m, (5.9, 0.0), u + 0.03, "wall")


@pytest.mark.parametrize("form", ["gable", "hip"])
def test_a_storey_in_a_one_form_roof_ends_under_the_slab_and_its_rooms_stay_open(brief, form):
    b = attic(brief, form)
    m, surf = recipe.build(b), roof_of(b)
    assert surf.under(0.0, 0.0) == pytest.approx(surf.z(0.0, 0.0) - recipe.ROOF_SLAB)
    sloped = [p for p in attic_walls(m) if "z1_plane" in p]
    assert sloped
    for p in sloped:                                                      # the walls end at the slab's underside, no gap
        for x, y in p["polygon"].exterior.coords:
            assert recipe.z_at(p, x, y)[1] == pytest.approx(surf.under(x, y))
    for pt in ((0.0, 0.05), (1.0, -1.5)):                                 # under the slab, inside the rooms: no solid
        assert not inside_any(m, pt, surf.under(*pt) - 0.05)
    assert inside_any(m, (0.0, 0.05), surf.z(0.0, 0.05) - 0.05, "roof")
    if form == "gable":
        for x in (-4.9, 4.9):                                             # the gable ends go on above the storey's top
            u = surf.under(x, 0.3)
            assert u > 5.75 + 0.3 and inside_any(m, (x, 0.3), u - 0.03, "wall") and not inside_any(m, (x, 0.3), u + 0.03, "wall")


def test_a_dormer_in_a_one_form_roof_opens_the_slab_behind_its_window(brief):
    m = recipe.build(attic(brief, "gable"))
    w2 = next(o for o in m.openings if o["id"] == "W2")
    n = 1 if w2["mid"][1] < 0 else -1                                     # into the building
    behind = (w2["mid"][0], w2["mid"][1] + n * 0.6)
    assert not inside_any(m, behind, w2["z1"] - 0.1)
    (slab,) = [p for p in m.prisms if p["id"] == "1. KAT:dormer0:roof"]
    assert not any(p["polygon"].intersection(slab["polygon"].buffer(-recipe.DORMER_OVERHANG - 0.01)).area > 1e-6 for p in roof_slabs(m))


def test_end_overhang_replaces_the_default_at_the_ridge_ends(brief):
    def length(**roof):
        x0, x1, y0, y1 = roof_bounds(recipe.build(block(brief, [rect(0, 0, 600, 1000)], {"ridge": "y", "overhang": 0.5, **roof})))
        return y1 - y0
    assert length(form="gable") == pytest.approx(10.0 + 2 * recipe.END_OVERHANG)
    assert length(form="gable", end_overhang=0.1) == pytest.approx(10.2)
    assert length(form="barrel", rise=1.0, end_overhang=0.7) == pytest.approx(11.4)
    assert length(form="gable", end_overhang=None) == pytest.approx(10.8)
    assert length(form="hip", end_overhang=0.1) == pytest.approx(11.0)    # a hip has no ridge ends: the overhang all round


def test_a_terrace_slab_on_the_ground_takes_its_place_out_of_the_ground(brief):
    b = copy.deepcopy(brief)
    b["storeys"][0].setdefault("balconies", []).append({"kind": "terrace", "outline": [[1000, 100], [1200, 100], [1200, 300], [1000, 300]],
                                                           "railing": "none", "ev": {"sheet": "S1"}, "conf": 0.8, "by": "model"})
    validate(b)
    m = recipe.build(b)
    slab = next(p for p in m.prisms if p["cls"] == "balcony" and p["storey"] == b["storeys"][0]["name"] and p["z1"] == pytest.approx(m.ground_z))
    pt = slab["polygon"].representative_point().coords[0]
    assert not solid_at(m, "ground", pt, m.ground_z - 0.05)                 # two solids in one place render black
    assert solid_at(m, "ground", (pt[0] + 3.0, pt[1]), m.ground_z - 0.05)


def test_a_head_that_ends_inside_the_roof_slab_needs_no_dormer():
    surf = recipe.RoofSurface("gable", 3.0, [], [], False, [(Polygon([(-5, -5), (5, -5), (5, 5), (-5, 5)]), (5.0, 0.0, 0.0))], gap=recipe.ROOF_SLAB)
    rec = {"mid": (0.0, 0.0), "dir": (1.0, 0.0), "width": 1.0}
    under = 5.0 - recipe.ROOF_SLAB
    assert not recipe._through_roof(surf, {"z1": under + recipe.DORMER_MIN - 0.01}, rec)     # hidden in the slab
    assert recipe._through_roof(surf, {"z1": under + recipe.DORMER_MIN + 0.01}, rec)


def test_a_hip_part_that_starts_above_the_storey_it_roofs_gets_a_wall_ring_up_to_its_base(brief):
    b = copy.deepcopy(brief)
    top = max(st["level"] + st["height"] for st in b["storeys"])
    b["roof"] = {**b["roof"], "form": "flat"}
    part = {"id": "x1", "kind": "hip", "outline": [[-50, -50], [1050, -50], [1050, 850], [-50, 850]], "z0": top + 0.2, "z1": top + 1.5,
            "axis": [1, 0], "ev": {"sheet": "S1"}, "conf": 0.7, "by": "model"}
    b["extras"] = [part]
    m = recipe.build(b)
    seat = [p for p in m.prisms if p["id"].endswith(":seat:x1")]
    assert seat and all((p["z0"], p["z1"]) == pytest.approx((top, top + 0.2)) for p in seat)
    b["extras"] = [{**part, "z0": top + 2.0, "z1": top + 3.0}]                    # far above: a part of its own, no ring
    assert not [p for p in recipe.build(b).prisms if ":seat:" in p["id"]]


# ---------------------------------------------------------------- a part from a plan never stands through the roof

def plan_part(id_, z0, z1, plan=True, outline=None, **kw):
    """A column 40 x 40 cm under the middle of the fixture house's ridge (model x, y -0.2 to 0.2)."""
    return {"id": id_, "kind": "box", "cls": "wall", "outline": outline or rect(480, 380, 520, 420), "z0": z0, "z1": z1,
            **({"plan": True, "sheet": "S1"} if plan else {}), **kw}


def test_a_wall_part_from_a_plan_ends_at_the_roofs_underside_over_it(brief):
    b = with_planes(brief, gable_planes())                       # eaves 6.0, ridge 8.25 at model y 0: the slope rises 0.5 a metre
    b["extras"] = [plan_part("col", 3.0, 9.0), plan_part("elev", 3.0, 9.0, plan=False), plan_part("low", 3.0, 5.0),
                   plan_part("canopy", 3.0, 9.0, cls="roof")]
    m = recipe.build(b)
    (col,) = extra_prisms(m, "col")
    assert col["z0"] == 3.0 and col["z1"] == pytest.approx(8.25 - 0.5 * 0.2 - recipe.ROOF_SLAB)   # the lowest underside over its outline
    assert extra_prisms(m, "elev")[0]["z1"] == 9.0                                          # a part from the elevations: as it was
    assert extra_prisms(m, "low")[0]["z1"] == 5.0                                           # under the roof already: as it was
    assert extra_prisms(m, "canopy")[0]["z1"] == 9.0                                        # not a wall: as it was
    g = with_planes(brief, gable_planes())
    g["extras"] = [plan_part("out", 3.0, 9.0, outline=rect(1200, 380, 1240, 420))]          # beside the roof: nothing over it
    assert extra_prisms(recipe.build(g), "out")[0]["z1"] == 9.0


def test_a_wall_part_from_a_plan_above_the_roofs_underside_is_left_out_with_a_note(brief):
    b = with_planes(brief, gable_planes())
    b["extras"] = [plan_part("high", 8.5, 9.5), plan_part("elev", 8.5, 9.5, plan=False)]
    m = recipe.build(b)
    assert not extra_prisms(m, "high") and extra_prisms(m, "elev")
    assert [n for n in m.notes if n.startswith("extra left out: high") and "roof" in n]


def test_a_wall_part_from_a_plan_ends_under_a_roof_of_one_form(brief):
    b = copy.deepcopy(brief)                                     # the fixture's own gable roof, ridge along x
    b["extras"] = [plan_part("col", 3.0, 12.0)]
    validate(b)
    m = recipe.build(b)
    (col,) = extra_prisms(m, "col")
    under = min(top_of(m, (x, y), "roof:gable") for x in (-0.2, 0.2) for y in (-0.2, 0.2)) - recipe.ROOF_SLAB
    assert 6.0 < col["z1"] < 12.0 and col["z1"] == pytest.approx(under, abs=1e-6)


# ---------------------------------------------------------------- light wells and shafts

WELL = rect(650, 500, 950, 775)    # model x 1.5 .. 4.5, y 1.0 .. 3.75; its middle (3.0, 2.4)
MID = (3.0, 2.4)


def roofed(m, pt, z0=6.0):
    """Some roof slab over the plan point between z0 and z0 + 4 m."""
    return any(solid_at(m, "roof", pt, z0 + 0.05 * k) for k in range(81))


def with_well(brief, kind="lightwell", name="AYDINLIK", form=None, top_only=False):
    """The fixture house with a void on both storeys (or on the top storey alone); the other rooms shrink round it."""
    b = copy.deepcopy(brief)
    g, f = b["storeys"]
    well = {**copy.deepcopy(g["rooms"][1]), "id": "well", "name": name, "type": kind, "flat": None, "area_text": None,
            "outline": WELL}
    g["rooms"][1]["outline"] = rect(625, 25, 975, 475)
    f["rooms"] = [{**f["rooms"][0], "outline": rect(25, 25, 975, 475)},
                  {**f["rooms"][0], "id": "yatak2", "outline": rect(25, 500, 625, 775)}, copy.deepcopy(well)]
    if not top_only:
        g["rooms"].append(well)
    if form:
        b["roof"] = {**b["roof"], "form": form}
    validate(b)
    return b


@pytest.mark.parametrize("form", ["gable", "flat"])
def test_a_light_well_is_open_from_its_floor_to_the_sky(brief, form):
    m = recipe.build(with_well(brief, form=form))
    assert solid_at(m, "floor", MID, -0.1)                       # the well's bottom stays
    assert not solid_at(m, "floor", MID, 2.9)                    # no floor over it on the upper storey
    assert solid_at(m, "floor", (-3.0, -2.0), 2.9)               # the rest of that floor is there
    assert not any(solid_at(m, "ceiling", MID, z) for z in (5.8, 5.9, 6.0))   # no ceiling of its own
    assert solid_at(m, "ceiling", (-3.0, -2.0), 5.9)
    assert not roofed(m, MID)   # the roof is open over it
    assert roofed(m, (-3.0, -2.0))
    for z in (1.5, 4.5):                                         # its sides are walls on both storeys
        assert solid_at(m, "wall", (1.4, 2.4), z) and solid_at(m, "wall", (3.0, 0.9), z)
    if form == "gable":                                          # and up to the roof's underside in the attic
        assert solid_at(m, "wall", (1.4, 2.4), 6.3) and solid_at(m, "wall", (3.0, 0.9), 6.3)
        assert not solid_at(m, "wall", MID, 6.3)


def test_a_shaft_has_no_floors_but_a_closed_roof(brief):
    m = recipe.build(with_well(brief, "shaft", "TESİSAT ŞAFTI"))
    assert solid_at(m, "floor", MID, -0.1) and not solid_at(m, "floor", MID, 2.9)
    assert solid_at(m, "ceiling", MID, 5.9)
    assert roofed(m, MID)
    assert not any(p["id"].endswith(":well") for p in m.prisms)


def test_a_shaft_named_a_light_well_is_a_light_well(brief):
    m = recipe.build(with_well(brief, "shaft", "Aydınlık Boşluğu"))
    assert not solid_at(m, "floor", MID, 2.9) and not solid_at(m, "ceiling", MID, 5.9)
    assert not roofed(m, MID)


def test_a_light_well_on_the_top_storey_alone_keeps_its_floor(brief):
    m = recipe.build(with_well(brief, top_only=True))
    assert solid_at(m, "floor", MID, 2.9) and not solid_at(m, "ceiling", MID, 5.9)


def test_a_light_well_goes_through_a_storey_that_shares_a_plan(brief):
    b = with_well(brief)
    b["storeys"].append({**copy.deepcopy(b["storeys"][1]), "name": "2. KAT", "level": 6.0, "like": "1. KAT"})
    validate(b)
    m = recipe.build(b)
    assert not solid_at(m, "floor", MID, 2.9) and not solid_at(m, "floor", MID, 5.9)
    assert not solid_at(m, "ceiling", MID, 8.9) and solid_at(m, "wall", (1.4, 2.4), 7.5)
    assert not roofed(m, MID, 9.0)


def test_a_light_well_under_a_roof_of_planes_is_open(brief):
    m = recipe.build(with_planes(with_well(brief), gable_planes()))
    assert not roofed(m, MID)
    assert roofed(m, (-3.0, -2.0))
    assert solid_at(m, "wall", (1.4, 2.4), 6.3)


# ---------------------------------------------------------------- a void of the plan look: open to the sky over its outline

def with_void(b, outline=WELL, sheet="S1", id_="v1"):
    b = copy.deepcopy(b)
    b["extras"] = (b.get("extras") or []) + [{"id": id_, "kind": "void", "plan": True, "outline": outline, "sheet": sheet,
                                              "what": "TERAS", "conf": 0.7, "by": "model"}]
    validate(b)
    return b


@pytest.mark.parametrize("form", ["gable", "flat", "planes"])
def test_a_void_opens_the_roof_and_the_top_ceiling_over_it_and_builds_nothing(brief, form):
    b = with_planes(brief, gable_planes()) if form == "planes" else copy.deepcopy(brief)
    if form == "flat":
        b["roof"] = {**b["roof"], "form": "flat"}
    before, m = recipe.build(b), recipe.build(with_void(b))
    assert roofed(before, MID) and solid_at(before, "ceiling", MID, 5.9)          # the model had a roof over it
    assert not roofed(m, MID) and not any(solid_at(m, "ceiling", MID, z) for z in (5.8, 5.9, 6.0))
    assert roofed(m, (-3.0, -2.0)) and solid_at(m, "ceiling", (-3.0, -2.0), 5.9)  # the roof and the ceiling are whole elsewhere
    assert solid_at(m, "floor", MID, 2.9)                                          # the top storey's floor stays
    assert not any(p["storey"] == "extras" for p in m.prisms)                       # no solid of its own
    if form != "flat":                                                             # its sides close the attic up to the roof
        assert solid_at(m, "wall", (1.4, 2.4), 6.3) and not solid_at(m, "wall", MID, 6.3)


def test_a_void_in_a_roof_of_planes_the_top_storey_stands_in_is_cut_in_like_a_terrace(brief):
    b = with_planes(brief, gable_planes(low=4.0, high=7.0))
    edge = rect(650, 500, 1050, 850)                                                # the north east corner and past the walls
    before, m = recipe.build(b), recipe.build(with_void(b, edge))
    assert m.notes[-1] == "in the roof: 1. KAT"
    assert roofed(before, (4.8, 3.8), 3.0) and not roofed(m, (4.8, 3.8), 3.0)
    assert roofed(m, (-3.0, -2.0), 3.0)
    surf = recipe.roof_surface(b["roof"], m.storeys[-1]["footprint"], 6.0, P=plane_P(m), sky=Polygon([(1.5, 1.0), (5.5, 1.0), (5.5, 4.5), (1.5, 4.5)]))
    assert surf.covers.contains(Point(MID)) and all(not r.contains(Point(MID)) for r, _ in surf.regions)   # no ceiling, no slope over it
    assert surf.near and surf.z(3.0, 1.2) < math.inf and surf.z(3.0, 3.0) == math.inf   # a band beside the slope, open further in
    assert not solid_at(before, "wall", (4.95, 3.0), 5.5, "1. KAT")                 # the east wall ended under the slope;
    assert solid_at(m, "wall", (4.95, 3.0), 5.5, "1. KAT")                          # in the void it stands as a terrace's wall does


def test_a_void_under_a_storey_above_opens_nothing_and_a_bad_void_is_left_out_with_a_note(brief):
    b = copy.deepcopy(brief)
    b["sheets"].append({**copy.deepcopy(b["sheets"][0]), "id": "S0", "title": "ZEMİN KAT PLANI"})
    b["storeys"][0]["sheet"] = "S0"
    plain = [sig(p) for p in recipe.build(b).prisms]
    assert [sig(p) for p in recipe.build(with_void(b, sheet="S0")).prisms] == plain   # 1. KAT stands over it: not open to the sky
    m = recipe.build(with_void(b, outline=[[650, 500], [950, 500], [950, 500]]))
    assert [sig(p) for p in m.prisms] == plain and "extra left out: v1: a void without area" in m.notes


def test_the_schema_takes_a_void_without_levels_and_still_wants_them_of_a_box(brief):
    validate(with_void(brief))
    b = copy.deepcopy(brief)
    b["extras"] = [{"id": "x", "kind": "box", "outline": WELL}]
    with pytest.raises(jsonschema.ValidationError):
        validate(b)
