"""Replacing a plugin secret requires explicit confirmation (#2357)."""

import io
import json

import pytest

from kollabor_ai.profile_manager import _keyring_get
from kollabor_plugins.cli import main
from kollabor_plugins.packages import files_sha256


def test_existing_secret_requires_replace_flag(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    home = tmp_path / ".kollab"
    root = home / "plugins" / "demo"
    root.mkdir(parents=True)
    (root / "kollab-plugin.json").write_text(json.dumps({"id": "demo"}))
    record = {
        "enabled": True,
        "enabled_path": "/bin",
        "granted": ["secret:DEMO_TOKEN"],
        "files_sha256": files_sha256(root),
    }
    (home / "plugins.json").write_text(json.dumps({"plugins": {"demo": record}, "dev": {}}))

    monkeypatch.setattr("sys.stdin", io.StringIO("first\n"))
    assert main(["secret", "demo", "DEMO_TOKEN"]) == 0
    monkeypatch.setattr("sys.stdin", io.StringIO("second\n"))
    with pytest.raises(ValueError, match="--replace"):
        main(["secret", "demo", "DEMO_TOKEN"])
    assert _keyring_get("\x1fplugin:demo:DEMO_TOKEN") == "first"

    monkeypatch.setattr("sys.stdin", io.StringIO("second\n"))
    assert main(["secret", "demo", "DEMO_TOKEN", "--replace"]) == 0
    assert _keyring_get("\x1fplugin:demo:DEMO_TOKEN") == "second"
