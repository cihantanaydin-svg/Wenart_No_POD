"""The saved model: model.blend and model.glb from prisms.json (Blender), and the --blend flag (no Blender)."""
import json
import struct
import subprocess
from pathlib import Path

import pytest

from test_recipe import brief  # noqa: F401  (the fixture house)
from wenart2 import tools
from wenart2.build import __main__ as cli
from wenart2.build import blend, recipe
from wenart2.build.classes import CLASSES
from wenart2.render import cameras

FIX = Path(__file__).parent / "fixtures"

READ = '''
import bpy, json, sys
bpy.ops.wm.open_mainfile(filepath=sys.argv[sys.argv.index("--") + 1])
s = bpy.context.scene
print("JSON" + json.dumps({
    "children": [c.name for c in s.collection.children],
    "objects": {c.name: [o.name for o in c.objects] for c in bpy.data.collections},
    "materials": {m.name: list(m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value)[:3]
                  for m in bpy.data.materials},
    "glass_alpha": bpy.data.materials["glass"].node_tree.nodes["Principled BSDF"].inputs["Alpha"].default_value,
    "camera": s.camera.name if s.camera else None, "units": [s.unit_settings.system, s.unit_settings.scale_length]}))
'''


@pytest.fixture(scope="module")
def saved(tmp_path_factory):
    model = recipe.build(json.loads((FIX / "house.json").read_text()))
    out = tmp_path_factory.mktemp("model")
    (out / "prisms.json").write_text(json.dumps(recipe.to_json(model.prisms)))
    cams = cameras.exterior_cameras(model, (768, 512))
    (out / "cameras.json").write_text(json.dumps(cams))
    return model, cams, out, blend.save_model(out)


@pytest.mark.blender
@pytest.mark.skipif(tools.blender() is None, reason="Blender not installed")
def test_model_files_are_written_and_hold_the_building(saved, tmp_path):
    model, cams, out, rec = saved
    assert rec["objects"] > 0 and rec["seconds"] > 0
    assert (out / "model.blend").stat().st_size > 1000
    glb = (out / "model.glb").read_bytes()
    assert glb[:4] == b"glTF" and len(glb) > 1000
    n = struct.unpack("<I", glb[12:16])[0]                        # the first chunk is the JSON of the glTF
    gltf = json.loads(glb[20:20 + n])
    assert {m["name"] for m in gltf["materials"]} >= {"wall", "floor", "glass"} and gltf["meshes"]
    assert next(m for m in gltf["materials"] if m["name"] == "glass").get("alphaMode") == "BLEND"
    script = tmp_path / "read.py"
    script.write_text(READ)
    r = subprocess.run([tools.blender(), "-b", "--factory-startup", "--python", str(script), "--", str(out / "model.blend")],
                       capture_output=True, text=True)
    info = json.loads(next(line for line in r.stdout.splitlines() if line.startswith("JSON"))[4:])
    storeys = [s["name"] for s in model.storeys]
    assert info["children"] == storeys + ["site", "cameras"]            # lowest storey first, then site, then the cameras
    for s in storeys:
        assert f"{s} wall" in info["objects"][s]
    assert info["materials"].keys() == set(CLASSES) and info["materials"]["wall"] == pytest.approx([0.86, 0.84, 0.80], abs=1e-3)
    assert info["glass_alpha"] == pytest.approx(0.35)
    assert sorted(info["objects"]["cameras"]) == sorted(c["id"] for c in cams)
    assert info["units"] == ["METRIC", 1.0]
    fused = json.loads((out / "prisms_fused_storeys.json").read_text())             # one wall solid per storey
    assert {p["id"] for p in fused if p["cls"] == "wall"} == {f"fused:{s}:wall" for s in storeys}


def test_blend_flag_writes_the_model_and_renders_nothing(tmp_path, brief, monkeypatch):  # noqa: F811
    from wenart2.render import guide
    calls = []
    monkeypatch.setattr(blend, "save_model", lambda out: calls.append(Path(out)) or {"blend": "b", "glb": "g", "objects": 3, "seconds": 0.1})
    monkeypatch.setattr(guide, "render", lambda *a, **k: pytest.fail("no view may be rendered"))
    f = tmp_path / "brief.json"
    f.write_text(json.dumps(brief))
    cli.main([str(f), "--out", str(tmp_path / "b"), "--blend"])
    assert calls == [tmp_path / "b"] and (tmp_path / "b" / "prisms.json").is_file()
    cli.main([str(f), "--out", str(tmp_path / "c"), "--blend", "--prisms-only"])      # prisms only: no Blender
    assert calls == [tmp_path / "b"] and (tmp_path / "c" / "prisms.json").is_file()


def test_save_model_says_what_blender_said_when_it_fails(tmp_path, monkeypatch):
    (tmp_path / "prisms.json").write_text("[]")
    monkeypatch.setattr(tools, "blender", lambda: "/bin/false")
    with pytest.raises(RuntimeError, match="Blender failed"):
        blend.save_model(tmp_path)
