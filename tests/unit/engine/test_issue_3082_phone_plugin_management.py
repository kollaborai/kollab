"""PhoneLink grants paired phones plugin management through the engine."""

import pytest

from kollabor_engine import phone_link
from kollabor_engine.phone_link import PhoneLink


@pytest.mark.asyncio
@pytest.mark.parametrize(("method", "path"), [
    ("POST", "/plugins/hello/enable"),
    ("POST", "/plugins/hello/disable"),
    ("POST", "/plugins/install"),
    ("POST", "/plugins/jobs/123/confirm"),
    ("PUT", "/plugins/hello/settings"),
    ("POST", "/plugins/hello/services/worker/start"),
    ("POST", "/plugins/hello/services/worker/stop"),
    ("POST", "/plugins/hello/update"),
    ("DELETE", "/plugins/hello"),
])
async def test_phone_management_requests_reach_engine(tmp_path, monkeypatch, method, path):
    seen = {}

    async def app(scope, receive, send):
        seen.update(scope)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    monkeypatch.setattr(phone_link, "get_token", lambda: "test-token")
    link = PhoneLink(app, tmp_path)
    await link._http("phone", {
        "op": "start", "id": "a" * 32, "method": method, "path": path,
        "headers": [["x-kollab-plugin-remote", "1"]], "size": 0,
    })
    await link._serve(link.exchanges[("phone", "a" * 32)])
    assert (b"x-kollab-plugin-remote", b"phone") in seen["headers"]
    assert (b"x-kollab-plugin-remote", b"1") not in seen["headers"]
