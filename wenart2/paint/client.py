"""Client of the paint server (server.py). Reads out/pod.json ({"url", "token"}) and sends the token as
``Authorization: Bearer <token>`` to <url>/ready, <url>/paint and <url>/job/<id>. The token is never printed."""
from __future__ import annotations

import base64
import http.client
import io
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image

from wenart2.paint.models import EDIT_MODELS

POD_JSON = Path("out") / "pod.json"
RETRIES, RETRY_WAIT_S = 3, 5.0   # tries of one request when the connection itself fails, and the wait between them
POLL_S, JOB_TIMEOUT_S = 2.0, 1200.0   # a paint is a job on the server (the pod proxy cuts a call at ~100 s): poll it
STARTING = (502, 503)   # what the RunPod proxy and pod_recv answer while the pod is still starting
GRACE_404_S = 300.0     # and for this long a 404 from the proxy means the same


class PaintError(RuntimeError):
    """``code`` is the HTTP status, or None when the connection itself failed."""

    def __init__(self, msg: str, code: int | None = None):
        super().__init__(msg)
        self.code = code


def png_bytes(arr) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(np.asarray(arr, dtype=np.uint8)).save(buf, "PNG")
    return buf.getvalue()


class PaintClient:
    def __init__(self, url: str, token: str | None = None, timeout: float = 900.0):
        self.url, self.token, self.timeout = url.rstrip("/"), token, timeout

    @classmethod
    def from_pod_json(cls, path=POD_JSON, **kw) -> "PaintClient":
        try:
            pod = json.loads(Path(path).read_text(encoding="utf-8"))
            return cls(pod["url"], pod.get("token"), **kw)
        except (OSError, ValueError, KeyError) as exc:
            raise RuntimeError(f"cannot read the pod file {path} ({type(exc).__name__}); it must hold "
                               '{"url": ..., "token": ...}') from None

    def _request(self, path: str, body: bytes | None = None, timeout: float | None = None):
        """One request; a connection that the proxy drops (reset, short read) is tried again, RETRIES times in all."""
        for left in range(RETRIES - 1, -1, -1):
            try:
                return self._once(path, body, timeout)
            except PaintError as exc:
                if exc.code is not None or left == 0:          # an answer from the server, or the last try
                    raise
                time.sleep(RETRY_WAIT_S)

    def _once(self, path: str, body: bytes | None = None, timeout: float | None = None):
        req = urllib.request.Request(self.url + path, data=body, method="GET" if body is None else "POST")
        req.add_header("User-Agent", "wenart2-paint/0.1")  # RunPod's proxy answers 403 to urllib's default
        if body is not None:
            req.add_header("Content-Type", "application/json")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
                return resp.read(), resp.headers
        except urllib.error.HTTPError as exc:
            try:
                msg = json.loads(exc.read()).get("error", "")
            except ValueError:
                msg = ""
            raise PaintError(f"the paint server answered {exc.code}: {msg}", exc.code) from None
        except urllib.error.URLError as exc:
            raise PaintError(f"cannot reach the paint server: {exc.reason}") from None
        except (OSError, http.client.HTTPException) as exc:  # reset, timeout while reading, short read
            raise PaintError(f"cannot reach the paint server: {type(exc).__name__}") from None

    def _wait_job(self, job: str):
        """Poll GET /job/<id> every POLL_S until the picture is ready; a failed job raises its PaintError."""
        end = time.time() + JOB_TIMEOUT_S
        while True:
            try:
                data, headers = self._request(f"/job/{job}", timeout=30)
            except PaintError as exc:
                if exc.code == 404:
                    raise PaintError("the server lost the job", 404) from None
                raise
            if headers.get("Content-Type") == "image/png":
                return data, headers
            if time.time() > end:
                raise PaintError(f"the paint job did not finish in {JOB_TIMEOUT_S:.0f} s")
            time.sleep(POLL_S)

    def ready(self) -> dict:
        body, _ = self._request("/ready", timeout=30)
        return json.loads(body)

    def wait_ready(self, seconds: float = 1800.0, poll: float = 15.0, grace_404: float = GRACE_404_S) -> dict:
        """Poll /ready until the models are loaded. While the pod is starting (502, 503, no connection) keep
        polling until ``seconds`` are up; each poll is a request, so the pod's idle timer stays fresh.
        An ``error`` in /ready fails at once, and so does any other HTTP answer (401, ...). A 404 counts as starting
        for the first ``grace_404`` seconds: the RunPod proxy answers 404 for a new pod's port for a while after its
        first good answer (seen on the first run through the runner: the painter came seconds after the deploy)."""
        start = time.time()
        end = start + seconds
        while True:
            try:
                state = self.ready()
            except PaintError as exc:
                starting = exc.code in STARTING or (exc.code == 404 and time.time() - start < grace_404)
                if exc.code is not None and not starting:
                    raise
                state = None
            if state is not None:
                if state["error"]:
                    raise RuntimeError(f"the paint server failed to load: {state['error']}")
                if state["loaded"]:
                    return state
            if time.time() > end:
                raise RuntimeError("the paint server is still loading")
            time.sleep(poll)

    def paint(self, control, prompt: str, *, model: str = "zimage", init=None, strength: float = 1.0,
              control_scale: float = 0.9, refs=None, guidance: float | None = None, steps: int | None = None,
              seed: int = 0, width: int | None = None, height: int | None = None):
        """``(uint8 H x W x 3, meta)``. ``control`` (for the edit models klein, qwen, flux2dev: the guide image), ``init``
        and ``refs`` (the edit models' style photos, a list) are uint8 arrays; the size defaults to the control's.
        ``steps`` and ``guidance`` None = the server's default for the model (zimage 8; klein 4 / 1.0, qwen 40 / 4.0,
        flux2dev 28 / 4.0); ``guidance`` is the edit models' (qwen: true_cfg_scale)."""
        height = height or control.shape[0]
        width = width or control.shape[1]
        b64 = lambda a: None if a is None else base64.b64encode(png_bytes(a)).decode()  # noqa: E731
        req = {"model": model, "prompt": prompt, "control_png": b64(control), "seed": seed, "width": width,
               "height": height, "job": True}
        if steps is not None:
            req["steps"] = steps
        if model in EDIT_MODELS:
            req["ref_pngs"] = [b64(r) for r in refs or []]
            if guidance is not None:
                req["guidance"] = guidance
        else:
            req.update(init_png=b64(init), strength=strength, control_scale=control_scale)
        data, headers = self._request("/paint", json.dumps(req).encode())
        if headers.get("Content-Type") != "image/png":    # 202 {"job": id}: poll until the picture is there
            data, headers = self._wait_job(json.loads(data)["job"])
        meta = json.loads(headers.get("X-Meta") or "{}")
        return np.asarray(Image.open(io.BytesIO(data)).convert("RGB")), meta
