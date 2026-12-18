#!/usr/bin/env bash
# The second paint round of Step 3 (after "geometry is off"), on one pod that is up and deployed.
# The guide is the drawing itself: views/<id>/lines_drawn.png (wenart2.inspect drawn) for exteriors, the reader's words
# about each front (facade.sides[].details) and about each room (read/room_words.json).
#   bash scripts/step3/round2.sh zdrawn|kdrawn|zk|zwords|zkwords|qwords|all [project ...]
# zdrawn: Z-Image, lines control from lines_drawn, 3 seeds, refine.     kdrawn: klein from the lines_drawn picture, elevations as references.
# zk: klein over the zdrawn render, elevations as references.           zwords: Z-Image, lines control, the room words.
# zkwords: klein over the zwords render.                                qwords: Qwen from the clay picture, the room words.
set -uo pipefail
cd "$(dirname "$0")/../.."
WHAT=${1:-all}; shift || true
PROJECTS=${*:-real06 real17 real15 real13 real10}
BUILD=${BUILD:-build4}
EXT="light render and warm stone, clear glass, late afternoon sun, a quiet street, photographed with a full-frame camera"
INT="oak floor, white walls, soft daylight from the windows, photographed with a full-frame camera"
DRAWING="The first image is a line drawing of the building: paint it as a photograph and keep every line in its place"
OVER="The first image is a picture of this view: keep everything in it where it is and make it a real photograph"

run() {  # project, tag, style, ids..., then the model options after "--"
  local p=$1 tag=$2 style=$3; shift 3
  local ids=(); while [ $# -gt 0 ] && [ "$1" != "--" ]; do ids+=("$1"); shift; done; shift || true
  [ ${#ids[@]} -eq 0 ] && return 0
  echo "== $p $tag: ${ids[*]}"
  python3 -m wenart2.paint.views "out/$p/$BUILD" --brief "out/$p/check/brief.json" --style "$style" --tag "$tag" --only "${ids[@]}" "$@" \
    || echo "!! $p $tag failed"
}
want() { [ "$WHAT" = "$1" ] || [ "$WHAT" = all ]; }
for p in $PROJECTS; do
  mapfile -t ext < <(ls "out/$p/$BUILD/views" | grep '^ext_'); mapfile -t int < <(ls "out/$p/$BUILD/views" | grep -v '^ext_')
  fronts=(--check "out/$p/check" --ingest "out/$p/ingest")
  words=(--words "out/$p/read/room_words.json")
  want zdrawn  && run "$p" zdrawn  "$EXT" "${ext[@]}" -- --model zimage --seeds 3 --refine --lines lines_drawn "${fronts[@]}"
  want kdrawn  && run "$p" kdrawn  "$DRAWING. $EXT" "${ext[@]}" -- --model klein --seeds 1 --input lines --lines lines_drawn "${fronts[@]}"
  want zk      && run "$p" zk      "$OVER. $EXT" "${ext[@]}" -- --model klein --seeds 1 --input render:zdrawn "${fronts[@]}"
  want zwords  && run "$p" zwords  "$INT" "${int[@]}" -- --model zimage --seeds 3 --refine "${words[@]}"
  want zkwords && run "$p" zkwords "$OVER. $INT" "${int[@]}" -- --model klein --seeds 1 --input render:zwords "${words[@]}"
  want qwords  && run "$p" qwords  "$INT" "${int[@]}" -- --model qwen --seeds 1 --input clay "${words[@]}"
done
