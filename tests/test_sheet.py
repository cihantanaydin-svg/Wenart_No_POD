from PIL import Image

from wenart2.sheet import PANEL_H, make_sheet


def test_sheet_has_every_panel_even_a_missing_one(tmp_path):
    a = tmp_path / "a.png"
    Image.new("RGB", (300, 200), "red").save(a)
    out = make_sheet("t", [("drawing", str(a)), ("v1", None), ("v2", str(a))], str(tmp_path / "s.png"), note="n")
    im = Image.open(out)
    assert im.height > PANEL_H and im.width > 3 * 300 * PANEL_H // 200
    assert im.getpixel((40, im.height - 60)) == (255, 0, 0)
