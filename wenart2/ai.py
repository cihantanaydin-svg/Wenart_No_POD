"""Answer a job file through the Claude API: one agent run per job, no person in the loop.

    ai.available()                       True when ANTHROPIC_API_KEY or ANTHROPIC_AUTH_TOKEN is set
    ai.run_job(job_file, role, outputs)  the runner calls this for each waiting job (see run.py `need`)

The job file (markdown) is the user message; the system prompt is .claude/agents/<role>.md without its front matter.
The model has two tools: read_file(path) and write_file(path, text). Reads: only under the project root's wenart2/,
docs/ and the job's own out/<project>/. Writes: only the job's output files (the `outputs` paths, or else any .json
inside out/<project>/read/ or second/). A path outside gets a plain refusal message, not an exception. The inspector's
job says "answer with JSON only": its final text is parsed as JSON and written to the output file.
The key is read by the SDK from the environment; this module never prints or stores it.
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path

MODEL = "claude-opus-5-5"
MAX_TOKENS = 64000            # the run is streamed, so a large JSON written in one tool call is fine
MAX_TURNS = 60                # a stuck run stops here and ends as AIError (no output written)
READ_CHARS = 200_000          # one read_file call returns at most this many characters of a text file
IMAGE_BYTES = 5_000_000       # the API refuses a bigger picture
IMAGES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
AGENTS = Path(__file__).resolve().parents[1] / ".claude" / "agents"
JSON_ROLES = {"inspector"}    # these roles answer with JSON text; the caller saves it


class AIError(RuntimeError):
    """A job was not answered: the reason is one short line."""


def available() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


# ---------------------------------------------------------------- what the model may touch

class Sandbox:
    """The path rules and the two tool bodies. Methods return text (or image blocks); a refusal is a message."""

    def __init__(self, root: Path, project: str, outputs: list[Path] | None):
        self.root = Path(root).resolve()
        self.out = self.root / "out" / project
        self.readable = [(self.root / "wenart2").resolve(), (self.root / "docs").resolve(), self.out.resolve()]
        self.outputs = [self._resolve(o) for o in outputs] if outputs else None
        self.jsons = [(self.out / "read").resolve(), (self.out / "second").resolve()]
        self.written: set[Path] = set()

    def _resolve(self, path) -> Path:
        p = Path(str(path))
        return (p if p.is_absolute() else self.root / p).resolve()      # resolves `..` and symlinks

    def readable_path(self, path) -> Path | None:
        try:
            p = self._resolve(path)
        except (OSError, ValueError):
            return None
        return p if any(p.is_relative_to(d) for d in self.readable) else None

    def writable_path(self, path) -> Path | None:
        try:
            p = self._resolve(path)
        except (OSError, ValueError):
            return None
        if self.outputs is not None:
            return p if p in self.outputs else None
        return p if p.suffix == ".json" and any(p.is_relative_to(d) for d in self.jsons) else None

    def read_file(self, path: str, offset: int = 0):
        p = self.readable_path(path)
        if p is None:
            return f"refused: {path} is outside the folders you may read (wenart2/, docs/, out/{self.out.name}/)"
        if p.is_dir():
            names = sorted(f"{c.name}/" if c.is_dir() else c.name for c in p.iterdir())
            return "\n".join(names[:300] + ([f"... {len(names) - 300} more"] if len(names) > 300 else [])) or "(empty folder)"
        if not p.is_file():
            return f"not found: {path}"
        if p.suffix.lower() in IMAGES:
            data = p.read_bytes()
            if len(data) > IMAGE_BYTES:
                return f"picture too large to show ({len(data)} bytes): {path}"
            return [{"type": "image", "source": {"type": "base64", "media_type": IMAGES[p.suffix.lower()],
                                                  "data": base64.standard_b64encode(data).decode("ascii")}}]
        text = p.read_text(encoding="utf-8", errors="replace")
        end = offset + READ_CHARS
        if len(text) > end:
            return text[offset:end] + f"\n[cut at character {end} of {len(text)}; call read_file again with offset={end}]"
        return text[offset:]

    def write_file(self, path: str, text: str) -> str:
        p = self.writable_path(path)
        if p is None:
            allowed = ", ".join(str(o) for o in self.outputs) if self.outputs is not None else f"a .json file in out/{self.out.name}/read/ or second/"
            return f"refused: you may not write {path}. You may write only: {allowed}"
        if p.suffix == ".json":
            try:
                json.loads(text)
            except ValueError as e:
                return f"not written: the text is not valid JSON ({e}). Fix it and call write_file again."
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        self.written.add(p)
        return f"written: {p} ({len(text)} characters)"


def project_of(job_file: Path) -> tuple[Path, str]:
    """(project root, project name) of a job file at <root>/out/<project>/..."""
    parts = Path(job_file).resolve().parts
    for i in range(len(parts) - 3, 0, -1):
        if parts[i] == "out":
            return Path(*parts[:i]), parts[i + 1]
    raise AIError(f"{job_file} is not under out/<project>/")


def system_prompt(role: str) -> str:
    f = AGENTS / f"{role}.md"
    if not f.is_file():
        raise AIError(f"no agent file for role {role!r}")
    text = f.read_text(encoding="utf-8")
    if text.startswith("---"):
        text = text.split("---", 2)[2]
    return text.strip()


def json_in(text: str):
    """The JSON value in a model's final text (a ```json fence is allowed); AIError when there is none."""
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else ""
        t = t.rsplit("```", 1)[0]
    for i, ch in enumerate(t):
        if ch in "{[":
            try:
                return json.JSONDecoder().raw_decode(t[i:])[0]
            except ValueError:
                break
    raise AIError("the final answer is not JSON")


# ---------------------------------------------------------------- one run

def _tools(box: Sandbox):
    from anthropic import beta_tool

    @beta_tool(eager_input_streaming=True)
    def read_file(path: str, offset: int = 0):
        """Read a file or list a folder. A text file comes back as text, a PNG or JPG as a picture you can see.

        Args:
            path: Absolute path of the file or folder.
            offset: First character to read, for a long text file.
        """
        return box.read_file(path, offset)

    @beta_tool(eager_input_streaming=True)
    def write_file(path: str, text: str) -> str:
        """Write a whole text file (the job's output file). It replaces the file.

        Args:
            path: Absolute path of the output file named in the job.
            text: The full content of the file.
        """
        return box.write_file(path, text)

    return [read_file, write_file]


def run_job(job_file: Path, role: str, outputs: list[Path] | None = None, client=None) -> None:
    """One agent run for one job file. `client` is the object that talks to the API (tests pass a fake)."""
    job_file = Path(job_file)
    root, project = project_of(job_file)
    box = Sandbox(root, project, outputs)
    answer_to = (box.outputs or [(box.out / "read" / f"{job_file.stem}.json").resolve()])[0] if role in JSON_ROLES else None
    system, job = system_prompt(role), job_file.read_text(encoding="utf-8")
    if client is None:
        import anthropic
        client = anthropic.Anthropic()                                  # the key comes from the environment
    try:
        runner = client.beta.messages.tool_runner(
            model=MODEL, max_tokens=MAX_TOKENS, system=system, tools=_tools(box), stream=True, max_iterations=MAX_TURNS,
            thinking={"type": "adaptive"}, output_config={"effort": "high"},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            messages=[{"role": "user", "content": job}])
        message = runner.until_done()
    except AIError:
        raise
    except Exception as e:                                              # noqa: BLE001 SDK errors: say the class and status only
        raise AIError(f"API call failed: {type(e).__name__} {getattr(e, 'status_code', '')}".strip()) from None
    if message.stop_reason == "refusal":
        category = getattr(getattr(message, "stop_details", None), "category", None)
        raise AIError(f"the model refused ({category or 'no category'})")
    if answer_to is not None and answer_to not in box.written:
        text = "".join(b.text for b in message.content if b.type == "text")
        value = json_in(text)
        answer_to.parent.mkdir(parents=True, exist_ok=True)
        answer_to.write_text(json.dumps(value, indent=1, ensure_ascii=False), encoding="utf-8")
        box.written.add(answer_to)
    missing = [o for o in box.outputs if o not in box.written] if box.outputs else ([] if box.written else [job_file])
    if missing:
        why = "ran out of turns" if message.stop_reason == "tool_use" else f"stopped with {message.stop_reason}"
        raise AIError(f"{job_file.name}: {why} and did not write {', '.join(m.name for m in missing) if box.outputs else 'any output'}")
