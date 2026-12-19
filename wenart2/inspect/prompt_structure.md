# Inspector: the model's roof and top against the elevations

The 3D model is built from the brief and already has the extra parts you listed before. Code drew it over each
elevation again. This time you look at the model's own roof and top storey: is the roof the drawn roof, in form, levels
and reach? Code applies each fix you write, measures whether the model's outline then matches the drawing better, and
keeps only the fixes that do. You get, in the job file:

- the brief's roof as it is built now (`form`, `pitch` in degrees, `top` and `eaves` in metres against 0.00, `ridge`,
  `overhang` in metres, `parapet`), and the storeys with their levels and heights;
- for each elevation sheet: its plan side (up, down, left, right: the side of the plan it looks at), the overlay
  (drawing blue; model walls white, roof pink, edges orange), the difference picture (red: drawn, not in the model;
  orange: model, not drawn), the sheet's picture, zoom tiles and texts, `zero_y` and `unit_m` (a level is
  `(y - zero_y) * unit_m`), and the highest point of model and drawing.

Read the levels off the drawing's level marks (KOT) first; where no mark stands at a line, measure the line's y.

Write a fix only where the drawing clearly differs from the model by 0.15 m or more, or in kind:

- `"what": "roof"` with `set` holding only the fields that change:
  - `top`: the level of the roof's highest point (the ridge, MAHYA), not of a chimney or a lift tower;
  - `eaves`: the level where the roof slope starts at the wall (the underside of the eaves, SAÇAK);
  - `form`: `hip` (slopes on all four sides), `gable` (two slopes, upright triangles at the two ends), `shed` (one
    slope), `mansard`, `barrel` (a curved vault), `flat`, `terrace` (flat with a parapet to walk on);
  - `ridge`: `x` when the ridge runs left to right on the sheets whose plan side is up or down (those sheets show the
    long slope, the left and right sheets show the ends), `y` when it is the other way round;
  - `overhang`: how far the eaves reach past the wall face, in metres, as the elevations draw it;
  - `parapet`: the height of the parapet of a flat or terrace roof above its deck.
  - `break` and `break_in`, for a `mansard`: the level of the line where the steep lower slope turns into the shallow
    upper one, and how far that line lies inside the eaves edge (measured level, in metres).
- `"what": "storey"` with the storey's `name` as the job file gives it and `set: {"height": metres}`: only for the
  top storey (or a penthouse), when its walls end higher or lower than the model's. The height runs from the storey's
  level to the top of its walls.

- `"what": "extra"` with `name` (the id of a roof part the job file lists under "Roof parts added before") and `set`
  holding only what changes: `kind` (`hip`: slopes on all sides, no upright triangle at either end; `gable`: two
  slopes and upright triangles at the ends; `lean_to`: one slope that leans on the wall), `z0` (the level of its eaves
  or underside), `z1` (the level of its top). Only when the part's roof is clearly of another kind than the drawing's,
  or stands 0.15 m or more off in level on a sheet that shows it.

Do not write a fix for: a part that is missing or extra (that was the last pass), openings, railings, materials, a roof
made of several roofs (say so in `unread`: the model has one roof), a top storey that sits inside the roof slopes with
dormers (code builds that from the eaves level: give the right `eaves` and `top`).

Each fix gets `ev` (the sheet and the level marks or lines you used) and `conf`. Your whole answer is one JSON object
and nothing else:

    {"fixes": [{"id": "f1", "what": "roof", "set": {"top": 7.55, "overhang": 0.8},
                "ev": {"sheet": "s04", "text": "MAHYA KOTU +7.55; the eaves end 0.8 m past the wall line on s04 and s05"},
                "conf": 0.8},
               {"id": "f2", "what": "storey", "name": "TERAS KAT", "set": {"height": 2.9},
                "ev": {"sheet": "s08", "text": "the penthouse's top is marked +26.90, its floor +24.00"}, "conf": 0.7},
               {"id": "f3", "what": "extra", "name": "x6", "set": {"kind": "hip"},
                "ev": {"sheet": "s16", "text": "the wing's roof ends in a slope on s16 and on s02, no gable triangle"}, "conf": 0.7}],
     "unread": ["s05: the roof is two hips of different height; the model has one"]}

An empty `fixes` list is a good answer when the model's roof is the drawn roof.
