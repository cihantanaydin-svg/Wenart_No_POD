"""Reader pass 9's job file (read/sections.py): the section sheets, the plan sheets with their storeys, unit_m and the answer."""
import json

from wenart2.read import sections

EV = {"ev": {"sheet": "s1"}, "conf": 0.9, "by": "model"}


def brief():
    return {"project": "p", "unit_m": 0.01,
            "sheets": [{"id": "s1", "role": "plan", "title": "ZEMİN KAT PLANI", **EV},
                       {"id": "s2", "role": "plan", "title": "1. KAT PLANI", **EV},
                       {"id": "s3", "role": "plan", "title": "ÇATI PLANI", **EV},
                       {"id": "s7a", "role": "section", "title": "A-A KESİTİ", "zero_y": 41400.0, **EV},
                       {"id": "s7b", "role": "section", "title": "B-B KESİTİ", **EV},
                       {"id": "s8", "role": "elevation", "title": "ÖN GÖRÜNÜŞ", "zero_y": 41400.0, **EV}],
            "storeys": [{"name": "1. KAT", "level": 3.0, "height": 3.0, "sheet": "s2", "anchor": {"name": "3/A", "at": [10.0, 20.0], **EV}, **EV},
                        {"name": "ZEMİN KAT", "level": 0.0, "height": 3.0, "sheet": "s1", **EV},
                        {"name": "2. KAT", "level": 6.0, "height": 2.8, "like": "1. KAT", **EV}]}


def test_the_job_file_lists_the_sections_the_plans_and_the_answer(tmp_path):
    (tmp_path / "brief.json").write_text(json.dumps(brief()))
    job = sections.write_job(tmp_path / "brief.json", tmp_path / "ingest", tmp_path / "read")
    text = job.read_text()
    assert job == tmp_path / "read" / "jobs" / "sections.md"
    assert "prompt_common.md" in text and "prompt_section.md" in text and "drawing_conventions.md" in text
    assert "### s7a  (A-A KESİTİ)" in text and "### s7b  (B-B KESİTİ)" in text and "zero_y (the sheet y of level 0.00, as the brief has it): 41400.0" in text
    assert "zero_y: not in the brief" in text and "### s8" not in text and "### s3" not in text
    assert text.index("### s1  (ZEMİN KAT PLANI): storey ZEMİN KAT, level 0.0") < text.index("### s2  (1. KAT PLANI): storey 1. KAT, level 3.0")
    assert "its anchor: 3/A at [10.0, 20.0]" in text and "it has no anchor" in text and "2. KAT" not in text
    assert "unit_m: 0.01" in text and str((tmp_path / "read" / "sections.json").resolve()) in text


def test_no_section_sheet_means_no_job(tmp_path):
    b = brief()
    b["sheets"] = [s for s in b["sheets"] if s["role"] != "section"]
    (tmp_path / "brief.json").write_text(json.dumps(b))
    assert sections.write_job(tmp_path / "brief.json", tmp_path / "ingest", tmp_path / "read") is None
    assert sections.main([str(tmp_path / "brief.json"), str(tmp_path / "ingest"), str(tmp_path / "read")]) == 0
