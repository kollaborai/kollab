"""The packaged-desktop smoke tests serve a stand-in web UI the desktop app must accept as its own."""

import http.server
import json
import re
import sys
import threading
import urllib.request
from pathlib import Path

import httpx
from kollabor_webui.server import create_app

REPO = Path(__file__).resolve().parents[2]


def smoke_info() -> dict:
    sys.path.insert(0, str(REPO / "scripts"))
    try:
        from check_desktop_package import SmokeUI
    finally:
        sys.path.remove(str(REPO / "scripts"))
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), SmokeUI) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{server.server_address[1]}/openapi.json"
            with urllib.request.urlopen(url, timeout=5) as reply:
                return json.loads(reply.read())["info"]
        finally:
            server.shutdown()


def test_the_smoke_web_ui_carries_every_field_the_desktop_app_checks(monkeypatch):
    monkeypatch.delenv("KOLLAB_DESKTOP_CHANNEL", raising=False)
    source = (REPO / "desktop/src-tauri/src/desktop.rs").read_text()
    checked = set(
        re.findall(
            r'v\["info"\]\["([^"]+)"\]',
            source.split("fn webui_running", 1)[1].split("\n}\n", 1)[0],
        )
    )
    real = create_app(
        transport=httpx.MockTransport(lambda _: httpx.Response(200)),
        bind_hosts=["127.0.0.1"],
    ).openapi()["info"]
    served = smoke_info()

    assert {"title", "x-kollab-channel"} <= checked
    assert {key: served.get(key) for key in checked} == {
        key: real[key] for key in checked
    }


def test_the_linux_check_looks_for_the_window_title_the_app_sets():
    source = (REPO / "desktop/src-tauri/src/desktop.rs").read_text()
    script = (REPO / "scripts/check_desktop_package.py").read_text()
    pattern = re.search(r'"--name", "([^"]+)"', script).group(1)

    assert '"Kollab {} · {version}"' in source
    assert '{ "Nightly" } else { "Stable" }' in source
    assert re.search(pattern, "Kollab Stable · 1.2.3")
    assert not re.search(pattern, "Kollab")
