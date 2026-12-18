

def test_a_dropped_connection_is_tried_again_and_a_server_answer_is_not(monkeypatch):
    from wenart2.paint import client as cl
    c = cl.PaintClient("http://x")
    monkeypatch.setattr(cl, "RETRY_WAIT_S", 0.0)
    calls = []

    def flaky(path, body=None, timeout=None):
        calls.append(path)
        if len(calls) < 3:
            raise cl.PaintError("cannot reach the paint server: ConnectionResetError")
        return b"{}", {}
    monkeypatch.setattr(c, "_once", flaky)
    assert c._request("/ready") == (b"{}", {}) and len(calls) == 3
    calls.clear()

    def refused(path, body=None, timeout=None):
        calls.append(path)
        raise cl.PaintError("the paint server answered 400: bad", 400)
    monkeypatch.setattr(c, "_once", refused)
    import pytest
    with pytest.raises(cl.PaintError):
        c._request("/paint", b"{}")
    assert len(calls) == 1
