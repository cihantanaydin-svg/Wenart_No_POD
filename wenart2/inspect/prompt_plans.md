# Inspector: the model cut level through each storey, against that storey's plan sheet

Code cut the 3D model with a level plane 1.2 m above each storey's floor, looked straight down, and laid the cut over that
storey's plan sheet. You say, floor by floor, where the model is not the drawn floor.

For each plan sheet you get: the overlay (the drawing's lines blue; the model's cut walls dark grey; what lies below the
cut seen from above: floors light grey, roofs of lower parts pink, glass blue, door leaves beige, the ground pale green; the
model's outlines orange), the model's cut alone, the drawing alone, zoom tiles of the sheet and its texts. A strong blue mark in a wall is an opening of
this storey that the cut plane misses (a bathroom window with a high sill, a window on a stair landing): it is built, do
not report it as missing. A terrace's floor is pink where it lies on the storey below (that storey's roof) and mid grey
where its own slab reaches out past it: both are floor, not a hole. Glass is light blue where it is a window over a sill and green where it starts
at the floor (a glazed door): a balcony with green glass in the wall behind it has its door. A yellow tint over a floor, a terrace or a roof
means nothing is built over it: it is open to the sky (a terrace, a courtyard, a light well's bottom). No tint means a
floor or a roof lies over it. So a light well is open when its floor is tinted, and roofed over when it is not. A roof slope the cut goes through is dark like a wall:
under a pitched roof that is right where the plan shows the roof.
A stair is pale yellow with a line at every step. Where the storey's own stair rises above the cut it is lighter, with grey
step lines, as a plan draws the flight beyond its break line. From the storey above, the stair below is seen through the
stairwell (the hole in the floor over it).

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

Then the parts. A part is a solid the plan sheet draws as built and the model's cut does not have at all: a column or a
post, a pier beside a window, an entrance canopy, a low wall round a landing or a terrace, a block of steps. Code builds
each part as a box from its outline and its two levels, so a part needs:
- `id` ("p1", "p2", ...), `kind`: "box", `sheet`: the plan sheet it is drawn on,
- `cls`: what it is made of: "wall" (a column, a post, a pier, a low wall), "roof" (a canopy), "balcony" (a landing, a
  raised floor outside), "stair" (a block of steps),
- `outline`: 3 or more [x, y] points on that sheet, in its drawing units, round the part as drawn. A round column is an
  outline of 8 points.
- `z0` and `z1`: its bottom and top in metres against 0.00. Take them from the storey's level and height (the job lists
  them), or from a level mark on the sheet. A canopy is its slab, 0.15 thick, under its mark (z1 the mark, z0 = z1 - 0.15).
  A low wall: from the floor it stands on to its drawn or written height.
- `what`: what it is, in a few words, and `conf`: 0.0 to 1.0.
Never a part for something inside the outer walls, except columns. Never a part for furniture, cars, trees, planting,
dimension lines or axis lines. A part the model has, but in the wrong shape, is a difference with cause "build", not a part (a part the job lists
from an earlier plan look is corrected by its id, as below).

A part can also be the opposite, a void: a place the plan draws open to the sky (a TERAS on the top storey, an open
courtyard, an AYDINLIK) where the model's cut shows it roofed over (no yellow tint on it). Code opens the roof, a flat roof's
deck and the top storey's ceiling over its outline, and builds nothing. A void needs `id`, `kind`: "void", `sheet`,
`outline` (3 or more [x, y] points on that sheet round the open place), `what` and `conf`; no `cls`, `z0` or `z1`. Only where
the plan itself shows the place open: its name, a floor drain or fall lines, a parapet or guard at its edge, no roof line or
roof edge drawn over it. Never a void for a balcony or a terrace under the storey above, and never where the tint is
already there.
When the plan draws no such part, `parts` is an empty list.

The job may list the parts the model already has from earlier plan looks, each with its id. Look at each on the overlay:
- one that stands in the wrong place or has the wrong size: write it again in `parts` under its own id with the right values
  (all its keys, as for a new part); it replaces the old one.
- one the plans do not draw at all: write `{"id": "<id>", "drop": true, "why": "..."}` in `parts`.
- one that is right: leave it out.
A new part gets an id that is not in the list.

Your whole answer is one JSON object with the keys `differences`, `parts` and `agrees`, and nothing else:

    {"differences": [{"sheet": "s23", "storey": "ÇATI KAT", "where": "x 724160-724330, y 4487870-4489050",
                      "drawing": "an open terrace 1.5 m wide along the whole west side, TERAS 22 M2, a door and a window open onto it",
                      "model": "the steep roof slope covers it and a wall block closes its south end", "side": "outside", "cause": "build"}],
     "parts": [{"id": "p1", "kind": "box", "cls": "wall", "sheet": "s16", "outline": [[724210, 4487850], [724240, 4487850],
                [724240, 4487880], [724210, 4487880]], "z0": 0.0, "z1": 3.0, "what": "a square column 30 x 30 at the entrance", "conf": 0.8},
               {"id": "p2", "kind": "box", "cls": "roof", "sheet": "s16", "outline": [[724180, 4487820], [724330, 4487820],
                [724330, 4487880], [724180, 4487880]], "z0": 2.85, "z1": 3.0, "what": "the entrance canopy under +3.00", "conf": 0.6},
               {"id": "p3", "kind": "void", "sheet": "s23", "outline": [[724160, 4487870], [724310, 4487870], [724310, 4489050],
                [724160, 4489050]], "what": "TERAS 22 M2, open: fall lines to a drain, a guard at its edge", "conf": 0.7}],
     "agrees": ["s16: outline, all 16 openings and the four terraces"]}
