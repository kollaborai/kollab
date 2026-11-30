"""Issue #1661: tool-shell markers override the code-terminal boundary."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from kollabor import cli
from kollabor.cli import _handle_cli_hub


def test_tool_shell_is_refused_even_below_code_terminal_supervisor(
    tmp_path, capsys, monkeypatch
):
    monkeypatch.setattr(cli, "_cli_has_code_terminal_supervisor_ancestor", lambda: True)
    monkeypatch.setattr("plugins.hub.presence.get_presence_dir", lambda: tmp_path)
    monkeypatch.setenv("KOLLAB_TOOL_SHELL", "1")
    monkeypatch.delenv("KOLLAB_AGENT_PID", raising=False)
    stop = AsyncMock(return_value=(True, "stopped"))
    monkeypatch.setattr(cli, "stop_agent_record", stop)

    with pytest.raises(SystemExit) as exc:
        asyncio.run(_handle_cli_hub(["stop", "all"]))

    assert exc.value.code == 2
    assert "agent-context" in capsys.readouterr().err
    stop.assert_not_awaited()
