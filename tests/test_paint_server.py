"""Fake paint server round trip through the client, and the guide-folder CLI."""
import base64
import json
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from wenart2.paint import __main__ as cli
from wenart2.paint.client import PaintClient
from wenart2.paint.server import FakeBackend, FakeKleinBackend, Server

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def pod(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    srv = Server(("127.0.0.1", 0), FakeBackend(), token="s3cret", klein=FakeKleinBackend())
    srv.start_loading().join()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", srv
    srv.shutdown()
    srv.server_close()


def control(h=64, w=96):
    c = np.zeros((h, w, 3), np.uint8)
    c[20:22, :] = 255
    return c


def raw_post(url, token, body):
    req = urllib.request.Request(url + "/paint", data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def b64(arr):
    from wenart2.paint.client import png_bytes
    return base64.b64encode(png_bytes(arr)).decode()


def test_round_trip_through_the_client(pod):
    url, _ = pod
    client = PaintClient(url, "s3cret")
    ready = client.wait_ready(5, 0.1)
    assert {k: ready[k] for k in ("loaded", "gpu", "vram_gb", "error", "active")} == {
        "loaded": True, "gpu": "fake", "vram_gb": 0.0, "error": None, "active": "zimage"}
    assert ready["models"] == {"zimage": {"downloaded": True, "loaded": True, "error": None},
                               "klein": {"downloaded": True, "loaded": False, "error": None}}
    img, meta = client.paint(control(), "a living room", seed=3, width=128, height=80)
    assert img.shape == (80, 128, 3) and img.dtype == np.uint8
    assert meta["backend"] == "fake" and meta["seed"] == 3 and meta["mode"] == "txt2img"
    img, meta = client.paint(control(), "a living room", init=np.zeros((64, 96, 3), np.uint8), strength=0.5)
    assert img.shape == (64, 96, 3) and meta["mode"] == "img2img" and meta["strength"] == 0.5


def test_klein_round_trip_with_two_images_and_zimage_after_it(pod):
    url, srv = pod
    client = PaintClient(url, "s3cret")
    guide, style = np.full((64, 96, 3), 200, np.uint8), np.full((50, 70, 3), 20, np.uint8)
    img, meta = client.paint(guide, "a salon", model="klein", refs=[style], seed=5, width=128, height=80)
    assert img.shape == (80, 128, 3) and img.dtype == np.uint8
    assert meta["backend"] == "fake-klein" and meta["images"] == 2 and meta["steps"] == 4 and meta["guidance"] == 1.0
    assert meta["seed"] == 5 and img.mean() == 110           # the mean of both images: the style photo went in
    ready = client.ready()
    assert ready["active"] == "klein" and ready["models"]["klein"]["loaded"] and ready["models"]["zimage"]["loaded"]
    img, meta = client.paint(guide, "a salon", model="klein", width=96, height=64, steps=2, guidance=2.0)
    assert meta["images"] == 1 and meta["steps"] == 2 and meta["guidance"] == 2.0 and img.shape == (64, 96, 3)
    img, meta = client.paint(control(), "a living room", seed=3, width=128, height=80)        # zimage still works
    assert img.shape == (80, 128, 3) and meta["backend"] == "fake" and meta["steps"] == 8
    assert client.ready()["active"] == "zimage"
    # one model on the GPU at a time: the other is parked, loaded once, resumed after
    zim, kl = srv.backends["zimage"], srv.backends["klein"]
    assert zim.events == ["load", "park", "unpark"] and kl.events == ["load", "park"]


def test_klein_request_errors_and_the_note(pod, tmp_path):
    url, srv = pod
    good = {"model": "klein", "prompt": "p", "control_png": b64(control()), "width": 96, "height": 64}
    assert raw_post(url, "s3cret", good)[0] == 200
    bad = [dict(good, model="nope"), dict(good, ref_pngs="x"), dict(good, ref_pngs=["AAAA"]),
           dict(good, ref_pngs=[b64(control())] * 4), dict(good, init_png=b64(control())), dict(good, guidance=99),
           dict(good, model="zimage", ref_pngs=[b64(control())])]
    for body in bad:
        code, data = raw_post(url, "s3cret", body)
        assert code == 400 and json.loads(data)["error"], body
    note = tmp_path / "note.txt"
    srv.klein_note_file = str(note)
    assert PaintClient(url, "s3cret").ready()["notes"] == {}
    note.write_text("klein is off: test\n")
    assert PaintClient(url, "s3cret").ready()["notes"] == {"klein": "klein is off: test"}


def test_cli_klein_clay_with_a_style_photo(pod, tmp_path, capsys):
    url, _ = pod
    guide = tmp_path / "view"
    guide.mkdir()
    Image.fromarray(np.full((90, 130, 3), 150, np.uint8)).save(guide / "clay.png")
    Image.fromarray(np.full((40, 60, 3), 30, np.uint8)).save(tmp_path / "photo.jpg")
    podfile = tmp_path / "pod.json"
    podfile.write_text(json.dumps({"url": url, "token": "s3cret"}))
    out = tmp_path / "klein.png"
    rc = cli.main(["--guide", str(guide), "--prompt", "a room", "--model", "klein", "--input", "clay",
                   "--style-ref", str(tmp_path / "photo.jpg"), "--out", str(out), "--pod", str(podfile)])
    assert rc == 0 and np.asarray(Image.open(out)).shape == (96, 144, 3)
    assert '"images": 2' in capsys.readouterr().out
    with pytest.raises(SystemExit):                                  # klein needs --input; zimage needs --control
        cli.main(["--guide", str(guide), "--prompt", "p", "--model", "klein", "--out", str(out)])
    with pytest.raises(SystemExit):
        cli.main(["--guide", str(guide), "--prompt", "p", "--input", "clay", "--out", str(out)])


def test_wrong_input_is_a_400_and_a_wrong_token_a_401(pod):
    url, _ = pod
    good = {"prompt": "p", "control_png": b64(control()), "width": 96, "height": 64}
    assert raw_post(url, "s3cret", good)[0] == 200
    bad = [dict(good, width=100), dict(good, prompt=""), dict(good, control_png="not base64!"),
           dict(good, control_png=base64.b64encode(b"not a png").decode()), dict(good, strength=2.0),
           dict(good, steps=0), dict(good, seed="x"), dict(good, init_png="AAAA"),
           {k: v for k, v in good.items() if k != "control_png"}, {k: v for k, v in good.items() if k != "height"}]
    for body in bad:
        code, data = raw_post(url, "s3cret", body)
        assert code == 400 and json.loads(data)["error"], body
    assert raw_post(url, "nope", good)[0] == 401
    with pytest.raises(RuntimeError, match="answered 400"):
        PaintClient(url, "s3cret").paint(control(), "p", width=100, height=64)
    with pytest.raises(RuntimeError, match="answered 401"):
        PaintClient(url, "wrong").ready()


def test_not_loaded_is_a_503(pod):
    url, srv = pod
    srv.loaded = False
    code, data = raw_post(url, "s3cret", {"prompt": "p", "control_png": b64(control()), "width": 96, "height": 64})
    assert code == 503
    assert PaintClient(url, "s3cret").ready()["loaded"] is False
    srv.error = "boom"
    with pytest.raises(RuntimeError, match="boom"):
        PaintClient(url, "s3cret").wait_ready(5, 0.1)


def test_cli_paints_a_guide_folder_and_prints_kept(pod, tmp_path, capsys):
    url, _ = pod
    guide = tmp_path / "view"
    guide.mkdir()
    lines = np.zeros((90, 130), np.uint8)             # 130 x 90 -> 144 x 96
    lines[30:32, 10:120] = 255
    lines[10:80, 60:62] = 255
    Image.fromarray(lines).save(guide / "lines.png")
    Image.fromarray(np.full((90, 130, 3), 150, np.uint8)).save(guide / "clay.png")
    podfile = tmp_path / "pod.json"
    podfile.write_text(json.dumps({"url": url, "token": "s3cret"}))
    out = tmp_path / "r" / "render.png"
    rc = cli.main(["--guide", str(guide), "--prompt", "a room", "--control", "lines", "--out", str(out),
                   "--init", "clay", "--control-scale", "0.8", "--seed", "2", "--pod", str(podfile)])
    assert rc == 0 and np.asarray(Image.open(out)).shape == (96, 144, 3)
    text = capsys.readouterr().out
    assert "144x96" in text and '"strength": 0.7' in text and "geometry kept" in text and "s3cret" not in text
    with pytest.raises(RuntimeError, match="pod file"):
        PaintClient.from_pod_json(tmp_path / "missing.json")


def test_pod_start_script_parses():
    subprocess.run(["bash", "-n", str(ROOT / "scripts" / "pod_start.sh")], check=True)


def test_wait_ready_keeps_polling_through_502_and_503_and_a_dead_port(monkeypatch):
    import http.server
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    answers = [502, 502, 503, 200]
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.headers.get("Authorization"))
            code = answers.pop(0) if len(answers) > 1 else answers[0]
            body = json.dumps({"loaded": True, "error": None, "gpu": "x", "vram_gb": 0.0} if code == 200
                              else {"error": "starting"}).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        state = PaintClient(f"http://127.0.0.1:{srv.server_address[1]}", "tok").wait_ready(10, 0.05)
    finally:
        srv.shutdown()
        srv.server_close()
    assert state["loaded"] is True and len(seen) == 4 and set(seen) == {"Bearer tok"}
    # nothing listens: it polls until the time is up, then says so
    with pytest.raises(RuntimeError, match="still loading"):
        PaintClient(f"http://127.0.0.1:{srv.server_address[1]}", "tok").wait_ready(0.3, 0.05)


def test_wait_ready_fails_at_once_on_an_error_field_or_a_401(pod):
    url, srv = pod
    with pytest.raises(RuntimeError, match="answered 401"):
        PaintClient(url, "wrong").wait_ready(5, 0.05)
    srv.error = "boom"
    t = __import__("time").time()
    with pytest.raises(RuntimeError, match="boom"):
        PaintClient(url, "s3cret").wait_ready(30, 5)
    assert __import__("time").time() - t < 3
