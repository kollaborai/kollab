"""Exercise port selection with real listeners and controlled child exits."""

import asyncio
import socket
import subprocess
from unittest.mock import Mock

import pytest

from kollabor import cli


def test_busy_port_is_skipped_unless_fixed():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        assert cli._webui_port_candidates(port, fixed=True) == []
        assert port not in cli._webui_port_candidates(port, fixed=False, tries=1)
    assert cli._webui_port_candidates(port, fixed=True) == [port]


@pytest.mark.parametrize(("channel", "first"), [("stable", 8080), ("nightly", 8081)])
@pytest.mark.parametrize("exit_code", [0, 75, 1])
def test_launcher_retries_only_a_lost_bind(monkeypatch, channel, first, exit_code):
    monkeypatch.delenv("KOLLAB_WEBUI_PORT", raising=False)
    monkeypatch.setenv("KOLLAB_DESKTOP_CHANNEL", channel)
    monkeypatch.setattr(
        "urllib.request.urlopen", Mock(side_effect=ConnectionRefusedError)
    )
    monkeypatch.setattr(cli, "_pick_engine_port", lambda *a, **k: (7433, True))
    monkeypatch.setattr(cli, "_terminate_child", lambda *a: None)

    def available(port, *, fixed):
        assert port == first and not fixed
        return [first + 2, first + 3]

    monkeypatch.setattr(cli, "_webui_port_candidates", available)
    launched = []

    def spawn(*args, env, **kwargs):
        launched.append(int(env["KOLLAB_WEBUI_PORT"]))
        child = Mock()
        child.poll.return_value = exit_code if len(launched) == 1 else 0
        return child

    monkeypatch.setattr(subprocess, "Popen", spawn)
    if exit_code == 1:
        with pytest.raises(SystemExit) as exc:
            asyncio.run(cli._handle_cli_web_ui())
        assert exc.value.code == 1
    else:
        asyncio.run(cli._handle_cli_web_ui())
    assert launched == ([first + 2, first + 3] if exit_code == 75 else [first + 2])
