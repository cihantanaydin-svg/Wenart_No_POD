import json
from pathlib import Path

import numpy as np
import pytest

from wenart2 import tools
from wenart2.build import recipe
from wenart2.build.classes import MASK_COLOURS, PASS_INDEX
from wenart2.render import cameras, guide

FIX = Path(__file__).parent / "fixtures"


def test_passes_to_pictures():
    idx = np.zeros((8, 8))
    idx[:, :4] = PASS_INDEX["wall"]
    idx[:, 4:] = PASS_INDEX["floor"]
    z = np.full((8, 8), 5.0)
    z[:, 4:] = 7.0
    n = np.zeros((8, 8, 3))
    n[..., 2] = 1
    mask = guide.mask_png(idx)
    assert tuple(mask[0, 0]) == MASK_COLOURS["wall"] and tuple(mask[0, 7]) == MASK_COLOURS["floor"]
    lines = guide.lines_png(z, n, idx)
    assert lines[4, 3] == 0 and lines[4, 4] == 0 and lines[4, 0] == 255 and lines[4, 7] == 255
    d, near, far = guide.depth_png(z)
    assert d.dtype == np.uint16 and d[0, 0] > d[0, 7] > 0 and (near, far) == (5.0, 7.0)


def test_ground_against_sky_is_a_thin_line():
    """A ground plane at a grazing angle has depth steps of many percent per pixel: still no band, just the edge."""
    h, w = 60, 20
    rows = np.arange(h, dtype=float)
    horizon = 30
    z = np.full((h, w), 1e10)
    z[horizon:, :] = (4.0 / (rows[horizon:] - horizon + 0.5))[:, None] * 50  # z ~ 1 / (row - horizon)
    n = np.zeros((h, w, 3))
    n[..., 2] = 1
    idx = np.where(z < guide.SKY_Z, PASS_INDEX["ground"], 0).astype(float)
    dark = (guide.lines_png(z, n, idx) == 0).any(axis=1)
    assert dark.sum() == 2 and dark[horizon - 1] and dark[horizon]


def test_mask_slab_seen_from_below_is_ceiling_indoors():
    idx = np.full((4, 4), PASS_INDEX["floor"], float)
    n = np.zeros((4, 4, 3))
    n[:2, :, 2] = -1
    n[2:, :, 2] = 1
    inside = guide.mask_png(idx, n, interior=True)
    assert tuple(inside[0, 0]) == MASK_COLOURS["ceiling"] and tuple(inside[3, 0]) == MASK_COLOURS["floor"]
    assert tuple(guide.mask_png(idx, n)[0, 0]) == MASK_COLOURS["floor"]  # outdoors it is left alone


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    from PIL import Image  # noqa: F401
    model = recipe.build(json.loads((FIX / "house.json").read_text()))
    cams = cameras.interior_cameras(model, "salon", (768, 512))[:1] + cameras.exterior_cameras(model, (768, 512))[:1]
    out = tmp_path_factory.mktemp("guide")
    return cams, guide.render(model.prisms, cams, out, res=(768, 512), samples=16), out


@pytest.mark.blender
@pytest.mark.skipif(tools.blender() is None, reason="Blender not installed")
def test_render_one_interior_and_one_exterior_view(rendered):
    from PIL import Image
    cams, views, out = rendered
    assert [v["id"] for v in views] == [cams[0]["id"], "ext_street_l"]
    fused = json.loads((out / "prisms_fused.json").read_text())                    # the views were made of the fused solids
    assert [p["id"] for p in fused if p["cls"] == "wall"] == ["fused:all:wall"]
    recs = json.loads((out / "cameras.json").read_text())
    assert recs[0]["resolution"] == [768, 512] and recs[1]["shift_y"] == pytest.approx(cams[1]["shift_y"])
    assert recs[1]["shift_x"] == pytest.approx(cams[1]["shift_x"]) and "total" in recs[0]["score"]  # why the view was chosen
    for v in views:
        folder = Path(v["folder"])
        for name in ("clay", "depth", "normal", "mask", "lines"):
            assert Image.open(folder / f"{name}.png").size == (768, 512), name
        depth = np.asarray(Image.open(folder / "depth.png"))
        assert depth.dtype == np.uint16 and depth.std() > 100
        mask = np.asarray(Image.open(folder / "mask.png").convert("RGB")).reshape(-1, 3)
        assert len({tuple(c) for c in mask}) >= 4
        assert v["seconds"] < 180


@pytest.mark.blender
@pytest.mark.skipif(tools.blender() is None, reason="Blender not installed")
def test_exterior_lines_have_no_band_at_the_horizon(rendered):
    from PIL import Image
    _, views, _ = rendered
    lines = np.asarray(Image.open(Path(views[1]["folder"]) / "lines.png").convert("L"))
    # rows with a long black run: the horizon line beside the building (the building now fills most of the width,
    # so the horizon covers well under a third of a row); a band would be many such rows in a run
    dark = (lines < 128).mean(axis=1) > 0.12
    run = best = 0
    for d in dark:
        run = run + 1 if d else 0
        best = max(best, run)
    assert 1 <= best <= 4, best


@pytest.mark.blender
@pytest.mark.skipif(tools.blender() is None, reason="Blender not installed")
def test_interior_mask_has_the_ceiling_colour_on_top(rendered):
    from PIL import Image
    _, views, _ = rendered
    mask = np.asarray(Image.open(Path(views[0]["folder"]) / "mask.png").convert("RGB"))
    top = mask[: mask.shape[0] // 4].reshape(-1, 3)
    share = (top == MASK_COLOURS["ceiling"]).all(axis=1).mean()
    assert share > 0.2 and not (top == MASK_COLOURS["floor"]).all(axis=1).any()


@pytest.mark.blender
@pytest.mark.skipif(tools.blender() is None, reason="Blender not installed")
def test_arched_window_shows_its_arch_in_the_street_view(rendered):
    """The fixture's W3 is an arch: glass just under the crown, wall beside the crown at the same height."""
    from PIL import Image
    cams, views, _ = rendered
    mask = np.asarray(Image.open(Path(views[1]["folder"]) / "mask.png").convert("RGB"))
    model = recipe.build(json.loads((FIX / "house.json").read_text()))
    w = next(o for o in model.openings if o["id"] == "W3")

    def pixel(side, z):  # a point on the outer face of the wall
        n = (-w["dir"][1], w["dir"][0])
        out = -0.125 if model.street_side == "down" else 0.125
        mx, my = (w["mid"][0] + w["dir"][0] * side + n[0] * out, w["mid"][1] + w["dir"][1] * side + n[1] * out)
        x, y, _ = cameras.project(cams[1], (mx, my, z))
        return tuple(mask[int(round((1 - y) / 2 * mask.shape[0])), int(round((x + 1) / 2 * mask.shape[1]))])

    assert pixel(0.0, w["z1"] - 0.2) == MASK_COLOURS["glass"]          # just under the crown
    assert pixel(0.45, w["z1"] - 0.1) == MASK_COLOURS["wall"]          # beside the crown: the spandrel
    assert pixel(0.45, w["z0"] + 0.5) == MASK_COLOURS["glass"]         # lower down the same column is open


def test_a_sun_from_the_left_is_passed_as_one_word(tmp_path, monkeypatch):
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        raise KeyboardInterrupt

    monkeypatch.setattr(guide.subprocess, "run", fake_run)
    monkeypatch.setattr(guide.tools, "blender", lambda: "blender")
    monkeypatch.setattr(guide.fuse, "fused", lambda out: Path(out) / "prisms.json")
    with pytest.raises(KeyboardInterrupt):
        guide.render([], [], tmp_path, sun_from=(-1.0, 0.0))
    assert "--sun=-1.0,0.0" in seen["cmd"] and "--sun" not in seen["cmd"]
