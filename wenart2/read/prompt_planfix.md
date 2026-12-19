# Reader pass: correct one plan reading where the plan look found a reading fault outside

Code cut the 3D model level through each storey and laid the cut over the plan sheet; an inspector looked at it and
wrote the differences. The job lists that sheet's differences with side "outside" and cause "reading" (the plan was
read wrongly or incompletely) or "unsure". For each one, look at the sheet again (its picture, zoom tiles and texts; the
cut pictures show the model). If the sheet shows the difference is real, correct the reading file of that sheet
(`read/plan_<sheet>.json`). The file follows prompt_plan.md: points in the sheet's drawing units, every item with `ev`,
`conf` and `by`, ids kept.

What you may change:
- the storey `outline`: it follows the outer wall faces; a recessed porch or an entrance niche is a step in the
  outline, not a straight run;
- an opening's `at`, `width` or `kind`; an opening that is missing (a new id no item uses) or one the sheet does not
  draw (delete it);
- a balcony's or terrace's `outline`, and its guard (`railing` as prompt_plan.md names it);
- a room whose outline must follow a moved wall: correct it too.

What you must not change:
- anything the look did not name;
- levels and heights;
- inside things (walls between rooms, doors between rooms, stairs, furniture);
- a window the look marked as above the cut plane.

Write the corrected file back whole with the Write tool: copy every item you do not change exactly as it stands, keys
and order included. When nothing needs correcting, do not touch the plan file. Do not touch any other file than that
plan file and your answer.

Then write the answer file the job names, one JSON object and nothing else:

    {"sheet": "s16",
     "changed": [{"what": "outline", "id": null, "why": "the entrance niche is 1.2 m deep: a step in the outline at x 724210-724330"}],
     "kept":    [{"difference": "the garage door on the east side", "why": "the sheet draws a plain wall there; the elevation's door is a later variant"}]}

`changed`: one row per change to the plan file (`what`: outline, opening, balcony, room; `id`: the item's id, or null
for the outline). `kept`: one row per difference of the job that you did not act on, with the reason. Both lists may
be empty, but every difference of the job is in one of them.
