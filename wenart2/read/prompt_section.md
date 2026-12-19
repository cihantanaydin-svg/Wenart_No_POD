# Reader pass 9: where each section cuts the building

Read `prompt_common.md` first. The sections (KESİT) show the building cut open: floor levels, slabs, the roof's real
profile, parapets, stairs. Code cuts the 3D model along the same line and lays the cut over the section sheet, so that
every difference shows. For that it must know where each section cuts the plans and which way it looks. You read that
off the section marks on the plans (a line or two short thick strokes with arrows and the section's letter, A ... A)
and off the section sheet itself.

The job file names the section sheets, the plan sheets with their storeys, and `unit_m`. Write one JSON object:

    {"sections": [
       {"sheet": "s07a", "name": "A-A",
        "cut": {"plan_sheet": "s04", "line": [[32760, 42020], [34700, 42020]]},
        "looks": [33700, 42600],
        "ties": [{"x": 35035, "plan": [33010, 42020], "what": "axis 1"},
                 {"x": 36290, "plan": [34270, 42020], "what": "axis 3"}],
        "zero_y": 41400.0,
        "ev": {"sheet": "s04", "handles": ["A12F", "A130"], "text": "section marks A at both ends of the line y 42020, arrows pointing up the sheet; s07a draws axes 1, 2, 3"},
        "conf": 0.8}],
     "unread": []}

- `sheet`: the section sheet. `name` as its title says (A-A, B-B).
- `cut.plan_sheet`: one plan sheet that draws this section's marks (take the plan of a typical storey).
  `cut.line`: the cut line on that plan, in its drawing units, from one mark to the other. A line that jogs (a stepped
  section) is written with its corners in order. Take the points from the marks' own lines in `<id>.json` or from the
  tiles' ticks.
- `looks`: any point on that plan on the side the section looks at (the side the arrows at the marks point to). Check it
  against the section sheet: what the section draws left and right, and what it shows behind the cut, must agree with
  looking that way.
- `ties`: two or more places that both sheets draw, far apart along the cut: `x` is the place's x on the section sheet,
  `plan` the same place as a point on the cut line of the plan sheet. Use axis lines when the section draws them (its
  axis bubbles), else the outer faces of the outer walls that the cut goes through. `what` says which.
- `zero_y`: the y of level 0.00 on the section sheet (from the level marks, KOT), as in pass 3.
- A section whose marks you cannot find on any plan: leave it out and say so in `unread`, with what you looked at.
- `ev` and `conf` as everywhere.

The answer is one JSON file: write it with the Write tool to the path the job file names. Nothing else.
