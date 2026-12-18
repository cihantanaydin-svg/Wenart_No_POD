# Turkish permit drawings: usual conventions (hints, not rules)

Usual look of drawings, as hints for the reader. When the drawing disagrees, the drawing wins.
Sources: UL = v1 architect_lessons.json id; c = v1 reading_corrections.jsonl line (0-based); probe = DXF probe of 2026-12-18.
The sheets write Turkish letters (İ, Ş, Ç, Ö, Ü, Ğ); this page mostly writes them plain.

## 1. Sheets, titles and roles
- Plan titles: BODRUM KAT PLANI (basement), ZEMIN KAT PLANI (ground), NORMAL KAT PLANI, CATI KAT PLANI [real readings].
- KESİT is a section ("A-A KESİTİ"); CEPHE or GÖRÜNÜŞ is an elevation, often named by compass side: KUZEY north,
  GÜNEY south, DOĞU east, BATI west ("BATI CEPHESİ"); VAZİYET PLANI is the site plan [probe real13, real10].
- All sheets usually sit side by side in model space in one long strip, each with its title under it; detail
  sheets (DETAYI, 1/20) sit at the end [probe real13].
- A level in a title is that storey's floor level: "ZEMİN (+2.50 KOTU) KAT PLANI", "3.BODRUM (-5.50 KOTU) KAT
  PLANI", "TERAS (+13.30 KOTU) KAT PLANI" [UL707; probe real13].
- Roman numerals in titles are floor numbers: "I.KAT PLANI" is the 1st floor [c079].
- A title written twice does not turn a plan into a site plan [UL708].
- A frame holding two or more titles is a sheet frame, one plan per region [c073, UL268].
- One sheet area often holds two sections and two elevations [UL428].
- The scale stands beside the title: "Ö: 1/50" or "ÖLÇEK : 1/50"; plans, sections and elevations 1/50 or 1/100,
  the site plan 1/200, details 1/20 [probe real13, real10].

## 2. Units
- A bare whole number like 315 is in centimetres or millimetres, never metres [UL270, c076].
- Drawing units vary and the file header does not say: real13 is drawn in cm; real10's whole sheet set is only
  5 drawing units wide. Take the unit from a dimension text and the distance it measures [probe].

## 3. Layer names (any language)
- Wall words: DUVAR (masonry), SIVA (plaster), KOLON (column or concrete wall); all three draw walls [c067].
- Other words: KAPI door, PENCERE or PENC window, CAM glass, MERDIVEN stair, DIM or OLCU dimension,
  AKS axis, HATCH or TARAMA hatch, MOBILYA or TEFRIS furniture, KARO tile, KESIT section, YAZI text
  [ingest/generic/layer_names.py].
- Real layer names seen: KAPI-PENCERE, KAPI-ACILIM, KAPI-KASA, DUVAR-PENC, AKS_NK, AKS-NO, MAHAL (room names),
  pafta ismi (sheet title), doğrama (joinery), ADAKENARI (plot edge), AĞAÇ (tree), MERD, TEF, İÇ ÖLÇÜ; some files
  name layers by pen width (0.3, 0.5) and explode everything to lines [real readings; probe real13, real10].
- A layer naming both door and window says nothing about one opening's kind [UL533].
- Axis lines: grid layer, centre or dash-dot linetype, or a numbered bubble; never walls [c066, UL261].
- Dimension and text strokes are notation, not walls or windows [c023, c022].
- Tile grids on a finish layer are floor finish, not stairs [c006, UL280].

## 4. Room labels and room types
- Common labels: Salon, Oturma (living), Yatak Odasi or Oda (bedroom), Ebeveyn Odasi (master),
  Cocuk Odasi, Mutfak (kitchen), Banyo, WC, Dus (shower), Hol, Kat Holu (floor hall), Antre (entrance),
  Koridor, Depo (storage), Giyinme Soyunma (dressing), Balkon, Teras, Ruzgarlik (windbreak), Asansor,
  Merdiven, Yangin Merdiveni (fire stair), Kat Kaloriferi (boiler room), Hava Bacasi (flue), Havuz (pool)
  [real readings; c043, c045, c051, c055].
- Abbreviations: E.yat.od. (master bedroom), C.yat.od., Oturma.od., Y.odasi, Lav.-w.c, Banyo-wc, Wc+banyo,
  Kat Kal. [real readings].
- Letter-spaced text (H A V U Z) is read as its word [UL323]. HAVUZ marks a drawn pool [c048].
- A small unnamed room with one door and no window is often a storage closet [c019, UL289].
- Only shower words (DUS, DUSAKABIN, KUVET) make a small room a shower room [UL464].
- The inner hall of a flat (corridor past the bathrooms) is a room of its own, apart from the salon [c017, UL287].
- A galeri, bosluk, void or double-height label is an opening in the floor above [c011, UL283].
- Area summary words are not room labels: "Net Alan =", "Brut Alan =", "Kullanim Alani" [UL266].
- BINA TABAN HATTI is a drawing note, not a room [c055].

## 5. Area texts
- Area text has a symbol and a number with comma decimals, e.g. "A = 24,50 m2" [UL266].
- Open plans sum the printed areas of their labelled spaces to check the room outline [UL273].

## 6. Level marks (KOT)
- Level marks read KOT, KOTU, KOTH, or a bare +/- number on plans and sections [real readings].
- The ground floor's printed mark is the zero of the relative plan marks [c060, UL30].
- A ground line with a -0.50 mark in a section is terrain, not a wall [c030].
- Stair rise comes from marks at its foot and head, then numbered treads [UL879].

## 7. Storey heights in sections
- Sections name the storeys at their floor marks, e.g. BODRUM KAT 0.00, ZEMIN KAT +2.50,
  1.NORMAL KAT +5.50, 2.NORMAL KAT +8.50, CATI KAT +11.50 [UL278].
- A roof storey named in a section is built, not left out [UL878].
- The ground floor is the street storey the marks and the outside doors say, not the title word [UL835].

## 8. Area tables and footprint
- Table words: NET (net area), BRUT (gross area), OTURUM (footprint) [real readings; ground_floor.py].
- The OTURUM text is the footprint, on a building-outline layer (also BINA, IZDUSUM, TABAN, KAT IZI) [ground_floor.py].
- EMSAL (plot coverage) is not found in any reading or correction; only as a word in v1 code [wenart/ ingest grep].

## 9. Typical floors and mirrored flats
- Most plans are two mirrored halves; each wall pairs with its mirror twin [UL276, c003].
- The unlabelled half takes its room names from its mirror twin [c003, c007].
- Typical floors repeat; the labels of the copies carry into one representative plan [UL841].
- A window drawn on the typical plan appears on every floor the plan draws [c031].
- One sheet can hold plans of two blocks; match each plan to its block by title or area table [c025, UL843].
- Floors are aligned by the lift shaft or core [UL260, c065].

## 10. Window and door size tags
- A tag like K290/210 or 160/160 gives type and width/height; a glued 4-digit tag may read two ways [UL460, UL477].
- A tag written as several short texts, or two numbers one over the other, is one tag [UL792, UL869].
- A window tag types a doorless gap only in an outer wall or a light-well wall [UL478, UL534].
- Door tags sit on the door text layer, e.g. 80/210 for a heating-room door [c046].
- Side-by-side windows on one facade line share one sill line and one head line [UL210].
- An upper-floor opening that reaches the floor has a guard; otherwise it is a window at the sill [UL31].
- A sliding symbol beside a wall means a sliding window or door; words decide which [c084, UL697].

## 11. Stairs, lifts, shafts, light wells
- A stair room at the same place on 3 or more levels is the stair core, named Merdiven [UL279, c016].
- Core stairs are often U stairs with winders, read from their numbered treads [c012, c053].
- The stair and its landing are one open space, with no wall between them [c015].
- Lift doors are sliding doors, one per floor on the shared hall [c033, c086].
- Fire escape stairs sit in their own enclosure off the shared hall [c034].
- A small doorless gap in an outer wall that opens onto a light well or recess is open air [UL275, c036].
- A basement walled all round is entered from the stair core, then a door [UL263, c068].

## 12. Balconies, terraces, railings
- A balcony is a cantilevered slab with a guard, high above the ground [c035].
- A balcony line touching the facade closes a terrace in the plan [c013].
- A roof terrace edge usually has a low wall with a handrail; the section gives its height [c040, UL317].
- A door onto a drawn balcony or terrace at its floor is a door, not a window [UL295].

## 13. Roof drawings
- The roof plan's eaves line is the roof outline; it sits on the top level's walls [c061, UL48].
- Roof plans show hips, valleys and ridges over every part of the building [c047].
- Gable ends: the facade wall rises under the roof slope as a triangle [c014, UL291].
- An L or T shaped roof is usually one roof per part [UL572].
- The section gives the roof profile, straight or curved; a roof is not a flat lid by default [UL855].

## 14. Elevations
- An elevation is a source of the building's shape: storey lines, openings and roof profile [UL868].
- Facade drawings show a glazed shopfront as full glass with its frames [c037].
- Material notes: a stone or stone-look base, render above, an accent at the entrance [UL157]; a note may give
  the colour, e.g. "CEPHE KREM RENKLER OLACAKTIR" (the facade will be cream) [probe real13].
- Small boxes outside upper-floor plans are often air-conditioner units (KLIMA), not ground items [UL318, UL874].

## 15. Site plan (VAZIYET)
- The site plan shows how many buildings stand on the plot, and where; copies may be turned or mirrored [c049, UL324].
- The street may be missing from the drawing; it is then inferred on the plot's edge [UL840, UL252].
- Drives and parking need a way in and out [UL198].
- Garden paths and steps meet at landings at each door [UL202, UL203].
- Setbacks and north arrows: not found in the sources read [all sources].

## 16. Most corrected reading mistakes (user corrections)
- Walls drawn where none exist; only drawn walls are built [c038].
- Axis lines read as walls [c066].
- Dimension lines read as windows [c023].
- A window between two rooms belongs on the dark room's outer wall [c058, UL11].
- A balcony door gap read as a wall or a window [c020].
- Missing stairs; the core stair read as a room [c015, c053].
- Mirror halves left unmatched [c003].
- Area summary words taken as room labels [c070].
- Column walls on the KOLON layer missed [c067].
- A drawn garage door read as a normal door [c044].
