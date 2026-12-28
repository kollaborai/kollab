"""Source startup updates report when a newer release remains uninstalled."""

from pathlib import Path

import kollabor.updates.auto_update as updater
from kollabor.updates.git_update import UpdateResult


def test_unchanged_source_checkout_does_not_report_up_to_date(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(updater, "app_launcher", lambda: None)
    monkeypatch.setattr(updater, "running_binary", lambda: None)
    monkeypatch.setattr(updater, "_looks_like_source_checkout", lambda root: True)
    monkeypatch.setattr(updater, "_installed_version", lambda: "0.24.0")
    monkeypatch.setattr(
        updater,
        "run_source_update",
        lambda repo_root: UpdateResult(
            True, "Kollab is already up to date on main (abc123).", changed=False
        ),
    )

    result = updater.run_auto_update(repo_root=tmp_path, latest_version="0.26.4")

    assert result.success is False
    assert result.changed is False
    assert "v0.26.4 is available" in result.message
    assert "v0.24.0 remains installed" in result.message
    assert "already up to date" not in result.message.lower()
