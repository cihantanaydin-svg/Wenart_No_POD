#!/usr/bin/env bash
# Rebuild golden/ (client drawings, truth, v1 renders) from the read-only v1 checkout in _v1/.
# golden/ stays out of git while this repository is public (see .gitignore). Safe to run again.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
V1="$ROOT/_v1"; G="$ROOT/golden"
[ -d "$V1/projects" ] || { echo "no v1 checkout at $V1"; exit 1; }
GOLDEN="real13 real19 real10 real02 real04 real06 real26 real17 real15 real07"   # the scoreboard's 10
mkdir -p "$G/truth"
for d in "$V1"/projects/real*/; do
  p="$(basename "$d")"; mkdir -p "$G/$p"
  cp --update=none "$d"*.dwg "$d"*.pdf "$G/$p/" 2>/dev/null || true
  [ -f "$d/brief.yaml" ] && cp --update=none "$d/brief.yaml" "$G/$p/v1_brief.yaml"
  [ -d "$d/style_photos" ] && cp -r --update=none "$d/style_photos" "$G/$p/"
  [ -f "$d/architect_answers.json" ] && cp --update=none "$d/architect_answers.json" "$G/$p/v1_architect_answers.json"
done
for p in $GOLDEN; do                      # v1's latest renders of the golden projects, for the v1-against-v2 sheets
  src="$V1/results/baseline/latest/final/$p"; [ -d "$src" ] || src="$V1/results/final/$p"
  [ -d "$src" ] || { echo "$p: no v1 renders"; continue; }
  mkdir -p "$G/$p/v1_renders"
  find "$src" -maxdepth 1 -name '*_final_preview.jpg' -exec cp --update=none {} "$G/$p/v1_renders/" \;
done
cp --update=none "$V1/results/reading_corrections.jsonl" "$G/truth/"
mkdir -p "$G/truth/reading_truth" && cp --update=none "$V1"/results/reading_truth/real*.json "$G/truth/reading_truth/"
printf '%s\n' $GOLDEN > "$G/GOLDEN.txt"
echo "golden: $(ls -d "$G"/real* | wc -l) projects, $(find "$G" -name '*.dwg' | wc -l) DWGs, $(find "$G" -path '*v1_renders*' -name '*.jpg' | wc -l) v1 renders, $(wc -l < "$G/truth/reading_corrections.jsonl") corrections"
