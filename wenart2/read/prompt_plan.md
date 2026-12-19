# Reader pass 2: one plan sheet

Inputs: one plan sheet (`<id>.png`, its tiles, `<id>.json`), `unit_m`, the name of the storey it draws, and the
`anchor_axes` of the set (pass 1).

Write this JSON:

    {"storey": "...", "sheet": "<id>",
     "anchor":    {"name": "3/C", "at": [x, y], "ev", "conf", "by"},
     "outline":   [[x, y], ...],
     "rooms":     [ {"id", "name", "type", "flat", "area_text", "outline", "ev", "conf", "by"} ],
     "openings":  [ {"id", "kind", "at", "rooms", "width", "height", "sill", "tag", "ev", "conf", "by"} ],
     "stairs":    [ {"outline", "form", "up", "first", "base", "top", "ev", "conf", "by"} ],
     "balconies": [ {"kind", "outline", "flat", "railing", "area_text", "ev", "conf", "by"} ],
     "needs":     [ {"what", "ask", "assumed", "why"} ],
     "unread":    [ "..." ]}

- `rooms`: every room with a label, and every closed space with a door even when it has no label (`by`:
  "inferred"). `name` as drawn. `area_text` is the area written in the room (null when none). `outline` runs along
  the inner faces of the room's walls, corner by corner; the room's label and area text lie inside it. `flat` is
  the flat the room belongs to (as drawn, or A, B, ... from left to right); null for the stair hall, lift, shafts.
  A light well (AYDINLIK, AYDINLIK BOŞLUĞU, IŞIKLIK) is type "lightwell": a void open to the sky through every floor
  above it and the roof. ŞAFT, TESİSAT ŞAFTI, HAVALANDIRMA BACASI are type "shaft": a closed duct.
- Mirrored flats: write both halves in full. Rooms of an unlabelled half take their twin's names (`by`: "inferred").
- `openings`: every door, window and glazed door (a door that is mostly glass, to a balcony or terrace). `at` is
  the two ends of the opening on the centre line of its wall. `rooms` are the ids on its two sides, "out" for
  outside. `width` from the tag or the dimension, else measured. `height` and `sill` from the tag or a note (a tag
  like 120/140 is width/height in cm), else null: do not guess them. `tag` as drawn.
- `stairs`: the outline of the flights and landings; `up` is the direction of the first flight going up. When a stair
  does not climb one whole storey from this floor (outside steps from the ground up to the floor, steps to a raised
  part), also write `base` and `top`: the levels in metres of its foot and its head, as the level marks give them.
  For a `u` or `l` stair write `first` ("left" or "right", seen going up along `up`) as the arrow and the riser
  numbers show it: the half the first flight of a `u` takes, the side an `l` turns to.
- `balconies`: balconies and terraces with their outlines; `railing` when the drawing shows which kind.
- `anchor`: the crossing of the two `anchor_axes` on this sheet, named as drawn ("3/C"), `at` in this sheet's
  drawing units: the x of the up axis and the y of the across axis (from the axis bubbles' texts in `<id>.json`).
  It is the same point of the building on every plan; leave it out when this sheet does not draw both axes.
- `outline`: the outer face of the storey's outer walls, without balconies.
- `needs`: what the 3D model of this storey depends on and the sheet does not give, as questions for the client. For
  example a plan that draws no windows: `{"what": "windows", "ask": "Where are the windows, and how wide and high?",
  "assumed": "one window per room on an outer wall, inferred", "why": "the plan draws walls and doors but no windows"}`;
  then write the assumed openings with `by` "inferred". What you could not read stays in `unread`. When a client note
  answers a need, use the note and do not list the need again. Leave `needs` out when the sheet gives everything.
- A plan that draws no windows at all (no window symbol and no window tag on the whole sheet) still stands in a
  building with windows: the rule is to guess them and flag them. Give every room that lies on an outer wall one
  window in the middle of that wall (a living room: a wider one), every balcony and terrace one glazed door from the
  room behind it (a balcony nobody can step onto is wrong), and a wet
  room beside a light well a small one onto the well; each with `by` "inferred" and `conf` at most 0.3; and write the
  `needs` entry "windows". On a plan that draws some windows, never add one: a room without a drawn window has none.
  A storey that lies below the ground (a basement, a car park) is the exception: guess no window there; write the
  `needs` entry "basement windows" with `assumed` "none: the storey is below the ground".
- Before you answer, check each rectangular room: width times depth from your corners (times `unit_m` squared)
  against its `area_text`. When they differ by more than 5 %, look at that room again.
