"""A service whose secret cannot be read says so instead of staying at starting (#2352)."""

import json
import sys

import pytest
from kollabor_plugins.packages import files_sha256
from kollabor_plugins.services import run_service


def test_missing_secret_records_an_error_state(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    home = tmp_path / ".kollab"
    root = home / "plugins" / "demo"
    root.mkdir(parents=True)
    manifest = {"services": {"worker": {"command": [sys.executable, "-c", "pass"], "secrets": ["MISSING_TOKEN"]}}}
    (root / "kollab-plugin.json").write_text(json.dumps(manifest))
    record = {"enabled": True, "enabled_path": "/bin", "granted": ["secret:MISSING_TOKEN"],
              "files_sha256": files_sha256(root)}
    (home / "plugins.json").write_text(json.dumps({"plugins": {"demo": record}, "dev": {}}))
    with pytest.raises(ValueError):
        run_service("demo", "worker", "abcdef")
    state = json.loads((home / "plugin-data/demo/run/worker.state").read_text())
    assert state["status"] == "error"
    assert "MISSING_TOKEN" in state["error"]
