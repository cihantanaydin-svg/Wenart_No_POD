"""Save an inspector's JSON answer to its answer file without retyping it: the answer is read from the subagent's transcript.

    python3 scripts/step4/save_answer.py <transcript file> <answer file> [<top-level key>, default views]
    python3 scripts/step4/save_answer.py <transcript file> --multi <name>=<answer file> [...]

The inspector has only the Read tool, so its JSON comes back as its final report. This takes the last JSON object with
the given key from the transcript and writes it to the answer file.
"""
import json
import sys
from pathlib import Path


def objects(text):
    """Every top-level {...} of a text that parses as JSON."""
    dec, i = json.JSONDecoder(), 0
    while True:
        i = text.find("{", i)
        if i < 0:
            return
        try:
            obj, end = dec.raw_decode(text, i)
        except ValueError:
            i += 1
            continue
        yield obj
        i = end


def last_answer(path, key):
    found = None
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        m = d.get("message") or {}
        if m.get("role") != "assistant":
            continue
        for c in m.get("content") or []:
            texts = [c.get("text", "")] if c.get("type") == "text" else \
                [v for v in (c.get("input") or {}).values() if isinstance(v, str)] if c.get("type") == "tool_use" else []
            for t in texts:
                for obj in objects(t):
                    if isinstance(obj, dict) and key in obj:
                        found = obj
    return found


def main(argv):
    if len(argv) > 1 and argv[1] == "--multi":       # one agent answered several jobs: {"<name>": <that job's answer>, ...}
        wanted = dict(a.split("=", 1) for a in argv[2:])
        obj = None
        for name in wanted:
            obj = last_answer(argv[0], name) or obj
        if obj is None:
            print("no JSON answer with any of", list(wanted), "in", argv[0])
            return 1
        for name, path in wanted.items():
            if name in obj:
                Path(path).parent.mkdir(parents=True, exist_ok=True)
                Path(path).write_text(json.dumps(obj[name], indent=1, ensure_ascii=False), encoding="utf-8")
                print(path, "saved")
            else:
                print(name, "MISSING in the answer")
        return 0 if all(n in obj for n in wanted) else 1
    key = argv[2] if len(argv) > 2 else "views"
    obj = last_answer(argv[0], key)
    if obj is None:
        print("no JSON answer with the key", key, "in", argv[0])
        return 1
    Path(argv[1]).parent.mkdir(parents=True, exist_ok=True)
    Path(argv[1]).write_text(json.dumps(obj, indent=1, ensure_ascii=False), encoding="utf-8")
    print(argv[1], len(obj[key]), key)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
