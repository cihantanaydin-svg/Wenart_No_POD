"""Fusing the overlapping solids of a class (build/fuse.py and fuse_bpy.py)."""
import json
import subprocess
from pathlib import Path

import pytest
from test_recipe import brief  # noqa: F401  (the fixture house)

from wenart2 import tools
from wenart2.build import __main__ as cli
from wenart2.build import fuse


def square(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def prism(cls, ext, z0, z1, storey="A", pid=None):
    return {"cls": cls, "z0": z0, "z1": z1, "storey": storey, "id": pid or f"{storey}:{cls}:{ext[0]}", "inferred": False,
            "ext": ext, "holes": []}


def cube_mesh(cls, x0, y0, z0, s):
    """A closed cube as a mesh prism, faces outward."""
    v = [[x0 + dx * s, y0 + dy * s, z0 + dz * s] for dz in (0, 1) for dy in (0, 1) for dx in (0, 1)]
    f = [[0, 2, 3, 1], [4, 5, 7, 6], [0, 1, 5, 4], [2, 6, 7, 3], [0, 4, 6, 2], [1, 3, 7, 5]]
    return {"cls": cls, "z0": z0, "z1": z0 + s, "storey": "A", "id": f"m:{cls}:{x0}", "inferred": False,
            "mesh": {"verts": v, "faces": f}}


def run_fuse(tmp, prisms, by_storey=False):
    (tmp / "p.json").write_text(json.dumps(prisms))
    script = Path(fuse.__file__).with_name("fuse_bpy.py")
    r = subprocess.run([tools.blender(), "-b", "--factory-startup", "--python", str(script), "--", "--prisms",
                        str(tmp / "p.json"), "--out", str(tmp / "f.json")] + (["--by-storey"] if by_storey else []),
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    return json.loads((tmp / "f.json").read_text()), r.stdout


def inside(p, lo, hi, eps=1e-4):
    return all(lo[k] + eps < p[k] < hi[k] - eps for k in range(3))


# ------------------------------------------------------------------ in Blender

@pytest.mark.blender
@pytest.mark.skipif(tools.blender() is None, reason="Blender not installed")
def test_overlapping_boxes_of_a_class_become_one_closed_solid(tmp_path):
    a = prism("wall", square(0, 0, 2, 2), 0.0, 2.0)
    b = prism("wall", square(1, 1, 3, 3), 0.0, 2.0)                  # same top and bottom planes: the black-patch case
    roof = prism("roof", square(0, 0, 3, 3), 1.5, 2.5)
    grounds = [prism("ground", square(-5, -5, 5, 5), -0.3, 0.0, "site", "g1"),
               prism("ground", square(-4, -4, 4, 4), -0.3, 0.0, "site", "g2")]
    out, text = run_fuse(tmp_path, [a, b, roof] + grounds)
    walls = [p for p in out if p["cls"] == "wall"]
    assert len(walls) == 1 and walls[0]["id"] == "fused:all:wall" and walls[0]["z0"] == 0.0 and walls[0]["z1"] == 2.0
    m = walls[0]["mesh"]
    assert fuse.volume(m["verts"], m["faces"]) == pytest.approx(8 + 8 - 2, abs=1e-6)   # two 8 m3 boxes, 2 m3 shared
    edges = {}
    for f in m["faces"]:
        for i in range(len(f)):
            e = tuple(sorted((f[i], f[(i + 1) % len(f)])))
            edges[e] = edges.get(e, 0) + 1
    assert set(edges.values()) == {2}                                                # closed: every edge between two faces
    for f in m["faces"]:                                                             # no face inside either box
        c = [sum(m["verts"][i][k] for i in f) / len(f) for k in range(3)]
        assert not inside(c, (0, 0, 0), (2, 2, 2)) and not inside(c, (1, 1, 0), (3, 3, 2))
    assert [p for p in out if p["cls"] == "roof"] == [roof]                           # another class stays apart (one prism: copied)
    assert [p for p in out if p["cls"] == "ground"] == grounds                        # the ground is never fused
    assert "FUSE all wall 2 prisms" in text


@pytest.mark.blender
@pytest.mark.skipif(tools.blender() is None, reason="Blender not installed")
def test_a_union_that_fails_the_check_is_copied_unfused(tmp_path):
    good = cube_mesh("glass", 0, 0, 0, 2)
    bad = cube_mesh("glass", 5, 5, 5, 2)
    bad["mesh"]["faces"] = bad["mesh"]["faces"][:1]                 # a stray open surface: the union drops it
    out, text = run_fuse(tmp_path, [good, bad])
    assert out == [good, bad]
    assert "FUSE WARNING all glass: box moved" in text and "copied unfused" in text


@pytest.mark.blender
@pytest.mark.skipif(tools.blender() is None, reason="Blender not installed")
def test_by_storey_keeps_storeys_apart_and_takes_a_part_home(tmp_path):
    ps = [prism("wall", square(0, 0, 2, 2), 0.0, 3.0, "A"), prism("wall", square(1, 0, 3, 2), 0.0, 3.0, "A"),
          prism("wall", square(0, 0, 2, 2), 3.0, 6.0, "B"), prism("wall", square(1, 0, 3, 2), 3.0, 6.0, "B"),
          prism("wall", square(1.5, 0.5, 4, 1.5), 3.5, 5.0, "extras", "extra:x1")]
    out, _ = run_fuse(tmp_path, ps, by_storey=True)
    assert sorted(p["id"] for p in out) == ["fused:A:wall", "fused:B:wall"]
    b = next(p for p in out if p["storey"] == "B")["mesh"]
    assert max(v[0] for v in b["verts"]) == pytest.approx(4.0)                         # the part is in B's solid
    assert fuse.volume(b["verts"], b["faces"]) == pytest.approx(3 * 2 * 3 + 1 * 1 * 1.5)


# ------------------------------------------------------------------ no Blender

def test_home_storey_of_an_extras_part():
    ps = [prism("wall", square(0, 0, 1, 1), 0.0, 3.0, "A"), prism("wall", square(0, 0, 1, 1), 3.0, 6.0, "B"),
          prism("ground", square(-5, -5, 5, 5), -0.3, 0.0, "site", "g")]
    levels = fuse.bases(ps)
    assert levels == {"A": 0.0, "B": 3.0}
    part = lambda z: prism("roof", square(0, 0, 1, 1), z, z + 1, "extras", "x")  # noqa: E731
    assert [fuse.home(part(z), levels) for z in (-1.0, 0.0, 2.9, 3.0, 9.0)] == ["A", "A", "A", "B", "B"]
    gs = fuse.groups(ps + [part(4.0), prism("ground", square(0, 0, 1, 1), -0.3, 0.0, "site", "g2")], by_storey=True)
    assert [(s, c, len(x)) for s, c, x in gs] == [("A", "wall", 1), ("B", "wall", 1), ("site", "ground", 1),
                                                  ("B", "roof", 1), ("site", "ground", 1)]
    assert [(s, c, len(x)) for s, c, x in fuse.groups(ps)] == [("all", "wall", 2), ("site", "ground", 1)]


def test_check_catches_a_moved_box_and_a_wrong_volume():
    def cube(x0, s):
        m = cube_mesh("wall", x0, 0, 0, s)["mesh"]
        return m["verts"], m["faces"]
    a, b = cube(0, 2), cube(1, 2)                             # 8 m3 each; the union is x 0..3, y 0..2, z 0..2, 12 m3
    assert fuse.check([a], *a) is None
    assert fuse.check([a], [], []) == "empty result"
    assert "box moved" in fuse.check([a, b], *a)              # lost the part of b outside a
    twice = (a[0] + b[0] + a[0], a[1] + [[i + 8 for i in f] for f in b[1]] + [[i + 16 for i in f] for f in a[1]])
    assert "above" in fuse.check([a, b], *twice)              # 24 m3 > 16 m3: a solid counted twice
    wedge = ([[0, 0, 0], [3, 0, 0], [3, 2, 0], [0, 2, 0], [0, 0, 2], [3, 0, 2]],   # the right box, 6 m3 < the 8 m3 of a
             [[0, 3, 2, 1], [0, 1, 5, 4], [4, 5, 2, 3], [0, 4, 3], [1, 2, 5]])
    assert "below" in fuse.check([a, b], *wedge)


def fake_blender(calls, ok=True):
    def run(cmd, **kw):
        calls.append(cmd)
        out = Path(cmd[cmd.index("--out") + 1])
        if ok:
            out.write_text("[]")
        return subprocess.CompletedProcess(cmd, 0 if ok else 1, "FUSED 1 prisms -> 1\n" if ok else "boom", "")
    return run


def test_fused_is_made_once_per_prisms_json(tmp_path, monkeypatch):
    (tmp_path / "prisms.json").write_text("[1]")
    calls = []
    monkeypatch.setattr(tools, "blender", lambda: "/bin/blender")
    monkeypatch.setattr(fuse.subprocess, "run", fake_blender(calls))
    assert fuse.fused(tmp_path) == tmp_path / "prisms_fused.json" and len(calls) == 1
    (tmp_path / "prisms.json").write_text("[1]")                                   # written again, same model: still fresh
    assert fuse.fused(tmp_path) == tmp_path / "prisms_fused.json" and len(calls) == 1
    assert fuse.fused(tmp_path, by_storey=True) == tmp_path / "prisms_fused_storeys.json" and len(calls) == 2
    assert "--by-storey" in calls[-1]
    (tmp_path / "prisms.json").write_text("[2]")                                   # another model: made again
    assert fuse.fused(tmp_path) == tmp_path / "prisms_fused.json" and len(calls) == 3


def test_fused_falls_back_to_prisms_json(tmp_path, monkeypatch, capsys):
    (tmp_path / "prisms.json").write_text("[1]")
    monkeypatch.setattr(tools, "blender", lambda: None)
    assert fuse.fused(tmp_path) == tmp_path / "prisms.json"
    assert "Blender not found" in capsys.readouterr().out
    calls = []
    monkeypatch.setattr(tools, "blender", lambda: "/bin/blender")
    monkeypatch.setattr(fuse.subprocess, "run", fake_blender(calls, ok=False))
    assert fuse.fused(tmp_path) == tmp_path / "prisms.json" and len(calls) == 1
    assert "Blender failed" in capsys.readouterr().out and not (tmp_path / "prisms_fused.json").exists()


def test_prisms_only_fuses_nothing(tmp_path, brief, monkeypatch):  # noqa: F811
    monkeypatch.setattr(fuse, "fused", lambda *a, **k: pytest.fail("--prisms-only must not fuse"))
    f = tmp_path / "brief.json"
    f.write_text(json.dumps(brief))
    cli.main([str(f), "--out", str(tmp_path / "b"), "--prisms-only"])
    assert (tmp_path / "b" / "prisms.json").is_file() and not list((tmp_path / "b").glob("prisms_fused*"))
