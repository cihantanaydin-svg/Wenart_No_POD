"""views: the driver paints seeds, keeps the best, refines by the rule, writes render.png and render.json (fake client)."""
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from wenart2.build import recipe
from wenart2.paint import views
from wenart2.render import cameras

FIX = Path(__file__).parent / "fixtures"


def lines_png(path, h=368, w=480):
    img = np.zeros((h, w), np.uint8)
    img[60:62, 60:420] = 255
    img[280:282, 60:420] = 255
    img[60:282, 60:62] = 255
    img[60:282, 418:420] = 255
    Image.fromarray(img).save(path)


class FakeClient:
    """Paints a flat grey: the level of the seed (or of the refine pass) is the kept the patched kept() reports."""

    def __init__(self, levels, refine_level=None):
        self.levels, self.refine_level, self.calls = levels, refine_level, []

    def paint(self, control, prompt, *, init=None, strength=1.0, control_scale=0.9, steps=8, seed=0, width=None, height=None):
        self.calls.append({"control": control, "prompt": prompt, "init": init, "strength": strength,
                           "control_scale": control_scale, "seed": seed, "size": (width, height)})
        level = self.refine_level if init is not None else self.levels[seed]
        return np.full((height, width, 3), level, np.uint8), {}


@pytest.fixture
def guide(tmp_path, monkeypatch):
    monkeypatch.setattr(views, "kept", lambda lines, img: float(np.asarray(img)[0, 0, 0]) / 255)  # the level is the number
    g = tmp_path / "view"
    g.mkdir()
    lines_png(g / "lines.png")
    return g


def test_the_seed_with_the_highest_kept_is_chosen(guide):
    client = FakeClient([100, 204, 150])
    r = views.paint_view(client, guide, "a prompt", seeds=3)
    assert [c["seed"] for c in client.calls] == [0, 1, 2]
    assert all(c["init"] is None and c["strength"] == 1.0 and c["control_scale"] == 1.0 for c in client.calls)
    assert all(c["prompt"] == "a prompt" and c["size"] == (480, 368) for c in client.calls)
    assert r["chosen_seed"] == 1 and r["refined"] is False and "refine" not in r
    assert [s["kept"] for s in r["seeds"]] == [0.3922, 0.8, 0.5882]
    assert np.asarray(Image.open(guide / "render.png"))[0, 0, 0] == 204


def test_refine_is_kept_when_not_more_than_002_lower(guide):
    client = FakeClient([204, 100], refine_level=199)     # 0.8 -> 0.7804: 0.0196 lower
    r = views.paint_view(client, guide, "p", seeds=2, refine=True)
    assert r["refined"] is True and r["chosen_seed"] == 0
    up = client.calls[-1]
    assert up["strength"] == 0.375 and up["control_scale"] == 0.8 and up["seed"] == 0
    assert up["size"] == (672, 512) and up["init"].shape == (512, 672, 3) and up["control"].shape == (512, 672, 3)
    assert up["control"].max() == 255 and (up["control"] > 0).sum() > (client.calls[0]["control"] > 0).sum()
    img = Image.open(guide / "render.png")
    assert img.size == (672, 512) and np.asarray(img)[0, 0, 0] == 199
    assert r["refine"]["size"] == [672, 512] and r["kept"] == pytest.approx(0.7804, abs=1e-4)


def test_refine_is_dropped_when_more_than_002_lower(guide):
    client = FakeClient([204, 100], refine_level=198)     # 0.7765: 0.0235 lower
    r = views.paint_view(client, guide, "p", seeds=2, refine=True)
    assert r["refined"] is False and r["kept"] == 0.8 and r["refine"]["kept"] == pytest.approx(0.7765, abs=1e-4)
    img = Image.open(guide / "render.png")
    assert img.size == (480, 368) and np.asarray(img)[0, 0, 0] == 204


def test_render_json_is_complete(guide):
    views.paint_view(FakeClient([10, 20, 30], refine_level=30), guide, "the prompt", seeds=3, refine=True, model="zimage")
    j = json.loads((guide / "render.json").read_text())
    for key in ("prompt", "model", "seeds", "chosen_seed", "kept", "refined", "seconds", "size", "refine"):
        assert key in j, key
    assert j["prompt"] == "the prompt" and j["model"] == "zimage" and j["chosen_seed"] == 2
    assert [s["seed"] for s in j["seeds"]] == [0, 1, 2] and isinstance(j["seconds"], float)


def test_model_is_passed_only_to_a_client_that_takes_it(guide):
    class Takes(FakeClient):
        def paint(self, control, prompt, *, model="zimage", **kw):
            self.calls.append({"model": model})
            return FakeClient.paint(self, control, prompt, **kw)

    c = Takes([50])
    views.paint_view(c, guide, "p", seeds=1, model="klein")
    assert c.calls[0] == {"model": "klein"}
    views.paint_view(FakeClient([50]), guide, "p", seeds=1, model="klein")    # no `model` parameter: still works


@pytest.mark.parametrize("size,want", [((1536, 1024), (2144, 1440)), ((1280, 1280), (1792, 1792)), ((1152, 1440), (1616, 2016)),
                                       ((2000, 1000), (2160, 1088)), ((480, 368), (672, 512))])
def test_refine_size(size, want):
    got = views.refine_size(*size)
    assert got == want and got[0] % 16 == 0 and got[1] % 16 == 0 and max(got) <= 2160


def test_main_dry_run_prints_a_prompt_for_every_view_with_lines(tmp_path, capsys):
    brief = json.loads((FIX / "house.json").read_text())
    model = recipe.build(brief)
    cams = cameras.interior_cameras(model, "salon") + cameras.exterior_cameras(model)[:1]
    build = tmp_path / "build"
    for c in cams[:-1]:
        (build / "views" / c["id"]).mkdir(parents=True)
        lines_png(build / "views" / c["id"] / "lines.png")
    (build / "cameras.json").write_text(json.dumps(cams))
    (tmp_path / "brief.json").write_text(json.dumps(brief))
    assert views.main([str(build), "--brief", str(tmp_path / "brief.json"), "--style", "soft style", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert cams[0]["id"] + ": " in out and "living room" in out and "soft style" in out.lower()
    assert f"{cams[-1]['id']}: no lines.png, skipped" in out


def test_main_paints_with_the_pod_client(tmp_path, monkeypatch, capsys):
    from wenart2.paint import client as client_mod
    brief = json.loads((FIX / "house.json").read_text())
    cams = cameras.interior_cameras(recipe.build(brief), "salon")
    build = tmp_path / "build"
    (build / "views" / cams[0]["id"]).mkdir(parents=True)
    lines_png(build / "views" / cams[0]["id"] / "lines.png")
    (build / "cameras.json").write_text(json.dumps(cams))
    (tmp_path / "brief.json").write_text(json.dumps(brief))
    fake = FakeClient([100, 220])
    fake.wait_ready = lambda: {}
    monkeypatch.setattr(client_mod.PaintClient, "from_pod_json", classmethod(lambda cls, path=None, **kw: fake))
    monkeypatch.setattr(views, "kept", lambda lines, img: float(np.asarray(img)[0, 0, 0]) / 255)
    assert views.main([str(build), "--brief", str(tmp_path / "brief.json"), "--style", "s", "--seeds", "2"]) == 0
    assert "seed 1" in capsys.readouterr().out
    assert (build / "views" / cams[0]["id"] / "render.json").is_file()


def _two_views(tmp_path):
    brief = json.loads((FIX / "house.json").read_text())
    cams = cameras.interior_cameras(recipe.build(brief), "salon")[:2]
    assert len(cams) == 2
    build = tmp_path / "build"
    for c in cams:
        (build / "views" / c["id"]).mkdir(parents=True)
        lines_png(build / "views" / c["id"] / "lines.png")
    (build / "cameras.json").write_text(json.dumps(cams))
    (tmp_path / "brief.json").write_text(json.dumps(brief))
    Image.fromarray(np.full((50, 70, 3), 90, np.uint8)).save(tmp_path / "elevation.png")
    return build, cams


class RefClient(FakeClient):
    def paint(self, control, prompt, *, model="zimage", refs=None, **kw):
        out = FakeClient.paint(self, control, prompt, **kw)
        self.calls[-1].update(model=model, refs=refs)
        return out


def test_ref_goes_to_that_view_only(tmp_path, monkeypatch, capsys):
    from wenart2.paint import client as client_mod
    build, cams = _two_views(tmp_path)
    fake = RefClient([100])
    fake.wait_ready = lambda: {}
    monkeypatch.setattr(client_mod.PaintClient, "from_pod_json", classmethod(lambda cls, path=None, **kw: fake))
    monkeypatch.setattr(views, "kept", lambda lines, img: 0.5)
    args = [str(build), "--brief", str(tmp_path / "brief.json"), "--style", "s", "--seeds", "1", "--model", "qwen"]
    assert views.main(args + ["--ref", f"{cams[0]['id']}={tmp_path / 'elevation.png'}"]) == 0
    first, second = fake.calls
    assert first["model"] == "qwen" and len(first["refs"]) == 1 and first["refs"][0].shape == (50, 70, 3)
    assert second["refs"] is None                                  # the other view gets none
    fake.calls.clear()
    assert views.main(args + ["--model", "zimage", "--ref", f"{cams[0]['id']}={tmp_path / 'elevation.png'}"]) == 0
    assert "--ref ignored: model zimage takes no image reference" in capsys.readouterr().out
    assert all(c["refs"] is None for c in fake.calls)              # Z-Image gets none
    for bad in ("nope=" + str(tmp_path / "elevation.png"), f"{cams[0]['id']}={tmp_path / 'missing.png'}", "x"):
        with pytest.raises(SystemExit):
            views.main(args + ["--ref", bad])


def test_clay_guide_and_tag_for_an_edit_model(guide):
    class EditClient:
        def __init__(self):
            self.controls = []

        def paint(self, control, prompt, *, model="zimage", **kw):
            self.controls.append(np.asarray(control))
            return np.full((kw["height"], kw["width"], 3), 100, np.uint8), {}

    Image.fromarray(np.full((368, 480, 3), 200, np.uint8)).save(guide / "clay.png")
    c = EditClient()
    r = views.paint_view(c, guide, "p", seeds=1, model="klein", guide_input="clay", tag="klein_clay", refine=True)
    assert c.controls[0].ndim == 3 and int(c.controls[0][0, 0, 0]) == 200          # the clay picture went in, in colour
    assert len(c.controls) == 1 and r["refined"] is False                           # no refine pass from a clay guide
    assert (guide / "render_klein_clay.png").is_file() and json.loads((guide / "render_klein_clay.json").read_text())["guide"] == "clay"
    assert not (guide / "render.png").exists()


def test_lines_name_is_the_control_and_kept_still_uses_lines_png(guide, monkeypatch):
    drawn = np.zeros((368, 480), np.uint8)
    drawn[100:102, 100:380] = 255                                # a picture that differs from lines.png
    Image.fromarray(drawn).save(guide / "lines_drawn.png")
    seen = []
    monkeypatch.setattr(views, "kept", lambda lines, img: seen.append(Path(lines).name) or 0.5)
    client = FakeClient([100])
    r = views.paint_view(client, guide, "p", seeds=1, lines_name="lines_drawn")
    assert r["lines"] == "lines_drawn" and json.loads((guide / "render.json").read_text())["lines"] == "lines_drawn"
    assert client.calls[0]["control"][100, 200, 0] == 255 and client.calls[0]["control"][60, 200, 0] == 0
    assert seen == ["lines.png"]
    assert views.paint_view(FakeClient([100]), guide, "p", seeds=1)["lines"] == "lines"   # the default


def test_missing_lines_name_falls_back_and_says_so(guide, capsys):
    client = FakeClient([100])
    r = views.paint_view(client, guide, "p", seeds=1, lines_name="lines_drawn")
    assert r["lines"] == "lines" and client.calls[0]["control"][60, 200, 0] == 255
    out = capsys.readouterr().out
    assert out == "view: no lines_drawn.png, using lines.png\n"


def test_main_passes_lines_option(tmp_path, monkeypatch, capsys):
    from wenart2.paint import client as client_mod
    brief = json.loads((FIX / "house.json").read_text())
    cams = cameras.interior_cameras(recipe.build(brief), "salon")[:1]
    build = tmp_path / "build"
    g = build / "views" / cams[0]["id"]
    g.mkdir(parents=True)
    lines_png(g / "lines.png")
    lines_png(g / "lines_drawn.png")
    (build / "cameras.json").write_text(json.dumps(cams))
    (tmp_path / "brief.json").write_text(json.dumps(brief))
    fake = FakeClient([100])
    fake.wait_ready = lambda: {}
    monkeypatch.setattr(client_mod.PaintClient, "from_pod_json", classmethod(lambda cls, path=None, **kw: fake))
    monkeypatch.setattr(views, "kept", lambda lines, img: 0.5)
    assert views.main([str(build), "--brief", str(tmp_path / "brief.json"), "--style", "s", "--seeds", "1", "--lines", "lines_drawn"]) == 0
    assert json.loads((g / "render.json").read_text())["lines"] == "lines_drawn"


def test_an_edit_model_can_work_over_an_earlier_render(guide):
    class EditClient:
        def __init__(self):
            self.controls = []

        def paint(self, control, prompt, *, model="zimage", **kw):
            self.controls.append(np.asarray(control))
            return np.full((kw["height"], kw["width"], 3), 90, np.uint8), {}

    Image.fromarray(np.full((736, 960, 3), 150, np.uint8)).save(guide / "render_zimage.png")      # a refined, larger render
    c = EditClient()
    r = views.paint_view(c, guide, "p", seeds=1, model="klein", guide_input="render:zimage", tag="zk")
    assert c.controls[0].shape[:2] == (368, 480) and int(c.controls[0][0, 0, 0]) == 150 and r["guide"] == "render:zimage"
    assert (guide / "render_zk.png").is_file()


# ------------------------------------------------------------------ --check / --ingest: the fronts in view

def _corner_build(tmp_path):
    """A build with one exterior view at a corner (it faces E_down and E_right), the brief with words, check.json, an ingest folder."""
    brief = json.loads((FIX / "house.json").read_text())
    side = lambda word, sheet, text: {"side": word, "sheet": sheet, "openings": [], "details": text,
                                       "ev": {"sheet": "S1"}, "conf": 0.9, "by": "model"}
    brief["facade"] = {"bands": [], "sides": [side("south", "E_down", "Two fluted columns."), side("east", "E_right", "Arched windows."),
                                              side("north", "E_up", "Plain rendered walls.")]}
    cam = {"id": "ext_a", "kind": "exterior", "position": [6.0, -10.0, 1.6], "target": [0.0, 0.0, 4.0]}
    build = tmp_path / "build"
    (build / "views" / "ext_a").mkdir(parents=True)
    lines_png(build / "views" / "ext_a" / "lines.png")
    (build / "cameras.json").write_text(json.dumps([cam]))
    (tmp_path / "brief.json").write_text(json.dumps(brief))
    check = tmp_path / "check"
    check.mkdir()
    (check / "check.json").write_text(json.dumps({"facade": {"sides": {s: {"plan_side": p} for s, p in
                                                                        (("E_down", "down"), ("E_right", "right"), ("E_up", "up"))}}}))
    ingest = tmp_path / "ingest"
    ingest.mkdir()
    for i, sheet in enumerate(("E_down", "E_right", "E_up")):
        (ingest / f"{sheet}.json").write_text("{}")
        Image.fromarray(np.full((40, 60, 3), 50 + i * 60, np.uint8)).save(ingest / f"{sheet}.png")
    Image.fromarray(np.full((50, 70, 3), 90, np.uint8)).save(tmp_path / "mine.png")
    return build, check, ingest


def _args(tmp_path, build, check, ingest, *more):
    return [str(build), "--brief", str(tmp_path / "brief.json"), "--style", "late sun", "--check", str(check), "--ingest", str(ingest), *more]


def test_dry_run_prints_the_fronts_words_and_the_reference_files(tmp_path, capsys):
    build, check, ingest = _corner_build(tmp_path)
    assert views.main(_args(tmp_path, build, check, ingest, "--model", "klein", "--dry-run")) == 0
    out = capsys.readouterr().out
    assert "Front 1: Two fluted columns. Front 2: Arched windows." in out and "The other images are the architect's elevations" in out
    assert out.index(f"ref: {ingest / 'E_down.png'}") < out.index(f"ref: {ingest / 'E_right.png'}") and "E_up" not in out
    assert views.main(_args(tmp_path, build, check, ingest, "--model", "zimage", "--dry-run")) == 0
    out = capsys.readouterr().out
    assert "Front 1: Two fluted columns" in out and "The other images" not in out and "ref:" not in out     # Z-Image: words only


def test_an_edit_model_gets_the_guide_then_its_ref_then_the_elevations_and_zimage_gets_none(tmp_path, monkeypatch):
    from wenart2.paint import client as client_mod
    build, check, ingest = _corner_build(tmp_path)
    fake = RefClient([100])
    fake.wait_ready = lambda: {}
    monkeypatch.setattr(client_mod.PaintClient, "from_pod_json", classmethod(lambda cls, path=None, **kw: fake))
    monkeypatch.setattr(views, "kept", lambda lines, img: 0.5)
    Image.fromarray(np.full((368, 480, 3), 200, np.uint8)).save(build / "views" / "ext_a" / "clay.png")
    args = _args(tmp_path, build, check, ingest, "--seeds", "1", "--input", "clay", "--ref", f"ext_a={tmp_path / 'mine.png'}")
    assert views.main(args + ["--model", "klein"]) == 0
    call = fake.calls[0]
    assert int(call["control"][0, 0, 0]) == 200                                    # the guide (clay) comes first
    assert [r.shape for r in call["refs"]] == [(50, 70, 3), (40, 60, 3), (40, 60, 3)]
    assert [int(r[0, 0, 0]) for r in call["refs"]] == [90, 50, 110]                # the --ref, then E_down, then E_right
    assert "Front 1: Two fluted columns." in call["prompt"] and "The other images" in call["prompt"]
    fake.calls.clear()
    assert views.main(args + ["--model", "zimage"]) == 0
    assert fake.calls[0]["refs"] is None and "Front 1: Two fluted columns." in fake.calls[0]["prompt"]
    assert "The other images" not in fake.calls[0]["prompt"]


def test_a_front_without_a_picture_is_left_out_of_the_numbering(tmp_path, capsys):
    build, check, ingest = _corner_build(tmp_path)
    (ingest / "E_down.png").unlink()
    assert views.main(_args(tmp_path, build, check, ingest, "--model", "klein", "--dry-run")) == 0
    out = capsys.readouterr().out
    assert "Front 1: Arched windows." in out and "Two fluted" not in out and out.count("ref:") == 1


def test_without_check_the_prompt_and_refs_are_as_before(tmp_path, capsys):
    build, _, _ = _corner_build(tmp_path)
    base = [str(build), "--brief", str(tmp_path / "brief.json"), "--style", "late sun", "--model", "klein", "--dry-run"]
    assert views.main(base) == 0
    out = capsys.readouterr().out
    assert "Front" not in out and "ref:" not in out and "The other images" not in out
    brief = json.loads((tmp_path / "brief.json").read_text())
    cam = json.loads((build / "cameras.json").read_text())[0]
    from wenart2.paint.prompts import view_prompt
    assert out == f"ext_a: {view_prompt(brief, cam, 'late sun')}\n\n"
    with pytest.raises(SystemExit):
        views.main(base + ["--check", str(tmp_path / "check")])                      # one of the two is an error


def test_a_view_whose_camera_sees_nothing_is_skipped(tmp_path):
    from PIL import Image
    from wenart2.paint import views
    g = tmp_path / "v"; g.mkdir()
    assert not views.blind(g)                                              # no clay picture: not blind
    Image.new("RGB", (64, 48), (0, 0, 0)).save(g / "clay.png")
    assert views.blind(g)
    Image.new("RGB", (64, 48), (120, 120, 120)).save(g / "clay.png")
    assert not views.blind(g)


def test_keep_seeds_writes_every_seed_and_lists_them(guide):
    r = views.paint_view(FakeClient([100, 204, 150]), guide, "p", seeds=3, tag="t", keep_seeds=True)
    assert [c["file"] for c in r["candidates"]] == ["render_t_s0.png", "render_t_s1.png", "render_t_s2.png"]
    assert [c["seed"] for c in r["candidates"]] == [0, 1, 2] and all(c["refined"] is False for c in r["candidates"])
    assert [c["kept"] for c in r["candidates"]] == [0.3922, 0.8, 0.5882]
    for s, level in enumerate([100, 204, 150]):
        assert np.asarray(Image.open(guide / f"render_t_s{s}.png"))[0, 0, 0] == level
    assert np.asarray(Image.open(guide / "render_t.png"))[0, 0, 0] == 204 and r["chosen_seed"] == 1       # the best by kept, as before
    assert json.loads((guide / "render_t.json").read_text())["candidates"] == r["candidates"]
    assert views.paint_view(FakeClient([100]), guide, "p", seeds=1, keep_seeds=True)["candidates"][0]["file"] == "render_s0.png"


def test_keep_seeds_refines_every_seed_by_the_same_rule(guide):
    client = FakeClient([204, 100], refine_level=199)       # seed 0: 0.8 -> 0.7804 kept; seed 1: 0.3922 -> 0.7804 kept
    r = views.paint_view(client, guide, "p", seeds=2, refine=True, keep_seeds=True)
    assert [c["seed"] for c in client.calls if c["init"] is not None] == [0, 1]
    assert [c["refined"] for c in r["candidates"]] == [True, True] and r["refined"] is True and r["chosen_seed"] == 0
    assert Image.open(guide / "render_s1.png").size == (672, 512) and Image.open(guide / "render.png").size == (672, 512)
    dropped = views.paint_view(FakeClient([204, 100], refine_level=198), guide, "p", seeds=2, refine=True, keep_seeds=True)
    assert dropped["candidates"][0]["refined"] is False and dropped["candidates"][0]["kept"] == 0.8      # 0.0235 lower: not taken
    assert dropped["candidates"][1]["refined"] is True                                                   # 0.7765 against 0.3922
    assert Image.open(guide / "render_s0.png").size == (480, 368) and Image.open(guide / "render.png").size == (480, 368)


def test_without_keep_seeds_no_seed_files_and_no_candidates(guide):
    r = views.paint_view(FakeClient([100, 204]), guide, "p", seeds=2, tag="t")
    assert "candidates" not in r and sorted(p.name for p in guide.iterdir()) == ["lines.png", "render_t.json", "render_t.png"]


def test_main_keep_seeds_flag(tmp_path, monkeypatch):
    from wenart2.paint import client as client_mod
    brief = json.loads((FIX / "house.json").read_text())
    cams = cameras.interior_cameras(recipe.build(brief), "salon")
    build = tmp_path / "build"
    (build / "views" / cams[0]["id"]).mkdir(parents=True)
    lines_png(build / "views" / cams[0]["id"] / "lines.png")
    (build / "cameras.json").write_text(json.dumps(cams))
    (tmp_path / "brief.json").write_text(json.dumps(brief))
    fake = FakeClient([100, 220])
    fake.wait_ready = lambda: {}
    monkeypatch.setattr(client_mod.PaintClient, "from_pod_json", classmethod(lambda cls, path=None, **kw: fake))
    monkeypatch.setattr(views, "kept", lambda lines, img: float(np.asarray(img)[0, 0, 0]) / 255)
    assert views.main([str(build), "--brief", str(tmp_path / "brief.json"), "--style", "s", "--seeds", "2", "--tag", "q", "--keep-seeds"]) == 0
    d = build / "views" / cams[0]["id"]
    assert (d / "render_q_s0.png").is_file() and (d / "render_q_s1.png").is_file() and len(json.loads((d / "render_q.json").read_text())["candidates"]) == 2
