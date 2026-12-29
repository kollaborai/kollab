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


def test_upgrade_command_passes_newer_cached_release_to_updater(monkeypatch):
    from types import SimpleNamespace

    import kollabor.commands.system_commands.handlers.system as system_module
    import kollabor.updates as updates
    from kollabor.commands.system_commands.handlers.system import SystemCommandHandler

    config = SimpleNamespace(
        get=lambda key, default=None: {
            "kollabor.updates.cached_latest_version": "0.24.0",
            "kollabor.updates.cached_include_prereleases": False,
            "kollabor.updates.include_prereleases": False,
        }.get(key, default)
    )
    handler = SimpleNamespace(
        logger=system_module.logging.getLogger("test"),
        event_bus=SimpleNamespace(get_service=lambda name: None),
        _get_mode_config_service=lambda: config,
    )
    received = []

    def failed_upgrade(*, latest_version):
        received.append(latest_version)
        return updates.AutoUpdateResult(
            False,
            "Kollab v0.24.0 is available, but v0.15.6 remains installed.",
            "pip",
            changed=False,
        )

    monkeypatch.setattr(updates, "run_auto_update", failed_upgrade)

    import asyncio

    result = asyncio.run(SystemCommandHandler.handle_upgrade(handler, None))

    assert received == ["0.24.0"]
    assert result.success is False
    assert "v0.24.0 is available" in result.message


def test_upgrade_command_uses_stable_cache_for_package_with_prerelease_preference(
    monkeypatch,
):
    from types import SimpleNamespace

    import kollabor.commands.system_commands.handlers.system as system_module
    import kollabor.updates as updates
    import kollabor.updates.auto_update as auto_update
    from kollabor.commands.system_commands.handlers.system import SystemCommandHandler

    monkeypatch.setattr(auto_update, "running_binary", lambda: None)
    monkeypatch.setattr(auto_update, "app_launcher", lambda: None)
    config = SimpleNamespace(
        get=lambda key, default=None: {
            "kollabor.updates.cached_latest_version": "0.24.0",
            "kollabor.updates.cached_include_prereleases": False,
            "kollabor.updates.include_prereleases": True,
        }.get(key, default)
    )
    handler = SimpleNamespace(
        logger=system_module.logging.getLogger("test"),
        event_bus=SimpleNamespace(get_service=lambda name: None),
        _get_mode_config_service=lambda: config,
    )
    received = []

    def failed_upgrade(**kwargs):
        received.append(kwargs.get("latest_version"))
        return updates.AutoUpdateResult(
            False,
            "Kollab v0.24.0 is available, but v0.15.6 remains installed.",
            "pip",
            changed=False,
        )

    monkeypatch.setattr(updates, "run_auto_update", failed_upgrade)

    import asyncio

    result = asyncio.run(SystemCommandHandler.handle_upgrade(handler, None))

    assert received == ["0.24.0"]
    assert result.success is False
    assert "v0.24.0 is available" in result.message
