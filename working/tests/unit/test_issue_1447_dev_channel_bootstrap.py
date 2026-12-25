"""Source and nightly launches bootstrap isolated runtime paths (#1447)."""

import os
import sys
from pathlib import Path


def test_source_cli_selects_dev_and_prepares_isolated_tool_roots(
    tmp_path, monkeypatch
):
    import kollabor_cli_main
    from kollabor import service
    from plugins.hub import halt_runtime

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(kollabor_cli_main, "package_dir", Path(__file__).resolve().parents[2])
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("KOLLAB_RUNTIME_CHANNEL", raising=False)
    monkeypatch.delenv("KOLLAB_RUNTIME_ENV_PREPARED", raising=False)
    seen = {}

    monkeypatch.setattr(halt_runtime, "capture_entry", lambda: None)
    monkeypatch.setattr(halt_runtime, "boot_check", lambda: None)

    def service_main(_args):
        seen.update(os.environ)
        return 0

    monkeypatch.setattr(service, "main", service_main)
    monkeypatch.setattr(sys, "argv", ["kollab", "service", "status"])

    assert kollabor_cli_main.cli_main() == 0
    dev_home = home / ".kollab-dev"
    assert seen["KOLLAB_RUNTIME_CHANNEL"] == "dev"
    assert seen["HOME"] == str(dev_home)
    assert seen["XDG_CONFIG_HOME"] == str(dev_home / ".config")
    assert seen["XDG_DATA_HOME"] == str(dev_home / ".local/share")
    assert seen["XDG_CACHE_HOME"] == str(dev_home / ".cache")
    assert seen["XDG_STATE_HOME"] == str(dev_home / ".local/state")
    assert seen["HF_HOME"] == str(dev_home / ".cache/huggingface")
    assert seen["CODEX_HOME"] == str(dev_home / ".codex")
    assert seen["CLAUDE_CONFIG_DIR"] == str(dev_home / ".claude")


def test_nightly_version_selects_dev_channel(monkeypatch, tmp_path):
    import kollabor.version
    import kollabor_cli_main

    monkeypatch.setattr(kollabor_cli_main, "package_dir", tmp_path / "artifact")
    monkeypatch.setattr(kollabor.version, "get_kollabor_version", lambda: "1.2.3.dev20261211")
    assert kollabor_cli_main._should_use_dev_runtime()

    monkeypatch.setattr(kollabor.version, "get_kollabor_version", lambda: "1.2.3")
    assert not kollabor_cli_main._should_use_dev_runtime()
