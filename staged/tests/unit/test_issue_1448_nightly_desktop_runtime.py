"""Desktop launches recognize only a WebUI from their own release channel."""

import httpx
from kollabor_webui.server import create_app


def test_openapi_identifies_the_active_desktop_channel(monkeypatch):
    monkeypatch.setenv("KOLLAB_DESKTOP_CHANNEL", "nightly")

    app = create_app(
        transport=httpx.MockTransport(lambda _: httpx.Response(200)),
        bind_hosts=["127.0.0.1"],
    )

    assert app.openapi()["info"]["x-kollab-channel"] == "nightly"
