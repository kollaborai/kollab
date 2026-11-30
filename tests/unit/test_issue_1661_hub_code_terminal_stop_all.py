"""Issue #1661: a code terminal remains an operator shell for Hub stop-all."""

import asyncio
import json
import os
import time
from unittest.mock import AsyncMock

import pytest

from kollabor.cli import _handle_cli_hub


def test_code_terminal_can_stop_all_when_its_host_daemon_is_an_ancestor(
    tmp_path, monkeypatch
):
    from kollabor_config import config_utils
    from plugins.hub import presence
    from plugins.hub.network_halt import TOOL_SHELL_VARS

    presence_dir = tmp_path / "hub" / "presence"
    presence_dir.mkdir(parents=True)
    (presence_dir / "helper.json").write_text(
        json.dumps({
            "identity": "helper",
            "agent_id": "helper-id",
            "pid": os.getpid(),
            "last_heartbeat": time.time(),
            "socket_path": str(presence_dir / "helper.sock"),
        })
    )
    monkeypatch.setattr(config_utils, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(config_utils, "IS_WINDOWS", False)
    monkeypatch.setattr(presence, "all_presence_dirs", lambda **_kwargs: [presence_dir])
    monkeypatch.setattr("kollabor.cli._current_process_and_ancestors", lambda: {os.getpid()})
    monkeypatch.setattr(
        "kollabor.cli._cli_has_code_terminal_supervisor_ancestor", lambda: True,
        raising=False,
    )
    stop = AsyncMock(return_value=(True, "stopped"))
    monkeypatch.setattr("kollabor.cli.stop_agent_record", stop)
    monkeypatch.setattr(presence, "get_presence_dir", lambda: presence_dir)
    for variable in TOOL_SHELL_VARS:
        monkeypatch.delenv(variable, raising=False)

    asyncio.run(_handle_cli_hub(["stop", "all"]))

    stop.assert_awaited_once()
