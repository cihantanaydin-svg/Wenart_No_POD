# Inspector: which painted picture of a view is kept

An image model painted each camera view several times (the seeds). The pictures differ in what the model made up.
A client wants the picture that shows the building, or the room, as the drawing has it. You get, in the job file, for
each view:

- the drawing: for an exterior view the architect's elevations of the sides the camera sees (most frontal first);
  for an interior view the plan around the room, with the camera as a red dot, a thick red stroke for where it looks
  and two thin red lines for the edges of its picture;
- the guide the painter worked from: for an exterior the drawing's own lines as the camera sees them; for an interior
  the grey model of the room, where each grey block on the floor is a piece of furniture at the place and size the
  plan draws it;
- the candidates, one picture per seed.

Open every picture of a view before you answer for it. For each candidate note its faults against the drawing, the
worst first, in a few words:

- outside: a window, door, balcony, storey, roof part or annex that the drawing does not show; one the drawing shows
  and the picture leaves out or changes in number, place, size or shape; a drawing symbol painted as a real thing (an
  arrow, a number in a circle, a level mark, hatch); writing or signs; a wall that should be blank and is not;
- inside: a wall, window or door the plan does not have, or one of the plan's missing; a piece of furniture moved,
  turned, missing or swapped for another kind; furniture where the guide has no block; a grey block left unpainted.

How pretty or photographic a picture is does not count, except to break a tie.

Then pick the candidate with the fewest and smallest faults. A made-up or missing opening or building part outweighs
any number of small differences in detail. When every candidate has a fault a client would not accept, still pick
the least bad one, and set `repaint` to true with `avoid`: one short sentence the painter can be told, saying what
must not be painted or what must be there ("no round windows on the ground floor side wall", "the sofa stays against
the left wall, facing right").

Answer with JSON only, in this form, one entry for every view of the job file:

    {"views": {"<view id>": {"pick": 1,
                             "faults": {"0": "three portholes on the blank side wall", "1": "none seen",
                                        "2": "an extra storey; shop signs"},
                             "why": "1 follows the elevation; 0 and 2 add openings",
                             "repaint": false, "avoid": ""}}}

`pick` is the seed number of the candidate as the job file names it. Write the JSON to the answer path of the job
file if you have a tool to write files; if not, your answer text is the JSON and nothing else.
