# Scoreboard

No scored run yet: the scoreboard code comes in Step 2. Numbers from the check on the two Step 1 projects
(2026-12-18, after the change round). They are the check's own totals, not the scoreboard.

| project | storeys read | rooms | rooms with an area text | within 5 % | within 1 % | room edges on DWG lines | facade openings: elevation / plan / matched | mismatches open / settled by second look |
|---|---|---|---|---|---|---|---|---|
| real13 | 8 of 8 plans | 90 | 59 | 58 | 48 | 342 of 428 | 83 / 89 / 74 | 56 / 27 (15 kept, 12 drawing disagrees) |
| real10 | 4 plans, 6 storeys like the normal floor | 56 | 1 | 1 | 1 | 313 of 313 | 206 / 132 / 97 | 181 / 0 (144 are facade: storeys taken "like" have no openings of their own to match) |

Read with care: the snap uses the area text to choose between wall lines within 15 cm, so "within 5 %" after the
snap is not independent of the area text. The readers' own corners, before any snap, were within 5 % for about 10
of 12 rooms a floor on real13. Step 2 reports both.

Blind judges (2 judges, both orders, 4 votes a pair; Z-Image-Turbo + ControlNet against FLUX.2 klein 4B, same guides):

| view | votes Z-Image / klein | accepted for a client: Z-Image / klein | geometry kept: Z-Image / klein |
|---|---|---|---|
| real10 salon | 4 / 0 | 4 of 4 / 0 of 4 | 0.84 / 0.51 |
| real13 street view, north-east | 1 / 3 | 0 of 4 / 0 of 4 | 0.92 / 0.53 |
| real13 street view, south-east | 0 / 4 | 0 of 4 / 0 of 4 | 0.87 / 0.75 |

| project | rooms within 5 % of area text | storeys count | heights within 10 cm | facade openings vs elevations | v1 corrections that hold | views accepted | $ | min |
|---|---|---|---|---|---|---|---|---|
