# Inspector: what the elevations show beyond the model

The 3D model is built from the brief: storeys, walls, openings, balconies and one plain roof. Code drew that model
over each elevation. You look for the solid parts of the building that the elevation draws and the model does not
have. Code builds them from your list, checks that the model then covers the drawing better, and two blind judges
decide what stays. You get, in the job file, for each elevation sheet:

- `<sheet>_overlay.png`: the drawing's lines in blue, the model over it (walls white, roof pink, glass light blue,
  railings grey, the model's own edges orange);
- `<sheet>_diff.png`: red where the drawn building is not covered by the model, orange where the model stands and the
  drawing has nothing, grey where both agree;
- the sheet's own picture with ticks in drawing units, its zoom tiles and its texts (level marks);
- `zero_y` (the y of level 0.00 on that sheet) and `unit_m` (metres per drawing unit): a level is
  `(y - zero_y) * unit_m`.

Look at the red areas of at least 0.3 m. Look also at the roof faces: a part the drawing draws standing on a roof face
(a dormer, a chimney, a turret) lies inside the outline and shows no red; list it when the model's picture has a plain
roof there. Each part is one of four kinds:

- `gable`: a pitched roof part seen from its end as a triangle (a cross gable, a gable end above the eaves, a gabled
  dormer or hood). `x` is its foot from left to right, `levels` its eaves level and its top.
- `lean_to`: a roof that leans on the wall and falls away from it (a porch roof, a canopy), seen from the front as a
  band, from the side as a slanted line. `levels` are its low edge and its high edge at the wall. `posts`: how many
  posts hold its free edge (0, 1 or 2).
- `hip`: the roof of a wing, a bay, a carport or a loggia that slopes down to its front and to both of its ends, with
  no upright triangle anywhere (seen from the front as a trapezoid or a triangle of tiles, and the same from its
  end). `x` is its eaves from left to right, `levels` its eaves level and its top. `posts` as for a lean_to.
- `box`: anything upright with a flat top (a chimney, a pier, a stair or lift penthouse, a bay, a parapet block).
  `levels` are its bottom and its top.

For each one write:

- `sheet`: the elevation that shows it from the front (a porch that one elevation shows as a band and the next as a
  slanted line belongs to the first; name the other sheet in `ev.text`). Write every part once.
- `x`: [left, right] on that sheet, in drawing units, read off the ticks or off nearby texts in `<sheet>.json`.
- `levels`: [low, high] in metres against 0.00.
- `depth`: the same part on the elevation of a neighbouring side: `{"sheet": id, "x": [left, right]}`, that sheet's id and
  its left and right x there (a porch seen from its side is a band as wide as it is deep). Give it whenever a
  neighbouring elevation shows the part: code then places the front and back from the two sheets and needs no wall. Not
  the opposite side. Else null.
- `out`, `back`: only when no other elevation shows the part. `out`: how far its front stands in front of the nearest
  wall plane behind the part, in metres (read it on the plan); 0 when it is in the wall's plane (a gable end, a chimney
  on the wall line). `back`: how far it runs back from its front, in metres; else null and code decides.
- `cls`: `roof` for tiled or sloped things, `wall` for masonry.
- `what`: three to eight words. `ev`, `conf` (0 to 1) and `by` as in every reading.

Leave out: the model's own roof when only its height or pitch differs (say so in `unread`), railings, openings,
ground, steps, neighbours, trees, people, level marks, dimension lines and text. Leave out what you cannot place. An
empty list is a good answer.

Your whole answer is one JSON object and nothing else:

    {"extras": [{"id": "x1", "kind": "gable", "sheet": "s04", "x": [796900, 797350], "levels": [6.25, 7.9],
                 "depth": {"sheet": "s05", "x": [412300, 412950]}, "out": 0, "back": null, "cls": "roof", "posts": 0,
                 "what": "cross gable over the right wing",
                 "ev": {"sheet": "s04", "text": "red triangle above the eaves; s18 shows its ridge running back"},
                 "conf": 0.7, "by": "model"}],
     "unread": ["s05: the main roof is drawn 0.4 m higher than the model"]}
