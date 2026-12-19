"""wenart2.build: exterior views that would come out the same are kept (--reuse-exteriors)."""
import json

from PIL import Image

from test_recipe import brief  # noqa: F401  (the fixture house)
from wenart2.build import __main__ as cli
from wenart2.render import guide


def fake_render(calls):
    def render(prisms, cams, out, res=None, samples=48, sun_from=(0.0, -1.0)):
        from pathlib import Path

        from wenart2.build.recipe import to_json
        out = Path(out)
        calls.append([c["id"] for c in cams])
        (out / "prisms.json").parent.mkdir(parents=True, exist_ok=True)
        (out / "prisms.json").write_text(json.dumps(to_json(prisms)))
        views = [{**c, "seconds": 1.0, "folder": str(out / "views" / c["id"])} for c in cams]
        for v in views:
            (out / "views" / v["id"]).mkdir(parents=True, exist_ok=True)
            Image.new("L", (8, 8), 120).save(out / "views" / v["id"] / "clay.png")
        (out / "cameras.json").write_text(json.dumps(views))
        return views
    return render


def test_same_exteriors_are_kept_and_interiors_made_again(tmp_path, brief, monkeypatch):  # noqa: F811
    calls = []
    monkeypatch.setattr(guide, "render", fake_render(calls))
    room = brief["storeys"][0]["rooms"][0]["id"]
    f = tmp_path / "brief.json"
    f.write_text(json.dumps(brief))
    argv = [str(f), "--out", str(tmp_path / "b"), "--exterior", "--interior", room, "--reuse-exteriors"]
    cli.main(argv)
    first = json.loads((tmp_path / "b" / "cameras.json").read_text())
    ext = [c["id"] for c in first if c["kind"] == "exterior"]
    assert ext and calls[0] == [c["id"] for c in first]                      # nothing to reuse: every view is made
    (tmp_path / "b" / "prisms.json").write_text("[]")                        # a --prisms-only run in between is no witness
    cli.main(argv)
    assert all(i not in calls[1] for i in ext) and calls[1]                  # the same model: only the interiors again
    assert [c["id"] for c in json.loads((tmp_path / "b" / "cameras.json").read_text())] == [c["id"] for c in first]
    taller = json.loads(json.dumps(brief))
    taller["storeys"][-1]["height"] += 0.5
    f.write_text(json.dumps(taller))
    cli.main(argv)
    assert set(ext) <= set(calls[2])                                         # the building changed: the exteriors again
