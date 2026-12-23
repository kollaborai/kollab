"""The packaged-desktop smoke tests serve a stand-in web UI the desktop app must accept as its own."""

import http.server
import json
import re
import threading
import urllib.request
from pathlib import Path

import httpx
from kollabor_webui.server import create_app

from scripts.check_desktop_package import SmokeUI, package_channel, smoke_port, window_title_pattern

REPO = Path(__file__).resolve().parents[2]


def smoke_info() -> dict:
    SmokeUI.channel = "stable"
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), SmokeUI) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{server.server_address[1]}/openapi.json"
            with urllib.request.urlopen(url, timeout=5) as reply:
                return json.loads(reply.read())["info"]
        finally:
            server.shutdown()


def test_package_filenames_select_the_matching_smoke_port():
    packages = (
        ("Kollab_1.2.3_amd64.AppImage", "stable"),
        ("Kollab_1.2.4.dev202612010900_amd64.AppImage", "nightly"),
        ("kollab-desktop-windows-x86_64-1.2.3-setup.exe", "stable"),
        ("kollab-desktop-windows-x86_64-1.2.4-dev.202612010900-setup.exe", "nightly"),
    )
    for name, expected in packages:
        channel = package_channel(Path(name))
        assert channel == expected
        assert smoke_port(channel) == (8081 if expected == "nightly" else 0)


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

    assert '"Kollab {} · {version}"' in source
    assert '{ "Nightly" } else { "Stable" }' in source
    assert "window_title_pattern(channel)" in script
    assert re.search(window_title_pattern("stable"), "Kollab Stable · 1.2.3")
    assert re.search(window_title_pattern("nightly"), "Kollab Nightly · 1.2.4.dev202612010900")
    assert not re.search(window_title_pattern("nightly"), "Kollab Stable · 1.2.3")
