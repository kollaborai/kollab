"""The picker reports the shared resolver's status, not a connection probe."""
from unittest.mock import AsyncMock, Mock

import pytest
from kollabor_engine.routes import profiles

from kollabor.llm import acp_discovery, executable_resolution


@pytest.mark.asyncio
async def test_availability_returns_the_resolver_snapshot(monkeypatch):
    statuses = {"claude-code": "missing", "codex-cli": "available", "opencode": "unknown"}
    inspect = AsyncMock(return_value=statuses)
    monkeypatch.setattr(acp_discovery, "harness_availability", inspect, raising=False)

    assert await profiles.acp_availability() == {"harnesses": statuses}
    inspect.assert_awaited_once_with()


@pytest.mark.asyncio
async def test_resolver_failure_is_not_reported_as_missing(monkeypatch):
    inspect = AsyncMock(side_effect=RuntimeError("unavailable"))
    monkeypatch.setattr(acp_discovery, "harness_availability", inspect, raising=False)

    with pytest.raises(RuntimeError, match="unavailable"):
        await profiles.acp_availability()


@pytest.mark.asyncio
async def test_successful_install_invalidates_executable_resolution(monkeypatch):
    install = Mock(return_value={"success": True, "message": "Adapter installed."})
    invalidate = Mock()
    monkeypatch.setattr(profiles, "_run_acp_install", install, raising=False)
    monkeypatch.setattr(executable_resolution, "invalidate", invalidate)

    result = await profiles.install_acp_adapter(profiles.AcpInstallRequest(adapter="codex-cli"))

    assert result == {"success": True, "message": "Adapter installed."}
    install.assert_called_once_with("codex-cli")
    invalidate.assert_called_once_with()
