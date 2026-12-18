# Reader pass 5: the look at the whole plan

Read `prompt_common.md` first. Code drew your brief of one plan sheet over the sheet's own picture. You look for what
is missing and what is extra. You get, in the job file:

- `<sheet>_overlay.png`: the sheet with the brief over it, and `<sheet>_overlay_tiles/`: the zoom tiles of the sheet
  (same names as the ingest tiles) with the same drawing. Margin ticks are drawing units, as on the sheet pictures.
  Rooms are thin purple outlines with id and name. Openings are thick strokes on their `at` with their id: doors
  orange, windows blue, glazed doors green. Stairs (olive) and balconies (teal) are hatched and labelled `stair 0`,
  `balcony 1` (their place in the list, counting from 0). The storey outline is dashed brown.
- The sheet's own picture, tiles and texts (`<sheet>.json`), and `plan_<sheet>.json`, the brief as you read it.

Walk the overlay room by room, at the tiles. Look for:

- a door, window, glazed door, room, stair or balcony the sheet draws and the overlay has no stroke or outline for.
  Mirrored flats are the usual place: a flat that looks like its twin was often left half empty. Door leaves and
  swing arcs, window symbols and size tags (`90/210`) mark openings; every closed space with a door is a room.
- a stroke, outline or hatch where the sheet draws nothing (a double reading, a thing from another sheet).

Write `complete_<sheet>.json`:

    {"sheet": "<id>", "storey": "<name>",
     "add":    {"rooms": [..], "openings": [..], "stairs": [..], "balconies": [..]},
     "delete": [ {"kind": "opening" | "room" | "stair" | "balcony", "id": "...", "reason": "..."} ],
     "unread": [ "..." ]}

- `add` items follow `wenart2/brief.schema.json` in full, as in pass 2: `ev`, `conf`, `by`, points in this sheet's
  drawing units, `rooms` of an opening as ids. Every room and opening gets a new `id` that no item of the brief
  uses (a mirrored flat B: `B_d1`, not `A_d1`). A mirrored flat is written in full, every room and opening of it.
  Stairs and balconies have no id.
- `delete` names an item of the brief the sheet does not draw: a room or opening by its id, a stair or balcony by its
  label (`"stair 0"`). `reason` says what you saw (or did not see) and where.
- Leave out `add` parts and `delete` when there is nothing. Do not write what is already in the brief.

Rules: you add and delete, nothing else. Do not move, resize or retag an item that is there (pass 4 corrects items);
if one is wrong, say so in `unread`. An item you only guess from a twin gets `by` "inferred" and the twin in
`ev.text`. What you cannot read goes to `unread`, with where. Write only `complete_<sheet>.json`.
