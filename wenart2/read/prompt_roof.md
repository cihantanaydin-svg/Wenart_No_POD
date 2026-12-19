# Reader pass 8: the roof's planes from the roof plan

Read `prompt_common.md` first. So far the model has one roof of one form over the whole top storey. Most roofs are made
of several slopes: the roof plan (ÇATI PLANI) draws each of them, bounded by eaves lines, ridges (MAHYA), hips and
valleys (DERE), with an arrow and a slope (EĞİM %33) and sometimes level marks. You write every slope as a plane.
Code builds the roof from your planes and keeps it only when the model then matches the elevations better.

The job file names the roof plan's sheet (picture, zoom tiles, texts and lines), the plan sheet of the top storey, the
brief's roof and storeys as they are now, and `unit_m` (metres per drawing unit).

Write one JSON object:

    {"sheet": "s12",
     "anchor": {"at": [788270.5, 4161814.7], "same_as": [784746.6, 4161814.7], "storey": "1. KAT",
                "ev": {"sheet": "s12", "handles": ["1630B4"], "text": "axis crossing 3/C on both sheets"}, "conf": 0.9},
     "planes": [
       {"id": "r1", "outline": [[787680, 4162210], [789625, 4162210], [789625, 4162650], [787680, 4162650]],
        "fall": [[788650, 4162300], [788650, 4162600]], "slope_pct": 33, "low": 6.25, "high": 7.45,
        "ev": {"sheet": "s12", "handles": ["16A2F"], "text": "north slope of the north roof; %33 EĞİM arrow; ridge mark +7.45"},
        "conf": 0.8}],
     "flat": [{"id": "t1", "kind": "tower", "outline": [[...]], "level": 17.38,
               "ev": {"sheet": "s06", "text": "ASANSÖR VE MERDİVEN KULESİ, +17.38"}, "conf": 0.8}],
     "unread": []}

- `anchor`: one point of the building that both sheets draw. `at` is that point on the roof plan, `same_as` the same
  point on the top storey's plan sheet (each in its own sheet's drawing units), `storey` the storey's name as the job
  file gives it. When both sheets draw the set's anchor axes, use their crossing (the job file gives the storey's
  `anchor`). Otherwise use a corner of the outer wall that both sheets draw (the roof plan often draws the walls
  below as a thin or dashed line inside the eaves edge), and say which corner in `ev.text`.
- `planes`: one item for each sloping face of the roof, also the roofs of lower parts when the roof plan draws them (a
  porch, a wing, a bay).
  - `outline`: the corners of the face in order, in the roof plan's drawing units, on the lines that bound it: the
    eaves edge (the outermost roof line, past the wall), ridges, hips, valleys, the wall or the tower it runs into.
    Take the corners from the lines' end points in `<id>.json` or from the tiles' ticks, not by eye from the small
    picture. Faces that meet share their corners exactly.
  - `fall`: two points, from high to low: the way water runs down this face. The arrow at EĞİM shows it; the tile
    hatch runs along it. Without an arrow, water runs square away from the ridge, toward the eaves.
  - `slope_pct`: the slope written on this face in percent (EĞİM %33 is 33), or null.
  - `low`, `high`: the level in metres (against the set's 0.00) of the face's lowest and highest edge, where a level
    mark on the roof plan or the brief's `eaves` / `top` clearly gives it; else null. Never work a level out yourself.
  - A curved roof (a vault) cannot be written as planes: write no planes for it and say so in `unread`.
- `flat`: the level parts the roof plan draws at roof height. `kind`: `tower` (a lift or stair tower, a block that
  stands above the roof: `level` is its top), `flat_roof` (a flat or low-slope roof deck: `level` is its top),
  `terrace` (a terrace cut into the roof or left open beside it: `level` is its floor). `outline` as for a plane.
- Leave out: chimneys, roof windows, gutters and downpipes, small dormers over single windows (say in `unread` how
  many dormers the plan draws and on which faces).
- Every face of the roof is in `planes` or `flat` exactly once: together they cover what the roof plan draws as roof,
  without gaps and without overlap. Before you answer, count the faces on the picture and in your list.
- `ev` and `conf` as everywhere. What you could not read goes to `unread`. No roof plan in the job file, or a roof
  plan that draws no slopes: `{"sheet": null, "planes": [], "flat": [], "unread": ["why"]}`.

The answer is one JSON file: write it with the Write tool to the path the job file names. Nothing else.
