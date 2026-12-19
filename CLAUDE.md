# WenArt v2

Goal: a Turkish permit drawing set (one DWG: plans, sections, elevations, site plan) in; client-grade renders out
(interiors of each flat type, exteriors of the building), about 90 % faithful to the drawings, in hours, for a few
dollars, with no person in the loop. The picture comes first. v1 (`_v1/`, read-only, git-ignored) is only a quarry.

## Pipeline (`wenart2/`, keep each part small)

1. `ingest` (code): DWG to DXF with LibreDWG; split the sheets; per sheet a PNG at a fixed scale and an index of
   lines, arcs, blocks and texts with handles and layers.
2. `read` (AI): a frontier model reads each sheet with its texts and writes the brief (`wenart2/brief.schema.json`).
3. `check` (code): snap rooms, walls and openings to the DWG's lines; compare with the drawing's own numbers (area
   texts, dimension chains, level marks, the area table, window tags, section heights). A mismatch goes back to the
   reader with the evidence. No hand-written reading rules.
4. `build` (code): plain parametric Blender. Only what the cameras need.
5. `render` (code + AI): cameras; a guide pass (clay, depth, normals, lines, masks); an image model paints the
   photograph, keeps the geometry and furnishes the rooms. One style reference per project.
6. `inspect` (AI): an inspector writes typed fixes to the brief; code applies them; two blind judges keep a fix only
   when the after-view matches the drawing better.

## The only rules

- Secrets live in the environment. Never in git, logs or reports.
- Client drawings and renders stay in this private repository or in private storage.
- Budget: $60 of pods and API calls for the whole job, at most $10 a pod. Ask before going past it. Every spend
  gets a line in `COSTS.md`.
- Nothing of v1 is deleted or overwritten, on GitHub or on the RunPod volume. v2 writes under `/workspace/v2/`.
- Small and simple: models over rules. A new rule stays only if it raises the scoreboard.
- `SCOREBOARD.md` is the only measure. A change stays only when the scoreboard does not get worse.
- `PROGRESS.md`: one dated line per working session. Simple English everywhere.
- Every piece taken from v1 has a row in `V1_SOURCES.md` and a test here. Never take v1's rule reader, its
  thresholds (`defaults.yaml`), its reading-check gates, its rule-heavy Blender build or its `CLAUDE.md` rules.

## Roles (`.claude/agents/`)

The orchestrator plans, briefs, merges, runs pods, keeps the budget and reports. It writes little code.

| role | model | job |
|---|---|---|
| scout | haiku | find, count, run tests, make sheets; never edits code |
| researcher | sonnet | model cards, prices, licences, products; one table with links |
| builder | sonnet | one scoped task with tests in its own worktree |
| reviewer | opus | one review per change, blocking items only |
| reader | opus | sheet images to the brief JSON |
| inspector | opus | views and renders against the drawings; typed fixes |
| judge | opus | blind A/B verdicts in strict JSON |

- A brief to a subagent: goal, files, done test, answer format (at most 15 lines plus paths).
- At most 3 subagents at a time. A builder that fails twice gets a smaller task or opus.
- Builder worktrees: `git worktree add .claude/worktrees/<task> -b <task> HEAD`.
- Blind judging: images named A and B in random order; two judges, both orders each; a side wins with 3 of 4
  votes, anything else is a tie. The orchestrator never judges a pair.

## How to run a project

    python3 -m wenart2 run <p> [<p> ...] --pod --max-minutes 120 --max-usd 5   # golden/<p>/*.dwg to results/run/<p>/ sheets
    python3 -m wenart2 status <p>                                             # one line per stage (out/<p>/run.json)

Stages: ingest, read_set, resheet, read_sheets, check, second_look, whole_plan, ground, details, model, roof, extras, structure, sections,
section_fixes, plans, furniture, views, room_words, paint, pick, sheets. A stage whose outputs are there is skipped; `--until STAGE` stops early; `--redo STAGE`
forgets a stage and the later ones. An AI stage is answered through the Claude API when `ANTHROPIC_API_KEY` is set (`wenart2/ai.py`, not yet
run live). Without a key the runner prints the waiting job files (role, path) and exits 3; session subagents answer
them and the same command goes on. Exit 4: painting needs a pod (`--pod` starts one and always takes it down; at most
about two hours of projects a run).
A set that draws more than one building: the set reader reads one and lists the others in set.json `buildings`, and
the runner makes each a sibling project `<p>+2`, `<p>+3` (`out/<p>+2/`, `results/run/<p>+2/`) that links to `<p>`'s ingest
files, takes its client notes and reads only its own building. `run <p>` runs the siblings after `<p>`, the same stages,
and `status <p>` lists them after it; a sibling makes no siblings.

The same by hand, stage by stage:


    python3 -m wenart2.ingest golden/<p>/<file>.dwg --out out/<p>/ingest        # sheets, PNGs, tiles, index
    # readers (subagents): prompts in wenart2/read/, outputs out/<p>/read/set.json, plan_<sheet>.json, vertical.json
    python3 -m wenart2.check out/<p>/ingest out/<p>/read --out out/<p>/check     # brief.json, check.json, mismatches.json
    python3 -m wenart2.check packets out/<p>/ingest out/<p>/check --out out/<p>/second   # readers answer <id>.answer.json (prompt_second_look.md)
    python3 -m wenart2.check apply out/<p>/read out/<p>/second                          # then run check again
    python3 -m wenart2.read.ground out/<p>/check/brief.json out/<p>/ingest out/<p>/read   # job: the ground's levels (answer read/ground.json), then check again
    python3 -m wenart2.read.details out/<p>/check/brief.json out/<p>/ingest out/<p>/read  # job: the detail sheets (answer read/details.json), then check again
    python3 -m wenart2.build out/<p>/check/brief.json --out out/<p>/build --blend   # the 3D model alone: model.blend, model.glb
    python3 -m wenart2.build out/<p>/check/brief.json --out out/<p>/build --exterior --interior "<storey>/<room id>"
    python3 scripts/pod.py up --purpose "..." --max-minutes 120 --max-usd 5 --min-vram 32 && python3 scripts/pod.py deploy
    python3 -m wenart2.inspect elevations out/<p>/build out/<p>/check out/<p>/ingest --out out/<p>/inspect   # model over each elevation
    python3 -m wenart2.inspect job out/<p>/check out/<p>/ingest out/<p>/inspect --out out/<p>/read/jobs/extras.md --answer out/<p>/read/extras.json
    python3 -m wenart2.check ... ; python3 -m wenart2.inspect gate out/<p>/check out/<p>/ingest out/<p>/read   # the inspector's parts: placed, then measured
    python3 -m wenart2.inspect structure-job out/<p>/check out/<p>/ingest out/<p>/inspect --out out/<p>/read/jobs/structure.md --answer out/<p>/read/structure.json
    python3 -m wenart2.check ... ; python3 -m wenart2.inspect structure-gate out/<p>/check out/<p>/ingest out/<p>/read   # roof and top-storey fixes: applied, then measured
    python3 -m wenart2.inspect sections out/<p>/build out/<p>/check out/<p>/ingest --out out/<p>/inspect   # the model cut along each section line, over its sheet
    python3 -m wenart2.inspect sections-job out/<p>/check out/<p>/ingest out/<p>/inspect --out out/<p>/read/jobs/section_fixes.md   # answer: read/section_fixes.json
    python3 -m wenart2.check ... ; python3 -m wenart2.inspect sections-gate out/<p>/check out/<p>/ingest out/<p>/read   # fixes from the sections: applied, then measured
    python3 -m wenart2.inspect plans out/<p>/build out/<p>/check out/<p>/ingest --out out/<p>/inspect   # the model cut through each storey, over its plan
    python3 -m wenart2.inspect plans-job out/<p>/check out/<p>/ingest out/<p>/inspect --out out/<p>/read/jobs/plans.md   # answer: read/plan_look.json
    python3 -m wenart2.inspect plans-merge out/<p>/read ; python3 -m wenart2.check ... ; python3 -m wenart2.inspect gate ...   # its parts as extras, then measured
    python3 -m wenart2.inspect drawn out/<p>/build out/<p>/check out/<p>/ingest      # views/<id>/lines_drawn.png: the elevations' lines through each camera
    python3 -m wenart2.paint.views out/<p>/build --brief out/<p>/check/brief.json --style "..." --seeds 3 --refine \
        --lines lines_drawn --check out/<p>/check --ingest out/<p>/ingest --words out/<p>/read/room_words.json --tag <name>
    python3 scripts/pod.py down                                                   # always; it writes the COSTS.md row
    python3 -m wenart2.sheet --title "..." --out results/<step>/<name>.png "drawing=..." "guide=..." "v2=..." "v1=..."

Found in Step 1: line control at scale 1.0 holds geometry and lets the model furnish; depth control and starting
from clay do not help; name the windows in the prompt or a rectangle on a wall may become a picture. FLUX.2 klein
(an edit model, from the clay image) looks more like a photograph outdoors and keeps glass guards, but changes more
geometry; judges took Z-Image indoors and klein outdoors, and accepted no exterior yet (missing facade features).
The line guide carries a guard's shape, not its material. The geometry-kept number is not calibrated. The reader
writes its JSON to one file (tools Read, Write). Plans of one set are stacked on a shared axis crossing (`anchor`).
A project may come with client notes (`golden/<p>/client_notes.md`: the client's own statements, for example which
untitled plan is which floor); the reader gets them and they count as evidence (user decision, 18 Dec 2026).
What the model depends on and no sheet gives (how many floors, a storey's height, windows a plan does not draw) the readers
write as `needs`, each a question with what the model assumed; the check collects them (`check/needs.json`, `brief.needs`),
and `needs <p>` and the sheets stage write them beside the model as `results/run/<p>/needs.md`. The client's answers go into
the client notes, and on the next run the readers build from them and stop asking.
Readers run as session subagents until a key is added (user decision, 18 Dec 2026).
Found in Step 2: the reader names the real sheets (a part of an ingest sheet, or several joined); `ingest resheet`
gives each its own picture, texts and segments. A set without axes stacks on a shared point the set reader names (a
stair core). Area texts are often wrong or round: the second look settles them as `drawing_disagrees` with the
dimension chains, and the scoreboard counts those beside the misses. Elevation titles can contradict the north arrow:
the check picks the wall by fit. Readers skip a mirrored flat's openings unless told; the second look adds them.
Found in Step 3: a reader who sees its brief drawn over the sheet (`check overlay`, pass 5) finds what is missing.
Exteriors: an edit model (klein) with the clay picture, the elevation sheets the camera faces as reference images and
the reader's own words about each front paints the facade features the 3D model lacks; judges accept those and no
plain render. The words matter more than the reference picture: name only what the reader saw. Interiors: judges
took Qwen-Image-Edit over klein over Z-Image; Qwen is ten times slower and times out behind the pod proxy with
references. The kept number ranks the models the other way round from the judges: do not pick a model by it.
The RunPod volume's quota is full: v2 keeps models on the pod's own disk and writes nothing to the volume.
Found after Checkpoint 2 (the user: "geometry is off, it is nothing like drawings"): the 3D model sat on the elevations
within centimetres except roofs and railings (`inspect elevations` draws one over the other); the drift came from the
image model. The cure is the drawing itself as the guide: `inspect drawn` puts each elevation's own lines onto the model
and through the camera, and a line-controlled painter (Z-Image, scale 1.0) paints over them; `ext_front` is the square-on
street view to hold beside the elevation. Left out of that guide: roof hatch, the drawing's symbols on glass (only upright
and level bars stay), lines the model already has; where the drawing is in detail (balusters) it wins over the model's
lines. An edit model over that render (klein) looks more like a photograph but adds gables, annexes and cladding again:
judges, asked about geometry first, took the plain line-controlled render (3 to 1) and accepted 4 of 5 street fronts.
Plans and elevations disagree by 0.2 to 0.45 m about where some windows sit (15 of 16 second looks): outside, the model
follows the elevation in place, height and sill. Readers also write `roof.top`, `roof.eaves`, railing kinds, words about
each front (`facade.sides[].details`) and about each interior view (`read/room_words.json`, pass 6, prompt_room.md).
Interiors: Qwen from the clay picture with those room words is accepted on 3 of 4; Z-Image interiors are not (furniture
sketched on walls). A room whose plan draws no furniture: judges take the empty room, a client may not (open question).
Qwen needs about 120 s a picture on an A100 and the pod proxy cuts a call at about 100 s: use a faster GPU or make the
paint call a job that is polled. Open: what the drawing shows beyond the plain model (a porch, cross gables, chimneys) is
in neither the model nor the guide. Never edit a module that a running job imports in two steps: write the whole change
at once.
Found in Step 4: what the drawing shows beyond the plain model comes in as `extras` of the brief (box, gable, lean_to):
the inspector reads them off the model laid over each elevation (`inspect job`, prompt_extras.md) and places each by two
elevations (`depth`: its extent on a neighbouring side); `out`/`back` from one sheet landed a porch 2.4 m off. A gate
measures each part by the outline (IoU summed over all fitted sides): better stays, worse goes, no change is left to the
judges. The outline measure is too strict with a rough part: a porch roof built as one slope where the drawing has a hip
was dropped, and the judges took the model with it 4 to 0; a judges' verdict pins a part (`"judged": "kept"`). Judges
compare model variants square-on beside the elevation (`scripts/step4/extras_variant.py`, `extras_pairs.py`): the model
with the inspector's parts won in all 6 judged projects. An elevation's outward direction can follow the north arrow
and lean 30 degrees off its wall: lay parts out square to the wall, never along that normal. A sheet's border frame can
be measured as the building: `without_frame`. Paint calls are jobs that are polled, so a slow model is not cut by the pod
proxy. The proxy answers 404 for a new pod for some seconds after its first good answer: the painter waits through it.
Rooms: one living room per flat type (`read/rooms.py`); a room without openings in the brief renders black and is
skipped. Open after Step 4: `wenart2/ai.py` has never met the live API.
Found in Steps 6 and 7 (the user: "focus on structural precision" and "having a 3d blender model"; furniture is built
and parked): the roof is where the model was least like the drawing. A reader reads every slope off the roof plan as a
plane (outline, fall, slope, levels: pass 8, prompt_roof.md) and the roof is built from the planes; a gate keeps them
when the outline match is not worse (kept in 3 of 4 projects, about 2 % closer; the fourth lost by 0.002 and the judges
took it 4 to 0 on both sheets, so it is pinned with `"judged": "kept"`). Planes replace the extras they cover. A lower
roof without a level mark is left to the extras. A top storey whose ceiling is above the eaves ends under the roof, with
a dormer at each opening that reaches above it. The inspector also fixes the roof's levels, a storey's height and an
extra's kind (`hip`) (stage `structure`, prompt_structure.md); its gate drops one fix at a time, because fixes to one
roof depend on each other. An elevation's outward direction is square to its wall (`mapping.wall_directions`): with the
north arrow's, a side front counted as facing the street camera and its words and lines went into that picture. The
extras prompt also asks for parts on a roof face (dormers lie inside the outline and show no red). Judges on model
pairs, square-on beside the elevation: the new model wins 4 to 0 on every judged sheet of 5 projects; real13 is split
(one side each), real17 a tie before its plane roof. Every project gets `results/run/<p>/<p>.blend` and `.glb`
(storeys as collections, cameras, materials by class). All seeds of a painted view are kept and an inspector picks
(stage `pick`). Open: a wall behind a terrace cut into the roof gets a tall dormer box; dormers are flat-topped; an
overhang past 0.6 m beyond the storey below is cut (`ROOF_REACH`) unless planes give the edge; a project without fitted
elevations cannot gate its planes; a second extras look after the model changed is merged by hand.
Found in Step 8 (the user: "focus on the perfect clay of these buildings" and "understand the sections ... build section by
section"; painting, picks and furniture are parked): the sections are the structural truth. A reader names each section's
cut line on a plan (pass 9, prompt_section.md); `inspect sections` cuts the model along it and lays the cut over the section
sheet; an inspector writes typed fixes off that picture (stage `section_fixes`, prompt_sections.md): storey levels and
heights, roof planes (`high = low + tan(pitch) * run`; a plane with no `high` is cut flat at the roof's top), a roof's break
and overhangs (`end_overhang`), sizes used all over (slab, sill, head, guard), one opening's sill and height (cut by the
section or seen behind it), an extra that is not there (`drop`). The job file lists what the inspector needs to name things:
the openings each cut crosses and shows, the extras it cuts or shows, each plane's run. Every gate sums the outline match
over elevations and sections. A second look after the model changed adds fixes with new ids (t1...) and all are gated again.
What the cuts showed and the build now does: every pitched roof is a slab 0.2 m thick (planes or one form) with gable and
knee walls up to its underside, so rooms under the roof are open; a mansard has two pitches (`break`, `break_in`), stands
on the storey below and ends in a gable where the attic's wall stands on the end facade (a pyramid came out where the
section drew a full ridge); a tower is a ring of walls; a terrace the roof plan cuts into the roof is open (also under a roof of one
form), its walls end under the slope beside them and its door stands in a dormer box as long as the wall; only an opening at
the footprint's edge gets a dormer (none when its head ends inside the roof slab), a dormer ends at the opening's head, and
one the roof never closes is 1.8 m deep; an attic
opening no fitted elevation draws is not built; a gable part whose ridge runs along the fall of the plane under it is a
dormer on the roof and stays when planes come. Overlapping solids are fused per class before the views and the saved model
(two solids in one place render black). A section sheet's silhouette leaves out DIMENSION entities (a chain across the axis
lines closed a box above the roof that the fill took for building) and skips the box-share check. Drawings contradict
themselves: real17's A-A draws a plain gable where its roof plan and three elevations have a hip (two sources win over one);
a ground-level fix can be right on two sides and wrong on two. Floors sit on the drawn level marks in every project.
Open: stairs are solid under the flight and have no landings; boxed eaves and cornices; walls
are one layer (the drawn outer face is often 0.1 to 0.3 m out); a hip with a second, lower hip end; the scoreboard's
outline measure counts enclosed air (balcony bays) as building on the drawing's side.
Found in Step 9 (the user: "floor sections seems not counted ... real04 is nothing like the floor drawings ... ground slopes
gradients not taken into consideration"): the models stood on one flat ground, so a hillside villa's basement, a full glazed
storey on its garden side, was buried. A reader reads the ground round the building (pass 10, prompt_ground.md: site plan
spot levels, then the ground lines of sections and elevations, then what a plan draws outside a storey's doors) as points
(`site.ground`); the build lays triangles through them, level past the last points, cuts the ground under what stands in it,
and the cameras stand on it (a street camera rises just enough to see the building's foot over a step; a sloped site gets
`ext_high_2` from the far corner). An elevation's ground is the ground at its nearest front, and its silhouettes end at that
profile; a level line that runs past both ends of the building is left out (drawn ground and level-mark lines made sheets
unmeasurable). Every floor plan is counted: `inspect plans` cuts the model level 1.2 m above each storey's floor and lays the
cut over that storey's plan sheet; the share of cut walls on a drawn line joins every gate's sum beside the outline match
of sides and sections (a part an elevation suggested and no plan draws is now dropped), and the scoreboard has the column.
An inspector looks at the cuts floor by floor (stage `plans`, prompt_plans.md) and writes `parts`: solids the plans draw
and the model lacks (columns, piers, canopies, low walls, steps), placed by their plan outline and gated like the other
extras. What the plan looks showed: walls and openings sit on the plans almost everywhere; a window above the cut plane
(a bathroom's, a landing's) is not missing and is marked; real19's set holds two blocks and the client's note stacks them
as one building: the note stands (user decision, 19 Dec 2026), so a plan look there does not report the stacking. Strays (titles and a section outside every sheet) are listed in the set job;
real02 was read again with them (three storeys, a two-pitch roof). The runner redraws plan overlays older than the brief.
On a slope a terrace above the ground gets its guard; a roof of one form is a slab over the top storey's terraces.
The user then: "understand the drawings fully and apply it to the clay ... all sections of the drawing". An audit of each
set's sheets by role showed what no stage read: the detail sheets (role "other"). Reader pass 11 (prompt_details.md, stage
`details`) reads them into typed facts (slab, sill, head, door head, guard, parapet, eaves, roof slab, window surround,
plinth, garden wall, stair, pool, chimney); the check keeps the surest fact of each kind (`brief.details`) and gives the
build the sizes it has no value for; a size a detail writes beats the first reader's estimate and an inspector's typed fix
beats both. The build makes window surrounds from them. Many "other" sheets are not details at all (plumbing, sewer, lift,
tables, strips of a plan's dimension chains): the reader says so and gives no fact. A stair is built in its drawn form
(`form` straight, u, l; `first`: the half the first flight takes), flights and landings as slabs, open underneath. A plan
look's reading faults go back to the reader of that sheet, who corrects the plan file (a recessed porch is a step in the
outline) and lists the changes in `read/planfix_<sheet>.json`; the corrected plan then passes the second look again.
The planfix loop is part of stage `plans`: a corrected reading sends the run back to check, and the second look asks again
in new rounds, where an older answer counts only for an item the planfix did not change.
Open: light wells and sunk yards as pits, ramps, winding stairs, one gabled dormer per door group (the build makes a flat
one per opening), the facts the build does not use yet (parapet, plinth, garden wall, pool, chimney, boxed eaves' fascia),
a roof plan the set reader calls "other" (real06).
Found in Step 11 (the user: "the purpose is to have a generative system that can build any project that is given ... aim is
not fixing the individual projects"): a fix that lives in one project's files is not a fix. What had been done by hand became
the system: a plan look's reading faults go back to the reader inside stage `plans` (prompt_planfix.md), client notes reach
the inspectors as settled facts, a part taken from a plan ends under the roof, a level site is flat. Then drawing sets no
stage had ever seen went through the runner, every reader given only the line the runner prints. What they showed, each built
as a general feature: one DWG can hold several buildings (the set reader lists them and each becomes a sibling project,
`<p>+2`); a light well (AYDINLIK) is a void open to the sky through every floor and the roof, not a room with a slab; a later plan look adds to the
earlier parts and never doubles one; a void is measured on the plans alone, where the cut counts the roof too (a section's
outline takes the air over a terrace for building when the roof is seen beyond it); a set
can lack what a model needs (one typical floor and no word on how many floors, no section, no windows drawn): the readers
write `needs` (the question for the client, what the model assumed) and `results/run/<p>/needs.md` goes out beside the clay;
the client's answer comes back as a client note. A plan that draws no windows gets guessed ones (one per room on an outer wall, `by` "inferred") and the need "windows"
(user decision, 19 Dec 2026: "Guess and flag them"). A window the plan draws inside the outline under the roof slope (it
leads out and stands in no wall) gets a dormer where it is drawn: its front on the window's line, the slope going on below
it; the dormer takes the window's form, as wide as it, a gable over a pointed window (its roof follows the head, ridge at
the apex), a flat lid without overhang over a level head; an opening's `rooms` say whether it is between rooms, the distance from
the edge only when they do not. A roof tower stands for a box an elevation gave, never for a part a floor plan gave: columns
under a lift core stay. A void the plans keep and a section or elevation draws roofed is kept (the plans win), marked `denied_by`
by the gate, asked as a need and noted on the scoreboard. The floor over a stair that rises to the next storey is open over its outline (the stairwell), inside the outer walls, whether or not that plan draws a room there; the plan cut draws a line at every step and the storey's own flight above the cut light. A stair's outline and the stairwell over a stair from below are open space, never wall fill, and a stair a plan draws where it arrives (it climbs from the floor below to this one, over that storey's stair) is built once, below. Rule for the orchestrator: on an unseen set never add a hint to a job;
a place where a person had to step in is a fault of the system to fix for every set.
A later plan look sees the parts earlier looks added, listed by id in its job: it writes a misplaced one again under its id
(it replaces the old one and is gated again) or drops one the plans do not draw. The scoreboard's plans column counts the
faces of the cut walls on a drawn line, as the gates do, so a drawn column no longer lowers it.
This repository is public on GitHub: `golden/`, `out/` and `results/` stay out of git until it is private.

## Where things are

`golden/<project>/` the golden set (DWG, truth, v1 renders) · `out/` run outputs (git-ignored) ·
`results/<step>/` what is kept from a run (sheets, scoreboard inputs) · `scripts/` setup and the pod runner ·
`docs/` the drawing conventions (hints, never rules) and the research tables.
Setup in a fresh cloud session: `bash scripts/cloud-setup.sh` (LibreDWG and Blender into `~/.cache/wenart2`).
Tests: `python3 -m pytest -q`.
