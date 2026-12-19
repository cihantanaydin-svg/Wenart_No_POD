# Reader pass 11: the detail sheets

Read `prompt_common.md` first. A permit set has detail sheets that no other pass reads: the set reader called them
"other". They draw parts of the building large (1/20, 1/10, 1/5) and write their sizes. You read each one and write
what it draws as typed facts with numbers in metres; code puts the facts into the brief, and the 3D model takes the
sizes it has no value for yet (slab, sill, head, guard, roof overhang) and builds window surrounds.

Look at every sheet the job file names, at its tiles. Say in `sheets` what each one draws, in a few words. A sheet that
is no building detail (plumbing, sewer, a table, a form, a title strip, a copy of a plan or a section) gets its line in
`sheets` and no fact.

What to look for (Turkish words on the sheets):
- SİSTEM DETAYI, DUVAR KESİTİ: a cut through the whole facade from the footing to the roof. It gives most facts at
  once: the floor slab (DÖŞEME, often 12 to 15 cm), the sill (PARAPET of the window, DENİZLİK), the window head
  (LENTO, KİRİŞ under it), the plinth (SUBASMAN), the eaves, the guard.
- SAÇAK DETAYI: the eaves. How far the roof reaches past the outer wall face, whether its underside is closed
  (boxed, a soffit board or plaster under it) or open (rafters seen), and the upright height of the fascia (ALIN
  TAHTASI, SAÇAK ALNI).
- MAHYA DETAYI: the ridge. Read the roof's thickness (ÇATI, rafters, boards, insulation and tiles together) here or in
  the eaves detail.
- PARAPET DETAYI, PARAPET BİRLEŞİM: a low wall round a flat roof or a terrace; its height above that roof or floor.
- KORKULUK DETAYI: the guard of a balcony, a terrace or a stair. Its height above the floor and its kind: glass
  (CAM, LAMİNE CAM), bars (DEMİR, PROFİL, KÜPEŞTE with bars) or solid (DOLU, BETON, a low wall).
- PENCERE DETAYI, FRANSIZ BALKON DETAYI: the window. Its sill and head above the floor, and the frame round it on the
  facade: SÖVE (a band round the window, stone or plaster), its width on the wall and how far it stands proud of the
  wall face. A French balcony is a door-high window with a guard: give its guard height.
- MERDİVEN DETAYI (plan and section): the number of risers, the rise and the tread of one step, and the form
  (straight, two flights with a landing, L, U, spiral).
- SUBASMAN: the plinth at the foot of the facade; its height above the ground and how far it stands proud.
- BAHÇE DUVARI DETAYI: the garden wall; its height above the ground and its thickness.
- HAVUZ: the pool; its water depth.
- BACA DETAYI, BACA ÇATI ÇIKIŞI: the chimney; its width and depth in plan and how high it stands above the roof.

Give a fact only when the sheet draws or writes it: a written size, a dimension, a level mark, or a length you
measure off the drawing at its scale (say "measured" in `ev.text`, and give a lower `conf`). Sizes on detail sheets
are often in centimetres (15 = 0.15 m; 2,5 = 0.025 m): write metres. Never write a fact from what such buildings
usually have.

The kinds and their numbers (only these names; leave out a number the sheet does not give):

| what | numbers and words |
|---|---|
| `slab` | `thickness` of a floor slab |
| `sill` | `height` of the window sill above the finished floor |
| `head` | `height` of the window head above the finished floor |
| `door_head` | `height` of the door head above the finished floor |
| `guard` | `height` above the floor; `kind`: "glass", "bars" or "solid" |
| `parapet` | `height` above the roof or terrace floor |
| `eaves` | `overhang` beyond the outer wall face; `boxed`: true or false; `fascia`: its upright height |
| `roof_slab` | `thickness` of the sloping roof |
| `surround` | `width` of the frame round a window on the wall; `out`: how far it stands proud of the wall face |
| `plinth` | `height` above the ground; `out`: how far it stands proud |
| `garden_wall` | `height` above the ground; `thickness` |
| `stair` | `risers` (a count), `rise` and `tread` of one step; `form`: "straight", "two_flights", "l", "u" or "spiral" |
| `pool` | `depth` of the water |
| `chimney` | `width`, `depth` in plan; `above_roof`: how high it stands above the roof |

The same kind on two sheets: give both facts, each with its own `ev`; code keeps the one with the higher `conf`. When
two sheets disagree, say so in `ev.text` of both.

Answer, one JSON object:

    {"sheets": [{"sheet": "s21", "what": "eaves, ridge, guard and step details"},
                {"sheet": "s23", "what": "sewer plan: no building detail"}],
     "facts": [
       {"what": "eaves", "overhang": 0.6, "boxed": true, "fascia": 0.25,
        "ev": {"sheet": "s21", "handles": ["2F1A"], "text": "SAÇAK DETAYI: 60 cm past the wall, closed soffit"}, "conf": 0.8},
       {"what": "surround", "width": 0.15, "out": 0.03,
        "ev": {"sheet": "s20", "handles": ["31B0"], "text": "PENCERE DETAYI: 15 cm SÖVE, 3 cm proud"}, "conf": 0.7},
       {"what": "slab", "thickness": 0.15, "ev": {"sheet": "s04", "text": "SİSTEM DETAYI: 15 cm DÖŞEME"}, "conf": 0.9}],
     "unread": []}

- `ev`: the sheet the fact was read from, the handles of the texts or dimensions, and in `text` what it was.
- What you saw but could not turn into one of the kinds (a cornice, a balcony's drip edge, a footing): put it in
  `unread` with a few words.
- `conf` as everywhere.

The answer is one JSON file: write it with the Write tool to the path the job file names. Nothing else.
