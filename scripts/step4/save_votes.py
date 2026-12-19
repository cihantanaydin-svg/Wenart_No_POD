"""Save a judge's answer as a votes file without retyping it: the answer is read from the subagent's transcript.

    python3 scripts/step4/save_votes.py <key dir> <batch>=<transcript file> [...]

The judge has only the Read tool, so its lines come back as its final report; this copies the lines that start with a
folder name of the batch (pNN/x, sNN) into <key dir>/votes/<batch>.txt and says how many folders are missing.
"""
import json
import re
import sys
from pathlib import Path


def last_report(path):
    text = ""
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        m = d.get("message") or {}
        if m.get("role") != "assistant":
            continue
        for c in m.get("content") or []:
            if c.get("type") == "text" and re.search(r"^\s*[ps]\d\d", c.get("text", ""), re.M):
                text = c["text"]
            elif c.get("type") == "tool_use":
                for v in (c.get("input") or {}).values():
                    if isinstance(v, str) and re.search(r"^\s*[ps]\d\d", v, re.M):
                        text = v
    return text


def main(argv):
    kdir = Path(argv[0])
    batches = json.loads((kdir / "batches.json").read_text())
    for spec in argv[1:]:
        batch, path = spec.split("=", 1)
        want = batches[batch]
        lines = [ln.strip() for ln in last_report(path).splitlines() if ln.strip().split(" ")[0] in want]
        got = {ln.split(" ")[0] for ln in lines}
        (kdir / "votes" / f"{batch}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(batch, len(lines), "lines", "MISSING " + " ".join(sorted(set(want) - got)) if set(want) - got else "complete")


if __name__ == "__main__":
    main(sys.argv[1:])
