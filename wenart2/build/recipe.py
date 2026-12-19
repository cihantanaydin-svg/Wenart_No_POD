"""Brief -> prisms (pure Python + shapely, no Blender).

A prism is {cls, polygon (shapely, holes allowed), z0, z1, storey, id, inferred}; a sloped one also has `z0_plane` /
`z1_plane`. Solids that are not prisms (an extra's roof, an arched opening's frame) carry `mesh` ({verts, faces}) and
polygon None. A pitched roof is a slab ROOF_SLAB thick under each of its slopes; the space under it is open. All lengths are metres, the origin is the building's centre in plan,
z is the absolute level (0 = level 0.00 of the drawings).

The ground is flat at `site.ground_level`, or, with the brief's ground points (`site.ground`), triangles through them, each a
slab GROUND_THICK thick under its sloped top (`Ground`, `Model.ground_at`).

Walls of a storey = footprint minus the rooms, cut in z bands so every opening is a real hole (no booleans).
The rooms are first clipped to the footprint shrunk by OUTER_WALL, so a wrong room outline can thin an inner wall
but never remove the facade.
"""
from __future__ import annotations

import math
from contextlib import contextmanager
from dataclasses import dataclass, field

from shapely import affinity, constrained_delaunay_triangles
from shapely.geometry import LineString, MultiPoint, MultiPolygon, Point, Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import triangulate, unary_union

from wenart2.build.classes import CLASSES, MASK_COLOURS, PASS_INDEX  # noqa: F401

SLAB = 0.25          # floor slab thickness, and the gap between a storey's walls and the next level
SHELL = 0.25         # wall thickness of a storey that has an outline and no rooms
OUTER_WALL = 0.20    # the outer wall is at least this thick all round, whatever the rooms say
GROUND_RADIUS = 300.0
GROUND_THICK = 0.3   # the ground is a slab this thick under its surface
LEVEL_SITE = 0.01    # ground points whose levels differ by no more than this make a flat site
CUT_HALF_DEPTH = 0.25   # an opening cuts this far each side of the wall's centre line
FRAME_W, FRAME_HALF_DEPTH, GLASS_HALF_DEPTH, LEAF_HALF_DEPTH = 0.05, 0.07, 0.01, 0.025
DEFAULTS = {"door": (0.0, 2.10), "window": (0.90, 1.40), "glazed_door": (0.0, 2.20)}  # (sill, height)
STEP_RISE = 0.18
STAIR_WAIST = 0.15   # an inside stair's flights and landings are slabs this thick under their steps; open below
STAIR_WELL = 0.10    # the gap between the two flights of a u stair
BARREL_SEGMENTS = 8
END_OVERHANG = 0.40   # gable, shed and barrel roofs: most they project past the walls at the ridge ends (`roof.end_overhang` replaces it)
ROOF_REACH = 0.60     # the roof stays inside the storey below the top storey grown by this
END_REACH, END_SHARE = 0.3, 0.6   # a mansard over an attic: an end is a gable where the attic stands this near its edge over this share of it
ARC_SEGMENTS = 10     # straight pieces per half of an arch's curve; a round opening gets twice this per half
LEAN_THICK, POST_SIZE = 0.12, 0.20   # extras: the lean-to slab, the square side of a post
POST_REACH, POST_MIN = 0.25, 0.5     # a post stands on the highest slab or wall within POST_REACH of it that leaves it POST_MIN tall
POST_STANDS_ON = ("wall", "floor", "ceiling", "balcony", "roof")
BAR_GAP, BAR_SIZE, RAIL_H = 0.11, 0.025, 0.04   # railing bars: spacing, square side; top rail height
IN_ROOF_MIN, IN_ROOF_GAP = 0.3, 0.05      # a top storey is in the roof when the eaves are this far below its ceiling; a wall piece lower than this is left out
DORMER_SIDE, DORMER_HEAD = 0.25, 0.0     # a dormer front reaches this far past the opening's sides, and above its head
DORMER_MIN = 0.10        # an opening's head this far above the roof's underside gets a dormer; less ends inside the roof slab
INNER_FROM_EDGE = 0.6    # an opening further than this inside the footprint's edge is between rooms: it gets no dormer
DORMER_CHEEK, DORMER_ROOF, DORMER_OVERHANG = 0.12, 0.10, 0.10   # cheek thickness, flat roof slab thickness, slab overhang
DORMER_RUN = 60.0                          # a cheek is cut from a strip this long; the roof surface and the footprint end it
DORMER_DEEP = 1.8                          # a dormer whose cheeks the roof never ends (it looks along the slope) is this deep
NEAR_PLANE = 0.5      # a wall of a terrace cut into the roof ends under the slope this near beside it
TERRACE_CUT = 0.5     # a roof plan's terrace this far below the top storey's ceiling is cut into the roof: open, no ceiling
PLANE_THICK = 0.20    # a flat roof or tower slab is this thick
ROOF_SLAB = 0.20      # a roof plane is a slab this thick (measured upright) under its surface
EXTRA_SEAT = 0.6      # a gable or hip part that starts at most this far above the storey it roofs gets a wall ring up to its base
GABLE_MIN = 0.05      # an outer wall rises to a plane's underside where that is at least this far above the wall's top
DEFAULT_PITCH = 30.0  # a roof plane with no pitch of its own and none of the roof
EAVES_BELOW_HIGH = 0.3   # a plane with only its high edge starts at the eaves when they are at least this far below it
STEEPEST = 60.0       # degrees: a plane steeper than this is a misreading
WELL_WORDS = ("AYDINLIK", "IŞIKLIK", "ISIKLIK")   # the drawings' own words for a light well (a room a reader typed "shaft")


@dataclass
class Model:
    prisms: list = field(default_factory=list)
    rooms: list = field(default_factory=list)      # {id, name, type, flat, storey, polygon, z, height}
    openings: list = field(default_factory=list)   # {id, kind, storey, mid, width, z0, z1, rooms, inferred, dir}
    footprint: Polygon | None = None               # the largest storey footprint, metres, centred
    top_z: float = 0.0
    ground_z: float = 0.0
    street_side: str | None = None
    origin: tuple = (0.0, 0.0)
    storeys: list = field(default_factory=list)    # {name, level, z1, footprint}
    notes: list = field(default_factory=list)      # what the build left out, in words
    furniture: list = field(default_factory=list)  # {id, kind, storey, polygon, top}: the footprints, for the cameras
    ground: object = None                          # the Ground (flat or sloped); None: flat at ground_z

    def ground_at(self, x, y) -> float:
        """The finished ground's level at a plan point (metres, centred plan)."""
        return self.ground.at(x, y) if self.ground is not None else self.ground_z


EAVES_BOX = 0.6       # a roof of one form is boxed down to the eaves this far past the walls (or its overhang, if more); beyond, it is a slab
ON_GROUND = 0.5       # on a sloped site a terrace whose floor is at most this far above the ground under it needs no guard
GUARD = 1.0           # balcony and terrace guard height above the floor
SURROUND_W, SURROUND_OUT = (0.05, 0.5), (0.02, 0.3)   # a window surround (details.surround): its width on the wall and how far it stands proud


@contextmanager
def _sizes(given):
    """The sizes the sections show (`brief["build"]`: slab, sill, head, door_head, guard, roof_slab) stand in for the
    module's own for one build, and go back afterwards."""
    global SLAB, ROOF_SLAB, GUARD, DEFAULTS
    old = (SLAB, ROOF_SLAB, GUARD, DEFAULTS)
    num = lambda k, d: float(given[k]) if isinstance(given.get(k), (int, float)) and 0 < given[k] < 3 else d   # noqa: E731
    try:
        SLAB, ROOF_SLAB, GUARD = num("slab", SLAB), num("roof_slab", ROOF_SLAB), num("guard", GUARD)
        sill, head = num("sill", DEFAULTS["window"][0]), num("head", sum(DEFAULTS["window"]))
        door = num("door_head", DEFAULTS["door"][1])
        DEFAULTS = {"door": (0.0, door), "window": (sill, max(head - sill, 0.3)),
                    "glazed_door": (0.0, door if "door_head" in given else DEFAULTS["glazed_door"][1])}
        yield
    finally:
        SLAB, ROOF_SLAB, GUARD, DEFAULTS = old


def build(brief: dict) -> Model:
    """The model of a brief. `brief["build"]` holds sizes read off the sections; they replace the defaults for this build."""
    with _sizes(brief.get("build") or {}):
        return _build(brief)


def _frame(brief: dict):
    """How every storey's plan lands in the model: (storeys by level, by name, plan_of, Pof, origin). Pof(storey) maps a point
    in that storey's plan units to metres, centred (each plan moved so its anchor lies on the lowest anchored storey's)."""
    u = float(brief["unit_m"])
    storeys = sorted(brief["storeys"], key=lambda s: s["level"])
    byname = {s["name"]: s for s in storeys}

    def plan_of(s, seen=()):
        if s.get("like") and s["like"] in byname and s["name"] not in seen:
            return plan_of(byname[s["like"]], seen + (s["name"],))
        return s

    ref = next((a for a in (plan_of(s).get("anchor") for s in storeys) if a), None)

    def shift(s):
        """drawing units that bring this storey's anchor onto the lowest anchored storey's (0 without anchors)"""
        a = plan_of(s).get("anchor")
        return (ref["at"][0] - a["at"][0], ref["at"][1] - a["at"][1]) if ref and a else (0.0, 0.0)

    pts = []  # origin: centre of the bounds of every (shifted) plan point
    for s in storeys:
        p, (dx, dy) = plan_of(s), shift(s)
        for q in list(p.get("outline") or []) + [q for r in p.get("rooms") or [] for q in r["outline"]]:
            pts.append((q[0] + dx, q[1] + dy))
    if not pts:
        raise ValueError("brief has no plan points")
    xs, ys = [q[0] * u for q in pts], [q[1] * u for q in pts]
    ox, oy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2

    def Pof(s):
        dx, dy = shift(s)
        return lambda q: ((q[0] + dx) * u - ox, (q[1] + dy) * u - oy)

    return storeys, byname, plan_of, Pof, (ox, oy)


def _build(brief: dict) -> Model:
    storeys, byname, plan_of, Pof, (ox, oy) = _frame(brief)
    u = float(brief["unit_m"])

    def ring(r, s):
        return Polygon([Pof(s)(q) for q in r]).buffer(0)

    def footprint_of(s):
        p = plan_of(s)
        rooms = [ring(r["outline"], s) for r in p.get("rooms") or []]
        ru = unary_union(rooms) if rooms else None
        o = ring(p["outline"], s) if p.get("outline") else (ru.buffer(SHELL, join_style=2) if ru is not None else None)
        if o is None:
            return None, None
        fp = _biggest(o.union(ru) if ru is not None else o)
        if ru is not None:  # rooms stay OUTER_WALL inside the footprint
            ru = ru.intersection(fp.buffer(-OUTER_WALL, join_style=2))
        return fp, ru

    def voids_of(s, kinds=("lightwell", "shaft")):   # a storey's light wells and shafts: no floor over the storey below
        _, ru = footprint_of(s)
        g = [_clip(ring(r["outline"], s), ru) for r in plan_of(s).get("rooms") or [] if _void(r) in kinds]
        g = [x for x in g if not x.is_empty]
        return unary_union(g) if g else None

    site = brief.get("site") or {}
    notes = []
    Pe = lambda q: (q[0] * u - ox, q[1] * u - oy)   # noqa: E731 the extras' plan points
    skies = _skies(brief, storeys, [footprint_of(s)[0] for s in storeys], plan_of, Pe, notes)

    def stairwell(j, fp):   # storey j's stairs that rise to the storey above: the slab over them is open, inside the outer walls
        g = [ring(st["outline"], storeys[j]) for st in plan_of(storeys[j]).get("stairs") or [] if not _partial(st)]
        return unary_union(g).intersection(fp.buffer(-OUTER_WALL, join_style=2)) if g else None

    def stair_space(i, fp):   # open space, never wall fill: storey i's own stairs and the stairwell of a stair rising from below
        g = [ring(st["outline"], storeys[i]) for st in plan_of(storeys[i]).get("stairs") or []]
        g = unary_union(g).intersection(fp.buffer(-OUTER_WALL, join_style=2)) if g else None
        well = stairwell(i - 1, fp) if i > 0 else None
        return well if g is None else g if well is None else g.union(well)

    def arrives(i, st):   # drawn where it arrives: it climbs from the floor below to this one, over a stair of the storey below
        if i == 0 or st.get("base") is None or st.get("top") is None:
            return False
        if st["top"] > storeys[i]["level"] + 0.05 or st["base"] > storeys[i - 1]["level"] + 0.05:
            return False
        g = ring(st["outline"], storeys[i])
        return any(g.intersection(h).area >= 0.5 * min(g.area, h.area) for h in
                   (ring(q["outline"], storeys[i - 1]) for q in plan_of(storeys[i - 1]).get("stairs") or [] if not _partial(q)))

    def sky_over(i):   # what the plan looks open to the sky over storey i (void extras): no ceiling, no terrace roof, no roof
        g = [g for k, g in skies if k <= i]
        return unary_union(g) if g else None
    sky = sky_over(len(storeys))
    gnd = _ground(site, byname, Pof, notes)
    gl = gnd.level
    m = Model(ground_z=gl, street_side=site.get("street_side"), origin=(ox, oy), ground=gnd, notes=notes)
    out = m.prisms
    fps, carry = [], []

    def low_at(z):   # the lowest storey at or above the ground level z
        return next((i for i, s in enumerate(storeys) if s["level"] >= z - 0.05), 0)
    zmax = storeys[-1]["level"] + storeys[-1]["height"] - SLAB   # a tall panel stops at the top storey's ceiling
    rf = brief.get("roof") or {}
    sur = _surround_size(brief.get("details"), notes)
    surf, in_roof, openings_up, base = None, [], [], None   # eaves below the top storey's ceiling: the top storey is an attic inside the roof; openings_up: the dormers' plans
    alive = [(s, f) for s, f in ((s, footprint_of(s)[0]) for s in storeys) if f is not None]
    planes_P = Pof(byname[rf["planes_storey"]]) if rf.get("planes") and rf.get("planes_storey") in byname else None
    flats_P = Pof(byname[rf["planes_storey"]]) if rf.get("flats") and not rf.get("planes") and rf.get("planes_storey") in byname else None
    if rf.get("planes") and planes_P is None:
        m.notes.append(f"roof planes left out: no storey named {rf.get('planes_storey')!r}")
    ceil = alive[-1][0]["level"] + alive[-1][0]["height"] if alive else None
    if alive and planes_P is not None:   # a roof of planes: the top storey is in it when a plane over it starts low enough
        ps = roof_surface(rf, alive[-1][1], ceil, P=planes_P, sky=sky)
        surf = ps if ps.zb < ceil - IN_ROOF_MIN else None
    elif alive and rf.get("eaves") is not None and rf["eaves"] < ceil - IN_ROOF_MIN:
        top_fp, under_fp = alive[-1][1], alive[-2][1] if len(alive) > 1 else None
        base = top_fp
        if rf.get("form") == "mansard" and under_fp is not None and under_fp.union(top_fp).area > top_fp.area * 1.02:
            base = under_fp.union(top_fp)   # the attic stands inside a mansard: the roof sits on the storey below, whose walls carry its eaves
            m.notes.append("the mansard stands on the storey below its attic")
        surf = roof_surface(rf, base, ceil, under_fp, attic=top_fp if base is not top_fp else None)
    for i, s in enumerate(storeys):
        p = plan_of(s)
        level = s["level"]
        nxt = storeys[i + 1]["level"] if i + 1 < len(storeys) else None
        zt = (nxt if nxt is not None else level + s["height"]) - SLAB
        fp, room_union = footprint_of(s)
        if fp is None:
            continue
        name = s["name"]
        walls = fp.difference(room_union) if room_union is not None else fp.difference(fp.buffer(-SHELL, join_style=2))
        open_ = stair_space(i, fp)
        if open_ is not None:
            walls = walls.difference(open_)
        fps.append((level, fp))
        m.storeys.append({"name": name, "level": level, "z1": zt, "footprint": fp, "height": s["height"]})
        for r in p.get("rooms") or []:
            m.rooms.append({"id": r["id"], "name": r["name"], "type": r["type"], "flat": r.get("flat"),
                            "storey": name, "polygon": _clip(ring(r["outline"], s), room_union), "z": level, "height": zt - level})
        inroof = surf is not None and zt > surf.zb + IN_ROOF_GAP   # its walls reach above the eaves: they end under the roof
        if inroof:
            in_roof.append(name)
        cuts, src = [], []
        for o in p.get("openings") or []:
            c, ps, rec = _opening(o, Pof(s), level, zt, zmax, name, s["height"])
            if inroof and not c["rect"].is_empty and _through_roof(surf, c, rec):
                if o.get("drawn") is False:
                    m.notes.append(f"opening under the roof that no elevation draws, not built: {name}:{o['id']}")
                    continue                    # the plan has it, the fitted elevation of its wall does not: no dormer, no hole in the roof
                if _between_rooms(rec, fp):
                    ps, rec["inner"] = [], True  # a door between rooms under the low part of the roof: its wall is cut, no leaf stands through the roof, no dormer
                elif "out" in rec["rooms"] and fp.contains(Point(rec["mid"])) and not _cuts_wall(c, rec, walls):
                    rec["slope"] = True          # a window the plan draws in the roof slope, inside the outline: its dormer front stands on its own line
            if rec.get("slope"):
                cuts.append({**c, "rect": Polygon()})   # no wall of the storey here; the dormer's front gets the hole
            elif not _cuts_wall(c, rec, walls):   # the outlines touch here: no wall, so no glass or frame in the air
                m.notes.append(f"opening without a wall: {name}:{o['id']}")
                c, ps = {**c, "rect": Polygon(), "span": False}, []
            if not rec.get("slope"):
                cuts.append(c)
            src.append((c, rec))
            out.extend(ps)
            if sur and ps and rec["kind"] == "window":
                _surround(out, rec, fp, sur, name)
            m.openings.append(rec)
        # a panel that runs up from a storey below also cuts this storey's walls and its slab edge
        edge_cuts = [c["rect"] for c in carry if c["z0"] <= level - SLAB + 1e-6 and c["z1"] >= level - 1e-6]
        carry_rects = unary_union(edge_cuts) if edge_cuts else None
        slab = fp  # floor slab, with a hole over the stairs of the storey below (the stairwell) and over a well that goes on
        wells = voids_of(s, ("lightwell",))   # open to the sky: no ceiling, no terrace roof, no roof over them
        if sky_over(i) is not None:
            wells = sky_over(i) if wells is None else wells.union(sky_over(i))
        if i > 0:
            enclosed = fp.intersection(room_union.buffer(SHELL, join_style=2)) if room_union is not None else fp
            well = stairwell(i - 1, fp)   # steps that climb from base to top (outside) leave the slab whole
            holes = [well] if well is not None else []
            down, here = voids_of(storeys[i - 1]), voids_of(s)
            if down is not None and here is not None:   # a well or shaft that goes on from the storey below, inside the walls only
                holes.append(down.intersection(here).intersection(enclosed))
            if holes:
                slab = fp.difference(unary_union(holes))
        _slab(out, "floor", slab, fp, level - SLAB, level, name, carry_rects)
        if inroof and surf.covers is not None:   # a roof of planes: what no plane, tower, flat roof or cut-in terrace covers keeps its ceiling
            up_well = stairwell(i, fp) if nxt is not None else None   # open over a stair that rises to the storey above
            cut = surf.covers if wells is None else surf.covers.union(wells)
            _slab(out, "ceiling", fp, fp, zt, zt + SLAB, name, cut if up_well is None else cut.union(up_well))
        elif inroof:   # the roof is its ceiling
            pass
        elif nxt is None:
            _slab(out, "ceiling", fp, fp, zt, zt + SLAB, name, wells)
        else:  # what the storey above does not cover is a terrace roof
            up, _ = footprint_of(storeys[i + 1])
            exposed = fp.difference(up.buffer(0.01)) if up is not None else fp
            if wells is not None:
                exposed = exposed.difference(wells)
            if exposed.area > 0.5:
                _add(out, "roof", exposed, zt, zt + SLAB, name, f"{name}:terrace")
        dormers = _dormers(surf, src, fp, zt, walls) if inroof else []
        _walls(out, walls, cuts + carry, level, zt, name,
               {"regions": surf.under_regions, "near": surf.under_near, "flats": surf.flats,
                "dormers": [dm for dm in dormers if not dm["slope"]],
                "gap": 1e-3 if surf.form == "mansard" else IN_ROOF_GAP} if inroof else None)   # a mansard's gable end: no slit
        if dormers:
            openings_up += _dormer_parts(out, dormers, walls, surf, fp, name, level)
            _dissolve(out, lambda q: q["storey"] == name and ":dormer" in q["id"])
        carry = [c for c in carry + cuts if c["span"] and c["z1"] > zt + 1e-6]
        for k, st in enumerate(p.get("stairs") or []):
            if arrives(i, st):   # the stair of the storey below, seen from above: built there once
                m.notes.append(f"stair that arrives from below, not built again: {name}:stair{k}")
            elif _partial(st):
                _stair(out, ring(st["outline"], s), st, st["base"], st["top"] - st["base"], name, k, m.notes, closed=True)
            elif nxt is None:   # the top storey's plan draws where the flight from below arrives: a flight up from here would stand through the roof
                m.notes.append(f"stair with no storey above, not built: {name}:stair{k}")
            else:
                _stair(out, ring(st["outline"], s), st, level, nxt - level, name, k, m.notes)
        balconies = [ring(b["outline"], s) for b in p.get("balconies") or []]
        for k, b in enumerate(p.get("balconies") or []):
            on = gnd.at(*balconies[k].representative_point().coords[0]) if not balconies[k].is_empty else gl
            # on a slope a terrace is on the ground where the ground is at most ON_GROUND under its floor; a flat site: the lowest storey's
            _balcony(out, balconies[k], fp, b, level, name, k, fps[-2][1] if len(fps) > 1 else None,
                     ground=i == low_at(on) if gnd.flat else level - on <= ON_GROUND)
        if i == 0 and level > gnd.low_under(fp) + 0.05:   # the lowest floor is above the ground: carry it down on a solid base
            _add(out, "wall", fp, gnd.low_under(fp), level - SLAB, name, f"{name}:plinth", True)
            rest = unary_union(balconies).difference(fp) if balconies else None
            _add(out, "wall", rest, gnd.low_under(rest) if rest is not None else gl, level - 0.15, name, f"{name}:plinth_balcony", True)

    for f in brief.get("furniture") or []:   # the plan's furniture as plain solids
        s = byname.get(f["storey"])
        _furniture(m, f, Pof(s) if s else None, s["level"] if s else 0.0, brief["furniture"])
    top = m.storeys[-1]
    m.footprint = max((f for _, f in fps), key=lambda f: f.area)
    m.top_z = top["level"] + top["height"]
    below = m.storeys[-2]["footprint"] if len(m.storeys) > 1 else None
    holes = unary_union(openings_up) if openings_up else None
    wells = voids_of(byname[top["name"]], ("lightwell",))   # the top storey's light wells and the voids: the roof is open over them
    if sky is not None:
        wells = sky if wells is None else wells.union(sky)
    if wells is not None:
        holes = wells if holes is None else holes.union(wells)
    built = pitched = None   # pitched: the roof's surface over planes, for the parts the plans add
    if planes_P is not None:
        pitched = _plane_roof(m, rf, planes_P, m.top_z, top["name"], in_roof, holes, wells, sky)
    else:
        if flats_P is not None:   # a roof of one form with the roof plan's flats: open over each terrace or deck cut into it
            cut = _cut_in(rf, flats_P, m.top_z, ("terrace", "flat_roof"))
            holes = cut if holes is None else holes.union(cut)
        over = [ring(q["outline"], storeys[-1]) for q in plan_of(storeys[-1]).get("balconies") or []
                if q.get("kind") == "terrace"]   # the top storey's terraces: where the roof reaches over one it is a slab, not a boxed eaves
        built = _roof(out, brief.get("roof"), base or top["footprint"], m.top_z, top["name"], below, surf, holes,
                      unary_union(over) if over else None, wells)
        if built is not None:
            _gables(m, built, in_roof, sky)   # gable ends and knee walls up to the slabs' underside
            if built.note:
                m.notes.append(built.note)
    if wells is not None and (pitched or built) is not None and top["name"] not in in_roof:
        _well_sides(m, pitched or built, wells, top)
    if in_roof:
        m.notes.append("in the roof: " + ", ".join(in_roof))
    if built is None and (brief.get("roof") or {}).get("eaves") is not None and brief["roof"]["eaves"] > m.top_z + 0.05 and brief["roof"].get("form") not in (None, "flat", "terrace"):
        _add(out, "wall", top["footprint"], m.top_z, brief["roof"]["eaves"], top["name"], "roof:eaves_wall", True)   # walls up to the eaves
    for x in brief.get("extras") or []:   # parts the elevations and the plans show beyond the plain model
        if x.get("kind") == "void":       # built above as openings in the roof and the ceilings
            continue
        if x.get("plan") and (x.get("cls") or ("wall" if x.get("kind") == "box" else "roof")) == "wall" and (pitched or built) is not None:
            x = _under_roof_top(m, x, Pe, pitched or built)   # a wall the plan draws ends under the roof over it
        if x is not None:
            _extra(m, x, Pe)
    slabs = [q for q in out if q["cls"] == "balcony" and q.get("polygon") is not None]
    if gnd.flat:
        ground = box(-GROUND_RADIUS, -GROUND_RADIUS, GROUND_RADIUS, GROUND_RADIUS)
        low = [f for lv, f in fps if lv <= gl + 0.05]
        low += [q["polygon"] for q in slabs if q["z0"] < gl + 1e-6 and q["z1"] > gl - 0.3]   # a terrace slab lying in the ground
        if low:
            ground = ground.difference(unary_union(low))
        _add(out, "ground", ground, gl - GROUND_THICK, gl, "site", "ground")
        return m
    for tri, pl in gnd.tris:   # a sloped ground: cut where a storey's floor or a terrace slab reaches below the surface
        cut = [_half(f, pl, lv - 0.05, True) for lv, f in fps]
        cut += [_half(_half(q["polygon"], pl, q["z0"] - 1e-6, True), pl, q["z1"] + GROUND_THICK, False) for q in slabs]
        _add_sloped(out, "ground", tri.difference(unary_union(cut)), _lower(pl, GROUND_THICK), pl, "site", "ground")
    return m


@dataclass
class Ground:
    """The finished ground: flat at `level`, or (`tris`) triangles in plan, each with the plane (c0, cx, cy) of its surface,
    through the brief's ground points and their twins far out (`_ground`). `level`: the flat level, or the lowest point's."""
    level: float = 0.0
    tris: list = field(default_factory=list)       # (Polygon, plane)
    points: list = field(default_factory=list)     # (x, y, level) in the model's metres

    @property
    def flat(self) -> bool:
        return not self.tris

    def at(self, x, y) -> float:
        if not self.tris:
            return self.level
        q = Point(x, y)
        return _zv(min(self.tris, key=lambda t: t[0].distance(q))[1], x, y)

    def low_under(self, geom) -> float:
        """The lowest ground under a plan geometry (the surface is flat in each triangle: its lowest point is a corner of the
        geometry or a ground point inside it)."""
        if not self.tris or geom is None or geom.is_empty:
            return self.level
        pts = [c for g in _parts(geom) for c in g.exterior.coords]
        pts += [(x, y) for x, y, _ in self.points if geom.covers(Point(x, y))]
        return min(self.at(x, y) for x, y in pts) if pts else self.level


def _ground(site, byname, Pof, notes) -> Ground:
    """The ground of `site`: flat at `ground_level` without points, flat at their level when all points have one level
    (within LEVEL_SITE), else sloped."""
    pts, seen = [], set()
    for g in site.get("ground") or []:
        s = byname.get(g.get("storey"))
        if s is None:
            notes.append(f"ground point left out: no storey named {g.get('storey')!r}")
            continue
        x, y = Pof(s)(g["at"])
        if (round(x, 3), round(y, 3)) in seen:
            notes.append(f"ground point left out: a second point at {g['at']}")
            continue
        seen.add((round(x, 3), round(y, 3)))
        pts.append((x, y, float(g["level"])))
    if not pts:
        return Ground(level=float(site.get("ground_level") or 0.0))
    if max(p[2] for p in pts) - min(p[2] for p in pts) <= LEVEL_SITE:   # one point, or all at one level: a flat site
        return Ground(level=round(sum(p[2] for p in pts) / len(pts), 3), points=pts)
    r = GROUND_RADIUS
    hull = MultiPoint([(x, y) for x, y, _ in pts]).convex_hull
    if hull.geom_type == "Polygon":            # past the points the ground goes on level: each point of the hull has a twin far out on
        c = hull.centroid                      # its ray from the middle, so a side whose ends are level stays level all the way out
        on = [q for q in pts if hull.exterior.distance(Point(q[0], q[1])) < 1e-6]
        far = [(c.x + (x - c.x) * r / math.hypot(x - c.x, y - c.y), c.y + (y - c.y) * r / math.hypot(x - c.x, y - c.y), lv) for x, y, lv in on]
    else:                                      # two points, or all on one line: the ground square's corners, each as high as its nearest point
        far = [(cx, cy, min(pts, key=lambda q: math.hypot(q[0] - cx, q[1] - cy))[2]) for cx, cy in ((-r, -r), (r, -r), (r, r), (-r, r))]
    z = {(round(x, 6), round(y, 6)): lv for x, y, lv in pts + far}
    tris = []
    for t in triangulate(MultiPoint([(x, y) for x, y, _ in pts + far])):
        (x0, y0), (x1, y1), (x2, y2) = list(t.exterior.coords)[:3]
        z0, z1, z2 = (z[(round(a, 6), round(b, 6))] for a, b in ((x0, y0), (x1, y1), (x2, y2)))
        det = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
        if abs(det) < 1e-9:
            continue
        cx = ((z1 - z0) * (y2 - y0) - (z2 - z0) * (y1 - y0)) / det
        cy = ((x1 - x0) * (z2 - z0) - (x2 - x0) * (z1 - z0)) / det
        tris.append((t, (z0 - cx * x0 - cy * y0, cx, cy)))
    return Ground(level=min(q[2] for q in pts), tris=tris, points=pts)


def ground_surface(brief: dict) -> Ground:
    """The brief's ground in the model's metres, without building the model."""
    _, byname, _, Pof, _ = _frame(brief)
    return _ground(brief.get("site") or {}, byname, Pof, [])


def prisms(brief: dict) -> list[dict]:
    return build(brief).prisms


# ---------------------------------------------------------------- pieces

def _void(r):
    """"lightwell" (a void open to the sky), "shaft" (a closed duct) or None: a room with no floor over the storey below.
    A shaft whose name is the drawing's word for a light well is a light well."""
    t = r.get("type")
    if t == "shaft" and any(w in (r.get("name") or "").upper() for w in WELL_WORDS):
        return "lightwell"
    return t if t in ("lightwell", "shaft") else None


def _skies(brief, storeys, fps, plan_of, Pe, notes):
    """[(storey index, plan)] of the void extras (the plan draws the place open to the sky, the model has a roof over it):
    each on the highest storey whose plan sheet it is drawn on (no such storey: the top one), less the footprints of the
    storeys above that one (a place under a storey above is not open). A void without area is left out with a note."""
    res = []
    for x in brief.get("extras") or []:
        if x.get("kind") != "void":
            continue
        pts = [Pe(q) for q in x.get("outline") or []]
        g = Polygon(pts).buffer(0) if len(pts) >= 3 else Polygon()
        if g.is_empty or g.area < 1e-4:
            notes.append(f"extra left out: {x.get('id')}: a void without area")
            continue
        on = [i for i, s in enumerate(storeys) if x.get("sheet") is not None and plan_of(s).get("sheet") == x["sheet"]]
        k = on[-1] if on else len(storeys) - 1
        over = [f for f in fps[k + 1:] if f is not None]
        g = g.difference(unary_union(over)) if over else g
        if g.area > 1e-4:
            res.append((k, g))
    return res


def _well_sides(m, surf, wells, top):
    """Between the top storey's ceiling and a pitched roof, a ring of wall (OUTER_WALL wide) round each light well rises
    to the roof's underside, so the well stays closed up to the sky (`<storey>:well`)."""
    z = top["z1"] + SLAB
    ring = wells.buffer(OUTER_WALL, join_style=2).difference(wells).intersection(top["footprint"])
    for region, under in surf.under_regions:
        _add_sloped(m.prisms, "wall", _half(ring.intersection(region), under, z + GABLE_MIN, True), z, under,
                    top["name"], f"{top['name']}:well")


def _clip(room, allowed):
    """The room's part inside `allowed` (the union of the clipped rooms), as one polygon."""
    g = room.intersection(allowed) if allowed is not None else room
    polys = [x for x in getattr(g, "geoms", [g]) if isinstance(x, Polygon) and not x.is_empty]
    return max(polys, key=lambda x: x.area) if polys else Polygon()


def _parts(g):
    """The polygons of a geometry (none for an empty one or for lines and points)."""
    return [x for x in (g.geoms if hasattr(g, "geoms") else [g]) if isinstance(x, Polygon) and not x.is_empty]


def _biggest(g):
    return max(g.geoms, key=lambda x: x.area) if isinstance(g, MultiPolygon) else g


def _add(out, cls, geom, z0, z1, storey, id_, inferred=False):
    if geom is None or geom.is_empty or z1 - z0 < 1e-4:
        return
    for g in (geom.geoms if hasattr(geom, "geoms") else [geom]):
        if isinstance(g, Polygon) and g.area > 1e-4:
            out.append({"cls": cls, "polygon": orient(g), "z0": z0, "z1": z1, "storey": storey, "id": id_,
                        "inferred": inferred})


def _lower(spec, d):
    """A level (number or plane) moved down by d."""
    return spec - d if isinstance(spec, (int, float)) else (spec[0] - d, spec[1], spec[2])


def _zv(spec, x, y):
    """A level is a number, or a plane (c0, cx, cy): z = c0 + cx * x + cy * y."""
    return spec if isinstance(spec, (int, float)) else spec[0] + spec[1] * x + spec[2] * y


def z_at(p, x, y):
    """(bottom, top) of a prism at a plan point; prisms with a sloping bottom or top carry `z0_plane` / `z1_plane`."""
    return _zv(p.get("z0_plane", p["z0"]), x, y), _zv(p.get("z1_plane", p["z1"]), x, y)


def _add_sloped(out, cls, geom, zb, zt, storey, id_, inferred=False):
    """Like _add, with the bottom (zb) and/or the top (zt) a plane; z0 / z1 are the lowest and highest point."""
    if geom is None or geom.is_empty:
        return
    for g in (geom.geoms if hasattr(geom, "geoms") else [geom]):
        if not isinstance(g, Polygon) or g.area < 1e-4:
            continue
        v = list(g.exterior.coords)
        lows, highs = [_zv(zb, x, y) for x, y in v], [_zv(zt, x, y) for x, y in v]
        if max(h - l for l, h in zip(lows, highs)) < 1e-3:
            continue
        d = {"cls": cls, "polygon": orient(g), "z0": min(lows), "z1": max(highs), "storey": storey, "id": id_,
             "inferred": inferred}
        if not isinstance(zb, (int, float)):
            d["z0_plane"] = list(zb)
        if not isinstance(zt, (int, float)):
            d["z1_plane"] = list(zt)
        out.append(d)


def _slab(out, cls, geom, fp, z0, z1, storey, cut=None):
    """A slab a hair inside the walls, plus a wall-class edge ring, so the outside reads as one wall face.
    `cut` (a geometry) is left open: a glass panel running through the storeys."""
    inner, edge = geom.buffer(-0.02, join_style=2), fp.difference(fp.buffer(-0.02, join_style=2))
    if cut is not None:
        inner, edge = inner.difference(cut), edge.difference(cut)
    _add(out, cls, inner, z0, z1, storey, f"{storey}:{cls}")
    _add(out, "wall", edge, z0, z1, storey, f"{storey}:{cls}_edge")


def _rect(mid, d, half_len, half_depth):
    n = (-d[1], d[0])
    return Polygon([(mid[0] + d[0] * a + n[0] * b, mid[1] + d[1] * a + n[1] * b)
                    for a, b in ((-half_len, -half_depth), (half_len, -half_depth), (half_len, half_depth), (-half_len, half_depth))])


def _arc(w, ztop, rise, pointed):
    """The curved top of an arch as a polyline (s, z), left to right: s across the opening from its centre, z absolute.
    Round / segmental arch: one circle through the two springing points and the crown. Pointed: two circles whose
    centres lie on the springing line, meeting at the crown."""
    r = max(rise, 1e-3)
    zs, half, n = ztop - r, w / 2, ARC_SEGMENTS
    if pointed:
        k = (r * r - half * half) / w                    # centre of the left arc is at s = +k
        R = half + k
        a0, a1 = math.pi, math.atan2(r, -k)
        left = [(k + R * math.cos(a0 + (a1 - a0) * j / n), zs + R * math.sin(a0 + (a1 - a0) * j / n)) for j in range(n + 1)]
        left[0], left[-1] = (-half, zs), (0.0, ztop)
        return left + [(-s, z) for s, z in reversed(left[:-1])]
    R = (r * r + half * half) / (2 * r)
    th = math.asin(min(half / R, 1.0)) if r <= half else math.pi - math.asin(min(half / R, 1.0))
    pts = [(R * math.sin(-th + 2 * th * j / (2 * n)), ztop - R + R * math.cos(-th + 2 * th * j / (2 * n))) for j in range(2 * n + 1)]
    pts[0], pts[-1] = (-half, zs), (half, zs)
    return pts


def _profile(shape, w, z0, z1, rise):
    """(lower edge, upper edge) of the opening in the wall's plane: polylines (s, z), left to right."""
    half = w / 2
    if shape == "round":
        zc, n = (z0 + z1) / 2, 2 * ARC_SEGMENTS
        ang = [math.pi * j / n for j in range(n + 1)]
        return ([(-half * math.cos(a), zc - half * math.sin(a)) for a in ang],
                [(-half * math.cos(a), zc + half * math.sin(a)) for a in ang])
    h = z1 - z0
    if rise is None:
        rise = 0.6 * w if shape == "pointed_arch" else half
    rise = min(rise, h, half) if shape == "arch" else min(rise, h)
    return [(-half, z0), (half, z0)], _arc(w, z1, rise, shape == "pointed_arch")


def _opening(o, P, level, zt, zmax, storey, height):
    a, b = P(o["at"][0]), P(o["at"][1])
    mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    L = math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0
    d = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
    kind, w = o["kind"], float(o["width"])
    dsill, dh = DEFAULTS[kind]
    inferred = o.get("height") is None or o.get("sill") is None
    h = o["height"] if o.get("height") is not None else dh
    sill = o["sill"] if o.get("sill") is not None else dsill
    if o.get("sill") is None and sill + h > zt - level:   # the default sill would put the head above the ceiling
        sill = max(0.0, zt - level - h)
    span = sill + h > height + 1e-6                        # a panel through several storeys
    z0 = level + sill
    z1 = min(z0 + h, zmax if span else zt)
    shape = o.get("shape") or "rect"
    cut = {"rect": _rect(mid, d, w / 2, CUT_HALF_DEPTH), "z0": z0, "z1": z1, "fill": [], "span": span}
    fw, parts, oid = FRAME_W, [], f"{storey}:{o['id']}"
    if shape == "rect":
        def add(cls, mid_, hl, hd, za, zb):
            _add(parts, cls, _rect(mid_, d, hl, hd), za, zb, storey, oid, inferred)

        add("frame", mid, w / 2, FRAME_HALF_DEPTH, z1 - fw, z1)  # head
        for sgn in (-1, 1):  # jambs
            jm = (mid[0] + d[0] * sgn * (w / 2 - fw / 2), mid[1] + d[1] * sgn * (w / 2 - fw / 2))
            add("frame", jm, fw / 2, FRAME_HALF_DEPTH, z0, z1)
        if kind == "window":
            add("frame", mid, w / 2, FRAME_HALF_DEPTH, z0, z0 + fw)  # sill bar
        if kind == "door":
            add("door", mid, w / 2 - fw, LEAF_HALF_DEPTH, z0, z1 - fw)
        else:
            add("glass", mid, w / 2 - fw, GLASS_HALF_DEPTH, z0 + (fw if kind == "window" else 0.0), z1 - fw)
    else:
        lo, hi = _profile(shape, w, z0, z1, o.get("arch_rise"))
        cut["z0"], cut["z1"], cut["head"] = min(z for _, z in lo), max(z for _, z in hi), hi
        zlo, zhi = cut["z0"], cut["z1"]
        # wall left standing in the cut box: above the upper edge, and below the lower edge (round openings)
        for edge, top in ((hi, True), (lo, False)):
            for (sa, za), (sb, zb) in zip(edge, edge[1:]):
                if (zhi - za if top else za - zlo) < 1e-3 and (zhi - zb if top else zb - zlo) < 1e-3:
                    continue
                pl = _plane(sa, za, sb, zb, mid, d)
                strip = _rect((mid[0] + d[0] * (sa + sb) / 2, mid[1] + d[1] * (sa + sb) / 2), d, (sb - sa) / 2, CUT_HALF_DEPTH)
                cut["fill"].append((strip, pl, zhi) if top else (strip, zlo, pl))
        outer = Polygon(lo + hi[::-1]).buffer(0)
        keep = outer if kind == "window" else unary_union([outer, box(-w, zlo - 1, w, zlo)])  # doors have no sill bar
        inner = keep.buffer(-fw, join_style=2).intersection(box(-w, zlo, w, zhi + 1))
        for cls, g, hd in (("frame", outer.difference(inner), FRAME_HALF_DEPTH),
                           ("door" if kind == "door" else "glass", inner, LEAF_HALF_DEPTH if kind == "door" else GLASS_HALF_DEPTH)):
            for q in (g.geoms if hasattr(g, "geoms") else [g]):
                if isinstance(q, Polygon) and q.area > 1e-4:
                    msh = _extrude(q, mid, d, hd)
                    zs = [v[2] for v in msh["verts"]]
                    parts.append({"cls": cls, "polygon": None, "z0": min(zs), "z1": max(zs), "storey": storey, "id": oid,
                                  "inferred": inferred, "mesh": msh})
    rec = {"id": o["id"], "kind": kind, "storey": storey, "mid": mid, "width": w, "z0": cut["z0"], "z1": cut["z1"],
           "rooms": o.get("rooms") or [], "inferred": inferred, "dir": d, "shape": shape, "span": span}
    return cut, parts, rec


def _surround_size(details, notes):
    """(width, out) of the window surround the detail sheets draw (`details.surround`), or None."""
    s = (details or {}).get("surround") or {}
    w, o = s.get("width"), s.get("out")
    if w is None and o is None:
        return None
    if not (isinstance(w, (int, float)) and SURROUND_W[0] <= w <= SURROUND_W[1] and isinstance(o, (int, float)) and SURROUND_OUT[0] <= o <= SURROUND_OUT[1]):
        notes.append(f"window surround left out: width {w} (from {SURROUND_W[0]} to {SURROUND_W[1]}), out {o} (from {SURROUND_OUT[0]} to {SURROUND_OUT[1]})")
        return None
    return float(w), float(o)


def _surround(out, rec, fp, size, storey):
    """The frame round a window in an outer wall, on the wall's outer face: two upright boxes beside the opening, a sill box
    under it and, for a plain rectangle, a head box over it; `size` (width on the wall, how far it stands proud)."""
    (mx, my), (dx, dy), w = rec["mid"], rec["dir"], rec["width"]
    n = (-dy, dx)
    outside = [k for k in (1, -1) if not fp.contains(Point(mx + k * n[0], my + k * n[1]))]
    if len(outside) != 1:            # both sides inside (a wall between rooms) or both outside: no outer face
        return
    n = (n[0] * outside[0], n[1] * outside[0])
    ray = LineString([(mx - n[0] * INNER_FROM_EDGE, my - n[1] * INNER_FROM_EDGE), (mx + n[0], my + n[1])])
    hit = ray.intersection(fp.exterior)
    ts = [(q.x - mx) * n[0] + (q.y - my) * n[1] for q in getattr(hit, "geoms", [hit]) if isinstance(q, Point)]
    if not ts:
        return
    sw, so = size
    face = min(ts, key=abs) + so / 2              # the boxes' centre line, out from the opening's line
    z0, z1, half = rec["z0"], rec["z1"], w / 2 + sw

    def add(s, hl, za, zb):
        c = (mx + dx * s + n[0] * face, my + dy * s + n[1] * face)
        _add(out, "wall", _rect(c, rec["dir"], hl, so / 2), za, zb, storey, f"{storey}:{rec['id']}", rec["inferred"])

    for k in (-1, 1):                              # the uprights
        add(k * (w / 2 + sw / 2), sw / 2, z0, z1)
    add(0.0, half, z0 - sw, z0)                    # the sill
    if rec["shape"] == "rect":
        add(0.0, half, z1, z1 + sw)                # the head


def _cuts_wall(cut, rec, walls, samples=20):
    """True when the opening's cut removes wall material along most (over half) of its span."""
    if walls is None or walls.is_empty:
        return False
    (mx, my), (dx, dy), w = rec["mid"], rec["dir"], rec["width"]
    cutwall, hit = walls.intersection(cut["rect"]), 0
    for k in range(samples):
        t = w * ((k + 0.5) / samples - 0.5)
        x, y = mx + dx * t, my + dy * t
        across = LineString([(x - dy * CUT_HALF_DEPTH, y + dx * CUT_HALF_DEPTH), (x + dy * CUT_HALF_DEPTH, y - dx * CUT_HALF_DEPTH)])
        hit += cutwall.intersects(across)
    return hit > samples / 2


def _plane(sa, za, sb, zb, mid, d):
    """The plane z = za + m (t - sa), t the distance along d from mid, as (c0, cx, cy)."""
    m = (zb - za) / (sb - sa)
    return (za - m * sa - m * (mid[0] * d[0] + mid[1] * d[1]), m * d[0], m * d[1])


def _extrude(poly, mid, d, half_depth):
    """A polygon in the wall's plane (s along d, z up; holes allowed) pushed ±half_depth along the wall normal, as a
    closed mesh with outward faces."""
    n = (-d[1], d[0])
    poly = orient(poly)
    verts, faces, at = [], [], {}
    rings = [poly.exterior] + list(poly.interiors)
    for r in rings:
        for s_, z_ in list(r.coords)[:-1]:
            at[(round(s_, 9), round(z_, 9))] = len(verts)
            for t in (-half_depth, half_depth):
                verts.append([mid[0] + d[0] * s_ + n[0] * t, mid[1] + d[1] * s_ + n[1] * t, z_])
    for tri in constrained_delaunay_triangles(poly).geoms:
        k = [at[(round(x, 9), round(y, 9))] for x, y in orient(tri).exterior.coords[:-1]]
        faces.append(list(k))                       # back (-n), counter-clockwise in (s, z)
        faces.append([i + 1 for i in reversed(k)])          # front (+n)
    for r in rings:
        ks = [at[(round(s_, 9), round(z_, 9))] for s_, z_ in list(r.coords)[:-1]]
        for i, j in zip(ks, ks[1:] + ks[:1]):
            faces.append([i, i + 1, j + 1, j])
    return {"verts": verts, "faces": faces}


def _walls(out, walls, cuts, level, zt, storey, clip=None):
    """`clip` ({regions, dormers}): the storey is in the roof, every wall piece ends under the roof surface."""
    if walls.is_empty:
        return
    zs = sorted({level, zt} | {min(max(z, level), zt) for c in cuts for z in (c["z0"], c["z1"])})
    bands = []
    for a, b in zip(zs, zs[1:]):
        if b - a < 1e-4:
            continue
        key = tuple(i for i, c in enumerate(cuts) if c["z0"] <= a + 1e-6 and c["z1"] >= b - 1e-6)
        if bands and bands[-1][2] == key:
            bands[-1][1] = b
        else:
            bands.append([a, b, key])
    for a, b, key in bands:
        g = walls.difference(unary_union([cuts[i]["rect"] for i in key])) if key else walls
        if clip:
            _under_roof(out, g, a, b, storey, clip)
        else:
            _add(out, "wall", g, a, b, storey, f"{storey}:walls")
    for c in cuts:  # what an arched or round opening leaves standing around its curve
        if level - 1e-6 <= c["z0"] and c["z1"] <= zt + 1e-6:
            for strip, zb, zu in c["fill"]:
                _add_sloped(out, "wall", walls.intersection(strip), zb, zu, storey, f"{storey}:walls")


def _half(geom, plane, z, above):
    """The part of `geom` where the plane (c0, cx, cy) is above z (or below it)."""
    c0, cx, cy = plane
    n = math.hypot(cx, cy)
    if n < 1e-9:
        return geom if (c0 >= z) == above else Polygon()
    u, big = (cx / n, cy / n), 1e4
    s0 = (z - c0) / n                                  # the line u . p = s0 is where the plane is at z
    sg = 1 if above else -1
    q = [(u[0] * s0 - u[1] * big, u[1] * s0 + u[0] * big), (u[0] * s0 + u[1] * big, u[1] * s0 - u[0] * big)]
    return geom.intersection(Polygon(q + [(x + sg * u[0] * big, y + sg * u[1] * big) for x, y in q[::-1]]))


def _under_roof(out, g, a, b, storey, clip):
    """A wall piece `g` between a and b of a storey in the roof. A dormer's front keeps a flat top; the rest ends at the
    roof's underside (`regions`: the surface's `under_regions`), flat at b where that is higher, cut away where it is lower
    than a + IN_ROOF_GAP (`gap`). A wall beside a terrace cut into the roof (`near`) ends under the slope next to it."""
    wid = f"{storey}:walls"

    def under(piece, pl):
        if piece.is_empty:
            return
        _add(out, "wall", _half(piece, pl, b, True), a, b, storey, wid)
        _add_sloped(out, "wall", _half(_half(piece, pl, b, False), pl, a + clip.get("gap", IN_ROOF_GAP), True), a, pl, storey, wid)

    for dm in clip["dormers"]:
        _add(out, "wall", g.intersection(dm["ext"]), a, min(b, dm["top"]), storey, f"{storey}:dormer{dm['k']}:front")
        g = g.difference(dm["ext"])
    for poly, z in clip.get("flats") or []:     # under a tower or a flat roof of a roof of planes: the wall ends at its underside
        _add(out, "wall", g.intersection(poly), a, min(b, z), storey, wid)
        g = g.difference(poly)
    for region, pl in clip["regions"]:
        under(g.intersection(region), pl)
    if clip.get("flats") is not None:           # a roof of planes may leave a part open: no roof over it, full height
        rest = unary_union(_parts(g.difference(unary_union([r for r, _ in clip["regions"]]))))
        for band, pl in clip.get("near") or []:
            under(unary_union(_parts(rest.intersection(band))), pl)
            rest = unary_union(_parts(rest.difference(band)))
        _add(out, "wall", rest, a, b, storey, wid)


def _through_roof(surf, c, rec):
    """Does the opening's head reach DORMER_MIN or more above the roof's underside somewhere along its width? A head that
    ends inside the roof slab needs no dormer: the slab hides it."""
    (mx, my), (dx, dy), w = rec["mid"], rec["dir"], rec["width"]
    return c["z1"] > min(surf.under(mx + dx * t, my + dy * t) for t in (-w / 2, 0.0, w / 2)) + DORMER_MIN


def _front(surf, rec, walls):
    """A dormer front's ends along its wall, from the opening's middle: DORMER_SIDE past the opening's sides; in a wall
    beside a terrace cut into the roof the whole wall stands up with it, to both its ends."""
    (mx, my), (dx, dy) = rec["mid"], rec["dir"]
    half = rec["width"] / 2 + DORMER_SIDE
    here = Point(mx, my)
    if walls is None or not any(g.distance(here) < 1e-6 for g, _ in surf.near):
        return -half, half
    run = _rect(rec["mid"], rec["dir"], DORMER_RUN / 2, CUT_HALF_DEPTH).intersection(walls)
    run = run.intersection(unary_union([g for g, _ in surf.near]))
    part = min(_parts(run), key=lambda g: g.distance(here), default=None)
    if part is None or part.distance(here) > CUT_HALF_DEPTH:
        return -half, half
    ts = [(x - mx) * dx + (y - my) * dy for x, y in part.exterior.coords]
    return min(min(ts), -half), max(max(ts), half)


def _between_rooms(rec, fp):
    """Is the opening between two rooms? Its `rooms` say so; an opening without both sides named: one further than
    INNER_FROM_EDGE inside the footprint's edge."""
    if "out" in rec["rooms"]:
        return False
    if len(rec["rooms"]) == 2:
        return True
    return fp.exterior.distance(Point(rec["mid"])) > INNER_FROM_EDGE


def _dormers(surf, src, fp, zt, walls=None):
    """A dormer for each opening (cut, record) of a storey in the roof whose head is above the roof's underside at its place.
    A window drawn in the roof slope (`slope`) has its front on its own line, and the roof rises behind it."""
    res = []
    for c, rec in src:
        if c["rect"].is_empty or rec["span"] or rec.get("inner"):
            continue
        (mx, my), (dx, dy), w = rec["mid"], rec["dir"], rec["width"]
        if not _through_roof(surf, c, rec):
            continue   # the roof's underside is above the head all along the opening: the wall just ends under it
        slope = bool(rec.get("slope"))
        n = (-dy, dx)  # into the building: the side of the wall that lies inside the footprint
        ahead, back = (Point(mx + k * 0.6 * n[0], my + k * 0.6 * n[1]) for k in (1, -1))
        if slope:      # both sides are inside: into the building is the side further from the footprint's edge
            if fp.exterior.distance(back) > fp.exterior.distance(ahead):
                n = (dy, -dx)
        elif fp.contains(back) and not fp.contains(ahead):
            n = (dy, -dx)
        t0, t1 = (-w / 2, w / 2) if slope else _front(surf, rec, walls)   # in the slope: as wide as the window
        mid = (mx + dx * (t0 + t1) / 2, my + dy * (t0 + t1) / 2)
        res.append({"k": len(res), "mid": mid, "d": rec["dir"], "n": n, "w": t1 - t0, "top": min(c["z1"] + DORMER_HEAD, zt),
                    "ext": _rect(mid, rec["dir"], (t1 - t0) / 2, CUT_HALF_DEPTH), "slope": slope, "cut": c})
    return res


def _slope_front(out, dm, surf, level, storey):
    """The front of a dormer in the roof slope: on the opening's line, from the roof's underside (never below the floor) up
    to the dormer's top, with the opening cut in it. Over a window with a curved or pointed head the front ends at its head."""
    c, top, fid = dm["cut"], dm["top"], f"{storey}:dormer{dm['k']}:front"
    for region, pl in surf.under_regions:
        strip = dm["ext"].intersection(region)
        if strip.is_empty:
            continue
        for g, z1 in ((strip.difference(c["rect"]), top), (strip.intersection(c["rect"]), c["z0"])):   # beside it; under its sill
            _add(out, "wall", _half(g, pl, level, False), level, z1, storey, fid)
            _add_sloped(out, "wall", _half(_half(g, pl, level, True), pl, z1, False), pl, z1, storey, fid)
        for g, zb, zu in c["fill"]:   # what a round opening leaves standing under its curve (none over the head)
            if not c.get("head") or isinstance(zb, (int, float)):
                _add_sloped(out, "wall", strip.intersection(g), zb, zu, storey, fid)


def _below(g, pl, z):
    """The part of `g` where the plane pl is below z (a level or a plane)."""
    if isinstance(z, (int, float)):
        return _half(g, pl, z, False)
    return _half(g, tuple(a - b for a, b in zip(pl, z)), 0.0, False)


def _behind(surf, strip_of, foot, n, z):
    """Behind a dormer's front, in the strip `strip_of(deep)` that runs back from `foot` (a point on the front) along n:
    where the roof is lower than z (a level or a plane), back until the roof first reaches z (past the ridge the roof is
    low again, and that is not this dormer); DORMER_DEEP deep where it never does (the dormer looks along the slope).
    -> [(piece, the roof's plane there)]"""
    (fx, fy), (nx, ny) = foot, n
    low = [(_below(strip_of(DORMER_RUN).intersection(region), pl, z), pl) for region, pl in surf.regions]
    near = [g for g in _parts(unary_union([g for g, _ in low if g is not None and not g.is_empty]))
            if g.intersects(Point(fx, fy).buffer(CUT_HALF_DEPTH + 0.3))]
    reach = unary_union(near) if near else Polygon()
    if not reach.is_empty:
        far = max((x - fx) * nx + (y - fy) * ny for g in _parts(reach) for x, y in g.exterior.coords) + 0.02
        px, py = fx + nx * far, fy + ny * far
        if not _zv(z, px, py) - 0.05 <= surf.z(px, py) < math.inf:
            reach = reach.intersection(strip_of(DORMER_DEEP))
    return [(g.intersection(reach) if g is not None and not g.is_empty else Polygon(), pl) for g, pl in low]


def _dissolve(out, pick):
    """Picked prisms of one class between the same levels (or planes) that overlap in plan become one prism, under the
    earlier one's id. Dormers of windows close together overlap; two solids in one place render black, each in the
    other's shadow."""
    def key(q):
        return (q["cls"], round(q["z0"], 4), round(q["z1"], 4),
                tuple(round(v, 6) for v in q.get("z0_plane") or ()), tuple(round(v, 6) for v in q.get("z1_plane") or ()))
    kept = []
    for q in [q for q in out if pick(q)]:
        k = key(q)
        while True:
            hit = next((o for o in kept if key(o) == k and o["polygon"].intersection(q["polygon"]).area > 1e-6), None)
            if hit is None:
                break
            kept.remove(hit)
            out.remove(q)                    # q goes into the earlier prism, which is then tried against the rest
            hit["polygon"] = orient(_biggest(hit["polygon"].union(q["polygon"]).buffer(0)))
            q = hit
        kept.append(q)


def _dormer_parts(out, dormers, walls, surf, fp, storey, level):
    """The two cheeks (up from the roof's underside to the dormer's top, back until the roof reaches it) and the flat roof
    slab over front and cheeks. The front is built with the walls (`_under_roof`), or on the roof slope (`_slope_front`).
    A dormer in the slope takes its window's form: as wide as the window, no overhang; under a curved or pointed head
    (`head`) the cheeks end at the springing line and the roof follows the head, each piece running back level until the
    roof closes it (a gable over a pointed window). -> each dormer's plan (front, cheeks, roof), where the roof is left open."""
    res = []
    for dm in dormers:
        (mx, my), (dx, dy), (nx, ny), top, k = dm["mid"], dm["d"], dm["n"], dm["top"], dm["k"]
        head = dm["cut"].get("head") if dm["slope"] else None
        if dm["slope"]:
            _slope_front(out, dm, surf, level, storey)
        plan = [dm["ext"] if dm["slope"] else walls.intersection(dm["ext"])]
        zc = min(z for _, z in head) if head else top       # the cheeks' top: the springing line under a curved head
        for sgn, side in ((-1, "l"), (1, "r")):
            off = sgn * (dm["w"] / 2 - DORMER_CHEEK / 2)
            fx, fy = mx + dx * off, my + dy * off           # the cheek's foot on the wall's centre line

            def strip_of(deep, fx=fx, fy=fy):
                run = CUT_HALF_DEPTH + deep / 2
                return _rect((fx + nx * run, fy + ny * run), (nx, ny), deep / 2, DORMER_CHEEK / 2).intersection(fp)

            for piece, pl in _behind(surf, strip_of, (fx, fy), (nx, ny), zc):
                # a dormer in the slope is part of the roof: its cheeks are roof, not walls a plan would draw
                _add_sloped(out, "roof" if dm["slope"] else "wall", piece, _lower(pl, surf.gap), zc, storey, f"{storey}:dormer{k}:cheek_{side}")
                plan.append(piece)
        if head:
            for (sa, za), (sb, zb) in zip(head, head[1:]):
                if sb - sa < 1e-6:
                    continue
                pl, sm = _plane(sa, za, sb, zb, (mx, my), (dx, dy)), (sa + sb) / 2
                fx, fy = mx + dx * sm, my + dy * sm

                def strip_of(deep, fx=fx, fy=fy, half=(sb - sa) / 2):   # from behind the window's frame back
                    a, b = FRAME_HALF_DEPTH, CUT_HALF_DEPTH + deep
                    return _rect((fx + nx * (a + b) / 2, fy + ny * (a + b) / 2), (nx, ny), (b - a) / 2, half).intersection(fp)

                for piece, _ in _behind(surf, strip_of, (fx, fy), (nx, ny), pl):   # its top on the head, the ridge at the apex
                    _add_sloped(out, "roof", piece, _lower(pl, DORMER_ROOF), pl, storey,
                                f"{storey}:dormer{k}:roof_{'l' if sm < 0 else 'r'}")
                    plan.append(piece)
            res.append(unary_union([g for g in plan if not g.is_empty]))
            continue
        hull = unary_union(plan).convex_hull
        lid = hull if dm["slope"] else hull.buffer(DORMER_OVERHANG, join_style=2)
        _add(out, "roof", lid, top, top + DORMER_ROOF, storey, f"{storey}:dormer{k}:roof")
        res.append(hull)
    return res


def _partial(st):
    """A stair that climbs from `base` to `top` and not one whole storey (outside steps)."""
    return st.get("base") is not None and st.get("top") is not None and st["top"] > st["base"]


def _stair(out, poly, st, level, rise_total, storey, k, notes, closed=False):
    """Steps from `level` up by `rise_total` in the stair's box (its outline turned so that `up` runs along x).
    Outside steps (`closed`) are one straight solid run whose last step reaches `level + rise_total`. A whole-storey
    stair stops one step short (the floor above is its last step) and is built by its `form` as slabs STAIR_WAIST
    thick, open below: `straight` one flight; `u` two flights side by side with a half landing at the far end, the
    first on the `first` half; `l` one flight, a quarter landing in the far corner, a second flight to the `first`
    side. Any other form is built straight, with a note."""
    if poly.is_empty:
        return
    mrr = poly.minimum_rotated_rectangle
    cs = list(mrr.exterior.coords)[:4]
    e1 = (cs[1][0] - cs[0][0], cs[1][1] - cs[0][1])
    e2 = (cs[2][0] - cs[1][0], cs[2][1] - cs[1][1])
    up = st.get("up")
    d = up if up and math.hypot(*up) > 0 else (e1 if math.hypot(*e1) >= math.hypot(*e2) else e2)
    ang = math.degrees(math.atan2(d[1], d[0]))
    c = mrr.centroid
    r = affinity.rotate(poly, -ang, origin=c)
    x0, y0, x1, y1 = r.bounds
    n = max(3, int(round(rise_total / STEP_RISE)))
    rise = rise_total / n
    sid = f"{storey}:stair{k}"

    def put(bx, top, z0):
        _add(out, "stair", affinity.rotate(r.intersection(bx), ang, origin=c), z0, top, storey, sid)

    if closed:   # outside steps: solid, as drawn from base to top
        for i in range(n):
            put(box(x0 + (x1 - x0) * i / n, y0 - 1, x0 + (x1 - x0) * (i + 1) / n, y1 + 1), level + (i + 1) * rise_total / n, level)
        return

    def flight(a, b, wa, wb, first_step, count, along_y=False):
        """`count` steps from a to b along x (along y with `along_y`; b < a runs back), wa..wb wide, the first one
        `first_step` risers up. Each step is a slab from STAIR_WAIST under its tread's front edge to its top."""
        for j in range(count):
            u0, u1 = a + (b - a) * j / count, a + (b - a) * (j + 1) / count
            top = level + (first_step + j) * rise
            bx = box(wa, min(u0, u1), wb, max(u0, u1)) if along_y else box(min(u0, u1), wa, max(u0, u1), wb)
            put(bx, top, max(level, top - rise - STAIR_WAIST))

    def landing(bx, step):
        top = level + step * rise
        put(bx, top, max(level, top - STAIR_WAIST))

    form = st.get("form") or "straight"
    if form not in ("straight", "u", "l"):
        notes.append(f"stair form {form} built as one straight flight: {sid}")
        form = "straight"
    left = st.get("first") == "left"
    L, W = x1 - x0, y1 - y0
    if form == "straight":
        flight(x0, x1, y0, y1, 1, n - 1)
        return
    if form == "u":
        fw = (W - STAIR_WELL) / 2
        deep = min(fw, L / 3)
        run1 = run2 = L - deep
    else:
        fw = deep = min(L, W) / 2
        run1, run2 = L - fw, W - fw
    h = 1 + int(round((n - 2) * run1 / (run1 + run2)))   # the landing's riser: the steps share the two runs
    lo, hi = (y0, y0 + fw), (y1 - fw, y1)                # the right and the left half, seen going up along x
    if form == "u":
        one, two = (hi, lo) if left else (lo, hi)
        flight(x0, x1 - deep, *one, 1, h - 1)
        landing(box(x1 - deep, y0, x1, y1), h)
        flight(x1 - deep, x0, *two, h + 1, n - 1 - h)
    else:   # l: the first flight runs on the side away from the turn; the second runs to the turn's side
        one = lo if left else hi
        flight(x0, x1 - fw, *one, 1, h - 1)
        landing(box(x1 - fw, one[0], x1, one[1]), h)
        a, b = (y0 + fw, y1) if left else (y1 - fw, y0)
        flight(a, b, x1 - fw, x1, h + 1, n - 1 - h, along_y=True)


def _balcony(out, poly, fp, b, level, storey, k, below=None, ground=False):
    # no floor where the storey below is itself solid (a terrace over a lower flat): it would overlap its roof slab
    floor = poly.difference(fp)
    _add(out, "balcony", floor if below is None else floor.difference(below.buffer(0.01)), level - 0.15, level, storey, f"{storey}:balcony{k}")
    kind = b.get("railing") or (None if ground else "solid")   # a terrace on the ground has no parapet unless one is drawn
    if kind in (None, "none"):
        return
    top = level + (b.get("railing_height") or GUARD)
    away = fp.buffer(0.02)                                           # the building's wall side has no railing
    rid = f"{storey}:railing{k}"
    if kind == "solid":
        _add(out, "railing", poly.difference(poly.buffer(-0.06)).difference(away), level, top, storey, rid)
        return
    _add(out, "railing", poly.difference(poly.buffer(-0.05)).difference(away), top - RAIL_H, top, storey, rid)  # top rail
    if kind == "glass":
        _add(out, "glass", poly.difference(poly.buffer(-0.02)).difference(away), level, top - RAIL_H, storey, rid)
    else:  # bars and balusters: posts one every BAR_GAP along the edge, the end ones at the corners of each run
        line = poly.buffer(-0.03).exterior.difference(fp.buffer(0.06))
        for run in (line.geoms if hasattr(line, "geoms") else [line]):
            n = max(1, round(run.length / BAR_GAP))
            for i in range(n + 1):
                q = run.interpolate(run.length * i / n)
                _add(out, "railing", box(q.x - BAR_SIZE / 2, q.y - BAR_SIZE / 2, q.x + BAR_SIZE / 2, q.y + BAR_SIZE / 2),
                     level, top - RAIL_H, storey, rid)


@dataclass
class RoofSurface:
    """What a pitched roof is: its mesh, and its top as slope regions (a plan polygon and the plane (c0, cx, cy) over it).
    A roof of planes (form "planes") has no mesh; its regions do not overlap, `flats` are (polygon, the underside of a tower
    or flat roof), `covers` is what the planes and those flats cover."""
    form: str
    zb: float                 # where the roof starts (the eaves line when the brief has one)
    verts: list
    faces: list
    inferred: bool
    regions: list = field(default_factory=list)
    flats: list | None = None
    covers: object = None
    gap: float = IN_ROOF_GAP   # the underside, where the walls of a storey in the roof end: this far under the top (ROOF_SLAB)
    note: str | None = None    # a line for the model's notes (a mansard whose break cannot be used, built as a hip)
    near: list = field(default_factory=list)   # a roof of planes: (the band of a cut-in terrace beside a plane, that plane)

    @property
    def under_regions(self):
        """`regions` with each plane lowered to the underside."""
        return [(g, _lower(pl, self.gap)) for g, pl in self.regions]

    @property
    def under_near(self):
        return [(g, _lower(pl, self.gap)) for g, pl in self.near]

    def under(self, x, y):
        return self.z(x, y) - self.gap

    def plane_at(self, x, y):
        """The slope at a plan point (the nearest one, for a point just outside). A roof of planes: the highest plane over
        the point, else the one beside it in a cut-in terrace (`near`); neither: None."""
        p = Point(x, y)
        if self.form == "planes":
            over = [pl for g, pl in self.regions if g.distance(p) < 1e-6] or [pl for g, pl in self.near if g.distance(p) < 1e-6]
            return max(over, key=lambda pl: _zv(pl, x, y)) if over else None
        return min(self.regions, key=lambda r: r[0].distance(p))[1]

    def z(self, x, y):
        """the roof's height at a plan point; a roof of planes with no plane there: no roof (infinity)."""
        pl = self.plane_at(x, y)
        return _zv(pl, x, y) if pl is not None else math.inf


def _regions(verts, faces):
    """The faces that face upward, each as (plan polygon, plane)."""
    res = []
    for f in faces:
        q = [verts[i] for i in f]
        n = [0.0, 0.0, 0.0]
        for i in range(len(q)):  # Newell normal
            u, v = q[i], q[(i + 1) % len(q)]
            n[0] += (u[1] - v[1]) * (u[2] + v[2])
            n[1] += (u[2] - v[2]) * (u[0] + v[0])
            n[2] += (u[0] - v[0]) * (u[1] + v[1])
        if n[2] > 1e-3 * math.hypot(*n):
            res.append((Polygon([(x, y) for x, y, _ in q]), ((n[0] * q[0][0] + n[1] * q[0][1] + n[2] * q[0][2]) / n[2], -n[0] / n[2], -n[1] / n[2])))
    return res


def plane_levels(p, roof, ceil, run):
    """(low, slope, None) of a roof plane whose extent along its fall is `run` (m), or (None, None, why). With s the tangent of
    its pitch (its own, the roof's, DEFAULT_PITCH): low and high: their slope; high and its own pitch: low = high - s run;
    low only: s; neither: low = the eaves (else `ceil`), s; high only: low = the eaves when they are EAVES_BELOW_HIGH below it
    (the slope from the two), else high - s run."""
    low, high, own = p.get("low"), p.get("high"), p.get("pitch")
    s = math.tan(math.radians(next(v for v in (own, roof.get("pitch"), DEFAULT_PITCH) if v is not None)))
    eaves = roof.get("eaves")
    if run <= 1e-9:
        return None, None, "no run along its fall"
    if low is not None and high is not None:
        slope = (high - low) / run
    elif high is not None and own is None and eaves is not None and eaves <= high - EAVES_BELOW_HIGH:
        low, slope = eaves, (high - eaves) / run
    elif high is not None:
        low, slope = high - s * run, s
    else:
        low, slope = (low if low is not None else eaves if eaves is not None else ceil), s
    if slope <= 0:
        return None, None, f"low {round(low, 2)} is not below high {round(low + slope * run, 2)}"
    if math.degrees(math.atan(slope)) > STEEPEST:
        return None, None, f"steeper than {STEEPEST:.0f} degrees ({math.degrees(math.atan(slope)):.0f})"
    return low, slope, None


def roof_planes(roof, P, ceil):
    """The roof's planes as (id, plan polygon in metres, top pieces [(polygon, plane (c0, cx, cy) or a level)], low, high);
    a plane `plane_levels` refuses is left out. `P` maps the planes' plan points (a shift and a scale: `fall` keeps its
    direction). Over a plane z = low + slope * (t_low - t(x, y)), t(q) = q . fall, t_low the largest t over it (its lowest
    edge). A plane without `high` is flat at the roof's `top` where it would rise above it."""
    res = []
    for p in roof.get("planes") or []:
        g = _biggest(Polygon([P(q) for q in p["outline"]]).buffer(0))
        n = math.hypot(*p["fall"])
        if g.is_empty or g.area < 1e-4 or n < 1e-9:
            continue
        f = (p["fall"][0] / n, p["fall"][1] / n)
        ts = [x * f[0] + y * f[1] for x, y in g.exterior.coords]
        t_low, run = max(ts), max(ts) - min(ts)
        low, slope, why = plane_levels(p, roof, ceil, run)
        if why:
            continue
        plane = (low + slope * t_low, -slope * f[0], -slope * f[1])
        cap = roof.get("top") if p.get("high") is None else None
        pieces = [(g, plane)] if cap is None else [(_half(g, plane, cap, False), plane), (_half(g, plane, cap, True), cap)]
        high = low + slope * run if cap is None else min(low + slope * run, cap)
        res.append((p["id"], g, [(q, pl) for q, pl in pieces if not q.is_empty], low, high))
    return res


def roof_flats(roof, P, ceil):
    """The roof's towers and flat roofs as (id, kind, plan polygon in metres, underside, level); a tower stands from the top
    storey's ceiling `ceil` (or the eaves when they are lower), a flat roof is a slab under its level. Terraces build nothing."""
    res = []
    eaves = roof.get("eaves")
    for f in roof.get("flats") or []:
        g = _biggest(Polygon([P(q) for q in f["outline"]]).buffer(0))
        if f["kind"] == "terrace" or g.is_empty or g.area < 1e-4:
            continue
        if f["kind"] == "tower":
            base = min(ceil, eaves) if eaves is not None else ceil
        else:
            base = f["level"] - PLANE_THICK
        res.append((f["id"], f["kind"], g, base, f["level"]))
    return res


def _cut_in(roof, P, ceil, kinds=("terrace",)):
    """The plan of the roof plan's flats (of these kinds) that lie TERRACE_CUT or more below the top storey's ceiling: cut
    into the roof, open to the sky."""
    cut = [_biggest(Polygon([P(q) for q in f["outline"]]).buffer(0)) for f in roof.get("flats") or []
           if f["kind"] in kinds and f.get("level") is not None and f["level"] < ceil - TERRACE_CUT]
    return unary_union(cut) if cut else Polygon()


def _planes_surface(roof, fp, ceil, P, sky=None):
    """`sky`: the plan looks' voids, cut into the planes as the roof plan's terraces are."""
    planes, flats = roof_planes(roof, P, ceil), roof_flats(roof, P, ceil)
    regions, taken = [], Polygon() if sky is None else sky
    for _, _, pieces, _, _ in planes:           # each point of the plan under one plane: the first one the reader wrote
        for q, pl in pieces:
            for r in _parts(q.difference(taken)):   # a void can cut a plane in two
                if r.area > 1e-6:
                    regions.append((r, pl if isinstance(pl, tuple) else (pl, 0.0, 0.0)))
            taken = taken.union(q)
    lows = [low for _, g, _, low, _ in planes if g.intersection(fp).area > 0.01]
    covers = unary_union([g for _, g, _, _, _ in planes] + [g for _, _, g, _, _ in flats])
    # a terrace cut into the roof is open (no ceiling); its walls end under the slope beside them, the nearest first
    cut_in = _cut_in(roof, P, ceil).difference(covers)
    cut_in = cut_in if sky is None else cut_in.union(sky)
    near, left = [], cut_in
    for step in (1, 2, 3):
        for r, pl in regions:
            band = unary_union(_parts(r.buffer(NEAR_PLANE * step / 3, join_style=2).intersection(left)))
            if band.area > 1e-6:
                near.append((band, pl))
                left = unary_union(_parts(left.difference(band)))
    return RoofSurface("planes", min(lows) if lows else ceil, [], [], False, regions,
                       [(g, base) for _, _, g, base, _ in flats], covers.union(cut_in), ROOF_SLAB, near=near)


def _plane_roof(m, roof, P, ceil, storey, in_roof=(), holes=None, wells=None, sky=None):
    """Each plane a slab ROOF_SLAB thick under its surface (`roof:plane:<id>`; flat under a cap at the roof's top), open
    over the dormers (`holes`); the outer walls under the planes rise to their underside (`_gables`); a tower as a ring of
    walls OUTER_WALL thick (a stair inside) with a roof slab on top; a flat roof as a slab under its level, open over the
    light wells (`wells`). -> the planes' surface (None without a plane)."""
    built = roof_planes(roof, P, ceil)
    for pid, _, pieces, _, _ in built:
        for q, top in pieces:
            _add_sloped(m.prisms, "roof", q.difference(holes) if holes is not None else q, _lower(top, ROOF_SLAB), top,
                        storey, f"roof:plane:{pid}")
    surf = _planes_surface(roof, m.storeys[-1]["footprint"], ceil, P, sky) if built else None
    if surf is not None:
        _gables(m, surf, in_roof)
    left = [p["id"] for p in roof.get("planes") or []]
    left = [i for i in left if i not in {b[0] for b in built}]
    if left:
        m.notes.append("roof planes left out (no area or bad levels): " + ", ".join(left))
    for fid, kind, g, base, level in roof_flats(roof, P, ceil):
        if kind == "tower":
            _add(m.prisms, "wall", g.difference(g.buffer(-OUTER_WALL, join_style=2)), base, level - PLANE_THICK, storey, f"roof:tower:{fid}")
        _add(m.prisms, "roof", g if wells is None or kind == "tower" else g.difference(wells), max(base, level - PLANE_THICK),
             level, storey, f"roof:{kind}:{fid}")
    return surf


def _gables(m, surf, in_roof, sky=None):
    """Gable and knee walls: under each part of the roof (of planes, or the slopes of a roof of one form), the outer wall ring (OUTER_WALL wide) of the highest
    storey whose top is not above the part's highest point rises from that top (the top of its ceiling slab; a storey in
    the roof: of its walls) to the planes' underside, where that is GABLE_MIN above it (`<storey>:gable`). Not inside a
    higher storey that reaches into the part: its own walls stand there (a lower wing's roof closes against them). A
    mansard over a storey in the roof: the ring of the storey below outside that storey's rectangle rises too (beside an
    attic that stands on a gable end, the end wall of the storey below closes the rest of the gable)."""
    def top(s):
        return s["z1"] if s["name"] in in_roof else s["z1"] + SLAB   # a storey in the roof has no ceiling under the planes

    for region, under in surf.under_regions:
        high = max(_zv(under, x, y) for x, y in region.exterior.coords) + surf.gap
        under_it = [s for s in m.storeys if s["level"] < high and s["footprint"].intersection(region).area > 0.01]
        fit = sorted((s for s in under_it if top(s) <= high), key=lambda s: -s["level"])
        for k, s in enumerate(fit):
            if k > 0 and (surf.form != "mansard" or fit[k - 1]["name"] not in in_roof):   # the roof stands on the storey above
                break
            fp, z = s["footprint"], top(s)
            ring = fp.difference(fp.buffer(-OUTER_WALL, join_style=2)).intersection(region)
            above = [q["footprint"] for q in under_it if q["level"] > s["level"]]
            if k > 0:   # a lower storey: only outside the rectangles of the fit storeys above it, no slivers
                ring = ring.difference(unary_union([q["footprint"].minimum_rotated_rectangle for q in fit[:k]]))
                ring = ring.intersection(ring.buffer(-GABLE_MIN, join_style=2).buffer(GABLE_MIN, join_style=2))
            if above:
                ring = ring.difference(unary_union(above))
            if sky is not None:   # no gable wall stands over a void (the plan looks'): the roof is open there
                ring = ring.difference(sky)
            _add_sloped(m.prisms, "wall", _half(ring, under, z + GABLE_MIN, True), z, under, s["name"], f"{s['name']}:gable")


def roof_surface(roof, fp, zb, below=None, P=None, attic=None, sky=None):
    """The pitched roof over `fp` starting at level `zb` (the top of the top storey), or None for a flat or terrace roof.
    The one place that turns the brief's roof into numbers: `_roof` builds its mesh from this, and the walls of a storey
    inside the roof are cut under its slopes. A roof with `planes` (and `P`, the map of their plan points): the surface of
    the planes; its `zb` is the lowest start of a plane over `fp`. `attic`: the footprint of the top storey inside a mansard
    that sits on the storey below; an end of the ridge where it stands on the edge of `fp` is a gable (`_gable_ends`). `sky`:
    the plan looks' voids, open in a roof of planes as its terraces are (a roof of one form is cut by `_roof`'s holes)."""
    if (roof or {}).get("planes") and P is not None:
        return _planes_surface(roof, fp, zb, P, sky)
    form = (roof or {}).get("form", "flat")
    if form in ("flat", "terrace"):
        return None
    inferred = roof.get("pitch") is None
    mrr = fp.minimum_rotated_rectangle
    cs = list(mrr.exterior.coords)[:4]
    e1 = (cs[1][0] - cs[0][0], cs[1][1] - cs[0][1])
    e2 = (cs[2][0] - cs[1][0], cs[2][1] - cs[1][1])
    axes = [(e1, math.hypot(*e1)), (e2, math.hypot(*e2))]
    pick = max(axes, key=lambda t: t[1])
    if roof.get("ridge") in ("x", "y"):
        want = (1, 0) if roof["ridge"] == "x" else (0, 1)
        pick = max(axes, key=lambda t: abs(t[0][0] * want[0] + t[0][1] * want[1]) / (t[1] or 1))
    a = (pick[0][0] / pick[1], pick[0][1] / pick[1])  # ridge axis
    b = (-a[1], a[0])                                 # across
    c = mrr.centroid
    ov = roof["overhang"] if roof.get("overhang") is not None else 0.5
    if roof.get("eaves") is not None:
        zb = roof["eaves"]                            # the roof starts at the eaves line the elevations mark
    pitch = roof["pitch"] if roof.get("pitch") is not None else (10.0 if form == "shed" else 30.0)
    la0 = max(abs((q[0] - c.x) * a[0] + (q[1] - c.y) * a[1]) for q in cs)
    wb0 = max(abs((q[0] - c.x) * b[0] + (q[1] - c.y) * b[1]) for q in cs)
    # gable, shed and barrel: the overhang is the eaves (across the ridge); the ridge ends project a little, or as the brief says
    end = roof["end_overhang"] if roof.get("end_overhang") is not None else min(ov, END_OVERHANG)
    la = la0 + (ov if form in ("hip", "mansard") else end)
    wb = wb0 + ov
    lg = la0 + end   # a mansard's gable end
    if below is not None:  # never past the storey below, grown by ROOF_REACH
        ext = []
        for ax in (a, b):
            d = [(q[0] - c.x) * ax[0] + (q[1] - c.y) * ax[1] for q in below.buffer(ROOF_REACH, join_style=2).exterior.coords]
            ext.append(min(max(d), -min(d)))
        la, wb, lg = max(min(la, ext[0]), la0), max(min(wb, ext[1]), wb0), max(min(lg, ext[0]), la0)
    t = math.tan(math.radians(pitch))
    f = 0.2  # fascia height
    top = roof.get("top")
    note = None
    if form == "mansard":
        why = _mansard_why(roof, zb, la, wb)
        if why is not None:   # built as a hip; a word in the notes when the break was given but cannot be used
            if roof.get("break") is not None or roof.get("break_in") is not None:
                note = f"mansard built as a hip: {why}"
            form = "hip"
        elif top is not None:
            inferred = False
    if top is not None and form != "mansard":  # the roof never rises above `top`: lower the pitch (or the arc) so that its highest point sits there
        avail = max(top - zb - f, 0.05)
        run = {"gable": wb, "shed": 2 * wb, "hip": min(wb, la)}.get(form)
        if run:
            t = avail / run if roof.get("pitch") is None else min(t, avail / run)
            inferred = False
        elif roof.get("eaves") is not None:            # eaves and top both read off the level marks: they are the arc's rise
            roof = {**roof, "rise": avail}
        elif roof.get("rise") is None or roof["rise"] > avail:
            roof = {**roof, "rise": min(roof.get("rise") or 0.4 * wb, avail)}

    def V(sa, sb, z):
        return [c.x + a[0] * sa + b[0] * sb, c.y + a[1] * sa + b[1] * sb, z]

    if form in ("gable", "shed", "barrel"):  # a profile across, extruded along the ridge axis
        if form == "gable":
            prof = [(-wb, 0), (wb, 0), (wb, f), (0, f + wb * t), (-wb, f)]
        elif form == "shed":
            prof = [(-wb, 0), (wb, 0), (wb, f + 2 * wb * t), (-wb, f)]
        else:
            rise = roof.get("rise") or 0.4 * wb
            inferred = roof.get("rise") is None
            r = (wb * wb + rise * rise) / (2 * rise)
            th = math.asin(min(wb / r, 1.0)) if rise <= wb else math.pi - math.asin(wb / r)
            arc = [(r * math.sin(-th + 2 * th * j / BARREL_SEGMENTS),
                    f + rise - r + r * math.cos(-th + 2 * th * j / BARREL_SEGMENTS)) for j in range(BARREL_SEGMENTS + 1)]
            prof = [(-wb, 0), (wb, 0)] + [(pb, pz) for pb, pz in reversed(arc)]  # arc from +b to -b
        k = len(prof)
        verts = [V(s, pb, zb + pz) for s in (-la, la) for pb, pz in prof]
        faces = [list(range(k)), list(range(k, 2 * k))]
        faces += [[i, (i + 1) % k, k + (i + 1) % k, k + i] for i in range(k)]
    else:  # hip: a fascia ring, then the hip; mansard: the steep lower slopes up to the break ring, then the hip on that ring
        bi, zr = (roof["break_in"], roof["break"]) if form == "mansard" else (0.0, zb + f)
        # a mansard over an attic whose walls stand on an end facade: that end is a gable, the profile runs straight to it
        gab = _gable_ends(fp, attic, c, a, b, la0, wb0) if form == "mansard" and attic is not None else (False, False)
        e0, e1 = [lg if g else la for g in gab]                   # the eaves' ends along the ridge (- end, + end)
        r0, r1 = [lg if g else la - bi for g in gab]              # the ring's ends: at a gable end the same as the eaves'
        A, B = (r0 + r1) / 2, wb - bi                             # the ring the hip stands on, half sizes along and across the ridge
        q0, q1 = [lg if g else r - B for g, r in zip(gab, (r0, r1))]   # the ridge's ends
        zh = top if form == "mansard" and top is not None else zr + (B if any(gab) else min(A, B)) * t   # the ridge
        verts = [V(sa, sb, zb) for sa, sb in ((-e0, -wb), (e1, -wb), (e1, wb), (-e0, wb))]
        verts += [V(sa, sb, zr) for sa, sb in ((-r0, -B), (r1, -B), (r1, B), (-r0, B))]
        faces = [[0, 1, 2, 3]] + [[i, (i + 1) % 4, 4 + (i + 1) % 4, 4 + i] for i in range(4)]
        if form == "mansard" and not any(gab) and B - A > 1e-6:   # a ring wider than long: the ridge runs across
            verts += [V(0, A - B, zh), V(0, B - A, zh)]
            faces += [[4, 5, 8], [5, 6, 9, 8], [6, 7, 9], [7, 4, 8, 9]]
        elif q0 + q1 > 1e-6:                                      # a ridge along the axis; at a gable end the faces stand upright
            verts += [V(-q0, 0, zh), V(q1, 0, zh)]
            faces += [[4, 5, 9, 8], [6, 7, 8, 9], [5, 6, 9], [7, 4, 8]]
        else:
            verts += [V(0, 0, zh)]
            faces += [[4, 5, 8], [5, 6, 8], [6, 7, 8], [7, 4, 8]]
    faces = _outward(verts, faces)
    return RoofSurface(form, zb, verts, faces, inferred, _regions(verts, faces), gap=ROOF_SLAB, note=note)


def _gable_ends(fp, attic, c, a, b, la0, wb0):
    """(- end, + end) along the ridge axis `a` from `c`: does the attic's footprint reach the edge of `fp` at that end
    (within END_REACH, over END_SHARE of the edge's length)? Its own wall stands on that facade: no steep slope there."""
    res = []
    for s in (-la0, la0):
        line = LineString([(c.x + a[0] * s + b[0] * w, c.y + a[1] * s + b[1] * w) for w in (-wb0, wb0)])
        edge = line.intersection(fp.buffer(END_REACH, join_style=2)).length
        res.append(edge > 0 and line.intersection(attic.buffer(END_REACH, join_style=2)).length >= END_SHARE * edge)
    return tuple(res)


def _mansard_why(roof, zb, la, wb):
    """Why the mansard cannot be built from its break (level `break`, `break_in` inside the eaves edge), or None. `zb`: the
    eaves; la, wb: the half sizes of the roof's rectangle."""
    k, bi, top = roof.get("break"), roof.get("break_in"), roof.get("top")
    if k is None or bi is None:
        return "no break" if k is None else "no break_in"
    if k <= zb + 1e-6:
        return f"break {k} is not above the eaves {round(zb, 2)}"
    if top is not None and k >= top - 1e-6:
        return f"break {k} is not below the top {top}"
    if bi <= 1e-6 or bi >= min(la, wb) - 1e-3:
        return f"break_in {bi} leaves no ring inside the eaves (half width {round(min(la, wb), 2)})"
    return None


def _roof(out, roof, fp, zb, storey, below=None, surf=None, holes=None, slab_over=None, wells=None):
    """A flat or terrace roof: a deck, open over the light wells (`wells`), and a parapet (-> None). A pitched roof: over `fp` each slope region of its surface
    is a slab ROOF_SLAB thick under its top (`roof:<form>`), open over the dormers (`holes`); past `fp` the overhang is
    closed down to the eaves, as the drawings box their eaves (-> the surface)."""
    roof = roof or {"form": "flat"}
    surf = surf or roof_surface(roof, fp, zb, below)
    if surf is None:
        par = roof.get("parapet")
        par = par if par is not None else (1.0 if roof.get("form") == "terrace" else 0.5)
        _add(out, "roof", fp if wells is None else fp.difference(wells), zb, zb + 0.10, storey, "roof:deck", roof.get("parapet") is None)
        if par > 0.10:
            _add(out, "wall", fp.difference(fp.buffer(-0.2, join_style=2)), zb + 0.10, zb + par, storey, "roof:parapet")
        return None
    rid = f"roof:{surf.form}"
    eaves = fp.buffer(max(roof.get("overhang") or 0.0, EAVES_BOX) + 0.1, join_style=2)   # only a real overhang is boxed
    for g, top in surf.regions:
        g, low = g.difference(holes) if holes is not None else g, _lower(top, ROOF_SLAB)
        boxed = g.difference(fp)
        far = boxed.difference(eaves)   # where the roof flies far past the walls (over a terrace of the storey below): a slab too
        if slab_over is not None:       # and over the top storey's own terraces
            far = far.union(boxed.intersection(slab_over))
        inside = g.intersection(fp)     # over the rooms: a slab
        if far.area > 1e-6:
            inside, boxed = inside.union(far), boxed.difference(far)
        _add_sloped(out, "roof", _half(inside, low, surf.zb, True), low, top, storey, rid, surf.inferred)
        _add_sloped(out, "roof", _half(inside, low, surf.zb, False), surf.zb, top, storey, rid, surf.inferred)   # never below the eaves
        _add_sloped(out, "roof", boxed, surf.zb, top, storey, rid, surf.inferred)   # the overhang: boxed down to the eaves
    return surf


def _seat(m, poly, z0, id_):
    """A gable or hip part that starts a little above the storey it roofs would float over a dark slot: that storey's outer
    wall ring under the part rises to the part's base (at most EXTRA_SEAT; not where a higher storey stands)."""
    under = [s for s in m.storeys if s["z1"] + SLAB <= z0 + 1e-6 and s["footprint"].intersection(poly).area > 0.5]
    if not under:
        return
    s = max(under, key=lambda q: q["z1"])
    top = s["z1"] + SLAB
    if not 0.02 < z0 - top <= EXTRA_SEAT:
        return
    fp = s["footprint"]
    ring = fp.difference(fp.buffer(-OUTER_WALL, join_style=2)).intersection(poly)
    higher = [q["footprint"] for q in m.storeys if q["level"] > s["level"]]
    _add(m.prisms, "wall", ring.difference(unary_union(higher)) if higher else ring, top, z0, s["name"], f"{s['name']}:seat:{id_}", True)


def _roof_underside(surf, poly):
    """The lowest underside of the pitched roof `surf` over a plan polygon (each slope is a plane: its lowest point over a
    piece is a corner of that piece), or None where no slope lies over it."""
    zs = [min(_zv(pl, px, py) for g in _parts(poly.intersection(r)) for px, py in g.exterior.coords)
          for r, pl in surf.under_regions if poly.intersection(r).area > 1e-6]
    return min(zs) if zs else None


def _under_roof_top(m, x, P, surf):
    """A wall part from a plan (`plan` true) with its top cut at the lowest underside of the roof over its outline; None,
    with a note, when nothing of it is left under the roof."""
    pts = [P(q) for q in x.get("outline") or []]
    poly = _biggest(Polygon(pts).buffer(0)) if len(pts) >= 3 else Polygon()
    z = _roof_underside(surf, poly) if not poly.is_empty else None
    if z is None or z >= x["z1"]:
        return x
    if z <= x["z0"] + 1e-3:
        m.notes.append(f"extra left out: {x['id']}: a part from the plan that lies above the roof's underside ({round(z, 2)})")
        return None
    return {**x, "z1": z}


def _extra(m, x, P):
    """One extra of the brief ("extras": box, gable, lean_to or hip, plan points in the frame the build maps with no
    shift) as prisms of storey "extras". A bad one is left out and a line goes to m.notes."""
    id_, kind, z0, z1 = x["id"], x["kind"], x["z0"], x["z1"]
    pts = [P(q) for q in x["outline"]]
    poly = _biggest(Polygon(pts).buffer(0)) if len(pts) >= 3 else Polygon()
    ax = x.get("axis")
    ax = (ax[0] / math.hypot(*ax), ax[1] / math.hypot(*ax)) if ax and math.hypot(*ax) > 1e-9 else None
    why = ("fewer than 3 outline points" if len(pts) < 3 else "outline has no area" if poly.is_empty or poly.area < 1e-4
           else "z1 is not above z0" if z1 <= z0 else "lean_to without an axis" if kind == "lean_to" and ax is None else None)
    if why:
        m.notes.append(f"extra left out: {id_}: {why}")
        return
    pid, cls = f"extra:{id_}", x.get("cls") or ("wall" if kind == "box" else "roof")
    under = lambda px, py: z0   # the underside at a plan point, for the posts
    if kind == "box":
        _add(m.prisms, cls, poly, z0, z1, "extras", pid)
    elif kind in ("gable", "hip"):
        verts, faces = (_gable if kind == "gable" else _hip)(poly, ax, z0, z1)
        m.prisms.append({"cls": cls, "polygon": None, "z0": z0, "z1": z1, "storey": "extras", "id": pid,
                         "inferred": False, "mesh": {"verts": verts, "faces": _outward(verts, faces)}})
        _seat(m, poly, z0, id_)
    else:
        ts = [px * ax[0] + py * ax[1] for px, py in poly.exterior.coords]
        t0, t1 = min(ts), max(ts)

        def top(px, py):   # z1 at the edge the fall starts from, z0 at the far edge
            f = (px * ax[0] + py * ax[1] - t0) / (t1 - t0) if t1 - t0 > 1e-9 else 0.0
            return z1 - (z1 - z0) * min(max(f, 0.0), 1.0)

        verts, faces = _slab_mesh(poly, top)
        m.prisms.append({"cls": cls, "polygon": None, "z0": z0 - LEAN_THICK, "z1": z1, "storey": "extras", "id": pid,
                         "inferred": False, "mesh": {"verts": verts, "faces": faces}})
        under = lambda px, py: top(px, py) - LEAN_THICK
    h = POST_SIZE / 2
    solid = [p for p in m.prisms if p.get("polygon") is not None and p["cls"] in POST_STANDS_ON and p["storey"] != "extras"]
    for k, q in enumerate(x.get("posts") or []):
        px, py = P(q)
        top_z, spot = under(px, py), Point(px, py).buffer(POST_REACH)
        foot = m.ground_at(px, py)
        base = max([p["z1"] for p in solid if p["z1"] <= top_z - POST_MIN and p["polygon"].intersects(spot)], default=foot)
        _add(m.prisms, "wall", box(px - h, py - h, px + h, py + h), max(base, foot), top_z, "extras", f"{pid}:post{k}")


# ---------------------------------------------------------------- furniture

BACKED = ("sofa", "armchair", "bed", "wardrobe", "cabinet", "tv_unit", "counter")   # kinds that stand with their back to a wall
BOX_TOP = {"wardrobe": 2.20, "cabinet": 0.90, "counter": 0.90, "tv_unit": 0.50, "other": 0.45, "rug": 0.012}   # plain boxes: height
SEAT_TOP, SEAT_BACK_TOP = 0.42, 0.85   # sofa and armchair: the seat, the top of the backrest
CHAIR_SEAT = (0.41, 0.46)              # chair and stool: the seat slab


def _furniture(m, f, P, level, items):
    """One item of the brief's `furniture` as prisms of class furniture (ids `furn:<id>:<part>`) and a footprint in
    m.furniture. A bad one is left out and a line goes to m.notes."""
    id_, kind = f["id"], f["kind"]
    poly = _biggest(Polygon([P(q) for q in f["outline"]]).buffer(0)) if P and len(f["outline"]) >= 3 else Polygon()
    why = ("a storey the brief does not have" if P is None else "fewer than 3 outline points" if len(f["outline"]) < 3
           else "outline has no area" if poly.is_empty or poly.area < 1e-4 else None)
    if why:
        m.notes.append(f"furniture left out: {id_}: {why}")
        return
    rect = list(poly.minimum_rotated_rectangle.exterior.coords)[:4]
    c = poly.minimum_rotated_rectangle.centroid
    edges = [(rect[i], rect[(i + 1) % 4]) for i in range(4)]
    sides = []   # (outward normal, middle of the side, length), the four sides of the rectangle
    for a, b in edges:
        mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        n = math.hypot(mid[0] - c.x, mid[1] - c.y) or 1.0
        sides.append((((mid[0] - c.x) / n, (mid[1] - c.y) / n), mid, math.dist(a, b)))
    long_side = max(sides[0][2], sides[1][2])
    back = f.get("back")
    if back and math.hypot(*back) > 1e-9:
        b = max(sides, key=lambda s: s[0][0] * back[0] + s[0][1] * back[1])[0]
    elif kind in BACKED:   # the long side nearest to the room's boundary
        room = next((r for r in m.rooms if r["id"] == f["room"] and r["storey"] == f["storey"]), None)
        longs = [s for s in sides if s[2] >= long_side - 1e-6]
        b = (min(longs, key=lambda s: room["polygon"].exterior.distance(Point(s[1]))) if room is not None else longs[0])[0]
    elif kind == "chair":   # the side away from the nearest table of its room
        tables = [Polygon([P(q) for q in g["outline"]]).centroid for g in items if g["kind"] in ("table", "coffee_table")
                  and g["storey"] == f["storey"] and g["room"] == f["room"] and len(g["outline"]) >= 3]
        t = min(tables, key=c.distance) if tables else c
        away = (c.x - t.x, c.y - t.y)
        b = max(sides, key=lambda s: s[0][0] * away[0] + s[0][1] * away[1])[0] if math.hypot(*away) > 1e-9 else sides[0][0]
    else:
        b = sides[0][0]
    w = (-b[1], b[0])   # across the piece; b runs to its back
    pts = [((x - c.x) * b[0] + (y - c.y) * b[1], (x - c.x) * w[0] + (y - c.y) * w[1]) for x, y in rect]
    eb, ew = max(s for s, _ in pts) - min(s for s, _ in pts), max(t for _, t in pts) - min(t for _, t in pts)

    def part(name, s0, s1, t0, t1, z0, z1, shape=None):
        """a box [s0, s1] along the back direction, [t0, t1] across, from the middle of the piece; `shape` replaces it"""
        g = shape or Polygon([(c.x + b[0] * s + w[0] * t, c.y + b[1] * s + w[1] * t) for s, t in ((s0, t0), (s1, t0), (s1, t1), (s0, t1))])
        _add(m.prisms, "furniture", g, level + z0, level + z1, f["storey"], f"furn:{id_}:{name}")

    def ellipse(sc):   # the circle (or ellipse) inside the box, scaled by sc
        e = affinity.scale(Point(0, 0).buffer(1.0, 16), eb / 2 * sc, ew / 2 * sc)
        return affinity.translate(affinity.rotate(e, math.atan2(b[1], b[0]), origin=(0, 0), use_radians=True), c.x, c.y)

    def legs(size, inset, z1):
        """four square legs, each `inset` from its corner (less on a small piece)"""
        si, ti = (min(inset, max(0.0, (e - 2 * size) / 2)) for e in (eb, ew))
        for k, (s, t) in enumerate((s, t) for s in (-1, 1) for t in (-1, 1)):
            a, a2, d, d2 = s * (eb / 2 - si), s * (eb / 2 - si - size), t * (ew / 2 - ti), t * (ew / 2 - ti - size)
            part(f"leg{k}", min(a, a2), max(a, a2), min(d, d2), max(d, d2), 0.0, z1)

    h2, w2 = eb / 2, ew / 2
    if kind in ("sofa", "armchair"):
        part("seat", -h2, h2, -w2, w2, 0.0, SEAT_TOP)
        back = h2 - min(0.18, eb)
        part("back", back, h2, -w2, w2, SEAT_TOP, SEAT_BACK_TOP)
        for name, t0, t1 in (("arm_l", -w2, -w2 + min(0.14, ew / 2)), ("arm_r", w2 - min(0.14, ew / 2), w2)):
            part(name, -h2, back, t0, t1, SEAT_TOP, 0.62)       # up to the backrest, not into it: two solids in one place render black
    elif kind in ("chair", "stool"):
        part("seat", -h2, h2, -w2, w2, CHAIR_SEAT[0], CHAIR_SEAT[1], ellipse(1.0) if f.get("round") else None)
        legs(0.04, 0.0, CHAIR_SEAT[0])
        if kind == "chair":
            part("back", h2 - min(0.04, eb), h2, -w2, w2, CHAIR_SEAT[1], 0.90)
    elif kind in ("table", "coffee_table"):
        z0, z1 = (0.71, 0.75) if kind == "table" else (0.36, 0.40)
        part("top", -h2, h2, -w2, w2, z0, z1, ellipse(1.0) if f.get("round") else None)
        if f.get("round"):
            part("leg0", -0.06, 0.06, -0.06, 0.06, 0.0, z0)
        else:
            legs(0.06, 0.06, z0)
    elif kind == "bed":
        part("box", -h2, h2, -w2, w2, 0.0, 0.50)
        part("headboard", h2 - min(0.06, eb), h2, -w2, w2, 0.50, 1.00)
    elif kind == "plant":
        r = min(0.2, min(eb, ew) / 2)
        part("pot", 0, 0, 0, 0, 0.0, 0.40, Point(c.x, c.y).buffer(r, 12))   # the box is not used when a shape is given
        part("leaves", 0, 0, 0, 0, 0.40, 1.30, Point(c.x, c.y).buffer(min(eb, ew) / 2, 12))
    else:   # wardrobe, cabinet, counter, tv_unit, rug, other
        part("box", -h2, h2, -w2, w2, 0.0, BOX_TOP.get(kind, BOX_TOP["other"]))
    top = max((p["z1"] for p in m.prisms if p["id"].startswith(f"furn:{id_}:") and p["storey"] == f["storey"]), default=level)
    m.furniture.append({"id": id_, "kind": kind, "storey": f["storey"], "polygon": poly, "top": top})


def _gable(poly, ax, z0, z1):
    """Ridge roof over the minimum rotated rectangle of `poly`: eaves at z0 on the two sides along the ridge, the
    ridge at z1 through the middle; the ridge runs along `ax` (the nearer side direction), else the longer side."""
    c = list(poly.minimum_rotated_rectangle.exterior.coords)[:4]
    if len(c) < 4:
        c = list(poly.envelope.exterior.coords)[:4]
    e = [(c[(i + 1) % 4][0] - c[i][0], c[(i + 1) % 4][1] - c[i][1]) for i in range(2)]
    n = [math.hypot(*d) for d in e]
    k = max((0, 1), key=lambda i: abs(e[i][0] * ax[0] + e[i][1] * ax[1]) / n[i]) if ax else (0 if n[0] >= n[1] else 1)
    p = [c[(k + i) % 4] for i in range(4)]   # p0 -> p1 runs along the ridge
    mid = lambda a, b: ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    r0, r1 = mid(p[0], p[3]), mid(p[1], p[2])
    verts = [[a[0], a[1], z0] for a in p] + [[r0[0], r0[1], z1], [r1[0], r1[1], z1]]
    return verts, [[0, 1, 2, 3], [0, 1, 5, 4], [3, 2, 5, 4], [0, 3, 4], [1, 2, 5]]


def _hip(poly, ax, z0, z1):
    """Hip roof over the minimum rotated rectangle of `poly`, a closed mesh: eaves at z0, top at z1. `ax` points out of the
    building; the side against it stays upright, the other three slope, each r = min(W/2, D) wide (W across the axis, D along
    it). No axis: the short side is the axis direction and all four sides slope, r = short side / 2. The height at a plan
    point is z0 + (z1 - z0) * min(1, distance to the sloping edges / r)."""
    c = list(poly.minimum_rotated_rectangle.exterior.coords)[:4]
    if len(c) < 4:
        c = list(poly.envelope.exterior.coords)[:4]
    e = [(c[(i + 1) % 4][0] - c[i][0], c[(i + 1) % 4][1] - c[i][1]) for i in range(2)]
    n = [math.hypot(*d) for d in e]
    if ax:
        k = max((0, 1), key=lambda i: abs(e[i][0] * ax[0] + e[i][1] * ax[1]) / n[i])
        sign = 1.0 if e[k][0] * ax[0] + e[k][1] * ax[1] >= 0 else -1.0
    else:
        k, sign = min((0, 1), key=lambda i: n[i]), 1.0
    u = (sign * e[k][0] / n[k], sign * e[k][1] / n[k])
    v = (-u[1], u[0])
    at = lambda s, t: (c[0][0] + u[0] * s + v[0] * t, c[0][1] + u[1] * s + v[1] * t)  # noqa: E731
    pr = [((x - c[0][0]) * u[0] + (y - c[0][1]) * u[1], (x - c[0][0]) * v[0] + (y - c[0][1]) * v[1]) for x, y in c]
    s0, s1 = min(p[0] for p in pr), max(p[0] for p in pr)
    t0, t1 = min(p[1] for p in pr), max(p[1] for p in pr)
    D, W = s1 - s0, t1 - t0
    sm, tm = (s0 + s1) / 2, (t0 + t1) / 2
    corners = [(s0, t0), (s1, t0), (s1, t1), (s0, t1)]    # A B C Dd
    if not ax:                                            # all four sides slope; u is the short side, so the ridge runs along t
        r = D / 2
        ridge = [(sm, t0 + r), (sm, t1 - r)]
        faces = [[0, 1, 2, 3], [0, 1, 4], [2, 3, 5], [1, 2, 5, 4], [3, 0, 4, 5]]
    else:
        r = min(W / 2, D)
        if W / 2 <= D:                                    # ridge from the wall outwards, a hipped end at the front
            ridge = [(s0, tm), (s1 - r, tm)]
            faces = [[0, 1, 2, 3], [0, 1, 5, 4], [3, 2, 5, 4], [1, 2, 5], [0, 3, 4]]
        else:                                             # ridge along the wall, a sloped triangle at each end
            ridge = [(s0, t0 + r), (s0, t1 - r)]
            faces = [[0, 1, 2, 3], [1, 2, 5, 4], [0, 1, 4], [3, 2, 5], [0, 3, 5, 4]]
    verts = [[*at(s, t), z0] for s, t in corners] + [[*at(s, t), z1] for s, t in ridge]
    dup = {5: 4} if math.dist(ridge[0], ridge[1]) < 1e-6 else {}          # the two ridge ends are one point: a pyramid
    cut = []
    for f in faces:
        f = [dup.get(i, i) for i in f]
        f = [i for j, i in enumerate(f) if i != f[j - 1]]
        if len(f) >= 3:
            cut.append(f)
    if dup:
        verts.pop()
    return verts, cut


def _slab_mesh(poly, top):
    """A slab LEAN_THICK thick under the surface z = top(x, y) over `poly`, as a closed mesh with outward faces."""
    poly = orient(poly)
    ring = list(poly.exterior.coords)[:-1]
    n = len(ring)
    verts = [[x, y, top(x, y)] for x, y in ring] + [[x, y, top(x, y) - LEAN_THICK] for x, y in ring]
    at = {(round(x, 9), round(y, 9)): i for i, (x, y) in enumerate(ring)}
    faces = []
    for tri in constrained_delaunay_triangles(poly).geoms:
        k = [at[(round(x, 9), round(y, 9))] for x, y in orient(tri).exterior.coords[:-1]]
        faces += [k, [i + n for i in reversed(k)]]
    faces += [[i + n, (i + 1) % n + n, (i + 1) % n, i] for i in range(n)]
    return verts, faces


def _outward(verts, faces):
    """Flip the faces of a convex solid so every normal points away from its centre."""
    cx, cy, cz = (sum(v[i] for v in verts) / len(verts) for i in range(3))
    res = []
    for f in faces:
        p = [verts[i] for i in f]
        n = [0.0, 0.0, 0.0]
        for i in range(len(p)):  # Newell normal
            q, r = p[i], p[(i + 1) % len(p)]
            n[0] += (q[1] - r[1]) * (q[2] + r[2])
            n[1] += (q[2] - r[2]) * (q[0] + r[0])
            n[2] += (q[0] - r[0]) * (q[1] + r[1])
        mx, my, mz = (sum(q[i] for q in p) / len(p) - (cx, cy, cz)[i] for i in range(3))
        res.append(list(f) if n[0] * mx + n[1] * my + n[2] * mz >= 0 else list(reversed(f)))
    return res


def to_json(prs: list[dict]) -> list[dict]:
    """Plain lists for Blender (which has no shapely)."""
    res = []
    for p in prs:
        d = {k: p[k] for k in ("cls", "z0", "z1", "storey", "id", "inferred", "z0_plane", "z1_plane") if k in p}
        if p.get("polygon") is not None:
            d["ext"] = [list(c) for c in p["polygon"].exterior.coords][:-1]
            d["holes"] = [[list(c) for c in r.coords][:-1] for r in p["polygon"].interiors]
        if p.get("mesh"):
            d["mesh"] = p["mesh"]
        res.append(d)
    return res
