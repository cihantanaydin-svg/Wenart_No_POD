"""One answer to "which files hold sheet `sid`": align, compare, second and snap all ask here, so they see the sheet the
reader read. Through index.json: a derived sheet first (made by `wenart2.ingest resheet`; its files may be `<id>_r.*`),
then an ingest sheet, then for an old folder the ingest sheet that holds the sheet (by its region, else by the id without
its trailing letters: s03c -> s03). A folder without index.json (or without the entry) falls back to `<id>.json`."""
import json
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass
class SheetFiles:
    id: str            # the sheet these files belong to (the containing ingest sheet's id for a part of it)
    base: str          # file name stem: `<base>.json` is what ingest.run.load_sheet and crop take
    json: Path
    segments: Path
    png: Path
    tiles: Path
    region: list | None
    derived: bool = False

    def data(self) -> dict:
        return json.loads(self.json.read_text(encoding="utf-8"))


def _index(d: Path) -> dict:
    f = d / "index.json"
    try:
        v = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def _entry(d: Path, e: dict, derived: bool) -> SheetFiles | None:
    try:
        fl = e["files"]
        j, s = d / fl["json"], d / fl["segments"]
        base = Path(fl["json"]).stem
        png, tiles = d / fl["png"], d / fl["tiles"]
    except (KeyError, TypeError):
        return None
    if any(Path(n).name != n for n in (fl["json"], fl["segments"], fl["png"], fl["tiles"])) or not (j.is_file() and s.is_file()):
        return None
    return SheetFiles(e["id"], base, j, s, png, tiles, e.get("region"), derived)


def _plain(d: Path, sid: str, region=None) -> SheetFiles | None:
    """An ingest sheet's files by its id (they are named `<id>.*`)."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", sid or ""):
        return None
    j, s = d / f"{sid}.json", d / f"{sid}.segments.npz"
    if not j.is_file() and not s.is_file():
        return None
    return SheetFiles(sid, sid, j, s, d / f"{sid}.png", d / f"{sid}_tiles", region)


def derived_files(ingest_dir) -> set:
    """The file names (json) of the derived sheets, which are no ingest sheets."""
    return {Path(e["files"]["json"]).name for e in _index(Path(ingest_dir)).get("derived", []) if isinstance(e, dict) and e.get("files")}


def sheet_files(ingest_dir, sid, region=None) -> SheetFiles | None:
    """The files of sheet `sid`, or None. `region`: where the sheet lies, to find the ingest sheet that holds it."""
    d = Path(ingest_dir)
    index = _index(d)
    for e in index.get("derived", []):
        if isinstance(e, dict) and e.get("id") == sid:
            f = _entry(d, e, True)
            if f:
                return f
    for e in index.get("sheets", []):
        if isinstance(e, dict) and e.get("id") == sid:
            f = _plain(d, sid, e.get("region"))
            if f:
                return f
    f = _plain(d, sid)
    if f:
        return f
    if region:
        cx, cy = (region[0] + region[2]) / 2, (region[1] + region[3]) / 2
        for e in index.get("sheets", []):
            r = e.get("region") if isinstance(e, dict) else None
            if r and r[0] <= cx <= r[2] and r[1] <= cy <= r[3]:
                f = _plain(d, e["id"], r)
                if f:
                    return f
    parent = re.sub(r"(?<=\d)[a-z]+$", "", sid or "")
    return _plain(d, parent) if parent != sid else None


def sheet_json(ingest_dir, sid, region=None, default=None):
    """The json of sheet `sid` as the files say, or `default`."""
    f = sheet_files(ingest_dir, sid, region)
    if f is None or not f.json.is_file():
        return default
    return f.data()


def brief_region(brief, sid):
    """The region the brief gives sheet `sid`."""
    return next((s.get("region") for s in brief.get("sheets", []) if s.get("id") == sid), None)
