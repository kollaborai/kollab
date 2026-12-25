"""The engine and its session daemons use the same runtime namespace."""

import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from kollabor_engine import __main__ as engine_main
from kollabor_engine import daemon_pool


def test_source_engine_selects_dev_runtime_channel(monkeypatch):
    monkeypatch.delenv("KOLLAB_RUNTIME_CHANNEL", raising=False)
    prepare = patch("kollabor_config.config_utils.prepare_runtime_environment")

    with prepare as prepare_runtime_environment:
        engine_main._prepare_runtime_namespace()

    assert os.environ["KOLLAB_RUNTIME_CHANNEL"] == "dev"
    prepare_runtime_environment.assert_called_once_with()


@pytest.mark.asyncio
async def test_spawned_session_daemon_inherits_engine_runtime_channel(monkeypatch):
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "dev")
    pool = daemon_pool.DaemonPool()
    handle = SimpleNamespace(connect=AsyncMock(), identity="web-runtime")

    with (
        patch.object(daemon_pool.subprocess, "Popen", return_value=SimpleNamespace()) as popen,
        patch.object(daemon_pool, "DaemonHandle", return_value=handle),
        patch.object(pool, "_await_socket", AsyncMock(return_value="/tmp/k.sock")),
    ):
        await pool.spawn("sess_runtime", workspace="/tmp")

    assert popen.call_args.kwargs["env"]["KOLLAB_RUNTIME_CHANNEL"] == "dev"


def test_engine_tests_start_with_the_stable_runtime_channel():
    assert os.environ["KOLLAB_RUNTIME_CHANNEL"] == "stable"
