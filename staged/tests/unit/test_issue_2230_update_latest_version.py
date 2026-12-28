"""Startup update attempts retain the version check's known latest release."""

import asyncio
from types import SimpleNamespace

import pytest

import kollabor.application as application_module
import kollabor.updates as updates
import kollabor.updates.auto_update as auto_update
from kollabor.application import TerminalLLMChat
from kollabor.updates.version_check_service import ReleaseInfo


class _Config:
    def get(self, key, default=None):
        return {"kollabor.updates.auto_update_enabled": True}.get(key, default)


class _MessageCoordinator:
    def __init__(self):
        self.messages = []

    def display_raw_text(self, message):
        self.messages.append(message)


def _release(version="9.9.9"):
    return ReleaseInfo(
        version=version,
        tag_name=f"v{version}",
        name=f"Version {version}",
        url=f"https://github.com/kollaborai/kollab/releases/tag/v{version}",
        is_prerelease=False,
    )


@pytest.mark.asyncio
async def test_in_app_startup_passes_known_release_to_auto_update(monkeypatch):
    app = object.__new__(TerminalLLMChat)
    app.args = SimpleNamespace(detached=False)
    app.config = _Config()
    app.version_check_service = SimpleNamespace(
        initialize=lambda: asyncio.sleep(0),
        check_for_updates=lambda: asyncio.sleep(0, result=_release()),
    )
    app.renderer = SimpleNamespace(message_coordinator=_MessageCoordinator())
    received = []

    def no_change(*, latest_version):
        received.append(latest_version)
        return updates.AutoUpdateResult(
            False,
            f"Kollab v{latest_version} is available, but v0.24.0 remains installed.",
            "pip",
            changed=False,
        )

    monkeypatch.setattr(application_module, "run_auto_update", no_change)

    await app._check_for_updates()

    assert received == ["9.9.9"]
    output = "\n".join(app.renderer.message_coordinator.messages)
    assert "v9.9.9 is available (current: v" in output
    assert "v0.24.0 remains installed" in output
    assert "already up to date" not in output


def test_prelaunch_auto_update_passes_known_release(monkeypatch):
    import kollabor.binary
    import kollabor.cli as cli
    import kollabor_config

    class _Stdout:
        def isatty(self):
            return True

        def write(self, value):
            return len(value)

        def flush(self):
            pass

    monkeypatch.setattr(cli.sys, "argv", ["kollab"])
    monkeypatch.setattr(cli.sys, "stdout", _Stdout())
    monkeypatch.setattr(cli, "_interactive_app_launch", lambda args: True)
    monkeypatch.setattr(cli, "_newer_release_version", lambda config: None)
    monkeypatch.setattr(kollabor_config, "ConfigService", lambda *a, **kw: _Config())

    async def latest(config):
        return "9.9.9"

    monkeypatch.setattr(cli, "_newer_release_version", latest)
    monkeypatch.setattr(kollabor.binary, "kollab_argv", lambda: ["/opt/kollab"])
    received = []

    def no_change(*, latest_version):
        received.append(latest_version)
        return updates.AutoUpdateResult(
            False,
            f"Kollab v{latest_version} is available, but v0.24.0 remains installed.",
            "pip",
            changed=False,
        )

    monkeypatch.setattr(updates, "run_auto_update", no_change)

    cli._update_before_launch()

    assert received == ["9.9.9"]


def test_binary_no_change_does_not_claim_up_to_date_when_known_release_is_newer(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(auto_update, "running_binary", lambda: tmp_path / "kollab")
    monkeypatch.setattr(auto_update, "_installed_version", lambda: "0.24.0")
    monkeypatch.setattr(auto_update, "platform_name", lambda: "test-platform")
    monkeypatch.setattr(
        auto_update, "_release_to_install", lambda: {"tag_name": "v0.24.0", "assets": []}
    )

    result = auto_update.run_auto_update(latest_version="0.26.4")

    assert "already up to date" not in result.message.lower(), result.message
    assert result.success is False
    assert "v0.26.4 is available" in result.message
    assert "v0.24.0 remains installed" in result.message
