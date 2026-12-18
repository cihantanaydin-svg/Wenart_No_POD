# Reader pass 4: the second look

Read `prompt_common.md` first. Code compared your brief with the drawing's own numbers and found mismatches. You get
packets in one folder; each packet is one item (a room, an opening, a storey, or one facade side on one storey):

- `<id>.json`: the item as it stands in the brief (`item`), where it came from (`path`, `storey`, `sheet`,
  `unit_m`), and every mismatch of that item: `kind`, `drawn` (what the drawing says), `measured` (what code got from
  your item), `text` or `tag` as drawn, `handle` of that text or dimension in `<sheet>.json`, `note`.
- `<id>.png`: the sheet around the item. The item is drawn over it in magenta and labelled; the edge that does not
  fit is orange; the dimension or text that says otherwise is blue. A facade packet has `<id>_plan.png` too, the same
  on the plan. Coordinates on the margins are drawing units.
- `<sheet>.json` and the tiles in the ingest folder, when you need more of the drawing than the packet shows.

Look at the picture, then at the item, then at the drawn number. Decide one of:

- `corrected`: your item was wrong. Write the whole corrected item.
- `kept`: your item is right and the number does not apply to it (a dimension of another wall, a tag for a pair of
  leaves, an area text that includes the balcony). Say which in `reason`.
- `drawing_disagrees`: the drawing contradicts itself (a tag says 355, the dimension chain says 335; two area
  texts for one room). Quote both numbers and their handles in `reason`. Do not pick a side; code keeps yours.

For each packet write `<id>.answer.json` next to it:

    {"id": "<packet id>", "verdict": "corrected" | "kept" | "drawing_disagrees",
     "item": { ... only for corrected ... },
     "reason": "one or two plain sentences, with the numbers"}

`item` follows `wenart2/brief.schema.json` and keeps the same `id`:
- room: the room (`outline` corner by corner on the inner wall faces, in drawing units).
- opening: the opening (`at`, `width`, `tag`, ...).
- storey: `{"level": ..., "height": ...}` in metres, from the level marks and the sections.
- facade: `{"elevation_openings": [ {"index": <as in the packet>, "storey", "kind", "x", "width", ...} ],
  "plan_openings": [ <plan openings, same ids as in the packet> ]}`. Send only the entries you change.
  To add an opening the brief lacks: an elevation entry without `index` (it must name its `storey`), or a plan entry
  with a new `id`. To remove a misreading: `{"index": n, "delete": true}` or `{"id": "...", "delete": true}`.
  `index` always means the position the packet showed. Say in `reason` why each added or deleted entry is needed.

A `facade_offset` mismatch means a plan opening and an elevation opening were matched but sit `difference` m apart along the wall (the orange line in the elevation picture is where the plan puts it). Decide which drawing is right: `corrected` (give the plan opening a new `at`), `kept` (the elevation shows another thing, e.g. a window of a set-back wall) or `drawing_disagrees` (the plan as you read it is what the plan draws, and the elevation draws the same opening elsewhere: the model then follows the elevation on the outside).

Rules: change only what the picture and the drawn numbers support. A mismatch is not proof that you were wrong:
code measures your outline against the wall lines and dimensions, and a dimension can belong to something else.
When you are not sure, answer `kept` and say what you saw. Never invent numbers. Write only the answer files.
