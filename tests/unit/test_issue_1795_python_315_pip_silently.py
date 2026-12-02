"""Regression coverage for pip silently keeping an older Kollab release."""

import platform
import subprocess
from pathlib import Path


def test_auto_update_reports_when_known_newer_release_stays_uninstalled(tmp_path, monkeypatch):
    import kollabor.updates.auto_update as auto_update

    monkeypatch.setattr(auto_update, "_install_method", lambda: "pip")
    monkeypatch.setattr(auto_update, "_dist_install_dir", lambda: Path("/venv/site-packages"))
    monkeypatch.setattr(auto_update, "_user_site_dir", lambda: None)
    monkeypatch.setattr(
        auto_update,
        "_run_cmd",
        lambda *args: subprocess.CompletedProcess(args, 0, "Successfully installed kollab-0.15.6\n", ""),
    )
    versions = iter(("0.15.6", "0.15.6"))
    monkeypatch.setattr(auto_update, "_installed_version", lambda: next(versions))

    result = auto_update.run_auto_update(repo_root=tmp_path, latest_version="0.24.0")

    assert result.success is False
    assert result.changed is False
    assert "v0.24.0 is available" in result.message
    assert "v0.15.6 remains installed" in result.message
    assert f"Python {platform.python_version()}" in result.message
