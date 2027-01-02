"""The web UI lists the plugins again for every plugin file it serves, so listing them must not start git."""

import json
import traceback

from kollabor import build_info
from kollabor_plugins import registry


def test_listing_the_plugins_starts_no_git_process(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    root = tmp_path / "bundles" / "create-plugin"
    (root / "web/dist").mkdir(parents=True)
    (root / "web/dist/index.js").write_text("export default function setup() {}")
    (root / "engine.py").write_text("def make_router(ctx): ...\n")
    (root / "kollab-plugin.json").write_text(json.dumps({
        "format": 1, "id": "create-plugin", "builtin": True, "name": "Create Plugin",
        "description": "Synthetic", "version": "0.0.1", "kollab": ">=0.0.1",
        "engine": "engine.py:make_router", "uses": ["agents"], "web": {"entry": "web/dist/index.js"},
    }))
    monkeypatch.setattr(registry, "_bundled_plugins_dir", lambda: root.parent)
    registry.plugin_entries()  # the first listing reads the bundle once and remembers it
    started = []

    def counted(_root, *arguments):
        callers = [frame.name for frame in traceback.extract_stack() if "kollabor_plugins" in frame.filename]
        started.append(f"git {' '.join(arguments)} from {callers[-1]}")

    monkeypatch.setattr(build_info, "_git_output", counted)
    assert "create-plugin" in {entry["id"] for entry in registry.plugin_entries()}
    assert started == []
