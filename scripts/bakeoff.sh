#!/usr/bin/env bash
# The image-model bake-off of Step 3, on one pod that is already up and deployed (scripts/pod.py up, deploy).
# Every model paints the same build folders; each writes views/<id>/render_<tag>.png and .json (kept, seconds).
#   bash scripts/bakeoff.sh zimage|klein|qwen|klein_ref|qwen_ref|all [project ...]
# zimage: lines control, 3 seeds, refine.  klein, qwen: the clay picture as guide, 1 seed.
# klein_ref, qwen_ref: klein and qwen again on one street view per project with the architect's street elevation as a second image.
set -uo pipefail
cd "$(dirname "$0")/.."
WHAT=${1:-all}; shift || true
PROJECTS=${*:-real06 real17 real15 real13 real10}
EXT="a contemporary Turkish residential building, light render and warm stone, clear glass, late afternoon sun, a quiet street, photographed with a full-frame camera"
INT="a bright contemporary living room, oak floor, white walls, soft daylight from the windows, photographed with a full-frame camera"
REF="The second image is the architect's elevation drawing of the street front: keep the building of the first image exactly (its shape, openings and camera) and give its facade the details that the drawing shows (columns, arches, balusters, window surrounds, cornices, roof tiles)."
declare -A ELEV=([real13]=s11 [real10]=s08 [real06]=s03 [real17]=s18 [real15]=s05)   # the street-side elevation sheet

views() { ls "out/$1/build3/views" | grep "${@:2}"; }
KIND=${KIND:-both}       # ext, int or both
run() {  # project, tag, style, ids..., then the model options after "--"
  local p=$1 tag=$2 style=$3; shift 3
  local ids=(); while [ $# -gt 0 ] && [ "$1" != "--" ]; do ids+=("$1"); shift; done; shift || true
  [ ${#ids[@]} -eq 0 ] && return 0
  echo "== $p $tag: ${ids[*]}"
  python3 -m wenart2.paint.views "out/$p/build3" --brief "out/$p/check/brief.json" --style "$style" --tag "$tag" --only "${ids[@]}" "$@" \
    || echo "!! $p $tag failed"
}
for p in $PROJECTS; do
  mapfile -t ext < <(views "$p" '^ext_'); mapfile -t int < <(views "$p" -v '^ext_')
  one_ext=$(views "$p" '^ext_street_l' | head -1); one_int=${int[0]:-}
  [ "$KIND" = int ] && ext=() ; [ "$KIND" = ext ] && int=()
  if [ "$WHAT" = zimage ] || [ "$WHAT" = all ]; then
    run "$p" zimage "$EXT" "${ext[@]}" -- --model zimage --seeds 3 --refine
    run "$p" zimage "$INT" "${int[@]}" -- --model zimage --seeds 3 --refine
  fi
  if [ "$WHAT" = klein ] || [ "$WHAT" = all ]; then
    run "$p" klein "$EXT" "${ext[@]}" -- --model klein --input clay --seeds 1
    run "$p" klein "$INT" "${int[@]}" -- --model klein --input clay --seeds 1
  fi
  if [ "$WHAT" = qwen ] || [ "$WHAT" = all ]; then
    run "$p" qwen "$EXT" $one_ext -- --model qwen --input clay --seeds 1
    run "$p" qwen "$INT" $one_int -- --model qwen --input clay --seeds 1
  fi
  elev="out/$p/ingest/${ELEV[$p]}.png"
  if [ -n "$one_ext" ] && [ -f "$elev" ]; then
    if [ "$WHAT" = klein_ref ] || [ "$WHAT" = all ]; then
      run "$p" klein_ref "$EXT. $REF" $one_ext -- --model klein --input clay --seeds 1 --ref "$one_ext=$elev"
    fi
    if [ "$WHAT" = qwen_ref ] || [ "$WHAT" = all ]; then
      run "$p" qwen_ref "$EXT. $REF" $one_ext -- --model qwen --input clay --seeds 1 --ref "$one_ext=$elev"
    fi
  fi
done
