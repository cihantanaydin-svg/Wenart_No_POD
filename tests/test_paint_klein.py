"""CPU test of the klein backend's plumbing with fake torch/diffusers/huggingface_hub: the pipeline call (a list of PIL
images, guide first and at the asked size; 4 steps, guidance 1.0), load, park, the pins. The real numerics need a GPU."""
import subprocess
import sys
import types
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from wenart2.paint import klein as K
from wenart2.paint import models as M

CALLS = []


class Gen:
    def __init__(self, device):
        self.device = device

    def manual_seed(self, seed):
        self.seed = seed
        return self


class FakePipe:
    def __init__(self):
        self.where = None
        self.offload = False

    @classmethod
    def from_pretrained(cls, path, torch_dtype=None):
        CALLS.append(("from_pretrained", path, torch_dtype))
        return cls()

    def set_progress_bar_config(self, **kw):
        pass

    def to(self, device):
        self.where = device
        return self

    def enable_model_cpu_offload(self):
        self.offload = True

    def __call__(self, **kw):
        CALLS.append(("call", kw))
        w, h = kw["width"], kw["height"]
        return types.SimpleNamespace(images=[np.full((h, w, 3), 0.5, np.float32)])


@pytest.fixture
def fakes(monkeypatch, tmp_path):
    CALLS.clear()
    props = types.SimpleNamespace(total_memory=24 * 2 ** 30)
    cuda = types.SimpleNamespace(get_device_properties=lambda i: props, synchronize=lambda: None,
                                 empty_cache=lambda: None, is_available=lambda: True)
    monkeypatch.setitem(sys.modules, "torch", types.SimpleNamespace(
        cuda=cuda, bfloat16="bf16", Generator=Gen))
    monkeypatch.setitem(sys.modules, "diffusers", types.SimpleNamespace(Flux2KleinPipeline=FakePipe))
    monkeypatch.setattr(K, "local_snapshot", lambda repo, rev, patterns: tmp_path / repo.split("/")[1])
    return props


def test_load_then_paint_with_a_guide_and_a_style_photo(fakes):
    b = K.KleinBackend()
    b.load()
    assert CALLS[0][0] == "from_pretrained" and CALLS[0][2] == "bf16" and b.pipe.where == "cuda" and not b.offload
    guide, style = np.zeros((40, 60, 3), np.uint8), np.full((30, 50, 3), 255, np.uint8)
    img, meta = b.paint([guide, style], "a salon", seed=7, width=64, height=48)
    kw = CALLS[-1][1]
    assert img.shape == (48, 64, 3) and img.dtype == np.uint8 and img[0, 0, 0] == 128
    assert [p.size for p in kw["image"]] == [(64, 48), (50, 30)]      # guide at the asked size, the photo as it is
    assert kw["prompt"] == "a salon" and kw["num_inference_steps"] == 4 and kw["guidance_scale"] == 1.0
    assert kw["generator"].device == "cpu" and kw["generator"].seed == 7 and kw["output_type"] == "np"
    assert meta["images"] == 2 and meta["steps"] == 4 and meta["width"] == 64
    with pytest.raises(ValueError):
        b.paint([guide], "p", width=60, height=48)
    with pytest.raises(ValueError):
        b.paint([], "p", width=64, height=48)
    b.park()
    assert b.pipe.where == "cpu"
    b.unpark()
    assert b.pipe.where == "cuda"


def test_a_small_card_uses_model_cpu_offload(fakes):
    fakes.total_memory = 16 * 2 ** 30
    b = K.KleinBackend()
    b.load()
    assert b.offload and b.pipe.offload and b.pipe.where is None
    b.park()
    assert b.pipe.where is None


def test_pins_and_imports_without_torch():
    assert M.KLEIN["repo"] == "black-forest-labs/FLUX.2-klein-4B"
    assert M.KLEIN["revision"] == "e7b7dc27f91deacad38e78976d1f2b499d76a294"
    assert not any(p.endswith(".safetensors") for p in M.KLEIN["allow_patterns"])    # the 7.75 GB single-file copy
    assert "diffusers==0.40.0" in M.PIP_PINS                                         # 0.37.0 is the first with the pipeline
    code = "import sys, wenart2.paint.klein, wenart2.paint.server; assert 'torch' not in sys.modules"
    subprocess.run([sys.executable, "-c", code], check=True, cwd=str(Path(__file__).parents[1]))
