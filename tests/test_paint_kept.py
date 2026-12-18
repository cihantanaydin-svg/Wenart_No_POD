"""kept(): the share of the guide's lines that the render has an edge beside (v1 lost-edge recall)."""
import numpy as np
import pytest
from PIL import Image

from wenart2.paint.controls import line_mask, lines_control, make_control, size16
from wenart2.paint.kept import kept


def drawing(h=360, w=480):
    """A few 2 px lines, white on black, far apart (a plan-like sketch)."""
    img = np.zeros((h, w), np.uint8)
    img[60:62, 60:420] = 255
    img[280:282, 60:420] = 255
    img[60:282, 60:62] = 255
    img[60:282, 418:420] = 255
    img[170:172, 60:240] = 255
    img[170:282, 238:240] = 255
    return img


def save(path, grey):
    Image.fromarray(grey).save(path)
    return path


def test_kept_is_1_for_the_lines_image_itself(tmp_path):
    lines = save(tmp_path / "lines.png", drawing())
    assert kept(lines, lines) == 1.0
    assert kept(lines, np.repeat(drawing()[:, :, None], 3, axis=2)) == 1.0       # arrays work too


def test_kept_is_low_for_a_render_shifted_by_40_px(tmp_path):
    lines = save(tmp_path / "lines.png", drawing())
    shifted = np.roll(drawing(), (40, 40), axis=(0, 1))
    shifted[:40], shifted[:, :40] = 0, 0
    assert kept(lines, save(tmp_path / "shifted.png", shifted)) < 0.5


def test_kept_with_a_flat_render_is_0_and_black_on_white_lines_work(tmp_path):
    lines = save(tmp_path / "lines.png", 255 - drawing())                        # black lines on white
    assert kept(lines, np.full((360, 480, 3), 120, np.uint8)) == 0.0
    assert kept(lines, 255 - drawing()) == 1.0


def test_kept_resizes_a_render_of_another_size(tmp_path):
    lines = save(tmp_path / "lines.png", drawing())
    big = np.asarray(Image.fromarray(drawing()).resize((960, 720), Image.LANCZOS))
    assert kept(lines, big) > 0.9


def test_kept_rejects_an_empty_lines_image(tmp_path):
    with pytest.raises(ValueError):
        kept(save(tmp_path / "e.png", np.zeros((32, 32), np.uint8)), np.zeros((32, 32, 3), np.uint8))


def test_size16_rounds_up():
    assert size16(1920, 1080) == (1920, 1088) and size16(480, 360) == (480, 368) and size16(64, 64) == (64, 64)


def test_lines_control_is_white_on_black_and_depth_control_near_is_bright(tmp_path):
    save(tmp_path / "lines.png", 255 - drawing())
    ctrl = lines_control(tmp_path / "lines.png")
    assert ctrl.shape == (360, 480, 3) and set(np.unique(ctrl)) == {0, 255}
    assert ctrl[:, :, 0][line_mask(tmp_path / "lines.png")].min() == 255
    depth = np.zeros((40, 64), np.uint16)
    depth[:, 8:] = np.linspace(1000, 9000, 56, dtype=np.uint16)                  # mm; column 0..7 no surface
    Image.fromarray(depth).save(tmp_path / "depth.png")
    out = make_control(tmp_path, "depth")
    assert out.shape == (48, 64, 3) and out[10, 0, 0] == 0                       # padded to 16; no surface = 0
    assert out[10, 9, 0] > out[10, 60, 0]                                        # near is brighter
    with pytest.raises(ValueError):
        make_control(tmp_path, "canny")
    with pytest.raises(FileNotFoundError):
        make_control(tmp_path / "none", "lines")
