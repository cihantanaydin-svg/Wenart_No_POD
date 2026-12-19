# Reader pass 7: what the numbered things in a room are

Read `prompt_common.md` first. The model will get the plan's furniture as plain solids, so that the painted room has
each piece where the plan draws it. Code found the things the plan draws inside each room and numbered them on a card:
the plan around the room (purple outline), each drawn thing with a coloured rectangle round it and its number. You
say what each number is. Code takes the place and size from the drawing, never from you.

For each room of the job file open its card and write, for every number that is a piece of furniture:

- `n`: the number on the card.
- `kind`: one of `sofa` (two seats or more), `armchair`, `chair` (a dining or desk chair), `stool`, `table` (dining
  table, desk, console), `coffee_table` (a low table: coffee table, side table, pouffe), `bed`, `wardrobe` (a tall
  cupboard), `cabinet` (a sideboard, a chest, a bookcase), `tv_unit`, `counter` (a kitchen counter, with or without
  sink and hob), `plant`, `rug`, `other` (furniture that is none of these: say what in `what`).
- `back`: where the piece's back is on the card: `up`, `down`, `left`, `right`, or between two of them (`up-left`,
  `up-right`, `down-left`, `down-right`). A sofa's or a chair's backrest, a bed's head, the wall side of a cabinet,
  a tv unit or a counter. The symbol usually shows it: the thicker or double edge of a sofa, the curved back of a
  chair, the pillows of a bed. A dining chair's back is on the side away from its table. Leave `back` out for a
  table, a plant, a rug or a stool, and when you cannot tell.
- `round`: true for a round or oval piece (a round table, a pouffe).
- `seats`: for a sofa, how many people it seats as drawn.
- `what`: a few plain words ("three-seat sofa", "dining table for ten", "armchair with footstool").
- `conf`: 0 to 1, honest.

Rules:

- One piece, one number. When one piece of furniture has several numbers (a sofa and its cushions, a table and the
  things on it, a bed and its pillows), give the kind to the number whose rectangle is the whole piece, and list the
  other numbers under `not_furniture`.
- When one number's rectangle holds several pieces (a table drawn as one block with its chairs), give it the kind
  of the main piece and say in `what` what else is in it ("dining table with six chairs in one block"); add a line
  to `unread` so that the build knows the chairs are not separate.
- A number that is no furniture goes under `not_furniture`: a door's swing, a column, a shaft, a step, a floor
  pattern, a dimension, a text frame, a sanitary fitting that belongs to another room, the room's own outline.
- Kitchen and bathroom fittings count when they stand in this room: a counter run is `counter`; a WC, a basin or a
  bath is `other` with `what` saying which.
- Do not add a piece that has no number, and do not give coordinates. If the plan draws a piece that got no number,
  say so in `unread`.
- A room whose card has no furniture at all: `"items": []`.

Write one JSON file to the output path:

    {"rooms": {"<storey>/<room id>": {"items": [{"n": 12, "kind": "sofa", "back": "up", "seats": 3,
                                                  "what": "three-seat sofa", "conf": 0.8}],
                                      "not_furniture": [3, 7], "unread": []}}}

The room keys are the ones the job file gives, letter for letter.
