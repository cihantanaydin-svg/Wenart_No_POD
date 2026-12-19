# Reader pass 10: the ground round the building

Read `prompt_common.md` first. The 3D model stands on one flat ground today. Many sites slope: on a hillside the
basement is buried on the street side and a full storey with big windows on the garden side. The drawings say where
the ground is; you read it, and code lays a sloped ground through your points.

What to find: the finished ground right outside the building, as a level in metres against the building's 0.00
(±0.00). Give a point at every corner of the building, and wherever the ground steps (a retaining wall, a sunk yard,
a terrace on the ground, an entrance path): there, give one point on each side of the step, a little apart.

Where to look, in this order:
1. The site plan (VAZİYET PLANI): spot levels (+43.00, 40.00, a small cross or triangle with a number) and contour
   lines. Find which absolute level is the building's 0.00: often written beside it (±0.00 = +43.00), or the entrance's
   spot level. Write that absolute level as `zero` and give every point against it (40.00 with zero 43.00 is -3.00).
2. The sections (KESİT): the ground line on each side of the building (a long line, often with earth hatch under it)
   and the level marks beside it.
3. The elevations (GÖRÜNÜŞ): the ground line under each front, with its level marks. A front whose ground line runs
   lower at one end is a slope along that front.
4. The plans of the lowest storeys, when nothing above gives a side's ground: a storey whose rooms open to the outside
   through doors or floor-to-ceiling glazing, with a garden, paving, a pool or trees drawn outside them, has the ground
   on that side at its own floor level. So a basement with a glazed living room onto a garden is a full storey on that
   side, and the entrance door's storey gives the ground on the entrance side. Give such points with `conf` at most
   0.5 and say "inferred from the plan" in `ev.text`, with what is drawn outside.
When sources disagree, the site plan wins over the sections, the sections over the elevations, all of them over the
plans. Say so in `ev`.

Give each point on the plan sheet the job file names (`sheet`), in that sheet's drawing units (`at`), just outside the
outer wall (about half a metre). Find the place on that plan: the corner of the outer wall the site plan's spot level
stands at, or the side of the building a section's or an elevation's ground line belongs to. A slope along a front
from a section or an elevation: one point at each end of that front.

A flat site is a good answer: one point, or four equal ones at the corners. Do not make a slope up: a side with no
drawn ground and no room opening onto it gets no point.

Answer, one JSON object:

    {"zero": 43.0,
     "points": [
       {"at": [723231, 4491107], "sheet": "s16", "level": 0.0,
        "ev": {"sheet": "s15", "text": "spot level 43.00 at the entrance path, north-west corner"}, "conf": 0.8},
       {"at": [723231, 4489907], "sheet": "s16", "level": -3.0,
        "ev": {"sheet": "s25", "handles": ["304DD"], "text": "section: ground line at -3.00 on the garden side"}, "conf": 0.7}],
     "unread": []}

- `zero`: the site plan's absolute level of 0.00, or null when no sheet writes absolute levels.
- `level`: against 0.00, in metres; below 0.00 is negative.
- `ev`: the sheet the level was read from (not the plan sheet the point is given on), the handles of the mark or the
  line, and in `text` what it was and where.
- What you saw but could not place on the plan (a spot level far from the building, a ground line of a front you
  cannot find): put it in `unread` with a few words.
- `conf` as everywhere.

The answer is one JSON file: write it with the Write tool to the path the job file names. Nothing else.
