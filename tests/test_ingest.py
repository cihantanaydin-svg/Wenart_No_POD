import json
import time
from pathlib import Path

import ezdxf
import numpy as np
import pytest
from PIL import Image

from wenart2 import tools
from wenart2.ingest import render, run
from wenart2.ingest.extract import decode_cad_text

GOLDEN = Path(__file__).resolve().parents[1] / "golden"
GOLDEN = GOLDEN if GOLDEN.is_dir() else Path("/home/user/Wenart_No_POD/golden")


def _cluster(msp, x, y, size, label):
    """An 11x11 grid of lines (22 lines) and a text in it."""
    step = size / 10
    for i in range(11):
        msp.add_line((x, y + i * step), (x + size, y + i * step))
        msp.add_line((x + i * step, y), (x + i * step, y + size))
    return msp.add_text(label, height=size * 0.05, dxfattribs={"insert": (x + size * 0.1, y + size * 0.55)})


def make_dxf(path, scale=1.0, ox=0.0, oy=0.0, frame=True):
    doc = ezdxf.new("R2018")
    msp = doc.modelspace()
    t = _cluster(msp, ox, oy, 100 * scale, "SALON İŞÇİ ŞÖĞÜ")
    _cluster(msp, ox + 400 * scale, oy, 100 * scale, "BANYO")
    if frame:                                   # a frame around both clusters must not merge them
        msp.add_lwpolyline([(ox - 50 * scale, oy - 50 * scale), (ox + 550 * scale, oy - 50 * scale),
                            (ox + 550 * scale, oy + 150 * scale), (ox - 50 * scale, oy + 150 * scale)], close=True)
    doc.saveas(path)
    return t.dxf.handle


@pytest.mark.parametrize("scale,ox,oy", [(1.0, 0.0, 0.0), (0.001, 2020.0, 13722.0)])
def test_two_clusters_two_sheets(tmp_path, scale, ox, oy):
    dxf = tmp_path / "in.dxf"
    handle = make_dxf(dxf, scale, ox, oy)
    out = tmp_path / "out"
    idx = run.ingest(dxf, out, log=lambda *_: None)
    assert len(idx["sheets"]) == 2                       # the frame does not merge them
    first = idx["sheets"][0]
    meta = json.loads((out / first["files"]["json"]).read_text(encoding="utf-8"))
    hit = [t for t in meta["texts"] if t["handle"] == handle]
    assert len(hit) == 1
    assert hit[0]["text"] == "SALON İŞÇİ ŞÖĞÜ"
    assert hit[0]["x"] == pytest.approx(ox + 10 * scale, abs=1e-6 * max(scale, 1e-3))
    assert hit[0]["y"] == pytest.approx(oy + 55 * scale, abs=1e-6 * max(scale, 1e-3))
    assert (out / "overview.png").is_file() and (out / "drawing.dxf").is_file()
    assert idx["counts"]["by_type"]["LINE"] == 2 * 22
    # snapping file: segments with handles and layers, full precision
    z = np.load(out / first["files"]["segments"])
    assert z["seg"].dtype == np.float64 and len(z["seg"]) >= 22
    assert len(z["ent_handle"]) == len(z["ent_layer"]) and z["seg_ent"].max() < len(z["ent_handle"])


def test_picture_size_ticks_and_round_trip(tmp_path):
    dxf = tmp_path / "in.dxf"
    make_dxf(dxf)
    out = tmp_path / "out"
    idx = run.ingest(dxf, out, log=lambda *_: None)
    s = idx["sheets"][0]
    img = Image.open(out / s["files"]["png"])
    w, h = s["view"]["size_px"]
    assert img.size == (w, h) and max(img.size) <= render.MAX_SIDE
    arr = np.asarray(img.convert("L"))
    # the margins carry the coordinate labels (dark pixels outside the plot area)
    assert (arr[: render.MARGIN_Y, :] < 200).any() and (arr[:, : render.MARGIN_X] < 200).any()
    view = render.View(**{k: s["view"][k] for k in ("x0", "y0", "x1", "y1")}, s=s["view"]["px_per_unit"])
    # world -> pixel -> world within 1 px, also for a drawing far from the origin
    for x, y in [(view.x0, view.y0), (view.x1, view.y1), ((view.x0 + view.x1) / 3, (view.y0 + view.y1) / 1.7)]:
        u, v = view.to_px(x, y)
        x2, y2 = view.to_world(u, v)
        assert abs(x2 - x) * view.s < 1 and abs(y2 - y) * view.s < 1
    big = render.View(2020.0, 13722.0, 2020.1, 13722.05, 5000.0)
    u, v = big.to_px(2020.05, 13722.025)
    x2, y2 = big.to_world(u, v)
    assert abs(x2 - 2020.05) * big.s < 1 and abs(y2 - 13722.025) * big.s < 1
    # a drawn line lands where to_px says
    data = render.SheetData(np.array([[2020.0, 13722.025, 2020.1, 13722.025]]), np.array([[0, 0, 0]], np.uint8))
    pic = render.render(data, big, texts_on=False)
    gray = pic.mean(axis=2)
    u, v = big.to_px(2020.05, 13722.025)
    assert gray[int(round(float(v))) - 1: int(round(float(v))) + 2, int(round(float(u)))].min() < 128


def test_crop_command(tmp_path):
    from wenart2.ingest.__main__ import main

    dxf = tmp_path / "in.dxf"
    make_dxf(dxf)
    out = tmp_path / "out"
    run.ingest(dxf, out, log=lambda *_: None)
    png = tmp_path / "c.png"
    assert main(["crop", str(out), "s01", "0", "0", "50", "50", "--out", str(png)]) == 0
    assert max(Image.open(png).size) <= render.MAX_SIDE


def test_decode_cad_text():
    assert decode_cad_text("D\\U+00DCKKAN 127.00m\\U+00B2") == "DÜKKAN 127.00m²"
    assert decode_cad_text("%%c20 %%d %%p") == "Ø20 ° ±"
    assert decode_cad_text("plain") == "plain"


def test_sheet_json_stays_small(tmp_path):
    dxf = tmp_path / "in.dxf"
    doc = ezdxf.new("R2018")
    msp = doc.modelspace()
    for k in range(3000):                                # many texts: the writer must round, never drop
        msp.add_text(f"T{k}", height=2.0, dxfattribs={"insert": (1000.123456789 + k * 0.37, 2000.987654321 + (k % 50) * 3.1)})
    for i in range(30):
        msp.add_line((1000 + i * 40, 2000), (1000 + i * 40, 2200))
    doc.saveas(dxf)
    idx = run.ingest(dxf, tmp_path / "out", log=lambda *_: None)
    total = sum(len(json.loads((tmp_path / "out" / s["files"]["json"]).read_text(encoding="utf-8"))["texts"]) for s in idx["sheets"])
    assert total == 3000
    assert all(s["json_decimals"] is not None or s["json_bytes"] <= run.JSON_LIMIT for s in idx["sheets"])


needs_tools = pytest.mark.skipif(tools.dwg2dxf() is None, reason="LibreDWG dwg2dxf is not installed")


@pytest.mark.golden
@needs_tools
@pytest.mark.parametrize("name,min_sheets", [("real13", 12), ("real10", 8)])
def test_golden_sheets(tmp_path, name, min_sheets):
    dwg = GOLDEN / name / f"{name}.dwg"
    if not dwg.is_file():
        pytest.skip("golden folder is absent")
    t0 = time.time()
    idx = run.ingest(dwg, tmp_path / name, log=lambda *_: None)
    assert time.time() - t0 < 90
    assert len(idx["sheets"]) >= min_sheets
    for s in idx["sheets"]:
        assert max(Image.open(tmp_path / name / s["files"]["png"]).size) <= render.MAX_SIDE
    if name == "real13":
        want = "ZEMİN (+2.50 KOTU) KAT PLANI Ö: 1/50"
        found = [s["id"] for s in idx["sheets"]
                 if any(t["text"] == want for t in json.loads((tmp_path / name / s["files"]["json"]).read_text(encoding="utf-8"))["texts"])]
        assert found


def test_sheet_json_survives_split_surrogates():
    from wenart2.ingest.run import _clean
    assert _clean('a\ud83d\ude00b') == 'a\U0001F600b'        # a pair left split is joined
    _clean('x\ud800y').encode("utf-8")                         # a lone one no longer breaks the write


def test_long_y_labels_are_not_cut_at_the_picture_edge():
    import numpy as np
    from PIL import Image
    from wenart2.ingest import render as R
    view = R.View(182769.17, 101811.75, 182769.50, 101812.20, 3000.0)
    w, h = view.size
    pil = Image.new("RGB", (w, h), (255, 255, 255))
    R._frame(pil, view)
    a = np.asarray(pil)
    assert (a[:, :2] == 255).all() and (a[:, -2:] == 255).all()      # no label ink in the outermost columns
