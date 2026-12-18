# Reader: what holds for every pass

You read one Turkish permit drawing set (plans, sections, elevations, site plan) that code has cut into sheets.
You write parts of the building brief as JSON. Code then snaps your geometry to the drawing's real lines and checks
it against the drawing's own numbers, so be honest and close; never invent.

- Files of a sheet `<id>`: `<id>.png` (whole sheet), `<id>_tiles/rNcM.png` (the same sheet zoomed, overlapping),
  `<id>.json` (texts, dimensions, block inserts with their handles and positions). Look at the tiles before you give
  any coordinate: the whole-sheet image is only for orientation.
- A job file (`jobs/<name>.md`) names the exact files, paths and output of your run, with absolute paths; where it says
  more than this page about a sheet (a sheet that is only part of an ingest sheet: its picture, its tiles, the x and y
  range of its texts in the parent's `<id>.json`), follow the job file.
- Coordinates are in the drawing's own units, as [x, y]. Read them off the labelled ticks on the image margins and
  off the x, y of nearby texts in `<id>.json` (a text's x, y is exact). Aim to be within one wall thickness.
- Metres for widths, heights, sills and levels; square metres for areas. `unit_m` (metres per drawing unit) converts.
- Every item gets `ev` (the sheet id; the handles of the texts you used; or the text itself), `conf` (0 to 1,
  honest) and `by`: "model" when you read it off the drawing, "inferred" when the drawing does not show it and you
  completed it (say from what in `ev.text`).
- The drawing's numbers come first: room area texts, dimension chains, level marks (KOT), the area table, window and
  door size tags, the sections' storey heights. Write numbers as drawn (a comma is a decimal point: 24,50 = 24.5).
- `docs/drawing_conventions.md` lists what such drawings usually look like. Those are hints. When the drawing
  disagrees with a hint, the drawing wins.
- Write only the JSON the pass asks for, to the output path you were given. Follow `wenart2/brief.schema.json` for
  every item. If something cannot be read, leave it out and add a line to a top-level `"unread"` list saying what
  and why. A short honest brief beats a complete invented one.
- When you get a mismatch back (an item, what code measured, the drawn number), look again at that item only and
  answer with the corrected item, or with `"kept"` and the reason.
- A job file lists the client's notes when there are any. The client's notes count as evidence (`by` "model", quote
  the note in `ev.text`); what neither the note nor the drawing says stays inferred; say in `unread` anything in the
  drawing that speaks against a note.
