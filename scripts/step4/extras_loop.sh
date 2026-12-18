#!/usr/bin/env bash
# One project through the extras loop by hand, after the inspector's answer is saved as out/<p>/read/extras.json:
# check (places the parts), gate (drops what makes the outline worse), check again, the model's prisms, the model over the elevations.
#   bash scripts/step4/extras_loop.sh <project>     -> out/<p>/build5p/prisms.json, out/<p>/inspect5/
set -uo pipefail
cd "$(dirname "$0")/../.."
p=$1
python3 -m wenart2.check out/$p/ingest out/$p/read --out out/$p/check | tail -1 | cut -c1-120
python3 -c "
import json; n=json.load(open('out/$p/check/notes.json')); b=json.load(open('out/$p/check/brief.json'))
print('  extras in brief:', [(x['id'], x['kind'], round(x['z0'],2), round(x['z1'],2)) for x in b.get('extras', [])], '| notes:', n.get('extras'))"
python3 -m wenart2.inspect gate out/$p/check out/$p/ingest out/$p/read
python3 -m wenart2.check out/$p/ingest out/$p/read --out out/$p/check > /dev/null
python3 -m wenart2.build out/$p/check/brief.json --out out/$p/build5p --prisms-only --exterior | tail -1
python3 -m wenart2.inspect elevations out/$p/build5p out/$p/check out/$p/ingest --out out/$p/inspect5 | cut -c1-110
