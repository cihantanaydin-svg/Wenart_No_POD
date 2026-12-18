"""wenart2/ai.py: path rules, the two tools, one run with a fake client, and the runner's use of it. No network, no key."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from wenart2 import ai, run


@pytest.fixture
def proj(tmp_path):
    """<root>/{wenart2,docs,out/p/{read/jobs,second,ingest}} plus a secret outside, and a job file."""
    for d in ("wenart2", "docs", "out/p/read/jobs", "out/p/second", "out/p/ingest", "out/q"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "wenart2" / "prompt.md").write_text("how to read")
    (tmp_path / "docs" / "hints.md").write_text("hints")
    (tmp_path / "out" / "q" / "other.json").write_text("{}")
    (tmp_path / "secret.txt").write_text("no")
    Image.new("RGB", (8, 8), "red").save(tmp_path / "out" / "p" / "ingest" / "s1.png")
    job = tmp_path / "out" / "p" / "read" / "jobs" / "plan_s1.md"
    job.write_text("# Job plan_s1\nWrite out/p/read/plan_s1.json")
    return SimpleNamespace(root=tmp_path, job=job, out=tmp_path / "out" / "p" / "read" / "plan_s1.json")


def box(proj, outputs=None):
    return ai.Sandbox(proj.root, "p", outputs)


def test_available(monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    assert not ai.available()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    assert not ai.available()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    assert ai.available()
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "x")
    assert ai.available()


def test_reads_are_limited_to_three_folders(proj):
    b, r = box(proj), proj.root
    assert b.read_file(str(r / "wenart2" / "prompt.md")) == "how to read"
    assert b.read_file(str(r / "docs" / "hints.md")) == "hints"
    assert b.read_file("docs/hints.md") == "hints"                               # a relative path counts from the root
    assert "prompt.md" in b.read_file(str(r / "wenart2"))                        # a folder is a listing
    assert "s1.png" in b.read_file(str(r / "out" / "p" / "ingest"))
    for bad in (r / "secret.txt", r / "out" / "q" / "other.json", r / "out", "/etc/passwd",
                r / "docs" / ".." / "secret.txt", r / "out" / "p" / ".." / "q" / "other.json", "../secret.txt", "a\0b"):
        assert b.read_file(str(bad)).startswith("refused"), bad


def test_a_symlink_out_of_the_folders_is_refused(proj):
    (proj.root / "out" / "p" / "link.txt").symlink_to(proj.root / "secret.txt")
    assert box(proj).read_file(str(proj.root / "out" / "p" / "link.txt")).startswith("refused")


def test_png_comes_back_as_image_content(proj):
    got = box(proj).read_file(str(proj.root / "out" / "p" / "ingest" / "s1.png"))
    assert got[0]["type"] == "image" and got[0]["source"]["media_type"] == "image/png" and got[0]["source"]["data"]


def test_long_text_is_cut_with_an_offset_note(proj, monkeypatch):
    monkeypatch.setattr(ai, "READ_CHARS", 10)
    (proj.root / "docs" / "long.md").write_text("0123456789abcdef")
    b = box(proj)
    first = b.read_file("docs/long.md")
    assert first.startswith("0123456789") and "offset=10" in first
    assert b.read_file("docs/long.md", 10) == "abcdef"


def test_writes_go_only_to_the_outputs(proj):
    b = box(proj, [proj.out])
    assert b.write_file(str(proj.out), '{"a": 1}').startswith("written")
    assert json.loads(proj.out.read_text()) == {"a": 1}
    other = proj.root / "out" / "p" / "read" / "other.json"
    for bad in (other, proj.root / "secret.txt", proj.root / "wenart2" / "x.md", str(proj.out) + "/../other.json"):
        assert b.write_file(str(bad), "{}").startswith("refused"), bad
    assert not other.exists() and (proj.root / "secret.txt").read_text() == "no"


def test_without_outputs_any_json_in_read_or_second(proj):
    b = box(proj)
    assert b.write_file(str(proj.out), "{}").startswith("written")
    assert b.write_file(str(proj.root / "out" / "p" / "second" / "r1" / "a.answer.json"), "{}").startswith("written")
    for bad in (proj.root / "out" / "p" / "read" / "x.md", proj.root / "out" / "p" / "ingest" / "x.json",
                proj.root / "out" / "q" / "x.json", proj.root / "out" / "p" / "read" / ".." / "ingest" / "x.json"):
        assert b.write_file(str(bad), "{}").startswith("refused"), bad


def test_bad_json_is_not_written(proj):
    b = box(proj, [proj.out])
    assert b.write_file(str(proj.out), "{oops").startswith("not written")
    assert not proj.out.exists() and not b.written


# ---------------------------------------------------------------- one run with a fake client

class FakeClient:
    """client.beta.messages.tool_runner(...).until_done(): `script(tools)` plays the model; it returns the final text."""

    def __init__(self, script, stop_reason="end_turn"):
        self.script, self.stop_reason, self.kw = script, stop_reason, None
        self.beta = SimpleNamespace(messages=SimpleNamespace(tool_runner=self.tool_runner))

    def tool_runner(self, **kw):
        self.kw = kw
        tools = {t.name: t for t in kw["tools"]}
        return SimpleNamespace(until_done=lambda: self.finish(self.script(tools)))

    def finish(self, text):
        return SimpleNamespace(stop_reason=self.stop_reason, content=[SimpleNamespace(type="text", text=text)],
                               stop_details=SimpleNamespace(category="cyber"))


needs_sdk = pytest.mark.skipif(importlib.util.find_spec("anthropic") is None, reason="pip install anthropic (the ai extra)")


@needs_sdk
def test_a_run_that_reads_and_writes_the_output(proj):
    seen = {}

    def script(tools):
        seen["pic"] = tools["read_file"].call({"path": str(proj.root / "out" / "p" / "ingest" / "s1.png")})
        seen["prompt"] = tools["read_file"].call({"path": str(proj.root / "wenart2" / "prompt.md")})
        seen["no"] = tools["read_file"].call({"path": str(proj.root / "secret.txt")})
        tools["write_file"].call({"path": str(proj.out), "text": '{"rooms": []}'})
        return "done"

    c = FakeClient(script)
    ai.run_job(proj.job, "reader", [proj.out], client=c)
    assert json.loads(proj.out.read_text()) == {"rooms": []}
    assert seen["pic"][0]["type"] == "image" and seen["prompt"] == "how to read" and seen["no"].startswith("refused")
    assert c.kw["messages"] == [{"role": "user", "content": proj.job.read_text()}]
    assert c.kw["system"].startswith("You are the reader") and "---" not in c.kw["system"].split("\n")[0]
    assert c.kw["model"] == ai.MODEL and c.kw["thinking"] == {"type": "adaptive"}
    assert {t.name for t in c.kw["tools"]} == {"read_file", "write_file"}


@needs_sdk
def test_a_run_that_writes_nothing_raises(proj):
    with pytest.raises(ai.AIError, match="did not write plan_s1.json"):
        ai.run_job(proj.job, "reader", [proj.out], client=FakeClient(lambda tools: "I could not do it"))
    assert not proj.out.exists()


@needs_sdk
def test_a_run_that_writes_only_a_refused_path_raises(proj):
    def script(tools):
        assert tools["write_file"].call({"path": str(proj.root / "secret.txt"), "text": "x"}).startswith("refused")
        return "done"
    with pytest.raises(ai.AIError):
        ai.run_job(proj.job, "reader", [proj.out], client=FakeClient(script))
    assert (proj.root / "secret.txt").read_text() == "no"


@needs_sdk
def test_without_outputs_one_json_write_is_enough(proj):
    ai.run_job(proj.job, "reader", client=FakeClient(lambda t: t["write_file"].call({"path": str(proj.out), "text": "{}"}) and "ok"))
    assert proj.out.is_file()


@needs_sdk
def test_a_refusal_raises(proj):
    with pytest.raises(ai.AIError, match="refused.*cyber"):
        ai.run_job(proj.job, "reader", [proj.out], client=FakeClient(lambda t: "", stop_reason="refusal"))


@needs_sdk
def test_an_api_error_raises_without_the_message(proj):
    class Boom(Exception):
        status_code = 401

    def script(tools):
        raise Boom("sk-ant-secret-key")
    with pytest.raises(ai.AIError) as e:
        ai.run_job(proj.job, "reader", [proj.out], client=FakeClient(script))
    assert "Boom 401" in str(e.value) and "sk-ant" not in str(e.value) and e.value.__cause__ is None


@needs_sdk
def test_inspector_json_answer_lands_in_the_output_file(proj):
    job = proj.root / "out" / "p" / "read" / "jobs" / "extras.md"
    job.write_text("# Job extras\nanswer with JSON only")
    out = proj.root / "out" / "p" / "read" / "extras.json"
    ai.run_job(job, "inspector", [out], client=FakeClient(lambda t: 'Here:\n```json\n{"fixes": [{"op": "add"}]}\n```'))
    assert json.loads(out.read_text()) == {"fixes": [{"op": "add"}]}


@needs_sdk
def test_inspector_without_json_raises_and_default_output_is_beside_the_jobs(proj):
    job = proj.root / "out" / "p" / "read" / "jobs" / "extras.md"
    job.write_text("x")
    with pytest.raises(ai.AIError, match="not JSON"):
        ai.run_job(job, "inspector", [], client=FakeClient(lambda t: "no idea"))
    ai.run_job(job, "inspector", None, client=FakeClient(lambda t: "[]"))
    assert (proj.root / "out" / "p" / "read" / "extras.json").read_text() == "[]"


@needs_sdk
def test_job_outside_out_is_an_error(tmp_path):
    (tmp_path / "x.md").write_text("job")
    with pytest.raises(ai.AIError, match="not under out"):
        ai.run_job(tmp_path / "x.md", "reader", client=FakeClient(lambda t: ""))


@needs_sdk
def test_unknown_role_is_an_error(proj):
    with pytest.raises(ai.AIError, match="no agent file"):
        ai.run_job(proj.job, "nobody", [proj.out], client=FakeClient(lambda t: ""))


def test_json_in():
    assert ai.json_in('{"a": 1}') == {"a": 1}
    assert ai.json_in('text before [1, 2] after') == [1, 2]
    with pytest.raises(ai.AIError):
        ai.json_in("{broken")


# ---------------------------------------------------------------- the runner uses it

def waiting_project(tmp_path):
    out = tmp_path / "out" / "p" / "read"
    return out / "jobs" / "j.md", out / "a.json", out / "b.json"


def test_the_runner_uses_run_job_when_a_key_is_set(tmp_path, monkeypatch):
    job, a, b = waiting_project(tmp_path)
    b.parent.mkdir(parents=True), job.parent.mkdir(parents=True), b.write_text("{}")      # b is there, a is missing
    calls = []
    monkeypatch.setattr(run, "AI", None)
    monkeypatch.setattr(ai, "available", lambda: True)
    monkeypatch.setattr(ai, "run_job", lambda f, role, outs=None: (calls.append((f, role, outs)), a.write_text("{}")))
    run.need([(job, [a, b], "reader")])
    assert calls == [(job, "reader", [a])]


def test_the_runner_waits_without_a_key_and_prefers_run_ai(tmp_path, monkeypatch):
    job, a, _ = waiting_project(tmp_path)
    monkeypatch.setattr(run, "AI", None)
    monkeypatch.setattr(ai, "available", lambda: False)
    monkeypatch.setattr(ai, "run_job", lambda *x: pytest.fail("no key: the API must not be called"))
    with pytest.raises(run.Waiting):
        run.need([(job, [a], "reader")])
    monkeypatch.setattr(ai, "available", lambda: True)
    hand = []
    monkeypatch.setattr(run, "AI", lambda f, role: (hand.append(role), a.parent.mkdir(parents=True, exist_ok=True), a.write_text("{}")))
    run.need([(job, [a], "inspector")])
    assert hand == ["inspector"]
