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


@pytest.mark.blender
@pytest.mark.skipif(tools.blender() is None, reason="Blender not installed")
def test_render_one_interior_and_one_exterior_view(tmp_path):
    from PIL import Image
    model = recipe.build(json.loads((FIX / "house.json").read_text()))
    cams = cameras.interior_cameras(model, "salon")[:1] + cameras.exterior_cameras(model)[:1]
    views = guide.render(model.prisms, cams, tmp_path, res=(768, 512), samples=16)
    assert [v["id"] for v in views] == [cams[0]["id"], "ext_street_l"]
    assert json.loads((tmp_path / "cameras.json").read_text())[0]["resolution"] == [768, 512]
    for v in views:
        folder = Path(v["folder"])
        for name in ("clay", "depth", "normal", "mask", "lines"):
            assert Image.open(folder / f"{name}.png").size == (768, 512), name
        depth = np.asarray(Image.open(folder / "depth.png"))
        assert depth.dtype == np.uint16 and depth.std() > 100
        mask = np.asarray(Image.open(folder / "mask.png").convert("RGB")).reshape(-1, 3)
        assert len({tuple(c) for c in mask}) >= 4
        assert v["seconds"] < 180
