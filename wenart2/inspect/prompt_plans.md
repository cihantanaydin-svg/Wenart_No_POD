# Inspector: the model cut level through each storey, against that storey's plan sheet

Code cut the 3D model with a level plane 1.2 m above each storey's floor, looked straight down, and laid the cut over that
storey's plan sheet. You say, floor by floor, where the model is not the drawn floor.

For each plan sheet you get: the overlay (the drawing's lines blue; the model's cut walls dark grey; what lies below the
cut seen from above: floors light grey, roofs of lower parts pink, glass blue, door leaves beige, the ground pale green; the
model's outlines orange), the model's cut alone, the drawing alone, zoom tiles of the sheet and its texts. A strong blue mark in a wall is an opening of
this storey that the cut plane misses (a bathroom window with a high sill, a window on a stair landing): it is built, do
not report it as missing. A terrace's floor is pink where it lies on the storey below (that storey's roof) and mid grey
where its own slab reaches out past it: both are floor, not a hole. A roof slope the cut goes through is dark like a wall:
under a pitched roof that is right where the plan shows the roof.

Go through each storey from the outside in:
1. The outline: does the model's outer wall run where the drawing's does, all round? Steps, recesses, bays, a part that
   reaches further on one storey than on the next.
2. Every opening in an outer wall: is it there in the model, at the drawn place, as wide as drawn, and of the drawn kind
   (a window, a door, glazing from floor to ceiling, a garage door)? A plain coloured line in a wall is glazing.
3. What stands outside the walls: balconies and terraces (their edge, their guard or the lack of one, whether the drawing
   leaves them open to the sky or the model has put a roof or a wall over them), outside stairs and steps, ramps, columns
   and posts, canopies, planters, pools and paved yards right at the building.
4. Inside: walls between rooms, doors, stairs (their shape: straight, with a landing, winding), voids in the floor, shafts.

Write one line per difference. Do not write what agrees. Say for each:
- `sheet`, `storey`, `where` (x and y on the sheet, from - to), 
- `drawing`: what the plan draws there, `model`: what the model has there,
- `side`: "outside" (it changes what the building looks like from outside) or "inside",
- `cause`: "reading" (the plan was read wrongly or incompletely: a thing is missing, misplaced or of the wrong kind in the
  model because nobody wrote it down), "build" (the thing is known but built in the wrong shape: a stair, a roof over a
  terrace, a guard), or "unsure".
Order the lines by how much each changes the look of the building, the biggest first.

Your whole answer is one JSON object and nothing else:

    {"differences": [{"sheet": "s23", "storey": "ÇATI KAT", "where": "x 724160-724330, y 4487870-4489050",
                      "drawing": "an open terrace 1.5 m wide along the whole west side, TERAS 22 M2, a door and a window open onto it",
                      "model": "the steep roof slope covers it and a wall block closes its south end", "side": "outside", "cause": "build"}],
     "agrees": ["s16: outline, all 16 openings and the four terraces"]}
