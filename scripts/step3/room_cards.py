"""For every interior camera of a build: the plan around its room with the camera and its view wedge in red.
usage: room_cards.py <project> [build dir name]   -> out/<p>/rooms/<view id>.png and rooms.json
The logic lives in wenart2/read/rooms.py now (`python -m wenart2 run` calls it)."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from wenart2.read import rooms

root = Path("out") / sys.argv[1]
build = root / (sys.argv[2] if len(sys.argv) > 2 else "build")
cards = rooms.write_cards(json.loads((root / "check/brief.json").read_text()), build, root / "ingest", root / "rooms")
print(sys.argv[1], len(cards), "cards")
