# Reader pass 3: sections and elevations

Inputs: the section and elevation sheets (`<id>.png`, tiles, `<id>.json`), `unit_m`, and the storeys of pass 1.

Write this JSON:

    {"storeys": [ {"name", "level", "height", "ev", "conf", "by"} ],
     "roof":    {"form", "pitch", "overhang", "parapet", "ridge", "ev", "conf", "by"},
     "facade":  {"bands": [ {"storeys", "material", "colour", "ev", "conf", "by"} ],
                 "sides": [ {"side", "sheet", "openings": [ {"storey", "kind", "x", "width", "height", "sill", "shape", "arch_rise", "spans"} ],
                             "ev", "conf", "by"} ]},
     "site":    {"ground_level", "ev", "conf", "by"},
     "unread":  [ "..." ]}

- `storeys`: confirm or correct pass 1 from the sections: each storey's floor level (level marks) and its floor to
  floor height. Say in `ev.text` which marks you used. Write only the keys shown above (no `sheet`, no `like`).
- `roof`: the form (flat, terrace, gable, hip, shed, mansard) from the sections, elevations and the roof plan;
  the pitch in degrees (from a written slope such as %33, or measured off the section); the eaves overhang; the
  parapet height for flat and terrace roofs; `ridge`: the plan axis the ridge runs along (x or y).
- `facade.sides`: one per elevation sheet. List every opening it draws: its storey, kind, the sheet x of its centre
  (drawing units), its width, height and sill in metres (measured against the level marks and `unit_m`).
  `shape` as drawn: rect, arch (a round or segmental arch on top, with `arch_rise`, the height of its curved part),
  pointed_arch, or round (a circle). A tall opening or glass panel that runs through several storeys is ONE opening,
  on its lowest storey, with `spans` (how many storeys) and its full height.
- `facade.bands`: the materials and colours the elevations show or note, per band of storeys (for example a stone
  base on the ground storey, render above). Quote the note when there is one.
- `site.ground_level`: the level of the ground line at the street side.
