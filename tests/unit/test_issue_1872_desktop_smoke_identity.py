"""Packaged desktop smoke checks follow the package's release channel (#1872)."""

import http.server
import json
import threading
import urllib.request
from pathlib import Path

from scripts.check_desktop_package import SmokeUI


def smoke_info() -> dict:
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), SmokeUI) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{server.server_address[1]}/openapi.json"
            with urllib.request.urlopen(url, timeout=5) as reply:
                return json.loads(reply.read())["info"]
        finally:
            server.shutdown()


def test_shared_stand_in_matches_package_channel():
    packages = (
        (Path("Kollab_1.2.3_amd64.AppImage"), "stable"),
        (Path("Kollab_1.2.4.dev202612010900_amd64.AppImage"), "nightly"),
        (Path("kollab-desktop-windows-x86_64-1.2.3-setup.exe"), "stable"),
        (Path("kollab-desktop-windows-x86_64-1.2.4-dev.202612010900-setup.exe"), "nightly"),
    )
    for package, expected in packages:
        info = smoke_info()
        assert info["x-kollab-channel"] == expected, package.name
