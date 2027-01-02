"""Explicitly empty attach targets must not start a normal session."""

import pytest

from kollabor import acp_server
from kollabor.cli import parse_arguments


@pytest.mark.parametrize("argv", [["--attach", ""], ["--attach="]])
def test_cli_rejects_empty_attach(argv, capsys):
    with pytest.raises(SystemExit) as exc:
        parse_arguments(plugin_classes=[], argv=argv)
    assert exc.value.code == 2
    assert "--attach" in capsys.readouterr().err


def test_cli_accepts_absent_and_nonempty_attach():
    assert parse_arguments(plugin_classes=[], argv=[]).attach is None
    for target in ("lapis", "lapis@devbox", "é" * 200):
        assert parse_arguments(plugin_classes=[], argv=["--attach", target]).attach == target


@pytest.mark.parametrize("argv", [["--attach", ""], ["--attach="]])
def test_acp_rejects_empty_attach_before_startup(argv, capsys, monkeypatch):
    def unexpected_start():
        pytest.fail("ACP startup must not run for an empty attach target")

    monkeypatch.setattr(acp_server, "isolated_stdout", unexpected_start)
    with pytest.raises(SystemExit) as exc:
        acp_server.main(argv)
    assert exc.value.code == 2
    assert "--attach" in capsys.readouterr().err
