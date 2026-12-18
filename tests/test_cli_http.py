import json
import threading
import urllib.error
import urllib.request

from engine.cli import build_server

# Talk to the local test server directly, never through an environment proxy.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _request(port: int, method: str, path: str, body: bytes | None = None):
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=body,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with _OPENER.open(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


def _with_server(fn):
    server = build_server(0, host="127.0.0.1")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        return fn(server.server_address[1])
    finally:
        server.shutdown()
        server.server_close()


def test_delcert_sweep_does_not_claim_a_purge_it_cannot_perform():
    status, body = _with_server(lambda port: _request(port, "POST", "/v1/retention/delcert-sweep", b"{}"))
    assert status == 501
    assert body["ok"] is False
    assert body["deleted"] == 0
    assert "Nothing was deleted" in body["message"]


def test_healthz_still_reports_ok():
    status, body = _with_server(lambda port: _request(port, "GET", "/healthz"))
    assert status == 200
    assert body["ok"] is True
