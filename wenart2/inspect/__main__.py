"""python -m wenart2.inspect elevations <build dir> <check dir> <ingest dir> --out <dir>
Per elevation sheet: the sheet's linework, the built model seen from that side, both overlaid, and elevations.json.
python -m wenart2.inspect sections <build dir> <check dir> <ingest dir> --out <dir>
Per section of the brief: the model cut along the section line, the sheet's linework, both overlaid, and sections.json.
python -m wenart2.inspect plans <build dir> <check dir> <ingest dir> --out <dir>
Per storey with a plan sheet: the model cut 1.2 m above the storey's level, seen from above, over the plan sheet, and plans.json.
python -m wenart2.inspect drawn <build dir> <check dir> <ingest dir>
Per exterior view: drawn.png and lines_drawn.png (the elevations' own lines in perspective on the model), and drawn.json.
python -m wenart2.inspect job <check dir> <ingest dir> <inspect dir> --out <job.md> [--answer <extras.json>]
The inspector's job file (what the elevations show beyond the model; answer: extras.json).
python -m wenart2.inspect gate <check dir> <ingest dir> <read dir>
Keep an extra only when the model built with it is closer to the drawing on its sheet; writes extras_gate.json.
python -m wenart2.inspect structure-job <check dir> <ingest dir> <inspect dir> --out <job.md> [--answer <structure.json>]
The inspector's job file for the model's roof and top storey (prompt_structure.md; answer: structure.json).
python -m wenart2.inspect structure-gate <check dir> <ingest dir> <read dir>
Keep a roof or storey fix only when the model built with it matches the elevations better; writes structure_gate.json.
python -m wenart2.inspect sections-job <check dir> <ingest dir> <inspect dir> --out <job.md> [--answer <section_fixes.json>]
The inspector's job file for the model cut along the sections (prompt_sections.md; answer: read/section_fixes.json, the job's folder's parent).
python -m wenart2.inspect sections-gate <check dir> <ingest dir> <read dir>
Keep a fix from the sections only when the model built with it matches the elevations and sections better; writes section_fixes_gate.json.
python -m wenart2.inspect plans-job <check dir> <ingest dir> <inspect dir> --out <job.md> [--answer <plan_look.json>] [--notes <client_notes.md>]
The inspector's job file for the model cut through each storey (prompt_plans.md; answer: read/plan_look.json, the job's folder's parent).
python -m wenart2.inspect planfix-jobs <check dir> <ingest dir> <inspect dir> <read dir> [--notes <client_notes.md>]
The reader's jobs read/jobs/planfix_<sheet>.md: the plan look's differences outside with cause reading or unsure, per sheet
(prompt wenart2/read/prompt_planfix.md; answer: read/planfix_<sheet>.json).
python -m wenart2.inspect plans-merge <read dir>
Add the `parts` of read/plan_look.json to read/extras.json as items placed by their plan outline (`"plan": true`); earlier items stay.
python -m wenart2.inspect roof-gate <check dir> <ingest dir> <read dir>
Keep the roof plan's planes only when the model built with them matches the elevations better; writes roof_gate.json.
python -m wenart2.inspect pick-job <build dir> <check dir> <ingest dir> --rooms DIR --kind exterior|interior --tag TAG --out <job.md> --answer <pick.json>
The inspector's job: which painted seed of each view to keep (paint.views --keep-seeds writes them).
python -m wenart2.inspect pick-apply <build dir> <answer.json> --tag TAG
Copy each picked seed over views/<id>/render_<tag>.png and note the pick in render_<tag>.json."""
import argparse
import sys

from wenart2.inspect import elevation


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m wenart2.inspect")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("elevations", help="the model against each elevation sheet")
    e.add_argument("build_dir")
    e.add_argument("check_dir")
    e.add_argument("ingest_dir")
    e.add_argument("--out", required=True)
    sc = sub.add_parser("sections", help="the model cut along each section line against its section sheet")
    for n in ("build_dir", "check_dir", "ingest_dir"):
        sc.add_argument(n)
    sc.add_argument("--out", required=True)
    pl = sub.add_parser("plans", help="the model cut level through each storey against its plan sheet")
    for n in ("build_dir", "check_dir", "ingest_dir"):
        pl.add_argument(n)
    pl.add_argument("--out", required=True)
    d = sub.add_parser("drawn", help="the elevations' linework in perspective, per exterior view")
    d.add_argument("build_dir")
    d.add_argument("check_dir")
    d.add_argument("ingest_dir")
    j = sub.add_parser("job", help="the inspector's job file")
    for n in ("check_dir", "ingest_dir", "inspect_dir"):
        j.add_argument(n)
    j.add_argument("--out", required=True)
    j.add_argument("--answer", help="where the answer goes (default: extras.json beside the job file)")
    g = sub.add_parser("gate", help="drop the extras that do not bring the model closer to the drawing")
    for n in ("check_dir", "ingest_dir", "read_dir"):
        g.add_argument(n)
    sj = sub.add_parser("structure-job", help="the inspector's job: the model's roof and top storey")
    for n in ("check_dir", "ingest_dir", "inspect_dir"):
        sj.add_argument(n)
    sj.add_argument("--out", required=True)
    sj.add_argument("--answer", help="where the answer goes (default: structure.json beside the job file)")
    sg = sub.add_parser("structure-gate", help="drop the roof and storey fixes that do not bring the model closer to the drawing")
    for n in ("check_dir", "ingest_dir", "read_dir"):
        sg.add_argument(n)
    xj = sub.add_parser("sections-job", help="the inspector's job: the model cut along the sections")
    for n in ("check_dir", "ingest_dir", "inspect_dir"):
        xj.add_argument(n)
    xj.add_argument("--out", required=True)
    xj.add_argument("--answer", help="where the answer goes (default: section_fixes.json beside the job's folder)")
    xg = sub.add_parser("sections-gate", help="drop the fixes from the sections that do not bring the model closer to the drawing")
    for n in ("check_dir", "ingest_dir", "read_dir"):
        xg.add_argument(n)
    lj = sub.add_parser("plans-job", help="the inspector's job: the model cut level through each storey, against the plan sheets")
    for n in ("check_dir", "ingest_dir", "inspect_dir"):
        lj.add_argument(n)
    lj.add_argument("--out", required=True)
    lj.add_argument("--answer", help="where the answer goes (default: plan_look.json beside the job's folder)")
    lj.add_argument("--notes", help="the client's notes (golden/<p>/client_notes.md)")
    lf = sub.add_parser("planfix-jobs", help="the reader's jobs: the plan look's reading faults outside, one job per plan sheet")
    for n in ("check_dir", "ingest_dir", "inspect_dir", "read_dir"):
        lf.add_argument(n)
    lf.add_argument("--notes", help="the client's notes (golden/<p>/client_notes.md)")
    lm = sub.add_parser("plans-merge", help="the plan look's parts into read/extras.json")
    lm.add_argument("read_dir")
    rg = sub.add_parser("roof-gate", help="drop the roof plan's planes when they do not bring the model closer to the drawing")
    for n in ("check_dir", "ingest_dir", "read_dir"):
        rg.add_argument(n)
    pj = sub.add_parser("pick-job", help="the inspector's job: which painted seed of each view to keep")
    for n in ("build_dir", "check_dir", "ingest_dir"):
        pj.add_argument(n)
    pj.add_argument("--rooms", required=True, help="the room cards folder (read/rooms: <view id>.png)")
    pj.add_argument("--kind", required=True, choices=("exterior", "interior"))
    pj.add_argument("--tag", default="")
    pj.add_argument("--out", required=True)
    pj.add_argument("--answer", required=True)
    pa = sub.add_parser("pick-apply", help="copy the picked seeds over render_<tag>.png")
    pa.add_argument("build_dir")
    pa.add_argument("answer")
    pa.add_argument("--tag", default="")
    a = ap.parse_args(argv)
    if a.cmd == "pick-job":
        from wenart2.inspect import pick
        out = pick.write_job(a.build_dir, a.check_dir, a.ingest_dir, a.rooms, a.kind, a.out, a.answer, a.tag)
        print(f"wrote {out.resolve()}" if out else "no view has two candidates: no job")
        return 0
    if a.cmd == "pick-apply":
        from wenart2.inspect import pick
        for note in pick.apply(a.build_dir, a.answer, a.tag):
            print(note)
        return 0
    if a.cmd == "job":
        from pathlib import Path
        from wenart2.inspect import extras
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(extras.job_text(a.check_dir, a.ingest_dir, a.inspect_dir, a.answer or out.parent / "extras.json"), encoding="utf-8")
        print(f"wrote {out.resolve()}")
        return 0
    if a.cmd == "structure-job":
        from pathlib import Path
        from wenart2.inspect import structure
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(structure.job_text(a.check_dir, a.ingest_dir, a.inspect_dir, a.answer or out.parent / "structure.json"), encoding="utf-8")
        print(f"wrote {out.resolve()}")
        return 0
    if a.cmd == "sections-job":
        from pathlib import Path
        from wenart2.inspect import section_fixes
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        text = section_fixes.job_text(a.check_dir, a.ingest_dir, a.inspect_dir, a.answer or out.parent.parent / "section_fixes.json")
        out.write_text(text, encoding="utf-8")
        print(f"wrote {out.resolve()} ({len(text.splitlines())} lines)")
        return 0
    if a.cmd == "plans-job":
        from pathlib import Path
        from wenart2.inspect import plan
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(plan.job_text(a.check_dir, a.ingest_dir, a.inspect_dir, a.answer or out.parent.parent / "plan_look.json", a.notes),
                       encoding="utf-8")
        print(f"wrote {out.resolve()}")
        return 0
    if a.cmd == "planfix-jobs":
        from wenart2.inspect import plan
        jobs = plan.planfix_jobs(a.check_dir, a.ingest_dir, a.inspect_dir, a.read_dir, a.notes)
        for job, answer in jobs:
            print(f"reader {job} -> {answer}")
        print(f"{len(jobs)} planfix jobs" if jobs else "no reading fault outside: no planfix job")
        return 0
    if a.cmd == "plans-merge":
        from wenart2.inspect import plan
        print(plan.merge_parts(a.read_dir))
        return 0
    if a.cmd == "sections-gate":
        from wenart2.inspect import section_fixes
        section_fixes.gate(a.check_dir, a.ingest_dir, a.read_dir)
        return 0
    if a.cmd == "structure-gate":
        from wenart2.inspect import structure
        structure.gate(a.check_dir, a.ingest_dir, a.read_dir)
        return 0
    if a.cmd == "roof-gate":
        from wenart2.inspect import roof
        roof.gate(a.check_dir, a.ingest_dir, a.read_dir)
        return 0
    if a.cmd == "gate":
        from wenart2.inspect import extras
        extras.gate(a.check_dir, a.ingest_dir, a.read_dir)
        return 0
    if a.cmd == "sections":
        from wenart2.inspect import section
        res = section.run(a.build_dir, a.check_dir, a.ingest_dir, a.out)
        for sid, r in res["sections"].items():
            s, worst = r["silhouette"], max(abs(t["residual_m"]) for t in r["ties"])
            lv = [x["diff_m"] for x in r["levels"] if x["diff_m"] is not None]
            print(f"{sid} {r['name']}: ties worst {worst} m; covers drawing {s['model_covers_drawing']}, outside {s['model_outside_drawing']}, "
                  f"IoU {s['model_iou']}; levels worst {max(map(abs, lv)) if lv else None} m"
                  + ("" if s["measure_usable"] else f" (NOT USABLE: {s['note']})"))
        for k in res["skipped"]:
            print(f"{k['sheet']} {k['name']}: skipped, {k['why']}")
        return 0
    if a.cmd == "plans":
        from wenart2.inspect import plan
        res = plan.run(a.build_dir, a.check_dir, a.ingest_dir, a.out)
        for sid, r in res["sheets"].items():
            print(f"{sid} {r['storey']} (cut {r['cut_level_m']} m): cut wall faces on a drawn line {r['cut_face_on_line']}, "
                  f"cut walls {r['cut_wall_on_line']} "
                  f"(area {r['cut_wall_area_m2']} m2), outline on a drawn line {r['outline_on_line']} ({r['outline_length_m']} m)")
        for k in res["skipped"]:
            print(f"{k['sheet']} {k['storey']}: skipped, {k['why']}")
        return 0
    if a.cmd == "drawn":
        from wenart2.inspect import drawn
        res = drawn.run(a.build_dir, a.check_dir, a.ingest_dir)
        for vid, v in res["views"].items():
            used = ", ".join(f"{s} {r['side']}" for s, r in v["sheets"].items() if r["faces_camera"]) or "none"
            print(f"{vid}: sheets {used}; drawn {v['drawn']}, dropped {v['dropped']}; occlusion {v['occlusion']}")
        return 0
    res = elevation.run(a.build_dir, a.check_dir, a.ingest_dir, a.out)
    for sid, r in res["sheets"].items():
        o, s = r["openings"], r["silhouette"]
        print(f"{sid} {r['title_side']}/{r['plan_side']}: openings {o['n']} median {o['median_abs_m']} worst {o['worst_abs_m']} m; "
              f"covers drawing {s['model_covers_drawing']}, outside {s['model_outside_drawing']}"
              + ("" if s["measure_usable"] else f" (NOT USABLE: {s['note']})"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
