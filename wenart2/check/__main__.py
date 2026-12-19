"""python -m wenart2.check <ingest dir> <read dir> --out <dir>
Merges the reader's pass files into brief.json, anchors every storey, matches the plans' openings with the elevations', snaps it to the
DWG's lines, compares it with the drawing's own numbers. Writes brief.json, check.json, mismatches.json (the open ones), notes.json
and needs.json (the readers' questions for the client: what the model depends on and no sheet gives, with what it assumed).
`packets <ingest dir> <check dir> --out <dir>` writes the evidence packets for the reader's second look;
`apply <read dir> <answers dir>` writes the reader's corrections back into the read files (see second.py);
`overlay <ingest dir> <check dir> --out <dir>` draws the checked brief over every plan sheet for the reader's look at the whole plan;
`apply-complete <read dir>` puts the reader's complete_<sheet>.json (items the brief lacks, items the sheet does not draw) into the plan files (see overlay.py)."""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import jsonschema

from wenart2.check import align as aln
from wenart2.check import compare as cmp
from wenart2.check import details as det
from wenart2.check import extras as ext
from wenart2.check import facade as fac
from wenart2.check import furniture as furn
from wenart2.check import ground as gnd
from wenart2.check import merge as mrg
from wenart2.check import needs as nds
from wenart2.check import roof as rf
from wenart2.check import sections as sec
from wenart2.check import snap as snp
from wenart2.check import structure as struct


def run(ingest_dir, read_dir, out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    brief, notes = mrg.merge(read_dir)
    needs = nds.collect(read_dir)                                 # what the drawing does not say: questions for the client
    if brief and needs:
        brief["needs"] = needs
    det_notes = det.convert(brief, read_dir) if brief else []    # the detail sheets' facts and the build sizes they give; before the fixes, so a fix wins
    if det_notes:
        notes["details"] = det_notes
    structure, struct_notes = struct.apply(brief, read_dir) if brief else ({}, [])      # the inspector's roof, storey, site and build fixes
    if struct_notes:
        notes["structure"] = struct_notes
    align_notes = aln.align(brief, ingest_dir, (notes.get("dropped") or {}).get("anchor_axes")) if brief else []
    errors = [f"{'/'.join(map(str, e.absolute_path))}: {e.message[:200]}"
              for e in jsonschema.Draft202012Validator(mrg.SCHEMA).iter_errors(brief)][:50] if brief else ["empty brief"]
    fac_report, fac_mism = fac.apply(brief) if not errors else ({"sides": {}, "removed": [], "notes": []}, [])
    roof_report = {"replaced": [], "replaced_extras": []}
    as_read = cmp.areas_as_read(brief) if not errors else {}     # before the snap moves the corners
    snapped = snp.snap(brief, ingest_dir, read_dir) if not errors else {"rooms": [], "openings": [], "unsnapped": []}
    rooms, mism = cmp.compare(brief, ingest_dir, as_read) if not errors else ([], [])
    mism += fac_mism
    mism, settled = cmp.settle(mism, read_dir)
    moved = fac.follow_elevation(brief, settled)
    if not errors:
        found, extra_notes = ext.convert(brief, fac_report, read_dir)
        if extra_notes:
            notes["extras"] = extra_notes
        if found:
            brief["extras"] = found
        roof_notes = rf.convert(brief, read_dir)                     # the roof plan's planes
        replaced, more = rf.replace_extras(brief)                    # the extras they draw again leave the brief
        roof_report = {"replaced": [x["id"] for x in replaced], "replaced_extras": replaced}
        if roof_notes or more:
            notes["roof"] = roof_notes + more
        sec_notes = sec.convert(brief, read_dir)                     # where the section sheets cut the plans
        if sec_notes:
            notes["sections"] = sec_notes
        ground_notes = gnd.convert(brief, read_dir)                  # the ground's levels round the building
        if ground_notes:
            notes["ground"] = ground_notes
        fixed, fix_notes = struct.apply_late(brief, read_dir, roof_report["replaced"])     # the inspector's fixes to those extras, planes, flats
        structure.update(fixed)
        if fix_notes:
            notes["structure"] = notes.get("structure", []) + fix_notes
        needs = nds.collect(read_dir, brief)                     # and the voids a side or section draws closed (read/extras_gate.json)
        if needs:
            brief["needs"] = needs
        if found or (brief.get("roof") or {}).get("planes_storey") or brief.get("sections") or (brief.get("site") or {}).get("ground"):
            errors += [f"extras, roof, sections and ground: {e.message[:200]}" for e in jsonschema.Draft202012Validator(mrg.SCHEMA).iter_errors(brief)][:10]
        pieces, furn_notes = furn.convert(brief, read_dir)
        if furn_notes:
            notes["furniture"] = furn_notes
        if pieces:
            brief["furniture"] = pieces
            errors += [f"furniture: {e.message[:200]}" for e in jsonschema.Draft202012Validator(mrg.SCHEMA).iter_errors(brief)][:10]
    edges = [e for r in snapped["rooms"] for e in r["edges"]]
    for r, row in zip(snapped["rooms"], rooms):
        row["edges"], row["edges_snapped"] = len(r["edges"]), sum(e["snapped"] for e in r["edges"])
    with_text = [r for r in rooms if r["area_text"]]
    totals = {"storeys": len(brief.get("storeys", [])), "rooms": len(rooms), "rooms_with_area_text": len(with_text),
              "area_within_5pct": sum(r["ok"] for r in with_text), "area_read_within_5pct": sum(abs(r["area_read"] / r["area_text"] - 1) <= cmp.AREA_TOL for r in with_text if r.get("area_read")),
              "area_within_1pct": sum(abs(r["ratio"] - 1) <= 0.01 for r in with_text),
              "room_overlaps": len(snp.room_overlaps(brief)), "edges": len(edges), "edges_snapped": sum(e["snapped"] for e in edges),
              "openings": sum(len(s.get("openings", [])) for s in brief.get("storeys", [])),
              "opening_ends_snapped": sum(sum(o["ends_snapped"]) for o in snapped["openings"]),
              **fac.totals(fac_report), "mismatches": dict(Counter(m["kind"] for m in mism + settled)),
              "open_mismatches": len(mism), "kept_by_reader": sum(m["verdict"] == "kept" for m in settled),
              "drawing_disagrees": sum(m["verdict"] == "drawing_disagrees" for m in settled), "needs": len(needs), "valid": not errors}
    dump = lambda name, obj: (out / name).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")  # noqa: E731
    dump("brief.json", brief)
    dump("check.json", {"valid": not errors, "errors": errors, "align": align_notes, "facade": fac_report, "structure": structure, "roof": roof_report, "totals": totals, "rooms": rooms, "settled": settled, "moved_to_elevation": moved, "unsnapped": snapped["unsnapped"]})
    dump("mismatches.json", mism)
    dump("needs.json", needs)
    dump("notes.json", notes)
    return totals, errors


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] in ("packets", "apply"):
        from wenart2.check import second
        return second.main(argv)
    if argv and argv[0] in ("overlay", "apply-complete"):
        from wenart2.check import overlay
        return overlay.main(argv)
    ap = argparse.ArgumentParser(prog="wenart2.check", description=__doc__.split("\n")[0])
    ap.add_argument("ingest")
    ap.add_argument("read")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    t, errors = run(a.ingest, a.read, a.out)
    print(f"{'valid' if t['valid'] else 'INVALID'} brief, {t['storeys']} storeys, {t['rooms']} rooms, "
          f"area within 5 % {t['area_within_5pct']}/{t['rooms_with_area_text']}, edges snapped {t['edges_snapped']}/{t['edges']}, "
          f"opening ends snapped {t['opening_ends_snapped']}/{2 * t['openings']}, open mismatches {t['open_mismatches']} of {sum(t['mismatches'].values())}, "
          f"needs {t['needs']} -> {a.out}")
    for e in errors[:5]:
        print("  schema:", e, file=sys.stderr)
    return 0 if t["valid"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
