"""Job files: one self-contained instruction file per reader run, so a run needs one line: "do the job in <file>".

Written into <read dir>/jobs/ as far as the inputs exist: 01_set.md always; with set.json one plan_<sheet>.md per
plan sheet that draws a storey and vertical.md; with a packets folder one second_<sheet>.md per sheet of
packets.json. jobs/jobs.json lists every job with its output files (status and lint read it).
"""
from __future__ import annotations

import json
from pathlib import Path

from wenart2.check.merge import norm
from wenart2.ingest import run as ingest_run

HERE = Path(__file__).resolve().parent
PROMPT = {k: HERE / f"prompt_{n}.md" for k, n in (("common", "common"), ("set", "set"), ("plan", "plan"),
                                                  ("vertical", "vertical"), ("second", "second_look"))}
CONVENTIONS = HERE.parents[1] / "docs" / "drawing_conventions.md"
SCHEMA = HERE.parent / "brief.schema.json"
NOTES_RULE = ("The client's notes count as evidence (`by` \"model\", quote the note in `ev.text`); what neither the note nor "
              "the drawing says stays inferred; say in `unread` anything in the drawing that speaks against a note.")
SAME_REGION = 0.02          # a set region within this share of the ingest sheet's size is the whole ingest sheet


def _load(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _rng(r) -> str:
    return f"x {r[0]:.0f} to {r[2]:.0f}, y {r[1]:.0f} to {r[3]:.0f}"


def _overlap(a, b) -> float:
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    return max(w, 0) * max(h, 0)


# ---------------------------------------------------------------- where a reader sheet's files are

class Sheets:
    """Files of reader sheets. A sheet with its own ingest id uses the ingest files; a sheet that is only part of an
    ingest sheet (set.json gives it its own id and region) is cut once: <id>.png and <id>_tiles/ beside the ingest
    files, its texts stay in the parent's json."""

    def __init__(self, ingest: Path):
        self.dir = ingest
        self.index = _load(ingest / "index.json")
        self.ids = {s["id"]: s for s in self.index["sheets"]}
        self.cache: dict = {}

    def get(self, sheet: dict) -> dict:
        sid = sheet["id"]
        if sid not in self.cache:
            self.cache[sid] = self._find(sheet)
        return self.cache[sid]

    def _find(self, sheet: dict) -> dict:
        sid, region = sheet["id"], sheet.get("region")
        if sid in self.ids:
            s = self.ids[sid]
            tiles = [(t["name"], t["region"]) for t in s["tiles"]]
            hint = None
            if region:
                r0, size = s["region"], max(s["region"][2] - s["region"][0], s["region"][3] - s["region"][1])
                if any(abs(a - b) > SAME_REGION * size for a, b in zip(region, r0)):
                    hint = region
            return {"id": sid, "png": self.dir / f"{sid}.png", "tiles_dir": self.dir / f"{sid}_tiles", "tiles": tiles,
                    "json": self.dir / f"{sid}.json", "parent": None, "hint": hint}
        if not region:
            return {"id": sid, "error": "set.json gives it no region"}
        ev = sheet.get("ev") or {}
        parent = ev.get("sheet") if isinstance(ev, dict) else None
        if parent not in self.ids or not _overlap(self.ids[parent]["region"], region):     # ev.sheet names the parent
            best = max(self.ids.values(), key=lambda s: _overlap(s["region"], region), default=None)
            parent = best["id"] if best and _overlap(best["region"], region) > 0 else None
        if parent is None:
            return {"id": sid, "error": "no ingest sheet holds its region"}
        try:
            tiles = ingest_run.crop_part(self.dir, parent, region, sid)
        except FileNotFoundError as e:
            return {"id": sid, "error": f"could not cut it from {parent}: {e}"}
        return {"id": sid, "png": self.dir / f"{sid}.png", "tiles_dir": self.dir / f"{sid}_tiles",
                "tiles": [(t["name"], t["region"]) for t in tiles], "json": self.dir / f"{parent}.json",
                "parent": parent, "hint": region}


def sheet_block(f: dict, sheet: dict | None = None) -> str:
    """The files of one reader sheet, as lines of a job file."""
    head = f"### {f['id']}"
    if sheet:
        bits = [sheet.get("role"), sheet.get("title"), f"1:{sheet['scale']}" if sheet.get("scale") else None,
                f"side {sheet['side']}" if sheet.get("side") else None,
                f"level 0.00 at y {sheet['zero_y']}" if sheet.get("zero_y") is not None else None]
        head += "  (" + ", ".join(str(b) for b in bits if b) + ")"
    if "error" in f:
        return f"{head}\n- no files: {f['error']}. Say so in `unread`.\n"
    out = [head, f"- picture: {f['png']}", f"- texts, dimensions, inserts: {f['json']}"]
    if f["parent"]:
        out[-1] += (f" (this sheet is only a part of ingest sheet {f['parent']}: use only {_rng(f['hint'])}; "
                    "texts outside that range belong to other sheets)")
    elif f["hint"]:
        out[-1] += f" (use only {_rng(f['hint'])}; the rest belongs to other sheets)"
    out.append(f"- zoom tiles in {f['tiles_dir']}/ (overlapping; the ticks on their margins are drawing units):")
    out += [f"  - {n}: {_rng(r)}" for n, r in f["tiles"]]
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- job texts

def _job(name: str, kind: str, intro: str, body: str, output_lines: str, done: list[str], answer: str) -> str:
    reads = [PROMPT["common"], PROMPT[kind], CONVENTIONS, SCHEMA]
    return (f"# Job {name}\n\n{intro}\n\n"
            "Do this one job, then stop. Do not read other files than the ones named here and write nothing else.\n\n"
            "## Read first, in this order\n" + "\n".join(f"{i}. {p}" for i, p in enumerate(reads, 1)) +
            f"\n(this job is the pass in file 2)\n\n{body}\n## Output\n{output_lines}\n\n"
            "## Done test (check it yourself before you answer)\n" + "\n".join(f"- {d}" for d in done) +
            f"\n\n## Answer\n{answer} Answer in at most 3 lines: the path, the item counts, what you could not read.\n")


def with_notes(text: str, notes: Path) -> str:
    """The client's notes file listed last under what to read first, with the rule for it."""
    return text.replace("\n(this job is the pass in file 2)\n",
                        f"\n5. {notes}  (the client's own notes)\n(this job is the pass in file 2)\n\n{NOTES_RULE}\n", 1)


def _notes(s: dict) -> str:
    u = s.get("unread") or []
    return ("Notes the set reader left (`unread` of set.json):\n" + "\n".join(f"- {x}" for x in u) + "\n") if u else ""


def _site(s: dict) -> str:
    site = s.get("site") or {}
    bits = {k: site[k] for k in ("north", "street_side", "streets", "ground_level") if site.get(k) is not None}
    return f"- site: {json.dumps(bits, ensure_ascii=False)}\n" if bits else ""


def set_job(read: Path, ingest: Path, sh: Sheets) -> tuple[str, list[Path]]:
    out = read / "set.json"
    rows = "\n".join(f"- {s['id']}: {sh.dir / (s['id'] + '.png')}  region {_rng(s['region'])}; tiles {sh.dir / (s['id'] + '_tiles')}/; "
                     f"texts {sh.dir / (s['id'] + '.json')}" for s in sh.index["sheets"])
    body = ("## Inputs\n"
            f"- overview of all of model space with the sheet boxes and ids: {ingest / 'overview.png'}\n"
            f"- index (per sheet: region, largest texts, layers): {ingest / 'index.json'}\n"
            f"- every sheet image (open each at least once; the tiles are for the sheets you need to read closely):\n{rows}\n\n"
            "## Facts\n- `unit_m` is not known yet: find it as the pass says.\n"
            "- The set may draw several plans or details in one ingest sheet; give each its own id, role and region.\n")
    done = [f"{out} is valid JSON with only the keys the pass lists (project, unit_m, sheets, storeys, anchor_axes, site, unread).",
            "every sheet image above is in `sheets` (or covered by a part with its own id and region).",
            "`unit_m` is a number; `storeys` run bottom to top; every sheet, storey and site item has ev, conf and by.",
            "`anchor_axes` is there, or `unread` says why not."]
    text = _job("01_set", "set", f"Pass 1: read the whole set, project {ingest.parent.name}.", body,
                f"Write the JSON of the pass to {out}", done, f"Output file: {out}.")
    return text, [out]


def _storey_below(storeys: list, st: dict, read: Path):
    """(name, plan file or None) of the storey under `st`; a typical floor stands for the storey it is like."""
    ordered = sorted(storeys, key=lambda s: s["level"])
    i = ordered.index(st)
    if i == 0:
        return None
    below = ordered[i - 1]
    src = below
    if below.get("like"):
        src = next((s for s in ordered if norm(s["name"]) == norm(below["like"])), below)
    f = read / f"plan_{src['sheet']}.json" if src.get("sheet") else None
    return below["name"], (f if f and f.is_file() else None)


def plan_job(read: Path, setj: dict, sheet: dict, st: dict, sh: Sheets):
    sid = sheet["id"]
    out = read / f"plan_{sid}.json"
    f = sh.get(sheet)
    like = [s["name"] for s in setj["storeys"] if s.get("like") and norm(s["like"]) == norm(st["name"])]
    ax = setj.get("anchor_axes")
    below = _storey_below(setj["storeys"], st, read)
    facts = (f"- unit_m: {setj['unit_m']} (metres per drawing unit)\n"
             f"- storey to write: \"{st['name']}\" (level {st['level']} m, floor to floor {st['height']} m); sheet id to write: \"{sid}\"\n"
             f"- anchor_axes of the set: {json.dumps(ax, ensure_ascii=False) if ax else 'none given: leave `anchor` out'}\n"
             + _site(setj) + (f"- typical floor: the storeys {', '.join(like)} repeat this plan; read it once, in full\n" if like else ""))
    early = f"- set.json (pass 1): {read / 'set.json'}\n"
    if below:
        early += (f"- storey below, \"{below[0]}\": {'its reading ' + str(below[1]) + ' (stairs, shafts and outer walls usually stand over each other; use it to check yours)' if below[1] else 'not read yet'}\n")
    body = ("## Inputs (pass 2, full scope: the whole storey)\n" + sheet_block(f, sheet) + "\n## Facts\n" + facts +
            "\n## Earlier readings that help\n" + early + "\n" + _notes(setj))
    done = [f"{out} is valid JSON with only the keys the pass lists (storey, sheet, anchor, outline, rooms, openings, stairs, balconies, unread).",
            f"`storey` is \"{st['name']}\" and `sheet` is \"{sid}\".",
            "every room, opening, stair and balcony has ev, conf and by; every point is [x, y] in this sheet's drawing units.",
            "each rectangular room's area from your corners is within 5 % of its area text, or you looked again.",
            "`anchor` is there, or `unread` says why not."]
    return (_job(f"plan_{sid}", "plan", f"Pass 2: the plan of \"{st['name']}\" (sheet {sid}).", body,
                 f"Write the JSON of the pass to {out}", done, f"Output file: {out}."), [out])


def vertical_job(read: Path, setj: dict, sh: Sheets):
    out = read / "vertical.json"
    has_plan = {s.get("sheet") for s in setj["storeys"]}
    use = [s for s in setj["sheets"] if s["role"] in ("section", "elevation")
           or (s["role"] == "plan" and s["id"] not in has_plan)]
    if not use:
        return None
    blocks = "\n".join(sheet_block(sh.get(s), s) for s in use)
    roofs = [s["id"] for s in use if s["role"] == "plan"]
    rows = "\n".join(f"  - {s['name']}: level {s['level']}, height {s['height']}" + (f", plan sheet {s['sheet']}" if s.get("sheet") else "")
                     + (f", like {s['like']}" if s.get("like") else "") for s in setj["storeys"])
    facts = (f"- unit_m: {setj['unit_m']} (metres per drawing unit; check it on the section if a sheet notes another)\n"
             f"- storeys of pass 1 (bottom to top):\n{rows}\n" + _site(setj) +
             (f"- roof plan sheets (no storey): {', '.join(roofs)}\n" if roofs else ""))
    body = ("## Inputs (pass 3: every section and elevation sheet, and the roof plans)\n" + blocks + "\n## Facts\n" + facts +
            "\n## Earlier readings that help\n" + f"- set.json (pass 1): {read / 'set.json'}\n\n" + _notes(setj))
    done = [f"{out} is valid JSON with only the keys the pass lists (storeys, roof, facade, site, unread).",
            "`facade.sides` has one entry for every elevation sheet above, with every opening it draws.",
            "`storeys` confirms or corrects each storey of pass 1, by name; every item has ev, conf and by.",
            "`roof` is there, or `unread` says why not."]
    return (_job("vertical", "vertical", "Pass 3: sections, elevations and roofs.", body,
                 f"Write the JSON of the pass to {out}", done, f"Output file: {out}."), [out])


def second_job(sid: str, plist: list, packets: Path, setj: dict | None, sh: Sheets, read: Path):
    sheet = next((s for s in (setj or {}).get("sheets", []) if s["id"] == sid), {"id": sid})
    f = sh.get(sheet) if (sid in sh.ids or sheet.get("region")) else {"id": sid, "error": "not in set.json or ingest"}
    outs = [packets / f"{p['id']}.answer.json" for p in plist]
    rows = []
    for p in plist:
        pj = packets / f"{p['id']}.json"
        imgs = ", ".join(str(packets / i) for i in p.get("images", []))
        rows.append(f"- {p['id']} ({p.get('type')}, storey {p.get('storey')}, item {p.get('item')}, {p.get('mismatches')} mismatch(es))\n"
                    f"  - packet: {pj}\n  - pictures: {imgs}\n  - write: {packets / (p['id'] + '.answer.json')}")
    facts = (f"- unit_m: {setj['unit_m']} (metres per drawing unit)\n" if setj and setj.get("unit_m") else "") + \
            f"- your brief so far: {read / 'set.json'} and plan_<sheet>.json beside it; each packet holds its own item, so you need not open them\n"
    body = (f"## Inputs (pass 4: the second look at sheet {sid}; {len(plist)} packets)\n" + "\n".join(rows) +
            "\n\n## The sheet, when a packet does not show enough\n" + sheet_block(f, sheet) + "\n## Facts\n" + facts)
    done = [f"each of the {len(plist)} packets has its `<id>.answer.json` at the path above, valid JSON.",
            "`verdict` is corrected, kept or drawing_disagrees; `item` is there for corrected; `reason` quotes the numbers."]
    return (_job(f"second_{sid}", "second", f"Pass 4: answer the packets of sheet {sid}.", body,
                 "One answer file per packet, at the `write:` path of that packet.", done,
                 f"Output files: the {len(plist)} `write:` paths."), outs)


# ---------------------------------------------------------------- the command

def write_jobs(ingest, read, packets=None, notes=None) -> list[dict]:
    ingest, read = Path(ingest).resolve(), Path(read).resolve()
    notes = Path(notes).resolve() if notes else None
    jdir = read / "jobs"
    jdir.mkdir(parents=True, exist_ok=True)
    sh = Sheets(ingest)
    made: list[dict] = []

    def put(name, kind, res):
        if res is None:
            return
        text, outs = res
        if notes:
            text = with_notes(text, notes)
        (jdir / f"{name}.md").write_text(text, encoding="utf-8")
        made.append({"job": name, "pass": kind, "file": str(jdir / f"{name}.md"), "outputs": [str(o) for o in outs]})

    put("01_set", "set", set_job(read, ingest, sh))
    setj = None
    if (read / "set.json").is_file():
        setj = _load(read / "set.json")
        plans = {s["sheet"]: s for s in setj.get("storeys", []) if s.get("sheet") and not s.get("like")}
        for s in setj.get("sheets", []):
            if s["role"] == "plan" and s["id"] in plans:
                put(f"plan_{s['id']}", "plan", plan_job(read, setj, s, plans[s["id"]], sh))
        put("vertical", "vertical", vertical_job(read, setj, sh))
    if packets:
        packets = Path(packets).resolve()
        pk = _load(packets / "packets.json")["packets"]
        for sid, plist in pk.items():
            put(f"second_{sid}", "second", second_job(sid, plist, packets, setj, sh, read))
    (jdir / "jobs.json").write_text(json.dumps({"ingest": str(ingest), "read": str(read), "jobs": made}, indent=1), encoding="utf-8")
    return made
