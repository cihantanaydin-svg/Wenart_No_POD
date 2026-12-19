"""prompts: what the paint prompt says for the fixture house and for two small hand-made briefs."""
import copy
import json
from pathlib import Path

import pytest

from wenart2.build import recipe
from wenart2.paint import prompts
from wenart2.render import cameras

FIX = Path(__file__).parent / "fixtures"
EV = {"ev": {"sheet": "S"}, "conf": 0.9, "by": "model"}


@pytest.fixture(scope="module")
def house():
    return json.loads((FIX / "house.json").read_text())


def storey(name, level, openings=(), rooms=(), balconies=(), **kw):
    return {**EV, "name": name, "level": level, "height": 3.0, "outline": [[0, 0], [600, 0], [600, 500], [0, 500]],
            "rooms": list(rooms), "openings": list(openings), "balconies": list(balconies), **kw}


def opening(id_, kind, x0, y0, x1, y1, width, rooms, **kw):
    return {**EV, "id": id_, "kind": kind, "at": [[x0, y0], [x1, y1]], "width": width, "rooms": rooms, **kw}


def living_room():
    return {**EV, "id": "salon", "name": "SALON", "type": "living", "flat": "A", "area_text": None,
            "outline": [[0, 0], [600, 0], [600, 500], [0, 500]]}


def test_interior_prompt_of_the_fixture_house(house):
    model = recipe.build(house)
    cam = cameras.interior_cameras(model, "salon")[0]
    text = prompts.view_prompt(house, cam, "bright Scandinavian style", model)
    low = text.lower()
    assert "living room" in low and "sofa" in low
    assert "window" in low and "daylight" in low
    assert "bright scandinavian style" in low
    assert "photograph" in low
    assert prompts.words(text) <= prompts.MAX_WORDS
    kitchen = prompts.view_prompt(house, cameras.interior_cameras(model, "mutfak")[0], "", model).lower()
    assert "kitchen" in kitchen and "sofa" not in kitchen


def test_interior_prompt_names_the_grey_blocks_when_the_brief_has_the_rooms_furniture(house):
    model = recipe.build(house)
    cam = cameras.interior_cameras(model, "salon")[0]
    piece = {"id": "salon_f1", "storey": cam["storey"], "room": "salon", "kind": "sofa", "outline": [[50, 50], [250, 50], [250, 140], [50, 140]]}
    with_blocks = prompts.view_prompt({**house, "furniture": [piece]}, cam, "", model, words="A three-seat sofa on the left wall.")
    assert "furnished as the plan draws it" in with_blocks and "three-seat sofa on the left wall" in with_blocks
    said = prompts.BLOCKS[1:]                                                         # the first letter is put in upper case
    assert said in with_blocks and "a TV unit" not in with_blocks                    # the stock list is gone
    other_room = prompts.view_prompt({**house, "furniture": [{**piece, "room": "mutfak"}]}, cam, "", model)
    assert said not in other_room and "sofa, armchairs" in other_room                # this room has no drawn piece: as before
    assert prompts.words(with_blocks) <= prompts.MAX_WORDS


def test_exterior_prompt_of_the_fixture_house(house):
    model = recipe.build(house)
    cam = cameras.exterior_cameras(model)[0]
    text = prompts.view_prompt(house, cam, "warm look", model)
    low = text.lower()
    assert "two-storey" in low and "gable roof" in low and "on a street" in low
    assert "balconies" not in low or "railings" in low or "parapets" in low
    assert "only the windows, doors and balconies that are drawn; plain walls stay plain" in low
    assert prompts.words(text) <= prompts.MAX_WORDS


def test_arched_shopfront_building():
    shop = [opening(f"s{i}", "window", 50 + 250 * i, 0, 250 + 250 * i, 0, 2.0, ["shop", "out"], height=2.4, sill=0, shape="arch")
            for i in range(2)]
    rails = [{**EV, "kind": "balcony", "outline": [[100, 500], [400, 500], [400, 600], [100, 600]], "railing": "glass"}]
    brief = {"project": "p", "unit_m": 0.01, "sheets": [], "site": {**EV, "street_side": "down", "ground_level": 0.0},
             "roof": {**EV, "form": "barrel", "rise": 0.6},
             "facade": {"bands": [{**EV, "storeys": ["GROUND", "UPPER"], "material": "render: plaster on brick", "colour": "cream: note"},
                                  {**EV, "storeys": ["GROUND"], "material": "glazed shopfront"}]},
             "storeys": [storey("GROUND", 0.0, shop, rooms=[{**living_room(), "id": "shop", "name": "DÜKKAN", "type": "shop", "flat": None}]),
                         storey("UPPER", 3.0, [opening("r1", "window", 100, 0, 220, 0, 1.2, ["x", "out"], shape="round")],
                                balconies=rails)]}
    cam = {"id": "ext", "kind": "exterior", "position": [0, -30, 1.6], "target": [0, 0, 1.6]}
    text = prompts.view_prompt(brief, cam, "realistic")
    low = text.lower()
    for want in ("two-storey", "shop storey at street level", "cream render", "arched windows", "round windows",
                 "balconies with glass railings", "barrel-vaulted roof", "on a street", "realistic"):
        assert want in low, want
    assert "corner" not in low
    assert prompts.words(text) <= prompts.MAX_WORDS
    brief["site"]["streets"] = ["Main", "Side"]
    assert "street corner" in prompts.view_prompt(brief, cam, "").lower()
    brief["facade"]["bands"][0]["material"] = "stone cladding"
    assert "stone cladding" in prompts.view_prompt(brief, cam, "").lower()


def test_no_shop_storey_when_the_street_storey_has_ordinary_windows(house):
    assert "shop" not in prompts.view_prompt(house, {"kind": "exterior", "position": [0, -30, 1.6]}, "").lower()


def living_brief(door_at):
    return {"project": "p", "unit_m": 0.01, "sheets": [], "site": {**EV, "street_side": "down", "ground_level": 0.0},
            "storeys": [storey("GROUND", 0.0, [opening("G1", "glazed_door", *door_at, 1.2, ["salon", "out"], height=2.2, sill=0),
                                               opening("D1", "door", 600, 50, 600, 140, 0.9, ["salon", "out"], height=2.1)],
                                rooms=[living_room()], balconies=[{**EV, "kind": "balcony", "outline": [[-100, 200], [0, 200], [0, 330], [-100, 330]]}])]}


def view_cam(seen):
    # the room is 6 x 5 m, centred; the camera stands at the south side and looks north, so west is on its left
    return {"id": "salon_a", "kind": "interior", "room": "salon", "storey": "GROUND", "position": [-1.0, -2.0, 1.5],
            "target": [-1.0, 2.0, 1.5], "lens": 18.0, "sensor": 36.0, "shift_x": 0.0, "shift_y": 0.0, "aspect": 1.5,
            "score": {"seen": seen}}


def test_living_room_that_sees_a_glazed_door_on_the_left():
    brief = living_brief((0, 200, 0, 320))
    text = prompts.view_prompt(brief, view_cam(["G1"]), "calm style")
    assert "living room" in text and "sofa" in text
    assert "glazed balcony door on the left wall" in text
    assert "real glazed windows" in text.lower() and "daylight" in text
    assert "D1" not in text and "entrance door" not in text      # a door that is not in view is not named
    assert prompts.words(text) <= prompts.MAX_WORDS


def test_the_same_door_on_the_right_and_far_ahead_is_named_there():
    right = prompts.view_prompt(living_brief((600, 200, 600, 320)), view_cam(["G1"]), "")
    assert "glazed balcony door on the right wall" in right
    ahead = living_brief((140, 500, 260, 500))
    assert "straight ahead" in prompts.view_prompt(ahead, view_cam(["G1"]), "")


def test_unseen_glazing_is_left_out_and_windows_get_counted_and_sized():
    brief = living_brief((0, 200, 0, 320))
    s = brief["storeys"][0]
    s["openings"] += [opening("W1", "window", 100, 500, 330, 500, 2.3, ["salon", "out"], height=1.4, sill=0.9),
                      opening("W2", "window", 400, 500, 450, 500, 0.5, ["salon", "out"], height=0.5, sill=1.5)]
    text = prompts.view_prompt(brief, view_cam(["W1", "W2"]), "")
    assert "wide window" in text and "small window" in text and "glazed" not in text.replace("Real glazed windows", "")
    assert "G1" not in text


def test_a_long_prompt_is_cut_to_the_word_limit():
    parts = [f"part {i} with some words in it" for i in range(40)]
    text = prompts.fit(parts, ["the style", "the light", "the photo words"])
    assert prompts.words(text) <= prompts.MAX_WORDS
    assert text.endswith("The style. The light. The photo words.") and text.startswith("Part 0")


def test_unknown_room_type_reads_as_other(house):
    brief = copy.deepcopy(house)
    brief["storeys"][0]["rooms"][0]["type"] = "lift"
    model = recipe.build(brief)
    cam = cameras.interior_cameras(model, "salon")[0]
    assert "entrance hall" in prompts.view_prompt(brief, cam, "", model)


def test_wide_glass_at_street_level_alone_is_not_a_shop():
    glass = [opening(f"g{i}", "glazed_door", 50 + 250 * i, 0, 250 + 250 * i, 0, 2.0, ["salon", "out"], height=2.4, sill=0) for i in range(2)]
    brief = {"project": "p", "unit_m": 0.01, "sheets": [], "site": {**EV, "street_side": "down", "ground_level": 0.0},
             "roof": {**EV, "form": "hip"}, "facade": {"bands": []}, "storeys": [storey("GROUND", 0.0, glass, rooms=[living_room()])]}
    assert "shop" not in prompts.view_prompt(brief, {"id": "ext", "kind": "exterior", "position": [0, -30, 1.6], "target": [0, 0, 1.6]}, "").lower()


# ------------------------------------------------------------------ fronts (the reader's words about the sides in view)

LONG = " ".join(f"word{i}" for i in range(44)) + " end"       # 45 words


def corner_house(house):
    """The fixture house with an elevation per plan side, each with its own words, and the check.json that names the plan sides."""
    b = copy.deepcopy(house)
    side = lambda word, sheet, text: {**EV, "side": word, "sheet": sheet, "openings": [], "details": text}
    b["facade"] = {"bands": [], "sides": [side("south", "E_down", "Two columns on the ground floor."), side("east", "E_right", LONG),
                                          side("north", "E_up", "Plain rendered walls."), side("west", "E_left", None)]}
    check = {"facade": {"sides": {s: {"plan_side": p} for s, p in (("E_down", "down"), ("E_right", "right"), ("E_up", "up"), ("E_left", "left"))}}}
    return b, check


CORNER_CAM = {"id": "ext_street_l", "kind": "exterior", "position": [6.0, -10.0, 1.6], "target": [0.0, 0.0, 4.0]}


def test_fronts_at_a_corner_are_the_two_facing_sides_most_frontal_first(house):
    from wenart2.paint import fronts
    b, check = corner_house(house)
    got = fronts.fronts_facing(b, check, CORNER_CAM)
    assert [f["sheet"] for f in got] == ["E_down", "E_right"]           # dots 0.86 and 0.51; up and left face away
    assert got[0]["details"] == "Two columns on the ground floor."
    swung = {**CORNER_CAM, "position": [10.0, -6.0, 1.6]}                 # the same corner seen from the other side
    assert [f["sheet"] for f in fronts.fronts_facing(b, check, swung)] == ["E_right", "E_down"]
    square = {**CORNER_CAM, "position": [0.0, -10.0, 1.6]}                # square on: one side only (the others are at 0)
    assert [f["sheet"] for f in fronts.fronts_facing(b, check, square)] == ["E_down"]
    b["facade"]["sides"][3]["details"] = None
    left = {**CORNER_CAM, "position": [-10.0, 0.0, 1.6]}
    assert fronts.fronts_facing(b, check, left) == [{"sheet": "E_left", "details": None}]    # no words: still a front


def test_front_words_come_after_the_building_sentence(house):
    b, check = corner_house(house)
    from wenart2.paint import fronts
    fr = fronts.fronts_facing(b, check, CORNER_CAM)
    text = prompts.view_prompt(b, CORNER_CAM, "late sun", None, fr, images=True)
    assert text.index("Front 1: Two columns on the ground floor.") < text.index("Front 2: word0 ")
    assert text.index("two-storey") < text.index("Front 1")
    assert "The other images are the architect's elevations of the fronts in view: keep the building of the first image exactly" in text
    assert prompts.words(text) <= prompts.MAX_WORDS
    no_images = prompts.view_prompt(b, CORNER_CAM, "late sun", None, fr)
    assert "Front 1: Two columns" in no_images and "The other images" not in no_images
    assert prompts.view_prompt(b, CORNER_CAM, "late sun", None, None, images=True) == prompts.view_prompt(b, CORNER_CAM, "late sun")


def test_front_words_survive_the_cap_and_the_generic_phrases_go_first(house):
    b, _ = corner_house(house)
    b["facade"]["bands"] = [{**EV, "storeys": ["ZEMİN KAT", "1. KAT"], "material": "stone cladding", "colour": "cream"}]
    b["roof"] = {**EV, "form": "gable"}
    fr = [{"sheet": "a", "details": LONG}, {"sheet": "b", "details": LONG}]
    plain = prompts.view_prompt(b, CORNER_CAM, "late sun")
    assert "stone cladding" in plain and "gable roof" in plain
    text = prompts.view_prompt(b, CORNER_CAM, "late sun", None, fr, images=True)
    assert prompts.words(text) <= prompts.MAX_WORDS
    assert f"Front 1: {LONG}." in text and f"Front 2: {LONG}." in text                         # both fronts whole
    assert "gable roof" not in text                                                            # the generic phrases go from the back
    assert "Late sun" in text and "Only what the fronts' words and the lines show" in text     # the style and the tail stay
    assert "plain walls stay plain" not in text and "plain walls stay plain" in plain          # that phrase would fight the fronts' words
    long2 = [{"sheet": "a", "details": LONG + " " + LONG}, {"sheet": "b", "details": LONG + " " + LONG}]   # too long even alone
    cut = prompts.view_prompt(b, CORNER_CAM, "late sun", None, long2, images=True)
    assert prompts.words(cut) <= prompts.MAX_WORDS and "Late sun" in cut and "Only what the fronts' words" in cut
    assert "Front 1: word0" in cut and "Front 2: word0" in cut     # the back of the second front goes first, not the whole


def test_fronts_do_not_touch_interiors(house):
    model = recipe.build(house)
    cam = cameras.interior_cameras(model, "salon")[0]
    fr = [{"sheet": "a", "details": "Two columns."}]
    assert prompts.view_prompt(house, cam, "s", model, fr, images=True) == prompts.view_prompt(house, cam, "s", model)


def test_the_readers_room_words_take_the_place_of_the_stock_furniture(house):
    cam = cameras.interior_cameras(prompts.make_model(house), "salon")[0]
    stock = prompts.view_prompt(house, cam, "warm")
    said = prompts.view_prompt(house, cam, "warm", words="A three-seat sofa on the left wall, a round table ahead.")
    assert "furnished as the plan draws it" in said and "A three-seat sofa on the left wall, a round table ahead." in said
    assert "furnished as the plan draws it" not in stock and stock != said
    assert prompts.view_prompt(house, cam, "warm", words="  ") == stock                        # empty words: the stock prompt


def test_a_room_the_plan_leaves_empty_keeps_the_stock_furniture_beside_the_readers_words(house):
    cam = cameras.interior_cameras(prompts.make_model(house), "salon")[0]
    stock = prompts.view_prompt(house, cam, "warm")
    bare = prompts.view_prompt(house, cam, "warm", words="A French window in the far wall.", furnished=False)
    assert "a sofa" in bare.lower() and "A French window in the far wall." in bare and "furnished as the plan draws it" not in bare
    assert "a sofa" in stock.lower()


def test_a_pitched_roof_is_named_with_its_surface_and_planes_as_several_slopes(house):
    model = recipe.build(house)
    cam = cameras.exterior_cameras(model)[0]
    assert "gable roof with a solid tiled surface" in prompts.view_prompt(house, cam, "", model).lower()
    flat = {**house, "roof": {**house["roof"], "form": "flat"}}
    low = prompts.view_prompt(flat, cam, "", recipe.build(flat)).lower()
    assert "a flat roof" in low and "tiled" not in low
    planes = {**house, "roof": {**house["roof"], "planes": [{"id": "r1"}]}}                 # the prompt only asks whether there are planes
    low = prompts.view_prompt(planes, cam, "", model).lower()
    assert "a pitched roof of several slopes with a solid tiled surface" in low and "gable roof" not in low
