# WenArt v2: final report (Checkpoint 3)

19 December 2026. Branch `claude/pensive-archimedes-kbvvpr`. Client drawings and renders are not in this file or in
git: the sheets are in `results/run/<project>/` on the working machine.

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
