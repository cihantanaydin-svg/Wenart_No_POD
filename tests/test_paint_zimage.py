"""CPU test of the Z-Image backend's plumbing with fake torch/diffusers/transformers (lifted from v1
tests/test_polish_zimage.py: the fake torch, the fake pipelines with diffusers 0.40.0's call signatures, the loading
and call checks). What is checked: the memory plan, the prompt cache, text-to-image and img2img calls, tiling, the OOM
retry, the model pins. The real numerics need a GPU."""
import hashlib
import json
import sys
import types
import weakref

import numpy as np
import pytest

from wenart2.paint import models as M
from wenart2.paint import schedule as S
from wenart2.paint import zimage as ZI


class FT:
    """A numpy-backed stand-in for a torch tensor (only what zimage.py uses)."""

    def __init__(self, a, device="cpu", dtype="float32"):
        self.a, self.device, self.dtype = np.asarray(a, dtype=np.float64), device, dtype

    shape = property(lambda self: self.a.shape)

    def to(self, *args, device=None, dtype=None):
        for arg in args:
            device, dtype = (arg, dtype) if isinstance(arg, str) and arg in ("cpu", "cuda") else (device, arg)
        return FT(self.a, device or self.device, dtype or self.dtype)

    def detach(self):
        return self

    def _v(self, o):
        return o.a if isinstance(o, FT) else o

    def __add__(self, o):
        return FT(self.a + self._v(o), self.device, self.dtype)

    __radd__ = __add__

    def __sub__(self, o):
        return FT(self.a - self._v(o), self.device, self.dtype)

    def __rsub__(self, o):
        return FT(self._v(o) - self.a, self.device, self.dtype)

    def __mul__(self, o):
        return FT(self.a * self._v(o), self.device, self.dtype)

    __rmul__ = __mul__


class OOM(RuntimeError):
    pass


class Generator:
    def __init__(self, device="cpu"):
        self.seed = None

    def manual_seed(self, seed):
        self.seed = int(seed)
        return self


class NoGrad:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


FREE_GIB = [5.0]          # what torch.cuda.mem_get_info reports as free after the diffusion models are in
LOG: dict = {}


def fake_torch():
    t = types.ModuleType("torch")
    t.__version__ = "2.9.1+fake"
    t.bfloat16, t.float32, t.Generator, t.no_grad = "bfloat16", "float32", Generator, NoGrad
    t.randn = lambda shape, generator=None, dtype=None: FT(np.random.default_rng(generator.seed).standard_normal(shape))
    t.cuda = types.SimpleNamespace(
        is_available=lambda: True, OutOfMemoryError=OOM, empty_cache=lambda: None, synchronize=lambda: None,
        get_device_name=lambda i=0: "Fake 24GB", mem_get_info=lambda: (int(FREE_GIB[0] * 2 ** 30), 24 * 2 ** 30),
        get_device_properties=lambda i=0: types.SimpleNamespace(total_memory=24 * 2 ** 30))
    return t


class Config(dict):
    __getattr__ = dict.get


class FakeScheduler:
    def __init__(self):
        self.config, self.sigmas, self.calls = Config(shift=3.0), None, []

    def set_timesteps(self, num_inference_steps=None, device=None, sigmas=None, mu=None, timesteps=None):
        self.calls.append(list(sigmas))
        self.sigmas = S.scheduler_sigmas(sigmas, self.config.shift)


class FakeVAE:
    dtype = "bfloat16"

    def __init__(self):
        self.config, self.tiling = Config(shift_factor=0.1159, scaling_factor=0.3611), None

    def to(self, device):
        return self

    def enable_tiling(self):
        self.tiling = True

    def disable_tiling(self):
        self.tiling = False

    def encode(self, x):
        n, c, h, w = x.shape
        mode = FT(np.full((n, 16, h // 8, w // 8), 0.5), x.device, self.dtype)
        return types.SimpleNamespace(latent_dist=types.SimpleNamespace(mode=lambda: mode))


class FakeImageProcessor:
    def preprocess(self, image, height=None, width=None, resize_mode="default", crops_coords=None):
        assert (image.width, image.height) == (width, height)
        return FT(np.zeros((1, 3, height, width)))


class FakeControlNetPipeline:
    """``ZImageControlNetPipeline`` of diffusers 0.40.0 (pipeline_z_image_controlnet.py): same keyword names."""
    _execution_device = "cuda"

    def __init__(self, scheduler, vae, text_encoder, tokenizer, transformer, controlnet):
        LOG["pipeline_init"] = (scheduler, vae, text_encoder, tokenizer, transformer, controlnet)
        self.scheduler, self.vae, self.image_processor = scheduler, vae, FakeImageProcessor()
        self.calls, self.fail_next, self.exc_at_call, self.failed_alive, self.failed_latents = [], 0, [], [], []

    def set_progress_bar_config(self, **kwargs):
        self.progress = kwargs

    def __call__(self, prompt=None, height=None, width=None, num_inference_steps=50, sigmas=None,
                 guidance_scale=5.0, control_image=None, controlnet_conditioning_scale=0.75,
                 cfg_normalization=False, cfg_truncation=1.0, negative_prompt=None, num_images_per_prompt=1,
                 generator=None, latents=None, prompt_embeds=None, negative_prompt_embeds=None, output_type="pil",
                 return_dict=True, joint_attention_kwargs=None, callback_on_step_end=None,
                 callback_on_step_end_tensor_inputs=["latents"], max_sequence_length=512):
        kwargs = dict(locals())
        kwargs.pop("self")
        if self.fail_next:
            self.fail_next -= 1
            self.failed_latents.append(weakref.ref(latents) if latents is not None else lambda: None)
            raise OOM("CUDA out of memory")
        self.exc_at_call.append(sys.exc_info()[0])
        self.failed_alive.append([r() is not None for r in self.failed_latents])
        self.calls.append(kwargs)
        return types.SimpleNamespace(images=np.full((1, height, width, 3), 0.5))


class FakeShell:
    """``ZImagePipeline`` used only for ``encode_prompt`` (pipeline_z_image.py)."""

    def __init__(self, scheduler, vae, text_encoder, tokenizer, transformer):
        LOG["shell_init"] = dict(scheduler=scheduler, vae=vae, text_encoder=text_encoder, transformer=transformer)

    def encode_prompt(self, prompt, device=None, do_classifier_free_guidance=True, negative_prompt=None,
                      prompt_embeds=None, negative_prompt_embeds=None, max_sequence_length=512):
        LOG.setdefault("encode", []).append({"prompt": list(prompt), "device": device,
                                             "cfg": do_classifier_free_guidance})
        out = [FT(np.full((len(p), 4), float(len(p))), device, "bfloat16") for p in prompt]
        prompt[:] = ["<chat>" + p for p in prompt]           # diffusers rewrites the list in place
        return out, []


class Module:
    def __init__(self, name):
        self.name, self.device = name, "cpu"

    def to(self, device):
        self.device = device
        LOG.setdefault("moved", []).append((self.name, device))
        return self


def loader(name):
    class L:
        @classmethod
        def from_pretrained(cls, path, **kwargs):
            LOG.setdefault("from_pretrained", []).append((name, path, kwargs))
            return {"vae": FakeVAE, "scheduler": FakeScheduler}.get(name, lambda: Module(name))()

        @classmethod
        def from_single_file(cls, path, **kwargs):
            LOG["single_file"] = (path, kwargs)
            return Module("controlnet")
    return L


@pytest.fixture
def fakes(monkeypatch, tmp_path):
    LOG.clear()
    FREE_GIB[0] = 5.0
    diffusers = types.ModuleType("diffusers")
    diffusers.__version__ = "0.40.0"
    diffusers.ZImagePipeline, diffusers.ZImageControlNetPipeline = FakeShell, FakeControlNetPipeline
    diffusers.ZImageTransformer2DModel, diffusers.ZImageControlNetModel = loader("transformer"), loader("controlnet")
    diffusers.AutoencoderKL, diffusers.FlowMatchEulerDiscreteScheduler = loader("vae"), loader("scheduler")
    cn_mod = types.ModuleType("diffusers.pipelines.z_image.pipeline_z_image_controlnet")
    cn_mod.retrieve_latents = lambda out, generator=None, sample_mode="sample": out.latent_dist.mode()
    transformers = types.ModuleType("transformers")
    transformers.Qwen2Tokenizer, transformers.Qwen3Model = loader("tokenizer"), loader("text_encoder")
    hub = types.ModuleType("huggingface_hub")

    def snapshot_download(repo_id, *, revision=None, allow_patterns=None, local_files_only=False):
        LOG.setdefault("snapshot", []).append((repo_id, revision, local_files_only))
        folder = tmp_path / "snap" / repo_id.replace("/", "--") / revision
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "model_index.json").write_text(json.dumps({
            "text_encoder": ["transformers", "Qwen3Model"], "tokenizer": ["transformers", "Qwen2Tokenizer"]}))
        return str(folder)

    hub.snapshot_download = snapshot_download
    for name, mod in (("torch", fake_torch()), ("diffusers", diffusers), ("transformers", transformers),
                      ("huggingface_hub", hub), ("diffusers.pipelines", types.ModuleType("diffusers.pipelines")),
                      ("diffusers.pipelines.z_image", types.ModuleType("diffusers.pipelines.z_image")),
                      ("diffusers.pipelines.z_image.pipeline_z_image_controlnet", cn_mod)):
        monkeypatch.setitem(sys.modules, name, mod)


def backend():
    b = ZI.ZImageBackend()
    b.load()
    return b


IMG = np.full((48, 64, 3), 100, np.uint8)
CTRL = np.full((48, 64, 3), 200, np.uint8)


def paint(b, **kw):
    args = dict(init=None, strength=1.0, control_scale=0.9, steps=8, seed=0, width=64, height=48)
    args.update(kw)
    prompt = args.pop("prompt", "prompt one")
    return b.paint(CTRL, prompt, **args)


def test_loading_follows_the_memory_plan(fakes):
    b = backend()
    loads = LOG["from_pretrained"]
    assert [n for n, _, _ in loads] == ["tokenizer", "text_encoder", "transformer", "vae", "scheduler"]
    assert all(local for *_, local in LOG["snapshot"])                       # cache only, never a hub lookup
    assert {(r, v) for r, v, _ in LOG["snapshot"]} == {(M.BASE["repo"], M.BASE["revision"]),
                                                       (M.CONTROLNET["repo"], M.CONTROLNET["revision"])}
    base_dir = next(p for n, p, _ in loads if n == "transformer")
    assert base_dir.endswith(M.BASE["revision"])
    kw = {n: k for n, _, k in loads}
    for name, path, kwargs in loads:
        assert "revision" not in kwargs
        assert path == f"{base_dir}/{name}" if name in ("tokenizer", "text_encoder") else path == base_dir
    assert kw["text_encoder"] == {"dtype": "bfloat16"}                       # on the CPU first
    assert kw["transformer"] == {"subfolder": "transformer", "dtype": "bfloat16", "device_map": "cuda"}
    assert kw["vae"]["dtype"] == "bfloat16"
    path, single = LOG["single_file"]
    assert path.endswith(f"{M.CONTROLNET['revision']}/{M.CONTROLNET['files'][0]}")
    assert single == {"config": str(M.CONFIG_DIR), "dtype": "bfloat16"}
    scheduler, vae, text_encoder, tokenizer, transformer, controlnet = LOG["pipeline_init"]
    assert text_encoder is None and controlnet.device == "cuda" and vae.dtype == "bfloat16"
    assert LOG["shell_init"]["transformer"] is None and LOG["shell_init"]["vae"] is None
    assert b.pipe.progress == {"disable": True}
    assert b.encoder_device == "cpu" and ("text_encoder", "cuda") not in LOG["moved"]     # 24 GB card: encode on CPU
    assert b.gpu_info() == {"gpu": "Fake 24GB", "vram_gb": 24.0}


def test_the_encoder_moves_to_the_gpu_only_when_there_is_room(fakes):
    FREE_GIB[0] = 60.0
    b = backend()
    assert b.encoder_device == "cuda" and ("text_encoder", "cuda") in LOG["moved"]
    paint(b)
    assert LOG["encode"][0]["device"] == "cuda"


def test_prompts_are_encoded_per_call_with_a_small_cache(fakes):
    b = backend()
    _, m1 = paint(b)
    _, m2 = paint(b)
    paint(b, prompt="prompt two")
    assert [e["prompt"] for e in LOG["encode"]] == [["prompt one"], ["prompt two"]]      # the second call hit the cache
    assert LOG["encode"][0] == {"prompt": ["prompt one"], "device": "cpu", "cfg": False}  # one text, no CFG
    assert (m1["prompt_cached"], m2["prompt_cached"]) == (False, True)
    assert all(e.device == "cpu" for e in b.cache.values()) and list(b.cache) == ["prompt one", "prompt two"]
    for i in range(ZI.PROMPT_CACHE_SIZE + 3):
        paint(b, prompt=f"p{i}")
    assert len(b.cache) == ZI.PROMPT_CACHE_SIZE and "prompt one" not in b.cache         # oldest dropped


def test_text_to_image_is_held_by_the_control_alone(fakes):
    b = backend()
    out, meta = paint(b, seed=7)
    assert out.shape == (48, 64, 3) and out.dtype == np.uint8 and (out == 128).all()
    call = b.pipe.calls[0]
    assert b.pipe.scheduler.calls[0] == S.default_sigmas(8)                  # set_timesteps(sigmas=...) first
    assert call["latents"] is None and call["sigmas"] == S.default_sigmas(8) and call["num_inference_steps"] == 8
    assert call["prompt"] is None and call["prompt_embeds"][0].device == "cuda" and len(call["prompt_embeds"]) == 1
    assert (call["height"], call["width"]) == (48, 64) and call["guidance_scale"] == 0.0
    assert call["controlnet_conditioning_scale"] == 0.9 and call["output_type"] == "np"
    assert call["control_image"].size == (64, 48) and call["generator"].seed == 7
    assert meta["mode"] == "txt2img" and meta["forwards"] == 8 and meta["sigma0"] == 1.0
    assert b.pipe.vae.tiling is False


def test_img2img_mixes_the_init_latents_with_noise_at_sigma0(fakes):
    b = backend()
    out, meta = b.paint(CTRL, "prompt one", init=IMG, strength=0.375, control_scale=0.8, steps=8, seed=7,
                        width=64, height=48)
    call = b.pipe.calls[0]
    assert b.pipe.scheduler.calls[0] == [0.375, 0.25, 0.125]
    assert call["sigmas"] == [0.375, 0.25, 0.125] and call["num_inference_steps"] == 3
    assert call["controlnet_conditioning_scale"] == 0.8 and call["generator"].seed == 7
    s0 = S.sigma0([0.375])
    x0 = (0.5 - 0.1159) * 0.3611
    noise = np.random.default_rng(7).standard_normal((1, 16, 6, 8))
    assert call["latents"].shape == (1, 16, 6, 8) and call["latents"].device == "cuda"
    assert np.allclose(call["latents"].a, s0 * noise + (1 - s0) * x0)
    assert meta["mode"] == "img2img" and meta["forwards"] == 3 and meta["strength"] == 0.375
    assert meta["sigma0"] == pytest.approx(0.642857, abs=1e-6) and meta["sigma0_numpy"] == meta["sigma0"]
    with pytest.raises(ValueError):
        b.paint(CTRL, "prompt one", init=IMG, strength=0.0, width=64, height=48)         # no denoising step left


def test_images_of_another_size_are_resized_and_sizes_are_checked(fakes):
    b = backend()
    out, _ = b.paint(np.zeros((20, 30, 3), np.uint8), "prompt one", init=np.zeros((20, 30, 3), np.uint8),
                     strength=0.5, width=64, height=48)
    assert out.shape == (48, 64, 3) and b.pipe.calls[0]["control_image"].size == (64, 48)
    with pytest.raises(ValueError):
        paint(b, width=65)
    with pytest.raises(RuntimeError):
        ZI.ZImageBackend().paint(CTRL, "p", width=64, height=48)                         # load() not called


def test_vae_tiling_above_1_5_megapixels(fakes):
    b = backend()
    b.paint(np.zeros((1088, 1920, 3), np.uint8), "prompt one", width=1920, height=1088)
    assert b.pipe.vae.tiling is True


def test_oom_retries_once_after_the_failed_call_is_released(fakes, monkeypatch):
    b = backend()
    frees = []
    monkeypatch.setattr(b, "free_cache", lambda: frees.append(1))
    b.pipe.fail_next = 1
    out, meta = b.paint(CTRL, "prompt one", init=IMG, strength=0.5, width=64, height=48)
    assert out.shape == (48, 64, 3) and meta["oom_retries"] == 1 and frees == [1]
    assert b.pipe.exc_at_call == [None]                      # retried outside the except block
    assert b.pipe.failed_alive == [[False]]                  # the failed call's tensors are gone
    b.pipe.fail_next = 2                                     # the retry fails too: raised
    with pytest.raises(OOM):
        b.paint(CTRL, "prompt one", width=64, height=48)


def test_pins():
    """The revisions and the vendored config are v1's (polish.yaml, SOURCE.md); the pod pins are pod_setup_polish.sh's."""
    assert M.BASE["revision"] == "f332072aa78be7aecdf3ee76d5c247082da564a6"
    assert M.CONTROLNET["revision"] == "5155fc56d17821007d6f62ac192c09e0f0e72016"
    assert hashlib.sha256((M.CONFIG_DIR / "config.json").read_bytes()).hexdigest() == \
        "f7225591bd7534c4ef9b9844c93a4d843813d55cd1f542b571af835cc70acba9"
    assert {"diffusers==0.40.0", "transformers==5.18.0", "accelerate==1.15.0", "huggingface-hub==1.33.0"} <= set(M.PIP_PINS)


def test_zimage_imports_without_torch():
    import subprocess
    code = "import sys, wenart2.paint.zimage, wenart2.paint.server, wenart2.paint.client; assert 'torch' not in sys.modules"
    subprocess.run([sys.executable, "-c", code], check=True, cwd=str(__import__("pathlib").Path(__file__).parents[1]))
