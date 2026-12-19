# Scoreboard

Written by `python -m wenart2.scoreboard`. Every number is counted by code from the check's outputs, the drawing's own
texts and the user's truth files. A blank cell means there is nothing to count yet.

| project | rooms within 5 % of area text: as read | after the snap | storey levels on a level mark | facade openings matched | v1 corrections that hold | 3D model against elevations: outline match; covers, outside, top | 3D model cut along the sections: outline match; floors on their marks | 3D model cut level through each storey: cut walls on a drawn plan line | views accepted by judges | $ | min |
|---|---|---|---|---|---|---|---|---|---|---|---|
| real13 | 54 of 59 | 51 of 59 (+7 where the text disagrees with the drawing's dimensions) | 7 of 8 | 74 of 83 | 0 of 0 (4 untestable) | 95%; 99%, 4%, 0 m (4 of 4 sides) | 90% (4 of 4 sections); floors 28 of 32 | 87% (8 plans; lowest 57% on s03a) | 2 of 8 | 3.55 | 133 |
| real19 | 60 of 62 | 60 of 62 (+2 where the text disagrees with the drawing's dimensions) | no level marks | 0 of 0 | 0 of 0 (1 untestable) | no usable side | no usable section | 99% (4 plans; lowest 99% on s06) | 0 of 2 | 5.05 | 127 |
| real10 | 1 of 1 | 1 of 1 | 10 of 10 | 205 of 206 | 69 of 73 (57 untestable) | 90%; 100%, 9%, 1.21 m (2 of 4 sides) | 95% (2 of 2 sections); floors 20 of 20 | 96% (4 plans; lowest 95% on s05) | 2 of 4 | 3.57 | 133 |
| real02 | 20 of 26 | 20 of 26 (+6 where the text disagrees with the drawing's dimensions) | no level marks | 0 of 0 |  | no usable side | 99% (1 of 1 sections) | 94% (3 plans; lowest 93% on p1) | 1 of 2 | 2.38 | 68 |
| real04 | 20 of 26 | 20 of 26 (+4 where the text disagrees with the drawing's dimensions) | no level marks | 0 of 0 | 0 of 0 (2 untestable) | no usable side | 99% (1 of 1 sections) | 95% (3 plans; lowest 93% on s12) | 1 of 2 | 0.75 | 21 |
| real06 | 12 of 12 | 12 of 12 | 2 of 2 | 21 of 21 | 1 of 1 (8 untestable) | 94%; 96%, 2%, 0.01 m (4 of 4 sides) | 93% (2 of 2 sections); floors 4 of 4 | 98% (2 plans; lowest 96% on s09) | 2 of 4 | 2.67 | 59 |
| real26 | 48 of 51 | 49 of 51 (+2 where the text disagrees with the drawing's dimensions) | 4 of 6 | 26 of 30 |  | 96%; 99%, 4%, 0.18 m (2 of 2 sides) | 92% (2 of 2 sections); floors 12 of 12 | 95% (6 plans; lowest 92% on s05) | 3 of 4 | 3.88 | 93 |
| real17 | 55 of 55 | 55 of 55 | 6 of 6 | 59 of 59 | 0 of 0 (9 untestable) | 97%; 99%, 2%, 0.22 m (3 of 3 sides) | 98% (2 of 2 sections); floors 12 of 12 | 95% (5 plans; lowest 88% on s02) | 3 of 4 | 2.65 | 59 |
| real15 | 28 of 30 | 28 of 30 (+1 where the text disagrees with the drawing's dimensions) | 2 of 2 | 41 of 44 | 2 of 3 (2 untestable) | 92%; 97%, 6%, 0.62 m (4 of 4 sides) | 92% (4 of 4 sections); floors 8 of 8 | 96% (2 plans; lowest 95% on s10) | 2 of 4 | 4.30 | 106 |
| real07 | 12 of 17 | 12 of 17 (+4 where the text disagrees with the drawing's dimensions) | no level marks | 22 of 22 | 4 of 6 (12 untestable) | 87%; 90%, 4%, 0.4 m (4 of 4 sides) | 88% (2 of 2 sections) | 95% (2 plans; lowest 93% on s09) | 1 of 4 | 3.57 | 84 |

Unseen drawing sets (`golden/UNSEEN.txt`): never used while the system was built; each ran through the runner with every reader
given only the job file the runner wrote. A name with `+2` is a second building of the same DWG.

| project | rooms within 5 % of area text: as read | after the snap | storey levels on a level mark | facade openings matched | v1 corrections that hold | 3D model against elevations: outline match; covers, outside, top | 3D model cut along the sections: outline match; floors on their marks | 3D model cut level through each storey: cut walls on a drawn plan line | views accepted by judges | $ | min |
|---|---|---|---|---|---|---|---|---|---|---|---|
| real09 |  | 0 of 0 | 1 of 5 | 60 of 60 | 6 of 6 (27 untestable) | 98%; 98%, 0%, 0.21 m (2 of 3 sides) | 97% (2 of 2 sections) | 86% (4 plans; lowest 80% on s05) |  |  |  |
| real21 | 12 of 12 | 12 of 12 | no level marks | 0 of 0 |  | no usable side | no usable section | 97% (1 plans; lowest 97% on s03) |  |  |  |
| real21+2 | 32 of 34 | 32 of 34 (+2 where the text disagrees with the drawing's dimensions) | no level marks | 0 of 0 |  | no usable side | no usable section | 98% (1 plans; lowest 98% on s07) |  |  |  |

real13: v1 corrections failed none; untestable C0072, C0074, C0077, C0082.

real19: v1 corrections failed none; untestable C0025.

real10: v1 corrections failed C0017 room x1, C0020 room x2, C0028 room x1; untestable C0018, C0019, C0021, C0023, C0024, C0031, C0033, C0034, C0035, C0036, C0037, C0041, C0042, C0055, C0066, C0067, C0068, C0069, C0070, C0085, C0087, C0089, C0091, C0093, C0094.

real04: v1 corrections failed none; untestable C0059, C0060.

real06: v1 corrections failed none; untestable C0022, C0061, C0062, C0064, C0065, C0100.

real17: v1 corrections failed none; untestable C0029, C0030, C0038, C0039.

real15: v1 corrections failed C0098 opening x1; untestable C0073, C0079.

real07: v1 corrections failed C0044 room x1, C0047 door x1; untestable C0002, C0010, C0012, C0045, C0047, C0048, C0049, C0050, C0051, C0053, C0080, C0083.

How the columns are counted:

- Rooms: rooms with an area text whose area is within 5 % of it, as the reader drew them (`area_read`, before the snap) and after the snap.
  (+n): rooms outside 5 % where the reader looked again and showed that the area text disagrees with the drawing's own dimensions.
- Storeys: brief storey levels with a level mark within 0.10 m in the section and elevation sheets. The storey count is not measured yet:
  sections also mark sills, ceilings and the ground, so the marks alone do not count floors.
- Facade: elevation openings matched to a plan opening (`check.json` facade).
- Model against elevations: the built model drawn square-on over each elevation sheet. Covers: share of the drawing's building silhouette
  the model covers; outside: share of the model's silhouette that lies outside the drawing's; top: the worst difference of the highest point.
  Outline match: the area both silhouettes share over the area either covers (intersection over union), the mean over the usable sides.
  It is the one number for how well the 3D model's shape is the drawn building's.
- Model cut along the sections: the model cut by the upright plane through each drawn section line and laid over that section sheet. Outline
  match as above, the mean over the usable section sheets. Floors: the model's storey floors within 0.10 m of the sheet's own level mark.
- Model cut level through each storey: the model cut 1.2 m above each storey's floor and laid over that storey's plan sheet. The share of
  the cut wall area within 0.10 m of a drawn line, the mean over the plan sheets; then the lowest sheet. A wall the plan does not draw
  lowers it; a drawn wall the model lacks does not (the plan look, an inspector, finds those).
- v1 corrections: each asserted element of the user's truth, tested at its DWG frame against the brief: a room holds when a brief room of the
  plan sheet holding the frame contains its centroid (and has its type); a door, window or opening when a brief opening of that kind is within
  0.6 m of the frame centre; a stair within 1.0 m; an absent element holds when nothing of that kind is there.
- Views: from `results/judges.json`: views that at least 3 of 4 blind votes accept. Since the change round after Checkpoint 2 the judges are asked about geometry against the drawing first (the first round's verdicts, asked more loosely, are in `results/judges_round1.json`; the second round's in `results/judges_round2.json`). The file now holds the Step 4 round: the front and the corner view of every project with elevations and every painted interior view. An accept vote is not an absolute mark: the same picture drew 8 of 8 in one round and 2 of 4 in the next, and a picture is refused more often beside a better one. The pair verdicts in `REPORT.md` are steadier. $ and min: the `COSTS.md` rows that name the project (a shared row counts in full for each project it names).
