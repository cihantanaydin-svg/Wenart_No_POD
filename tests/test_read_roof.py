"""Reader pass 8's job file (read/roof.py): the plan sheets no storey is read from, the top storey and the brief's roof."""
import json

from wenart2.read import roof

EV = {"ev": {"sheet": "s1"}, "conf": 0.9, "by": "model"}


def brief(**roof_):
    return {"project": "p", "unit_m": 0.01,
            "sheets": [{"id": "s1", "role": "plan", "title": "ZEMİN KAT PLANI", **EV},
                       {"id": "s2", "role": "plan", "title": "1. KAT PLANI", **EV},
                       {"id": "s3", "role": "plan", "title": "ÇATI PLANI", **EV},
                       {"id": "s4", "role": "plan", "title": "VAZİYET PLANI", **EV},
                       {"id": "s5", "role": "elevation", "title": "GÜNEY CEPHESİ", **EV}],
            "storeys": [{"name": "ZEMİN KAT", "level": 0.0, "height": 3.0, "sheet": "s1", **EV},
                        {"name": "1. KAT", "level": 3.0, "height": 3.0, "sheet": "s2",
                         "anchor": {"name": "1/A", "at": [10.0, 20.0], **EV}, **EV},
                        {"name": "2. KAT", "level": 6.0, "height": 2.8, "like": "1. KAT", **EV}],
            **({"roof": {"form": "gable", **roof_, **EV}} if roof_ else {})}


def test_the_roof_sheets_are_the_plan_sheets_no_storey_uses():
    assert [s["id"] for s in roof.roof_sheets(brief())] == ["s3", "s4"]


def test_the_top_storey_is_drawn_on_the_plan_it_is_like():
    assert roof.top_storey(brief()) == {"name": "2. KAT", "sheet": "s2", "anchor": {"name": "1/A", "at": [10.0, 20.0], **EV}}


def test_the_job_file_names_the_sheets_the_top_storey_and_the_answer(tmp_path):
    b = brief(pitch=30, eaves=8.5)
    (tmp_path / "check").mkdir()
    (tmp_path / "check" / "brief.json").write_text(json.dumps(b))
    job = roof.write_job(tmp_path / "check" / "brief.json", tmp_path / "ingest", tmp_path / "read")
    text = job.read_text()
    assert job == tmp_path / "read" / "jobs" / "roof.md"
    assert "### s3  (ÇATI PLANI)" in text and "### s4  (VAZİYET PLANI)" in text and "### s1" not in text and "### s5" not in text
    assert "## The top storey: 2. KAT, drawn on sheet s2" in text and "1/A at [10.0, 20.0]" in text
    assert "form gable, pitch 30" in text and "eaves 8.5" in text
    assert str((tmp_path / "read" / "roof_planes.json").resolve()) in text and "prompt_roof.md" in text


def test_no_plan_sheet_beyond_the_storeys_means_no_job(tmp_path):
    b = brief()
    b["sheets"] = [s for s in b["sheets"] if s["id"] in ("s1", "s2")]
    (tmp_path / "brief.json").write_text(json.dumps(b))
    assert roof.write_job(tmp_path / "brief.json", tmp_path / "ingest", tmp_path / "read") is None
    assert roof.main([str(tmp_path / "brief.json"), str(tmp_path / "ingest"), str(tmp_path / "read")]) == 0
