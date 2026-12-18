"""Blind judge folders from a list of pairs: <out>/pNN/<x|y>/{A,B,drawing}.png and <out>_key/key.json.
usage: judge_pack2.py <pairs.json> <out dir> [first pair number]   (a later pack adds to the same key)
pairs.json: [{"project", "view", "kind", "a": {"tag", "file"}, "b": {"tag", "file"}, "drawings": [files], "what": "..."}]
Numbered pairs in random order, both orders of every pair, both pictures at one size, the drawings side by side."""
import json, random, sys
from pathlib import Path
from PIL import Image

pairs = json.loads(Path(sys.argv[1]).read_text())
out = Path(sys.argv[2]); keydir = Path(str(out) + "_key")
rng = random.Random(len(pairs) * 7919 + 20261218)
rng.shuffle(pairs)
key = {}


def side_by_side(files, height=1400):
    ims = [Image.open(f).convert("RGB") for f in files]
    ims = [im.resize((max(1, round(im.width * height / im.height)), height), Image.LANCZOS) for im in ims]
    w = sum(im.width for im in ims) + 20 * (len(ims) - 1)
    sheet = Image.new("RGB", (w, height), "white")
    x = 0
    for im in ims:
        sheet.paste(im, (x, 0)); x += im.width + 20
    if sheet.width > 3600:
        sheet = sheet.resize((3600, round(height * 3600 / sheet.width)), Image.LANCZOS)
    return sheet


first_n = int(sys.argv[3]) if len(sys.argv) > 3 else 1          # so that a second pack goes on counting
if (keydir / "key.json").is_file():
    key = json.loads((keydir / "key.json").read_text())
for n, p in enumerate(pairs, first_n):
    pid = f"p{n:02d}"
    first, second = (p["a"], p["b"]) if rng.random() < 0.5 else (p["b"], p["a"])
    drawing = side_by_side(p["drawings"])
    for order, (ta, tb) in (("x", (first, second)), ("y", (second, first))):
        d = out / pid / order
        d.mkdir(parents=True, exist_ok=True)
        ia, ib = Image.open(ta["file"]).convert("RGB"), Image.open(tb["file"]).convert("RGB")
        size = min(ia.size, ib.size)                           # one size for both: no tell
        ia.resize(size, Image.LANCZOS).save(d / "A.png"); ib.resize(size, Image.LANCZOS).save(d / "B.png")
        drawing.save(d / "drawing.png")
        key[f"{pid}/{order}"] = {"A": ta["tag"], "B": tb["tag"], "project": p["project"], "view": p["view"],
                                 "kind": p["kind"], "drawing": p["what"]}
keydir.mkdir(parents=True, exist_ok=True)
(keydir / "key.json").write_text(json.dumps(key, indent=1, ensure_ascii=False))
print(len(pairs), "pairs", len(key), "folders ->", out)
