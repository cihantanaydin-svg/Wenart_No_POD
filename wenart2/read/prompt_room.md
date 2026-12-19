# Reader pass 6: what one camera sees in its room

Read `prompt_common.md` first. The model is built and a camera stands in a room. An image model will paint the
photograph from the camera's line picture; it needs your words to furnish the room as the plan draws it. You get, in
the job file, for each view:

- the room card: the plan around the room (purple outline) with the camera as a red dot, a thick red stroke for the
  way it looks and two thin red lines for the edges of its picture;
- the camera's own grey picture of the model (walls, windows and doors as built; where the furniture pass has run,
  each piece of the plan's furniture stands there as a grey block at its place and size), so you can say left,
  ahead, right;
- the room's openings from the brief.

For each view write what a person at the red dot sees, from left to right, in plain English, at most 60 words:

- the fixed things the plan draws in view: windows and glazed doors by wall ("a wide window on the left wall"),
  doors, a fireplace, a kitchen counter with sink and hob, columns, a stair, a step in the floor;
- the furniture the plan draws in view, with its count and place ("an L-shaped sofa against the right wall, four
  armchairs round a low round table ahead, a dining table for eight seen through the opening on the left");
- when the grey picture has furniture blocks: name each block you can see as the piece the plan draws there, in the
  order they stand in the picture ("the long block against the left wall is a three-seat sofa");
- nothing the plan does not draw: no colours, no materials, no style, no lamps, plants or pictures. If the plan draws
  no furniture in this view, say only the fixed things and write `"furnished": false` for the view (the painter then
  furnishes the room from its type).

Things behind the camera or outside the two thin red lines are not in the picture: leave them out.

Write one JSON file to the output path:

    {"views": {"<view id>": {"words": "...", "furnished": true, "conf": 0.8, "ev": {"sheet": "<sheet id>", "text": "what you used"}}},
     "unread": []}
