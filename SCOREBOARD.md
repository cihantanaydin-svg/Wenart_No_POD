# Scoreboard

Written by `python -m wenart2.scoreboard`. Every number is counted by code from the check's outputs, the drawing's own
texts and the user's truth files. A blank cell means there is nothing to count yet.

| project | rooms within 5 % of area text: as read | after the snap | storeys with a level mark; count right | facade openings matched | v1 corrections that hold | views accepted by judges | $ | min |
|---|---|---|---|---|---|---|---|---|
| real13 | 53 of 59 | 51 of 59 | 7 of 8; count right no (8 vs 9) | 74 of 83 | 0 of 0 (4 untestable) | 0 of 2 | 0.90 | 74 |
| real19 | not read yet |  |  |  |  |  |  |  |
| real10 | 1 of 1 | 1 of 1 | 10 of 10; count right yes | 112 of 206 | 41 of 73 (57 untestable) | 1 of 1 | 0.90 | 74 |
| real02 | not read yet |  |  |  |  |  |  |  |
| real04 | not read yet |  |  |  |  |  |  |  |
| real06 | not read yet |  |  |  |  |  |  |  |
| real26 | not read yet |  |  |  |  |  |  |  |
| real17 | not read yet |  |  |  |  |  |  |  |
| real15 | not read yet |  |  |  |  |  |  |  |
| real07 | not read yet |  |  |  |  |  |  |  |

real13: v1 corrections failed none; untestable C0072, C0074, C0077, C0082.

real10: v1 corrections failed C0017 room x1, C0020 room x2, C0028 room x1, C0032 window x6, C0034 door x7, C0040 door x7, C0043 door x7, C0086 window x1; untestable C0018, C0019, C0021, C0023, C0024, C0031, C0033, C0034, C0035, C0036, C0037, C0041, C0042, C0055, C0066, C0067, C0068, C0069, C0070, C0085, C0087, C0089, C0091, C0093, C0094.

How the columns are counted:

- Rooms: rooms with an area text whose area is within 5 % of it, as the reader drew them (`area_read`, before the snap) and after the snap.
- Storeys: brief storey levels with a level mark within 0.10 m in the section and elevation sheets. Count right: the number of brief storeys
  equals the number of distinct levels marked in every section sheet between the lowest and highest brief level.
- Facade: elevation openings matched to a plan opening (`check.json` facade).
- v1 corrections: each asserted element of the user's truth, tested at its DWG frame against the brief: a room holds when a brief room of the
  plan sheet holding the frame contains its centroid (and has its type); a door, window or opening when a brief opening of that kind is within
  0.6 m of the frame centre; a stair within 1.0 m; an absent element holds when nothing of that kind is there.
- Views: from `results/judges.json`. $ and min: the `COSTS.md` rows that name the project (a shared row counts for each project it names).
