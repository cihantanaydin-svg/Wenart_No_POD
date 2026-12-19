"""Briefs and tally for the blind judges of the runner's renders (after scripts/step4/final_pairs.py and judge_pack2.py).

    python3 scripts/step4/final_judge.py briefs <out dir>     -> <out dir>_key/brief_<batch>.txt, batches.json
    python3 scripts/step4/final_judge.py tally <out dir> [--write results/judges.json]

Pairs (<out dir>/pNN/<x|y>/{A,B,drawing}.png, key.json): two judges, both orders, the geometry question of round 2.
Singles (<out dir>_singles/sNN/{A,drawing}.png, singles.json): two judges, two looks each; a view is accepted with
3 of 4 votes. Votes are saved by the orchestrator as <out dir>_key/votes/<batch>.txt, one line per folder.
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BATCH = 8
EXT = ("drawing.png is the architect's elevations of the sides this camera sees (most frontal first).",
       "the same view of the building in that drawing",
       "Look at the building's shape and proportions, the number of storeys, and the number, place, size and shape of the windows, "
       "doors, balconies, railings, columns and roof. Things that the drawing does not show and a picture adds (extra windows, annexes, "
       "ornaments, objects) count against that picture; things the drawing shows and a picture leaves out count against it too.",
       "this drawing")
INT = ("drawing.png is the architect's plan around one room; the red dot is where the camera stands, the thick red stroke shows where it "
       "looks, and the two thin red lines are the left and right edges of its picture. The room's outline is purple.",
       "that room from that camera",
       "Look at the room's shape, the walls, the number and place of the windows and doors that the camera should see, and the furniture "
       "the plan draws inside the two thin red lines: is each piece there, and where the plan puts it? Windows, doors or walls the plan "
       "does not show count against a picture; drawn furniture that is missing or in the wrong place counts against it; furniture the "
       "plan does not draw counts a little.",
       "this room of this plan")


def pair_brief(kind, folders, base):
    d, same, look, of = EXT if kind == "exterior" else INT
    return (f"You are a blind judge. For each folder below there are three pictures: drawing.png, A.png and B.png.\n{d} A and B are two "
            f"pictures of {same}; you do not know how either was made.\n\nQuestion: which picture is closer to the drawing in GEOMETRY? "
            f"{look} How pretty or photographic a picture is only breaks a tie. Open all three pictures of a folder before you answer for "
            f"it.\n\naccept_A / accept_B: would a client accept this picture as a faithful render of {of}? (1 yes, 0 no)\n\n"
            f"Folders (each under {base}/):\n" + "\n".join(f"- {f}  (files: {f}/drawing.png, {f}/A.png, {f}/B.png)" for f in folders)
            + "\n\nAnswer with exactly one line per folder and nothing else, in this form:\n"
              "<folder> <A|B|tie> <accept_A 0|1> <accept_B 0|1> | <one-line reason>\n"
              "for example:  p07/x B 0 1 | B has the drawn arches and balusters; A adds a third storey\n")


def single_brief(kind, folders, base):
    d, same, look, of = EXT if kind == "exterior" else INT
    return (f"You are a blind judge. For each folder below there are two pictures: drawing.png and A.png.\n{d} A is a picture of {same}; "
            f"you do not know how it was made.\n\nCompare A with the drawing in GEOMETRY. {look.replace('that picture', 'the picture').replace('a picture', 'the picture')} "
            f"How pretty or photographic the picture is does not count. Open both pictures of a folder before you answer for it.\n\n"
            f"accept: would a client accept this picture as a faithful render of {of}? (1 yes, 0 no)\n\n"
            f"Folders (each under {base}/):\n" + "\n".join(f"- {f}  (files: {f}/drawing.png, {f}/A.png)" for f in folders)
            + "\n\nAnswer with exactly one line per folder and nothing else, in this form:\n<folder> <accept 0|1> | <one-line reason>\n"
              "for example:  s03 0 | the picture has four storeys, the drawing three, and no balcony railings\n")


def chunks(xs):
    return [xs[i:i + BATCH] for i in range(0, len(xs), BATCH)]


def briefs(out):
    kdir = Path(str(out) + "_key")
    batches = {}
    key = json.loads((kdir / "key.json").read_text()) if (kdir / "key.json").is_file() else {}
    for kind in ("exterior", "interior"):
        pids = sorted({k.split("/")[0] for k, v in key.items() if v["kind"] == kind})
        for order in ("x", "y"):
            for n, chunk in enumerate(chunks(pids)):
                for j in (1, 2):
                    name = f"p{kind[:3]}{n}{order}_j{j}"
                    batches[name] = [f"{p}/{order}" for p in chunk]
                    (kdir / f"brief_{name}.txt").write_text(pair_brief(kind, batches[name], out.resolve()))
    singles = json.loads((kdir / "singles.json").read_text()) if (kdir / "singles.json").is_file() else {}
    for kind in ("exterior", "interior"):
        sids = sorted(k for k, v in singles.items() if v["kind"] == kind)
        for n, chunk in enumerate(chunks(sids)):
            for look in ("a", "b"):
                for j in (1, 2):
                    name = f"s{kind[:3]}{n}{look}_j{j}"
                    batches[name] = chunk
                    (kdir / f"brief_{name}.txt").write_text(single_brief(kind, chunk, Path(str(out.resolve()) + "_singles")))
    (kdir / "batches.json").write_text(json.dumps(batches, indent=1))
    (kdir / "votes").mkdir(exist_ok=True)
    print(len(batches), "batches:", " ".join(batches))


def tally(out, write=None, new="step4", step="4 (the runner's renders: the inspector's parts in the model; judges asked about geometry first)"):
    kdir = Path(str(out) + "_key")
    key = json.loads((kdir / "key.json").read_text()) if (kdir / "key.json").is_file() else {}
    singles = json.loads((kdir / "singles.json").read_text()) if (kdir / "singles.json").is_file() else {}
    wins, acc = defaultdict(list), defaultdict(list)          # pair id -> winners; (project, view, tag) -> accept votes
    for f in sorted((kdir / "votes").glob("*.txt")):
        for line in f.read_text().splitlines():
            h = line.split("|")[0].split()
            if not h:
                continue
            if h[0] in singles:
                s = singles[h[0]]
                acc[(s["project"], s["view"], new)].append(h[1] == "1")
            elif h[0] in key:
                k = key[h[0]]
                wins[h[0].split("/")[0]].append(k[h[1]] if h[1] in ("A", "B") else "tie")
                acc[(k["project"], k["view"], k["A"])].append(h[2] == "1")
                acc[(k["project"], k["view"], k["B"])].append(h[3] == "1")
    rows, score = [], Counter()
    for pid, vs in sorted(wins.items()):
        k, c = key[pid + "/x"], Counter(vs)
        other = next(t for t in (k["A"], k["B"]) if t != new)
        win = new if c[new] >= 3 else other if c[other] >= 3 else "tie"
        score[(k["kind"], f"against {other}: {win}")] += 1
        rows.append({"project": k["project"], "view": k["view"], "kind": k["kind"], "votes": dict(c), "winner": win})
        print(f"{k['project']:7s} {k['view']:28s} {dict(c)} -> {win}")
    print("pairs:", {f"{a} {b}": n for (a, b), n in sorted(score.items())})
    views = []
    for (p, v, tag), xs in sorted(acc.items()):
        if tag != new:
            continue
        ok = sum(xs) * 4 >= len(xs) * 3
        views.append({"project": p, "view": v, "accepted": ok, "accept_votes": f"{sum(xs)} of {len(xs)}"})
        print(f"{p:7s} {v:28s} accept {sum(xs)} of {len(xs)}{'  ACCEPTED' if ok else ''}")
    before = {(p, v, tag): xs for (p, v, tag), xs in acc.items() if tag != new}
    print("the other picture of each pair:", {f"{p} {v} {t}": f"{sum(xs)} of {len(xs)}" for (p, v, t), xs in sorted(before.items())})
    (kdir / "tally.json").write_text(json.dumps({"pairs": rows, "views": views}, indent=1, ensure_ascii=False))
    if write:
        w = Path(write)
        old = json.loads(w.read_text()) if w.is_file() else []
        done = {(v["project"], v["view"]) for v in views}
        keep = [o for o in old if (o["project"], o["view"]) not in done]
        cams = {}
        for v in views:
            if v["project"] not in cams:
                cams[v["project"]] = {c["id"]: c["kind"] for c in json.loads((ROOT / "out" / v["project"] / "build" / "cameras.json").read_text())}
            keep.append({**v, "model": "zdrawn" if cams[v["project"]].get(v["view"]) == "exterior" else "qwords", "date": "2026-12-18",
                         "step": step})
        w.write_text(json.dumps(sorted(keep, key=lambda o: (o["project"], o["view"])), indent=1, ensure_ascii=False))
        print("wrote", w, len(keep), "views")


if __name__ == "__main__":
    cmd, out = sys.argv[1], Path(sys.argv[2])
    if cmd == "briefs":
        briefs(out)
    else:
        opt = lambda k, d=None: sys.argv[sys.argv.index(k) + 1] if k in sys.argv else d      # noqa: E731
        tally(out, opt("--write"), **({"new": opt("--new"), "step": opt("--step", opt("--new"))} if "--new" in sys.argv else {}))
