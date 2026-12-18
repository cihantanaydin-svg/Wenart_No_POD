"""CPU tests of the Qwen-Image-Edit-2511 and FLUX.2 [dev] backends (fake torch, diffusers and huggingface_hub): the right
images, prompt, steps, size and guidance reach the pipeline; a gated model without a token or cache says so; a half
downloaded snapshot is not "downloaded"; the pins. The real numerics need a GPU."""
import json
import subprocess
import sys
import types
from pathlib import Path

import numpy as np
import pytest

from wenart2.paint import edit as E
from wenart2.paint import models as M
from wenart2.paint.flux2dev import Flux2DevBackend
from wenart2.paint.qwen import QwenBackend

CALLS = []


class Gen:
    def __init__(self, device):
        self.device = device

    def manual_seed(self, seed):
        self.seed = seed
        return self


class FakePipe:
    def __init__(self):
        self.where, self.offload, self.hooks_removed = None, False, False

    @classmethod
    def from_pretrained(cls, path, torch_dtype=None):
        CALLS.append(("from_pretrained", cls.__name__, path, torch_dtype))
        return cls()

    def set_progress_bar_config(self, **kw):
        pass

    def to(self, device):
        self.where = device
        return self

    def enable_model_cpu_offload(self):
        self.offload = True

    def remove_all_hooks(self):
        self.hooks_removed = True

    def __call__(self, **kw):
        CALLS.append(("call", kw))
        return types.SimpleNamespace(images=[np.full((kw["height"], kw["width"], 3), 0.5, np.float32)])


class QwenPipe(FakePipe):
    pass


class FluxPipe(FakePipe):
    pass


def make_snapshot(path: Path, complete=True):
    """The files of a diffusers snapshot: model_index, the VAE and two sharded folders; one shard is missing if not complete."""
    path.mkdir(parents=True, exist_ok=True)
    (path / "model_index.json").write_text("{}")
    (path / "vae").mkdir(exist_ok=True)
    (path / "vae" / "diffusion_pytorch_model.safetensors").write_bytes(b"x")
    for folder, prefix in (("transformer", "diffusion_pytorch_model"), ("text_encoder", "model")):
        (path / folder).mkdir(exist_ok=True)
        shards = {f"w{i}": f"{prefix}-0000{i}-of-00002.safetensors" for i in (1, 2)}
        (path / folder / f"{prefix}.safetensors.index.json").write_text(json.dumps({"weight_map": shards}))
        for i, name in enumerate(sorted(set(shards.values()))):
            if complete or not (folder == "transformer" and i == 1):
                (path / folder / name).write_bytes(b"x")


@pytest.fixture
def world(monkeypatch, tmp_path):
    """cache: repo -> snapshot dir (absent = not in the cache); gib: the GPU's memory."""
    CALLS.clear()
    for k in ("HF_TOKEN",):
        monkeypatch.delenv(k, raising=False)
    w = types.SimpleNamespace(cache={}, gib=80.0, tmp=tmp_path, hub_calls=[])
    cuda = types.SimpleNamespace(get_device_properties=lambda i: types.SimpleNamespace(total_memory=int(w.gib * 2 ** 30)), synchronize=lambda: None,
                                 empty_cache=lambda: None, is_available=lambda: True,
                                 get_device_name=lambda i: "Fake GPU")
    monkeypatch.setitem(sys.modules, "torch", types.SimpleNamespace(cuda=cuda, bfloat16="bf16", Generator=Gen))
    monkeypatch.setitem(sys.modules, "diffusers", types.SimpleNamespace(
        QwenImageEditPlusPipeline=QwenPipe, Flux2Pipeline=FluxPipe, __version__="0.40.0"))

    def snapshot_download(repo, revision=None, local_files_only=False, allow_patterns=None):
        w.hub_calls.append((repo, revision, local_files_only))
        if repo not in w.cache:
            raise FileNotFoundError(repo)
        return str(w.cache[repo])
    monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(snapshot_download=snapshot_download))
    monkeypatch.setattr(E, "local_snapshot", lambda repo, rev, patterns: Path(w.cache[repo]))
    w.add = lambda spec, complete=True: (make_snapshot(tmp_path / spec["repo"].split("/")[1], complete),
                                         w.cache.__setitem__(spec["repo"], tmp_path / spec["repo"].split("/")[1]))
    return w


def images():
    return [np.zeros((40, 60, 3), np.uint8), np.full((30, 50, 3), 255, np.uint8)]


def test_qwen_gets_the_guide_the_photo_the_prompt_steps_and_cfg(world):
    world.add(M.QWEN)
    b = QwenBackend()
    assert b.downloaded() and b.unavailable() is None
    assert world.hub_calls[0] == (M.QWEN["repo"], M.QWEN["revision"], True)       # the pin, and no network
    b.load()
    assert CALLS[0][:2] == ("from_pretrained", "QwenPipe") and CALLS[0][3] == "bf16"
    assert b.pipe.where == "cuda" and not b.offload                                 # 80 GB: resident
    img, meta = b.paint(images(), "a salon, photograph", seed=7, width=64, height=48)
    kw = CALLS[-1][1]
    assert img.shape == (48, 64, 3) and img.dtype == np.uint8 and img[0, 0, 0] == 128
    assert [p.size for p in kw["image"]] == [(64, 48), (50, 30)]                    # guide at the asked size, photo as it is
    assert kw["prompt"] == "a salon, photograph" and kw["height"] == 48 and kw["width"] == 64
    assert kw["num_inference_steps"] == 40 and kw["true_cfg_scale"] == 4.0 and kw["negative_prompt"] == " "
    assert "guidance_scale" not in kw                                              # the card's 1.0 is only a warning
    assert kw["generator"].device == "cpu" and kw["generator"].seed == 7 and kw["output_type"] == "np"
    assert meta["backend"] == "qwen" and meta["images"] == 2 and meta["steps"] == 40 and meta["guidance"] == 4.0
    b.paint(images()[:1], "p", steps=12, guidance=1.0, width=64, height=48)         # no CFG: no negative prompt, one pass
    kw = CALLS[-1][1]
    assert kw["num_inference_steps"] == 12 and kw["true_cfg_scale"] == 1.0 and "negative_prompt" not in kw
    with pytest.raises(ValueError):
        b.paint(images() + images(), "p", width=64, height=48)                      # 4 images: the card says 1 to 3
    with pytest.raises(ValueError):
        b.paint(images(), "p", width=60, height=48)
    with pytest.raises(ValueError):
        b.paint([], "p", width=64, height=48)


def test_flux2dev_call_and_the_model_cpu_offload(world):
    world.add(M.FLUX2_DEV)
    b = Flux2DevBackend()
    assert b.unavailable() is None
    b.load()
    assert CALLS[0][:2] == ("from_pretrained", "FluxPipe") and b.offload and b.pipe.offload and b.pipe.where is None
    img, meta = b.paint(images(), "a salon", seed=3, width=96, height=64)
    kw = CALLS[-1][1]
    assert [p.size for p in kw["image"]] == [(96, 64), (50, 30)] and kw["prompt"] == "a salon"
    assert kw["num_inference_steps"] == 28 and kw["guidance_scale"] == 4.0
    assert "true_cfg_scale" not in kw and "negative_prompt" not in kw
    assert img.shape == (64, 96, 3) and meta["backend"] == "flux2dev" and meta["offload"] is True
    b.paint(images(), "a salon", steps=50, guidance=2.5, width=96, height=64)
    assert CALLS[-1][1]["num_inference_steps"] == 50 and CALLS[-1][1]["guidance_scale"] == 2.5


def test_qwen_offloads_on_a_48_gb_card_and_is_refused_on_a_40_gb_card(world):
    world.add(M.QWEN)
    world.gib = 47.5
    b = QwenBackend()
    b.load()
    assert b.offload and b.pipe.offload and b.pipe.where is None
    world.gib = 39.5
    assert "needs a GPU with 44 GiB or more" in QwenBackend().unavailable()
    with pytest.raises(E.ModelUnavailable, match="not available"):
        QwenBackend().load()


def test_flux2dev_gated_without_a_token_or_a_cache(world, monkeypatch):
    b = Flux2DevBackend()
    assert not b.downloaded()
    assert b.unavailable() == "not available: gated, needs HF_TOKEN or a cached copy"
    with pytest.raises(E.ModelUnavailable, match="gated, needs HF_TOKEN or a cached copy"):
        b.load()
    assert b.pipe is None and not any(c[0] == "from_pretrained" for c in CALLS)
    monkeypatch.setenv("HF_TOKEN", "hf_secret_value")
    reason = b.unavailable()
    assert "not downloaded yet" in reason and "hf_secret_value" not in reason
    world.add(M.FLUX2_DEV)                                   # a cached copy: no token needed
    monkeypatch.delenv("HF_TOKEN")
    assert Flux2DevBackend().unavailable() is None
    world.gib = 48.0                                         # bf16: the transformer alone is 64 GB
    assert "needs a GPU with 70 GiB or more" in Flux2DevBackend().unavailable()


def test_a_half_downloaded_snapshot_is_not_downloaded(world):
    world.add(M.QWEN, complete=False)                        # the folder exists, one transformer shard has not arrived
    b = QwenBackend()
    assert not b.downloaded() and "not downloaded yet" in b.unavailable()
    with pytest.raises(E.ModelUnavailable):
        b.load()
    make_snapshot(world.cache[M.QWEN["repo"]])               # the rest arrives
    assert b.downloaded() and b.unavailable() is None


def test_old_diffusers_without_the_pipeline_is_unavailable(world, monkeypatch):
    world.add(M.QWEN)
    monkeypatch.setitem(sys.modules, "diffusers", types.SimpleNamespace(__version__="0.35.2"))
    with pytest.raises(E.ModelUnavailable, match="0.35.2 has no QwenImageEditPlusPipeline .*0.36.0"):
        QwenBackend().load()


def test_park_drops_the_pipeline_and_unpark_loads_it_again(world):
    world.add(M.QWEN)
    b = QwenBackend()
    b.load()
    first = b.pipe
    b.park()
    assert b.pipe is None and b.drops_on_park
    b.unpark()
    assert b.pipe is not None and b.pipe is not first and sum(c[0] == "from_pretrained" for c in CALLS) == 2
    b.offload = True
    b.park()
    assert b.pipe is None


def test_pins_and_imports_without_torch():
    assert M.QWEN["repo"] == "Qwen/Qwen-Image-Edit-2511" and M.QWEN["revision"] == "6f3ccc0b56e431dc6a0c2b2039706d7d26f22cb9"
    assert M.FLUX2_DEV["repo"] == "black-forest-labs/FLUX.2-dev" and M.FLUX2_DEV["gated"] and not M.QWEN["gated"]
    assert M.FLUX2_DEV["revision"] == "e8af80c9dd820ab07ee4171d024f03e5c4b3024b"
    assert (M.QWEN["pipeline"], M.FLUX2_DEV["pipeline"]) == ("QwenImageEditPlusPipeline", "Flux2Pipeline")
    # FLUX.2 dev: the 64 GB single-file copy and ae.safetensors at the repo root are not downloaded
    assert not any(p.endswith(".safetensors") for p in M.FLUX2_DEV["allow_patterns"])
    assert "processor/*" in M.QWEN["allow_patterns"] and "tokenizer/*" in M.QWEN["allow_patterns"]
    pin = next(p for p in M.PIP_PINS if p.startswith("diffusers==")).split("==")[1]
    for spec in (M.QWEN, M.FLUX2_DEV, M.KLEIN):             # the pod's pin is new enough for every pipeline
        assert tuple(map(int, pin.split("."))) >= tuple(map(int, spec["min_diffusers"].split(".")))
    assert set(M.EDIT) == set(M.EDIT_MODELS) == {"klein", "qwen", "flux2dev"}
    code = ("import sys, wenart2.paint.qwen, wenart2.paint.flux2dev, wenart2.paint.server; "
            "assert 'torch' not in sys.modules and 'diffusers' not in sys.modules")
    subprocess.run([sys.executable, "-c", code], check=True, cwd=str(Path(__file__).parents[1]))


# ---- through the server, the client and the CLI -------------------------------------------------------------------------
import threading  # noqa: E402

from PIL import Image  # noqa: E402

from wenart2.paint import __main__ as cli  # noqa: E402
from wenart2.paint.client import PaintClient, PaintError  # noqa: E402
from wenart2.paint.server import FakeBackend, FakeKleinBackend, Server  # noqa: E402


@pytest.fixture
def pod(world, monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    world.add(M.QWEN)
    zim, klein = FakeBackend(), FakeKleinBackend()
    srv = Server(("127.0.0.1", 0), zim, token="tok", klein=klein, extra={"qwen": QwenBackend(), "flux2dev": Flux2DevBackend()})
    srv.start_loading().join()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    world.srv, world.zim, world.klein = srv, zim, klein
    world.client = PaintClient(f"http://127.0.0.1:{srv.server_address[1]}", "tok")
    yield world
    srv.shutdown()
    srv.server_close()


def guide(h=64, w=96, v=200):
    return np.full((h, w, 3), v, np.uint8)


def test_status_lists_downloaded_loaded_and_unavailable_with_the_reason(pod):
    models = pod.client.ready()["models"]
    assert models["zimage"] == {"downloaded": True, "loaded": True, "error": None}
    assert models["qwen"] == {"downloaded": True, "loaded": False, "error": None}
    assert models["flux2dev"] == {"downloaded": False, "loaded": False,
                                  "error": "not available: gated, needs HF_TOKEN or a cached copy"}
    pod.client.paint(guide(), "a salon", model="qwen", width=96, height=64)
    models = pod.client.ready()["models"]
    assert models["qwen"]["loaded"] and models["qwen"]["error"] is None and pod.client.ready()["active"] == "qwen"


def test_qwen_through_the_server_and_the_defaults_reach_the_pipeline(pod):
    img, meta = pod.client.paint(guide(), "a salon", model="qwen", refs=[guide(30, 50, 20)], seed=4, width=96, height=64)
    assert img.shape == (64, 96, 3) and img.dtype == np.uint8 and meta["backend"] == "qwen" and meta["images"] == 2
    kw = CALLS[-1][1]
    assert kw["prompt"] == "a salon" and [p.size for p in kw["image"]] == [(96, 64), (50, 30)]
    assert kw["num_inference_steps"] == 40 and kw["true_cfg_scale"] == 4.0 and kw["generator"].seed == 4
    pod.client.paint(guide(), "a salon", model="qwen", steps=10, guidance=2.0, width=96, height=64)
    kw = CALLS[-1][1]
    assert kw["num_inference_steps"] == 10 and kw["true_cfg_scale"] == 2.0
    with pytest.raises(PaintError, match="answered 400"):                # a guide and three photos: qwen takes 3 images
        pod.client.paint(guide(), "p", model="qwen", refs=[guide()] * 3, width=96, height=64)


def test_a_gated_model_without_a_token_is_a_clear_503_and_the_others_keep_working(pod):
    pod.client.paint(guide(), "a salon", model="qwen", width=96, height=64)       # qwen is on the GPU now
    with pytest.raises(PaintError, match="answered 503: not available: gated, needs HF_TOKEN or a cached copy") as exc:
        pod.client.paint(guide(), "a salon", model="flux2dev", width=96, height=64)
    assert exc.value.code == 503
    assert pod.client.ready()["active"] == "qwen" and pod.srv.backends["qwen"].pipe is not None   # nothing was parked
    img, _ = pod.client.paint(guide(), "a salon", model="klein", width=96, height=64)
    assert img.shape == (64, 96, 3)
    img, meta = pod.client.paint(guide(), "a salon", width=96, height=64)       # zimage
    assert meta["backend"] == "fake"


def test_with_a_cached_copy_flux2dev_is_served(pod):
    pod.add(M.FLUX2_DEV)
    state = pod.client.ready()["models"]["flux2dev"]
    assert state == {"downloaded": True, "loaded": False, "error": None}
    img, meta = pod.client.paint(guide(), "a salon", model="flux2dev", width=96, height=64)
    assert meta["backend"] == "flux2dev" and CALLS[-1][1]["guidance_scale"] == 4.0 and CALLS[-1][1]["num_inference_steps"] == 28


def test_one_big_model_stays_loaded(pod):
    pod.add(M.FLUX2_DEV)
    c, s = pod.client, pod.srv
    c.paint(guide(), "p", model="qwen", width=96, height=64)
    pods = lambda: {n: b.pipe is not None for n, b in s.backends.items() if hasattr(b, "pipe")}  # noqa: E731
    assert pods() == {"qwen": True, "flux2dev": False}
    c.paint(guide(), "p", model="flux2dev", width=96, height=64)                # qwen is dropped, flux2dev loaded
    assert pods() == {"qwen": False, "flux2dev": True} and s.on_gpu == "flux2dev"
    models = c.ready()["models"]
    assert [n for n, m in models.items() if m["loaded"]] == ["zimage", "flux2dev"]    # klein was never asked for
    c.paint(guide(), "p", model="klein", width=96, height=64)                   # flux2dev dropped, klein parked in RAM
    c.paint(guide(), "p", model="qwen", width=96, height=64)                    # qwen is loaded again from disk
    assert sum(c_[0] == "from_pretrained" and c_[1] == "QwenPipe" for c_ in CALLS) == 2
    assert pods() == {"qwen": True, "flux2dev": False} and s.on_gpu == "qwen"
    assert pod.zim.events == ["load", "park"] and pod.klein.events == ["load", "park"]
    models = c.ready()["models"]
    assert [n for n, m in models.items() if m["loaded"]] == ["zimage", "klein", "qwen"]


def test_bad_edit_requests_are_400(pod):
    from wenart2.paint.server import parse_request
    import base64
    from wenart2.paint.client import png_bytes
    b64 = lambda a: base64.b64encode(png_bytes(a)).decode()  # noqa: E731
    good = {"model": "qwen", "prompt": "p", "control_png": b64(guide()), "width": 96, "height": 64}
    assert parse_request(json.dumps(good).encode())["steps"] == 40
    for bad in (dict(good, init_png=b64(guide())), dict(good, guidance=99), dict(good, steps=0),
                dict(good, ref_pngs=[b64(guide())] * 3), dict(good, model="zimage", guidance=2.0)):
        with pytest.raises(ValueError):
            parse_request(json.dumps(bad).encode())


@pytest.mark.parametrize("model,steps,guidance", [("qwen", 40, 4.0), ("flux2dev", 28, 4.0)])
def test_cli_model_qwen_and_flux2dev_like_klein(model, steps, guidance, pod, tmp_path, capsys):
    pod.add(M.FLUX2_DEV)
    view = tmp_path / "view"
    view.mkdir()
    Image.fromarray(np.full((90, 130, 3), 150, np.uint8)).save(view / "clay.png")
    Image.fromarray(np.full((40, 60, 3), 30, np.uint8)).save(tmp_path / "photo.jpg")
    podfile = tmp_path / "pod.json"
    podfile.write_text(json.dumps({"url": pod.client.url, "token": "tok"}))
    out = tmp_path / f"{model}.png"
    rc = cli.main(["--guide", str(view), "--prompt", "a room", "--model", model, "--input", "clay",
                   "--style-ref", str(tmp_path / "photo.jpg"), "--out", str(out), "--pod", str(podfile)])
    assert rc == 0 and np.asarray(Image.open(out)).shape == (96, 144, 3)
    text = capsys.readouterr().out
    assert f'"steps": {steps}' in text and f'"guidance": {guidance}' in text and '"images": 2' in text and "tok" not in text
    with pytest.raises(SystemExit):                                  # an edit model needs --input
        cli.main(["--guide", str(view), "--prompt", "p", "--model", model, "--out", str(out)])
    with pytest.raises(SystemExit):                                  # and takes no ControlNet flags
        cli.main(["--guide", str(view), "--prompt", "p", "--model", model, "--input", "clay", "--control", "lines",
                  "--out", str(out)])


def test_views_takes_the_new_models(pod, tmp_path):
    from wenart2.paint import views
    view = tmp_path / "v1"
    view.mkdir()
    lines = np.zeros((90, 130), np.uint8)
    lines[30:32, 10:120] = 255
    Image.fromarray(lines).save(view / "lines.png")
    out = views.paint_view(pod.client, view, "a room", seeds=1, model="qwen")
    assert out["model"] == "qwen" and (view / "render.png").is_file() and CALLS[-1][1]["true_cfg_scale"] == 4.0
    with pytest.raises(SystemExit):
        views.main([str(tmp_path), "--brief", "b.json", "--style", "s", "--model", "nope"])


def test_pod_start_script_downloads_and_writes_only_where_it_should():
    text = (Path(__file__).parents[1] / "scripts" / "pod_start.sh").read_text()
    assert 'spec.get("gated") and not os.environ.get("HF_TOKEN")' in text        # FLUX.2 dev only with a token
    assert "export HF_HOME=$ROOT/hf" in text and "/workspace/v1" not in text      # the models on the pod's own disk
    assert [l for l in text.splitlines() if "rm -rf" in l and "/workspace" in l] == [
        'if [ -d /workspace/v2/hf ]; then rm -rf /workspace/v2/hf && echo "[pod_start] removed the unused /workspace/v2/hf"; fi']
    for line in text.splitlines():                                                # the token is never printed
        shown = line.replace('-z "${HF_TOKEN:-}"', "").replace('case "${HF_TOKEN:-}"', "")
        assert not (("echo" in shown or "print" in shown) and ("$HF_TOKEN" in shown or "${HF_TOKEN" in shown)), line
    assert text.index("klein:Flux2KleinPipeline") < text.index("qwen:QwenImageEditPlusPipeline") < text.index("flux2dev:Flux2Pipeline")
    assert text.count(") &\nfi") == 1                                              # one background job, after the checks
    assert text.index("flux2dev:Flux2Pipeline") < text.index(") &") < text.index("exec ")


def test_refs_reach_the_pipeline_between_the_guide_and_the_style_photo(pod, tmp_path, monkeypatch):
    """--ref images in the order given, the style photo last; for qwen and for klein (real backends, fake pipelines)."""
    from wenart2.paint import klein as K
    monkeypatch.setitem(sys.modules, "diffusers", types.SimpleNamespace(
        QwenImageEditPlusPipeline=QwenPipe, Flux2KleinPipeline=FluxPipe, Flux2Pipeline=FluxPipe, __version__="0.40.0"))
    monkeypatch.setattr(K, "local_snapshot", lambda repo, rev, patterns: tmp_path / "klein")
    pod.srv.backends["klein"] = K.KleinBackend()
    elevation, detail, style = guide(30, 50, 10), guide(20, 40, 20), guide(10, 30, 30)
    for model, n_max in (("qwen", 3), ("klein", 4)):
        refs = [elevation, style] if model == "qwen" else [elevation, detail, style]
        pod.client.paint(guide(), "a facade", model=model, refs=refs, width=96, height=64)
        sizes = [p.size for p in CALLS[-1][1]["image"]]
        assert sizes == [(96, 64)] + [(a.shape[1], a.shape[0]) for a in refs], model
        assert len(sizes) <= n_max
    with pytest.raises(PaintError, match="answered 400"):
        pod.client.paint(guide(), "p", model="qwen", refs=[elevation, detail, style], width=96, height=64)


def test_cli_ref_order_and_zimage_note(pod, tmp_path, monkeypatch, capsys):
    view = tmp_path / "view"
    view.mkdir()
    Image.fromarray(np.full((90, 130, 3), 150, np.uint8)).save(view / "clay.png")
    for name, size in (("elev.png", (60, 40)), ("det.png", (44, 30)), ("style.jpg", (50, 20))):
        Image.fromarray(np.full((size[1], size[0], 3), 30, np.uint8)).save(tmp_path / name)
    podfile = tmp_path / "pod.json"
    podfile.write_text(json.dumps({"url": pod.client.url, "token": "tok"}))
    base = ["--guide", str(view), "--prompt", "a facade", "--input", "clay", "--out", str(tmp_path / "o.png"), "--pod", str(podfile)]
    monkeypatch.setitem(sys.modules, "diffusers", types.SimpleNamespace(
        QwenImageEditPlusPipeline=QwenPipe, Flux2Pipeline=FluxPipe, __version__="0.40.0"))
    rc = cli.main(base + ["--model", "qwen", "--ref", str(tmp_path / "elev.png"), "--style-ref", str(tmp_path / "style.jpg")])
    assert rc == 0 and '"images": 3' in capsys.readouterr().out
    assert [p.size for p in CALLS[-1][1]["image"]] == [(144, 96), (60, 40), (50, 20)]      # guide, ref, style
    with pytest.raises(SystemExit):
        cli.main(base + ["--model", "qwen", "--ref", str(tmp_path / "missing.png")])
    z = ["--guide", str(view), "--prompt", "p", "--control", "lines", "--ref", str(tmp_path / "elev.png"),
         "--out", str(tmp_path / "z.png"), "--pod", str(podfile)]
    Image.fromarray(np.eye(90, 130, dtype=np.uint8) * 255).save(view / "lines.png")
    assert cli.main(z) == 0
    assert "--ref ignored: model zimage takes no image reference" in capsys.readouterr().out
