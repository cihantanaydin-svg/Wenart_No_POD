# Step 3 helpers (one-off)

Used once for the bake-off of 18 Dec 2026; to be folded into `wenart2.paint.views` and `python -m wenart2 run`.

- `ref_cmds.py <project> <model> <tag> [view ...]`: one paint command per exterior view, with the elevation sheets the
  camera faces as reference images and the reader's words about those fronts (`out/<p>/read/facade_details.json`).
- `judge_pack.py`: blind judge folders `out/judge3/pNN/<x|y>/{A,B,drawing}.png` (numbered pairs, both orders, equal
  sizes) and the key in `out/judge3_key/key.json`.
- `judge_tally.py`: the votes in `out/judge3_key/votes/*.txt` (one line per verdict: folder, winner, accept A, accept B,
  reason) to pair results (a side wins with 3 of 4 votes) and accept counts per model and view.
- `../bakeoff.sh`: the plain runs (Z-Image with the lines control, klein and Qwen from the clay picture).
