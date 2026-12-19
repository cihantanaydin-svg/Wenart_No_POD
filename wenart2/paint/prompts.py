"""Prompts for the paint step, made from the brief and the camera (no person writes them, no model is asked).

``view_prompt(brief, cam, style, model=None, fronts=None, images=False)`` -> one English prompt of at most MAX_WORDS words.

Interior: the room's type with a short furniture list (ROOM table), the glazing this camera sees (``cam["score"]["seen"]``,
or the windows in frame when the camera has no score) named by kind, size and where it sits in the picture (the projected
x of the opening's middle), each said to be a real window with daylight; the doors in frame; the style line; light; photo.
Exterior: storeys above ground, a shop storey at street level, facade material and colour (``facade.bands``), the opening
shapes, balcony railings, the roof form, the site, sky, light, photo, and "only what is drawn".
With ``fronts`` (the sides in view, most frontal first, each {"sheet", "details"}, see fronts.py) an exterior prompt also
carries "Front 1: <details>. Front 2: <details>." after the building sentence, and with ``images`` the sentence that says the
other images are the architect's elevations of those fronts. The fronts' words stay: the generic facade and opening phrases go
first, only a front's own words are cut when they alone do not fit. Interiors take no fronts.
The geometry comes from ``wenart2.build.recipe.build`` (pass ``model`` to skip building it again).
"""
from __future__ import annotations

import re

from shapely.geometry import Point

from wenart2.build.recipe import Model, build
from wenart2.render.cameras import project

MAX_WORDS = 175

ROOM = {  # type -> (what the room is, what stands in it)
    "living": ("a living room", "a sofa, armchairs, a low coffee table, a TV unit, a dining table with chairs, a rug and curtains"),
    "kitchen": ("a kitchen", "fitted cabinets, a worktop, a hob with a hood, a sink, a fridge and a small dining table"),
    "bedroom": ("a bedroom", "a double bed, bedside tables, a wardrobe, a rug and curtains"),
    "bath": ("a bathroom", "a bathtub or shower, a washbasin with a mirror, a toilet and tiled walls"),
    "wc": ("a small toilet room", "a toilet, a small washbasin and tiled walls"),
    "hall": ("an entrance hall", "a console table, a mirror, a shoe cabinet and coat hooks"),
    "corridor": ("a corridor", "a runner rug and a few framed pictures"),
    "other": ("a room", "a few simple furnishings"),
}
ROOM_TYPE = {"stair_hall": "hall", "lift": "hall"}   # the brief's other room types read as one of the eight above
LIGHT_IN = "soft daylight from the windows, gentle shadows"
PHOTO_IN = "interior architecture photograph, natural colours, sharp focus"
LIGHT_OUT = "clear sky with a few soft clouds, natural daylight"
PHOTO_OUT = "architecture photograph, natural colours, sharp focus"
ELEVATIONS = ("The other images are the architect's elevations of the fronts in view: keep the building of the first image "
              "exactly (shape, openings, camera) and give its facades what they show")
ONLY_DRAWN = "only the windows, doors and balconies that are drawn; plain walls stay plain"
BLOCKS = ("every grey block on the floor is one piece of the plan's furniture: paint each as that piece, where it stands, as large as it "
          "is and facing the way its back shows; add no other furniture and take none away")
ONLY_FRONTS = "only what the fronts' words and the lines show: no other windows, doors, balconies or ornament"
ROOFS = {"flat": "a flat roof", "terrace": "a roof terrace with a parapet", "gable": "a gable roof", "hip": "a hip roof",
         "shed": "a single-pitch roof", "mansard": "a mansard roof", "barrel": "a barrel-vaulted roof"}
PITCHED = ("gable", "hip", "shed", "mansard")
TILED = " with a solid tiled surface"    # an elevation that draws its roof as a bare outline was painted as sky inside a line
RAILINGS = {"solid": "solid parapets", "glass": "glass railings", "bars": "metal bar railings", "balusters": "turned-baluster railings"}
SHAPES = (("arch", "arched windows"), ("round", "small round windows"), ("pointed_arch", "pointed-arch windows"),
          ("tall_pointed_arch", "a tall pointed-arch glass panel"))
TALL_M = 4.0      # an opening this high (or one that spans storeys) is a tall panel, not a window
NUMBER = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve")
WIDE, SMALL = 1.8, 0.8   # m: a window at least this wide is "wide", under SMALL is "small"
AT_GRADE = 0.6           # m: the lowest storey is a street-level storey when its floor is this close to the ground


def make_model(brief: dict) -> Model:
    return build(brief)


def words(text: str) -> int:
    return len(text.split())


# ------------------------------------------------------------------ interior

def _where(x: float) -> str:
    if x < -0.6:
        return "on the left wall"
    if x < -0.2:
        return "left of centre"
    if x <= 0.2:
        return "straight ahead"
    if x <= 0.6:
        return "right of centre"
    return "on the right wall"


def _noun(o: dict, balconies: bool) -> str:
    if o["kind"] == "glazed_door":
        return "glazed balcony door" if balconies and "out" in (o.get("rooms") or []) else "glazed door"
    if o["kind"] == "door":
        return "entrance door" if "out" in (o.get("rooms") or []) else "interior door"
    return "window"


def _list(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _phrases(cam: dict, ops: list[dict], balconies: bool) -> list[str]:
    """'a wide window on the left wall', 'two windows straight ahead', ... in left-to-right order."""
    groups: dict[tuple, list] = {}
    for o in ops:
        pr = project(cam, (o["mid"][0], o["mid"][1], (o["z0"] + o["z1"]) / 2))
        if pr is None:
            continue
        size = "wide " if o["kind"] == "window" and o["width"] >= WIDE else "small " if o["kind"] == "window" and o["width"] < SMALL else ""
        groups.setdefault((size, _noun(o, balconies), _where(pr[0])), []).append(pr[0])
    out = []
    for (size, noun, where), xs in sorted(groups.items(), key=lambda kv: sum(kv[1]) / len(kv[1])):
        n = len(xs)
        if n == 1:
            out.append(f"{'an' if (size or noun)[0] in 'aeiou' else 'a'} {size}{noun} {where}")
        else:
            out.append(f"{NUMBER[n] if n < len(NUMBER) else 'several'} {size}{noun}s {where}")
    return out


def _room(model: Model, cam: dict) -> dict | None:
    rooms = [r for r in model.rooms if r["id"] == cam.get("room")]
    pick = [r for r in rooms if r["storey"] == cam.get("storey")]
    return (pick or rooms or [None])[0]


def interior_prompt(brief: dict, cam: dict, style: str = "", model: Model | None = None, words: str | None = None,
                    furnished: bool = True) -> str:
    """``words``: the reader's own words about what this camera sees in the plan (read/prompt_room.md). They take the place
    of the room type's stock furniture, unless the plan draws no furniture there (``furnished`` False): then the room still
    gets the stock furniture and the words say the fixed things."""
    model = model or make_model(brief)
    room = _room(model, cam)
    storey = cam.get("storey") or (room or {}).get("storey")
    rtype = ROOM_TYPE.get((room or {}).get("type"), (room or {}).get("type"))
    what, stuff = ROOM.get(rtype, ROOM["other"])
    mine = [o for o in model.openings if o["storey"] == storey]
    seen = (cam.get("score") or {}).get("seen")
    if seen is None and room is not None:   # no score on the camera: the windows of the room that are in frame
        seen = [o["id"] for o in mine if o["kind"] != "door" and room["polygon"].distance(Point(o["mid"])) <= 0.6
                and _in_frame(cam, o)]
    balconies = any(s.get("balconies") for s in _plans(brief) if s["name"] == storey)
    glass = [o for o in mine if o["id"] in set(seen or []) and o["kind"] != "door"]
    doors = [o for o in mine if o["kind"] == "door" and _in_frame(cam, o) and room is not None
             and room["polygon"].distance(Point(o["mid"])) <= 0.6]
    parts = [f"{what[0].upper()}{what[1:]} with {stuff}"]
    if words and words.strip():
        parts = [f"{what[0].upper()}{what[1:]}, furnished as the plan draws it" if furnished else parts[0], words.strip()]
    blocks = room is not None and any(f.get("room") == room["id"] and f.get("storey") == storey for f in brief.get("furniture") or [])
    if blocks:                              # the model holds the plan's furniture as plain solids: the painter dresses them
        parts = [f"{what[0].upper()}{what[1:]}, furnished as the plan draws it"] + ([words.strip()] if words and words.strip() else []) + [BLOCKS]
    if glass:
        parts.append("Real glazed windows with daylight coming in: " + _list(_phrases(cam, glass, balconies)))
    if doors:
        parts.append("Doors: " + _list(_phrases(cam, doors, balconies)))
    return fit(parts, [style, LIGHT_IN, PHOTO_IN])


def _in_frame(cam: dict, o: dict, margin: float = 0.92) -> bool:
    pr = project(cam, (o["mid"][0], o["mid"][1], (o["z0"] + o["z1"]) / 2))
    return pr is not None and abs(pr[0]) <= margin and abs(pr[1]) <= margin and pr[2] >= 0.4


# ------------------------------------------------------------------ exterior

def _plans(brief: dict) -> list[dict]:
    """The brief's storeys, each with the plan of the storey it repeats (``like``) in place of its own gaps."""
    byname = {s["name"]: s for s in brief["storeys"]}
    out = []
    for s in brief["storeys"]:
        p = byname.get(s.get("like")) if s.get("like") else None
        out.append({**s, **{k: p[k] for k in ("rooms", "openings", "balconies") if p and k in p}})
    return out


def _above(model: Model) -> list[dict]:
    # a storey counts when more than half of its height stands above the ground (a half-sunk basement does not)
    return [s for s in model.storeys if s["level"] + 0.5 * s["height"] > model.ground_z]


def _storeys_phrase(model: Model, brief: dict) -> str:
    above = _above(model)
    n = len(above)
    top = ""
    if n > 1 and above[-1]["footprint"].area < 0.5 * max(s["footprint"].area for s in above):
        n, top = n - 1, " with a smaller set-back top level"
    flats = any(r.get("flat") for r in model.rooms)
    kind = "residential building" if flats else "building"
    return f"A {NUMBER[n] if n < len(NUMBER) else n}-storey {kind}{top}"


def _band_head(text: str) -> str:
    return re.split(r"[:;,(]", text, maxsplit=1)[0].strip().lower()


def _walls(brief: dict) -> str | None:
    bands = (brief.get("facade") or {}).get("bands") or []
    if not bands:
        return None
    main = max(bands, key=lambda b: len(b["storeys"]))   # the band that covers most storeys is the wall
    material = _band_head(main["material"])
    colour = _band_head(main.get("colour") or "")
    return f"facade walls in {colour + ' ' if colour else ''}{material}"


def _shop(model: Model, brief: dict) -> bool:
    above = _above(model)
    if not above:
        return False
    plan = next(s for s in _plans(brief) if s["name"] == above[0]["name"])
    return any(r["type"] == "shop" for r in plan.get("rooms") or [])     # the reader's room types say it (wide glass alone is a villa too;
                                                                         # on a sloping street the shop floor can stand a metre above the corner)


def _shapes(model: Model, brief: dict) -> list[str]:
    names = {s["name"] for s in _above(model)}

    def shape(o):
        tall = (o.get("spans") or 1) > 1 or (o.get("height") or 0) >= TALL_M
        return "tall_pointed_arch" if o.get("shape") == "pointed_arch" and tall else o.get("shape")

    found = {shape(o) for s in _plans(brief) if s["name"] in names for o in s.get("openings") or [] if "out" in (o.get("rooms") or [])}
    for side in (brief.get("facade") or {}).get("sides") or []:
        found |= {shape(o) for o in side["openings"] if o["storey"] in names}
    return [text for key, text in SHAPES if key in found]


def _railings(model: Model, brief: dict) -> list[str]:
    names = {s["name"] for s in _above(model)}
    kinds = {b.get("railing") for s in _plans(brief) if s["name"] in names for b in s.get("balconies") or []}
    return [RAILINGS[k] for k in RAILINGS if k in kinds]


def _site(brief: dict) -> str:
    site = brief.get("site") or {}
    streets = site.get("streets") or [s for s in re.split(r"[,/ +&]+", site.get("street_side") or "") if s]
    return "on a street corner" if len(streets) >= 2 else "on a street"


def _view(cam: dict, model: Model) -> str:
    z = cam["position"][2]
    return "seen from a high viewpoint looking down" if z > model.ground_z + 8 else "seen from street level"


def _front_parts(fronts: list[dict]) -> list[str]:
    return [f"Front {i}: {f['details'].strip().rstrip('.')}" for i, f in enumerate(fronts or [], 1) if f.get("details")]


def _trim_fronts(parts: list[str], room: int) -> list[str]:
    """The front sentences cut from the back, a word at a time, until they fit in ``room`` words."""
    parts = list(parts)
    while parts and sum(words(p) for p in parts) > room:
        if words(parts[-1]) > 3:
            parts[-1] = " ".join(parts[-1].split()[:-1])
        else:
            parts.pop()
    return parts


def exterior_prompt(brief: dict, cam: dict, style: str = "", model: Model | None = None, fronts: list[dict] | None = None,
                    images: bool = False) -> str:
    model = model or make_model(brief)
    head = _storeys_phrase(model, brief) + " " + _site(brief) + ", " + _view(cam, model)
    front = _front_parts(fronts)
    tail = [style, LIGHT_OUT, PHOTO_OUT, ONLY_FRONTS if front else ONLY_DRAWN]
    said = [ELEVATIONS] if images and fronts else []
    if front:
        used = sum(words(t) for t in [head, *said, *tail] if t)
        front = _trim_fronts(front, MAX_WORDS - used)
    parts = [head, *front, *said]
    if _shop(model, brief):
        parts.append("a shop storey at street level with glazed shopfronts")
    for p in (_walls(brief),):
        if p:
            parts.append(p)
    shapes = _shapes(model, brief)
    if shapes:
        parts.append("openings: " + _list(shapes))
    rails = _railings(model, brief)
    if rails:
        parts.append("balconies with " + _list(rails))
    rf = brief.get("roof") or {}
    roof = rf.get("form")
    if rf.get("planes"):                 # the roof plan's own slopes: no single form
        parts.append("a pitched roof of several slopes" + TILED)
    elif roof in ROOFS:
        parts.append(ROOFS[roof] + (TILED if roof in PITCHED else ""))
    return fit(parts, tail)


# ------------------------------------------------------------------ both

def fit(parts: list[str], tail: list[str]) -> str:
    """Join ``parts`` and ``tail`` (the style, light and photo words) as one prompt of at most MAX_WORDS words. When it is
    too long, the parts are dropped from the back one by one (the first always stays, the tail is kept); a last resort
    cuts the words."""
    parts = [p.strip().rstrip(".") for p in parts if p and p.strip()]
    tail = [p.strip().rstrip(".") for p in tail if p and p.strip()]
    parts, tail = [p[0].upper() + p[1:] for p in parts], [p[0].upper() + p[1:] for p in tail]
    text = ". ".join(parts + tail)
    while words(text) > MAX_WORDS and len(parts) > 1:
        parts.pop()
        text = ". ".join(parts + tail)
    return " ".join(text.split()[:MAX_WORDS]).rstrip(".") + "."


def view_prompt(brief: dict, cam: dict, style: str = "", model: Model | None = None, fronts: list[dict] | None = None,
                images: bool = False, words: str | None = None, furnished: bool = True) -> str:
    if cam.get("kind") == "interior":
        return interior_prompt(brief, cam, style, model, words, furnished)
    return exterior_prompt(brief, cam, style, model, fronts, images)
