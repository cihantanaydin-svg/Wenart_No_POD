# WenArt v2: final report (Checkpoint 3)

19 December 2026. Branch `claude/pensive-archimedes-kbvvpr`. Client drawings and renders are not in this file or in
git: the sheets are in `results/run/<project>/` on the working machine.

## Step 11: a system for any drawing set (after Step 10)

You said: "The purpose is to have a generative system that can build any project that is given ... aim is not fixing the
individual projects." So this step fixed nothing in a project's own files. No pod ran; nothing was spent ($13.75 of $60).

What I had done by hand in Step 10 is now the system's own work:
- a plan look's reading faults go back to the reader of that sheet inside stage `plans`, and the corrected plan is checked
  again (it ran by itself on real20, real21+2, real09 and real19);
- a client's statement reaches the inspectors as settled (real19's plan look left the stacking alone without being told);
- a part taken from a plan ends under the roof (the two real04 columns I had removed by hand are back, cut by that rule).

Then drawing sets that no stage was ever built on went through the runner, every reader given only the job file the runner
wrote. The scoreboard has a second table for them.

| unseen set | what it is | result |
|---|---|---|
| real09 | a full permit set: 4 plans, 2 sections, 3 elevations, 5 storeys | sections 97 %, elevations 98 % (2 of 3 measurable), 60 of 60 elevation openings matched to plan openings, cut walls on plan lines 86 % |
| real21 | one building of a DWG that holds two; one typical floor plan, no section or elevation | 12 of 12 rooms within 5 % of their area texts, cut walls on plan lines 97 %; one storey, 5 questions for the client |
| real21+2 | the second building of that DWG, made a project of its own by the runner | 32 of 34 rooms within 5 %, plans 98 %; one storey, 7 questions for the client |

What the unseen sets showed, each built as a general feature and tested:
1. One DWG can hold several buildings: the set reader lists them and each becomes its own project (`<p>+2`).
2. A light well is a void open to the sky through every floor and the roof, not a small room with a slab.
3. A set can lack what a model needs (how many floors, a roof, the ground, windows). The readers write these as questions
   with what the model assumed, and `results/run/<p>/needs.md` goes out beside the clay; the answer comes back as a client note.
4. A plan that draws no windows gets guessed ones, flagged (your decision), and every balcony a glazed door behind it.
5. A plan look can say a terrace or courtyard is open to the sky where the model has roofed it over (part kind `void`).
6. The plan-cut pictures tint what is open to the sky and draw a glazed door apart from a window: two looks had reported
   faults that were only the picture's.

real19 keeps the client's note (your decision). Its plans were read again under the windows rule and it ran through every
stage by itself; it has 8 questions for the client.

Not done: the other seven unseen sets; a second run of real09 from scratch with today's prompts (its plans were read before
the light-well change, so the look found its wells solid and its attic terraces roofed over; the `void` part has not met
a real set yet); the ten golden projects have not been run again through the new stages; the outline measure still cannot
fill real09's south elevation; dormers per door group; the detail facts the build does not use.

## Steps 9 and 10: the ground, the floor plans and the detail sheets (after Step 8)

You said: "floor sections seems not counted into for these clays, for example real04 is nothing like the floor drawings also
there is info for the ground slopes gradients not taken into consideration", and then: "understand the drawings fully and
apply it to the clay ... all sections of the drawing properly understood and applied". Furniture and painting stay parked.
No pod ran and nothing was spent ($13.75 of the $60 so far).

What there is now for every golden project, in `results/step9/`: `<p>_clay.png` (the clay views on the drawn ground; a sloped
site has a second high view from the far corner), `<p>_plans.png` (each storey: the plan as drawn, the model cut level 1.2 m
above that floor, one over the other) and `<p>_sections.png`; the models are `results/run/<p>/<p>.blend` and `.glb`.

What was wrong, and what is built now:

1. The ground. Every model stood on one flat ground. real04's site plan puts the entrance side at 43.00 and the garden side
   at 40.00, so its basement is a full glazed storey on the garden side; the model had buried it. A reader now reads the
   ground round each building (site plan spot levels, then the ground lines of sections and elevations, then what a plan
   draws outside a storey's doors) and the model stands on a sloped ground through those points. Five sites slope or step
   (real04, real02, real13, real17, real26), four are level or nearly so, and real19's drawings give no ground level.
2. Every floor plan is counted. Code cuts the model level through each storey and lays the cut over that storey's plan sheet.
   The share of the cut walls that lie on a drawn line is in the scoreboard, and it is in every gate beside the elevations
   and the sections: a part that an elevation suggested and no plan draws is now dropped (real13 had one).
3. An inspector looks at each cut, floor by floor. What it found: walls and openings sit on the plans almost everywhere.
   Missing were solids the plans draw (columns, window piers, an entrance canopy, loggia side walls), and a few reading
   faults (real17's recessed entrance porch read as a straight wall, real10's pointed glazed bay built as two solid walls).
   The solids come in as parts placed by their plan outline, through the same gate as the other parts; the reading faults
   went back to the reader of that sheet, who corrected the plan.
4. The detail sheets. An audit of each set showed the sheets no stage read: system details, eaves and parapet details,
   guard, window and stair details, garden walls, pools. A reader now reads them into typed facts, and the build takes the
   sizes it had no value for (slab, sill, head, guard, eaves overhang) and builds window surrounds. Many of those sheets
   turned out to be plumbing, sewer or lift drawings, or strips of a plan's dimension chains: the reader says so.
5. Stairs are built in their drawn form: two flights with a landing for a U stair, open underneath (every plan look had
   reported one solid block).
6. real02 was read again: its plan titles and its section lay outside every sheet and no reader had seen them. It is now
   three storeys with a two-pitch roof on its slope (its ground comes from what the basement plan draws outside its glazed
   living room; the set has no site plan).

| project | ground round the building | cut walls on a drawn plan line (plans; lowest) | model on its elevations | model cut on its sections | differences the plan look still lists | plan parts in the model | plan readings corrected | facts from the detail sheets |
|---|---|---|---|---|---|---|---|---|
| real04 | -3.00 to +0.00 (10 points) | 95% (3; lowest 93%) | no elevations | 99% (1 of 1) | 4 | 2 of 4 | 0 | none |
| real02 | -3.00 to +0.00 (8 points) | 94% (3; lowest 93%) | no elevations | 99% (1 of 1) | 8 | 10 of 10 | 0 | none |
| real13 | -1.75 to +0.00 (8 points) | 87% (8; lowest 57%) | 95% (4 of 4) | 90% (4 of 4) | 15 | 20 of 22 | 0 | door_head, eaves, head, parapet, roof_slab, sill, slab, stair |
| real17 | -1.04 to +0.54 (7 points) | 95% (5; lowest 88%) | 97% (3 of 3) | 98% (2 of 2) | 14 | 4 of 4 | 12 | chimney, door_head, eaves, guard, head, roof_slab, slab, stair |
| real26 | -0.65 to +0.05 (7 points) | 95% (6; lowest 92%) | 96% (2 of 2) | 92% (2 of 2) | 12 | 2 of 4 | 0 | door_head, stair |
| real10 | flat at -0.50 | 96% (4; lowest 95%) | 90% (2 of 4) | 95% (2 of 2) | 11 | 6 of 7 | 2 | none |
| real15 | +0.00 to +0.35 (12 points) | 96% (2; lowest 95%) | 92% (4 of 4) | 92% (4 of 4) | 8 | 2 of 2 | 0 | door_head, eaves, garden_wall, guard, head, pool, roof_slab, sill, slab, stair |
| real07 | -0.50 to +0.00 (16 points) | 95% (2; lowest 93%) | 87% (4 of 4) | 88% (2 of 2) | 8 | 4 of 4 | 0 | eaves, garden_wall, plinth, roof_slab, slab, stair, surround |
| real06 | flat at +0.00 | 98% (2; lowest 96%) | 94% (4 of 4) | 93% (2 of 2) | 11 | 22 of 22 | 0 | none |
| real19 | no levels drawn: flat | 93% (4; lowest 80%) | no elevations | no sections | 0 | 0 of 0 | 0 | none |

Reading the table: the plan column is the share of the model's cut walls that lie on a drawn plan line (the lowest sheets are basements whose unnamed spaces the build fills, real13, and real19's wrongly stacked block). "Plan parts in the model" are the parts the gate kept, out of those the inspector wrote. Against Step 8, real13's section match went from 92 % to 90 %: its ground now follows the site plan's levels where the sections draw the south yard a little higher, and a part only an elevation suggested is out; real26's went from 87 % to 92 % and real07's elevations from 85 % to 87 %. Two of real04's attic columns were taken out by hand: their tops could not be read off the plan and they stood through the roof.

The plan looks still list differences that are not built yet: see "open" below. The numbers are in `SCOREBOARD.md`.

real19's set holds two blocks (A BLOK twice, B BLOK once, and a fourth plan of another block); the client's note says the
four plans are four floors of one building, and the model follows the note. The drawing itself says otherwise (different
footprints, different stair cores, the titles). You decided on 19 December 2026: the client's note stands. real19 then had
its own plan look, told not to report the stacking.

Open after these steps: light wells and sunk yards as pits in the ground, ramps, winding stairs, one gabled dormer per door
group (the build makes a flat one per opening), the detail facts the build does not use yet (parapet, plinth, garden wall,
pool, chimney, the fascia of boxed eaves), sending a plan look's reading faults back to the reader as a stage of the runner
(done by hand now), a roof plan the set reader filed as "other" (real06). Ten more drawing sets in `golden/` (real03, real08,
real09, real11, real12, real14, real16, real18, real20, real21) have never been run through this pipeline.

## Step 8: the clay models, built section by section (after Checkpoint 3)

You said: "Focus on the perfect clay of these buildings" and "understand the sections in the drawing, build section by
section". Painting, picking and furniture are parked. No pod ran and nothing was spent ($13.75 of the $60 so far).

What there is now for every golden project: fresh clay views of the outside, and the model as `results/run/<p>/<p>.blend`
and `.glb`. For the eight projects that have section drawings there is a sheet `results/step8/<p>_sections.png`: each
section as drawn, the model cut along that section's line, and one laid over the other. `results/step8/<p>_clay.png`
has the clay views. (Interior clay views were not rendered again.)

How a section is used. A reader finds each section's cut line on a plan. Code cuts the 3D model along that line and
draws the cut square-on over the section sheet. An inspector looks at that picture and writes typed fixes: a storey's
level or height, a roof plane's levels, a roof's break or overhang, a slab thickness, one window's sill and head, a part
that is not there. Code applies each fix and measures the model again against all elevations and sections; a fix that
makes the model worse is dropped. Every project with sections had two looks, some a third.

| project | cut model on its section sheets: outline match, first look | now | floors on the drawn level marks | model on its elevations | section fixes in the model (dropped) |
|---|---|---|---|---|---|
| real04 | 95 % (1 sheet) | 99 % | no marks | no elevations | 2 (1) |
| real17 | 97 % (2) | 98 % | 12 of 12 | 97 % | 9 (0), 1 refused |
| real10 | 95 % (2) | 95 % | 20 of 20 | 90 % | 10 (1), 12 refused |
| real06 | 94 % (2) | 94 % | 4 of 4 | 94 % | 4 (0) |
| real15 | 92 % (4) | 92 % | 8 of 8 | 92 % | 16 (1) |
| real13 | 84 % (2 of 4 usable) | 92 % (4 of 4) | 28 of 32 | 95 % | 4 (1) |
| real26 | 87 % (2) | 87 % | 12 of 12 | 95 % | 11 (4) |
| real07 | 87 % (2) | 88 % | no marks | 85 % | 8 (9) |

Read the table with care. The outline number only sees the silhouette of each cut. Most of what changed lies inside
the silhouette, so the number moves little while the cut itself comes much closer to the drawing: look at the sheets.
real13's jump is partly a measuring fault I fixed (the sheet's axis lines and a dimension chain closed a box above the
roof that was counted as building). real13's four floor misses are one level mark the drawing labels wrongly (-2.50 on a
line at -3.00). The refused fixes on real10 name storeys that share another storey's plan; the same fix on that plan
covers them.

What the cuts showed, and what the build does now:

- Every pitched roof was one solid block. It is now a slab 0.2 m thick, with the gable and knee walls rising to its
  underside, so the rooms under the roof are open as the sections draw them.
- real04's mansard has two pitches with the break where the section draws it, stands on the storey below, and ends in
  gable walls where the attic stands on the end facades (it came out as a pyramid; the section draws a full ridge).
- real17: the two terraces cut into the roof are open, their walls end under the slope beside them, and each terrace
  door stands in a box as the elevations draw it. Before, a wall block stood there to the full storey height. A second
  look added the five triangular roof dormers and a chimney.
- real13: the three terraces and the deck the roof plan draws at the corners of the roof storey are open (the vault
  covered them), and the vault ends flush with its gable walls.
- real26: three front dormers ran 5 to 9 m back across the roof; they now end 1.8 m behind their fronts. Four bathroom
  windows per the section sit high (sill 1.5 to 1.6 m).
- Towers are hollow. Dormer boxes end at the door's or window's head. A window under the roof that no elevation draws
  is not built. Stairs no longer stand through the roof.
- Window and door heights read off the sections: 22 fixes in six projects (a fix on a typical floor's plan covers every
  storey that uses that plan).
- Two solids in one place render black in clay: solids of one kind are now joined before rendering, and the ground is
  cut under a terrace slab. A roof part that starts just above its storey's walls (real07's wing roof) no longer floats
  over a dark slot: the walls rise to it.

What is still not the drawing (from the inspectors' notes, the most visible first):

- real19, real02 and real04 have no elevation sheets, and their plans draw few or no windows in the outer walls: their
  clay models have blank fronts in places. This is a limit of the drawings we have, not of the build.
- real26: its roof plan (45 %), its section (38 %) and its east elevation (top at +16.36) disagree about the main roof
  face. I tried the section's levels and a second reading of the roof plan; neither matched all four sheets better,
  so the roof is as before, with a level strip beside the tower. Its tower is about 0.5 m wider than the section draws.
- real07: the roof planes are still the weakest reading (87 % on sections, 85 % on elevations). Nine plane fixes from
  the section were dropped because the elevations contradict them, and one cut line is jogged.
- real13: the vault's curve is 0.35 m high at one wall and 0.18 m low at the crown; there is no field for its curve.
- real17: its A-A section draws a plain gable where the roof plan and all three elevations have a hip. The model
  follows the three. The eaves parapet exists only on the east side, and it is too deep.
- Everywhere: stairs are solid under the flight and have no landings; there is no stairwell hole in a slab; eaves
  boxes, cornices and beams under slabs are not built; outer walls are one layer, so the drawn outer face is often 0.1
  to 0.3 m outside the model's; dormers are flat-topped where the drawings draw small gables.

The checks I ran: 664 tests pass. Every change to the build was measured on all eight projects before it was kept; none
made a project's summed outline match worse by more than 0.002.

## Where it stands

One command takes a project from its DWG to its result sheets:

    python3 -m wenart2 run <project> [<project> ...] --pod --max-minutes 120 --max-usd 5

It ran on all ten golden projects. The code stages and the painting ran with no person. The AI stages (readers,
inspector, judges) ran as session subagents, because this environment has no Claude API key; the runner prints each
waiting job, a subagent answers it, and the same command goes on. With a key the runner calls the API itself
(`wenart2/ai.py`); that path is written and tested with a fake client, and has never met the live API.

The goal was client-grade renders about 90 % faithful to the drawings. It is not reached. Blind judges, asked about
geometry first, accept 5 of 7 street fronts, 5 of 7 corner views and 7 of 24 interior views. Outside, the pictures are
now recognisably the drawn building in most projects. Inside, the room and its openings are usually right and the
furniture is often in the wrong place.

## What the judges say (this round: 152 votes on 16 pairs and 22 single views)

A view is accepted with 3 of 4 votes. Exteriors are judged against the elevations the camera faces, interiors against
the plan with the camera drawn in.

| project | street front | corner | interior views accepted | notes |
|---|---|---|---|---|
| real13 | yes (4 of 4) | no (2 of 4) | 1 of 6 | the corner picture is the same as in round 2, when it drew 3 of 4 |
| real19 | not judged | not judged | 0 of 2 | no elevation the check could place; one room has no openings in the brief, so its two views are black and skipped |
| real10 | yes (4 of 4) | yes (3 of 4) | 0 of 2 | |
| real02 | not judged | not judged | 1 of 2 | no elevation the check could place |
| real04 | not judged | not judged | 1 of 2 | no elevation the check could place |
| real06 | yes (4 of 4) | yes (4 of 4) | 0 of 2 | both exteriors were refused in round 2 (0 of 8, 0 of 4) |
| real26 | yes (4 of 4) | yes (4 of 4) | 1 of 2 | first judged in this round |
| real17 | no (2 of 4) | yes (3 of 4) | 2 of 2 | the corner is round 2's picture: this step's lost to it 0 to 4 and was not kept; the attic room is not judged (one view renders black, one has no plan card) |
| real15 | yes (4 of 4) | yes (4 of 4) | 0 of 2 | the corner was refused in round 2 (1 of 4) |
| real07 | no (0 of 4) | no (0 of 4) | 1 of 2 | first judged in this round |

Pairs, the same view before and after:

- This step against round 2, exteriors: this step wins 7 of 10, 2 are the same picture (real13), 1 is worse (real17's
  corner: the painter put three portholes on a blank wall).
- This step against round 2, interiors: 1 win (real17), 3 near-identical pictures.
- real26 with the sheet's tag circles in the paint guide against without: without wins both pairs 4 to 0. A circle
  round a flat number was being painted as a round window.
- The 3D model with the inspector's parts against the model without them, square-on beside the elevation (80 votes,
  20 pairs): with wins in all 6 projects where the difference can be seen.

How to read an accept vote: it is not an absolute mark. The same picture drew 8 of 8 in round 2 and 2 of 4 in this
round (real06's living room), and a picture is refused more often when it stands beside a better one (real15's old
street front: 8 of 8 then, 0 of 4 now beside the new one). Pair verdicts are steadier, so the before and after pairs
above are the better evidence. Cells that fell on an unchanged picture: real13 corner (3 of 4 to 2 of 4), real06
interior (8 of 8 to 2 of 4), real10 interior (6 of 8 to 1 of 4). real17's street front fell from 8 of 8 to 2 of 4,
although this step's picture beat round 2's in its pair 4 to 0.

Why judges refuse a picture, from their one-line reasons:

- Outside: the painter adds something on a blank wall (portholes, an arched window beside a garage, an AC unit, shop
  signs); a drawing symbol is painted (slope arrows on real17); a side the reading or the model lacks (real07's side
  loggia, terrace and pergola); a top storey that sits inside a pitched roof is built as a box; a hip roof built as a
  gable.
- Inside: a sofa on the wrong wall or turned round, a piece missing, the whole layout mirrored, a door or window the
  plan does not draw. A room the plan draws empty gets furniture (real19), which the judges count against it.

## The scoreboard

`SCOREBOARD.md` has every number, counted by code. Against Checkpoint 2:

- Model against the elevations (share of the drawn outline the model covers): real06 92 to 95 %, real15 94 to 96 %,
  real17 99 to 100 %, real07 84 % and real26 96 % (new). Highest point: real13 0.5 m off to 0 m, real17 0.51 to 0.2 m.
- Rooms, storey levels, facade openings and v1 corrections are unchanged. No reading was redone in this step except
  roof levels and facade words for real07, real26 and real04.
- Views: see above. The count of judged views went from 15 to 38.

## What Step 4 added

- **Inspector loop on the model.** The inspector looks at the model laid over each elevation and writes the parts the
  drawing has and the model lacks (porch roofs, cross gables, chimneys, a lift tower, a portico, balcony hoods) as
  typed `extras` of the brief, each placed by two elevations. Code builds them. A gate measures each part by the
  outline; the judges settle what the gate cannot rate. 32 parts are in the models of 7 projects.
- **The runner.** Thirteen stages, each skipped when its outputs are there, so the command can be run again at any
  time. One pod serves several projects: all exteriors first, then all interiors.
- **Paint calls as jobs that are polled.** The slow interior model is no longer cut off by the pod proxy.
- **Room choice by rule:** one living room per flat type.
- **Faults found by running it for real, all fixed with tests:** a part placed along a north-arrow direction came out
  as a parallelogram (real13, real07); posts stood on the ground under first-floor hoods; a sheet's border frame was
  measured as the building (real26); a new pod's proxy answers 404 for some seconds, which failed two projects and
  one deploy; tag circles painted as round windows.

## Cost and time

Money: $11.22 of the $60, all on pods (`COSTS.md`). This step: $3.88 for four pods (21, 0, 59 and 13 minutes); one
start was stopped by the budget guard before any pod was made. No API spend: there is no key.

Machine time for one project, measured in this step:

| stage | time | where |
|---|---|---|
| ingest | 14 to 39 s | CPU |
| check | 1 to 9 s | CPU |
| model and the model over the elevations | 8 to 57 s | CPU |
| inspector's parts: place, gate | 14 to 67 s | CPU |
| views (Blender: clay, depth, normals, lines, masks) | 4 to 11 min | CPU, 4 cores |
| paint | 6 to 12 min, about $0.25 to $0.50 | one GPU: about 45 to 65 s an exterior (3 seeds and a refine), 80 to 120 s an interior |
| sheets | 2 s | CPU |

So about 12 to 25 minutes of machine time and under a dollar of GPU for a project, plus the pod's start (3 to 4
minutes, shared). AI stages as session subagents: the inspector 2 to 5 minutes a project, room words 40 to 90 s,
judges under a minute for 8 pictures. Reading a project (set, plans, sections and elevations, second look, whole-plan
look) was done in Steps 2 and 3 and not timed per project; it is the longest part, tens of minutes. Through the API
the AI stages would cost money: not measured, and my estimate from the subagents' token counts is $4 to $10 a project
at list prices, most of it reading.

## What works

- DWG to sheets, text and segments with handles: all ten projects.
- The check: rooms, openings and levels snapped to the DWG's lines and compared with the drawing's own numbers; a
  mismatch goes back to the reader with the evidence. No hand-written reading rule.
- The model sits on the elevations within centimetres for walls and openings; with the inspector's parts it covers 95
  to 100 % of the drawn outline on six of seven projects.
- Exteriors painted over the drawing's own lines keep the drawn facade: columns, arches, balusters, window surrounds,
  banding.
- The loop "inspector proposes, code applies, gate and blind judges decide" works and caught its own mistakes.
- The budget guard, the pod's own timer and "always take the pod down" held on every run, including the failed ones.

## What is open, in the order I would take it

1. **An AI look at each render before it is kept.** Most refusals are things the painter invented. The painter already
   makes three seeds of every exterior and keeps one by a number that cannot see an invented window. Keep all three,
   let the inspector pick or ask for a repaint. This is the missing half of stage 6.
2. **Interiors: the plan's furniture in the guide.** Words do not place furniture. Outside, the cure was the drawing's
   own lines through the camera; inside, the same can be done with the furniture outlines on the floor.
3. **A top storey inside a pitched roof** (real26, real17, real04, real13): walls up to the roof only, dormers at its
   windows, roof terraces cut in. Then hips on wings and roofs of several parts.
4. **The other drawing symbols** in the guide (slope arrows).
5. **Weak readings:** real07 (12 of 17 rooms, a side missing), real02 (24 of 36 rooms), real19 (a room without
   openings); three sets have no elevation the check could place.
6. **Run `wenart2/ai.py` live** once a key is there, and measure the API cost.
7. A room whose plan draws no furniture: judges want it empty, a client may not. This is a product decision.

## Keys

- `ANTHROPIC_API_KEY`: readers, inspector and judges through the API, so a run needs no person.
- `HF_TOKEN`: FLUX.2 dev (a gated model) as one more painter to try.

Neither is needed for what is reported here.

## Where things are

`CLAUDE.md` (how it works, what each step found), `SCOREBOARD.md`, `COSTS.md`, `PROGRESS.md`, `V1_SOURCES.md`;
`wenart2/run.py` (the runner), `wenart2/inspect/` (model over elevations, the paint guide, the inspector's job and
gate), `scripts/step4/` (the judges' material). 437 tests pass.
