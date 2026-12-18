# Reader pass 1: the set

Inputs: `overview.png` (all of model space with the sheet boxes and ids), `index.json` (per sheet: region, largest
texts, layers), and each sheet's `<id>.png`. Open every sheet image at least once.

Write this JSON:

    {"project": "...", "unit_m": 0.01,
     "sheets":  [ {"id", "role", "title", "scale", "region", "side", "zero_y", "ev", "conf", "by"} ],
     "storeys": [ {"name", "level", "height", "sheet", "like", "ev", "conf", "by"} ],
     "anchor_axes": {"up": "3", "across": "C", "ev": {"sheet", "handles", "text"}},
     "site":    {"north", "street_side", "streets", "ground_level", "ev", "conf", "by"},
     "unread":  [ "..." ]}

- `sheets`: one per drawn sheet. `role` is plan, section, elevation, site, area_table or other (details, legends,
  title blocks). `title` and `scale` as drawn. `region` is the ingest sheet's region; when ingest cut one sheet in
  two or joined two sheets, give the right region and say so in `ev.text`. For elevations give `side` as drawn
  (north, south, east, west, or front, back, left, right). For sections and elevations give `zero_y`, the sheet y
  of level 0.00, when a level mark shows it.
- `unit_m`: take it from a dimension (in `<id>.json`: its text against the distance between its two points) or
  from a room whose size is written. Say which in the brief's first sheet `ev.text`. Do not trust file headers.
- `storeys`: every real storey of the building, bottom to top, basements and roof storey included. Take the count
  from the sections and elevations, the names and levels from the plan titles and level marks. `height` is floor
  to floor (next level minus this level; the top storey's from the section). `sheet` is the plan that draws it.
  When one plan stands for several floors (NORMAL KAT, "1., 2., 3. KAT"), write one storey per real floor: the
  first has the `sheet`, the others have `like` with that storey's name.
- `anchor_axes`: write it when the plans draw axes. The plans of a set are drawn side by side, so their storeys only
  stack when one point of the building is found on every plan. Name the two axis labels as the plans draw them: `up`,
  one axis that runs up the sheet (a number or letter bubble at both its ends) and `across`, one that runs across
  (for example "3" and "C"); both must be drawn on every plan sheet. Their crossing is the anchor. `ev` is the
  evidence as everywhere (the sheet, the handles of the bubble texts, what you read). If no pair is on every plan, or the
  plans draw no axes, leave `anchor_axes` out and say so in `unread`; then give each storey that has a `sheet` its own
  `anchor` instead ({"name", "at": [x, y], "ev", "conf", "by"}): one point that every plan draws at the same place of the
  building, named the same on every storey (the insert point of the stair core block that every plan repeats, a lift
  shaft corner). Leave it out where you find no such point.
- `site`: north arrow, the street side on the plan sheets (up, down, left, right), the ground level at the street.
  `streets` lists every plan side that faces a street (a corner plot has two); `street_side` is the main one.
- If the set draws more than one building, read the first one and name the others in `unread`.
