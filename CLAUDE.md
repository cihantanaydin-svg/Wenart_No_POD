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

## Where things are

`golden/<project>/` the golden set (DWG, truth, v1 renders) · `out/` run outputs (git-ignored) ·
`results/<step>/` what is kept from a run (sheets, scoreboard inputs) · `scripts/` setup and the pod runner ·
`docs/` the drawing conventions (hints, never rules) and the research tables.
Setup in a fresh cloud session: `bash scripts/cloud-setup.sh` (LibreDWG and Blender into `~/.cache/wenart2`).
Tests: `python3 -m pytest -q`.
