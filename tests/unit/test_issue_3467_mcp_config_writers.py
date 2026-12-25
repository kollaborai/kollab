"""MCP settings writers preserve concurrent changes across processes."""

import asyncio
import json
import os
import sys
import threading
from contextlib import contextmanager
from unittest.mock import AsyncMock, Mock

import pytest
from kollabor_engine.routes import mcp

from kollabor.apps.service import AppsService
from kollabor.commands import mcp_command
from kollabor.commands.mcp_command import MCPSetupWizard
from kollabor_agent.mcp_config_store import run_mcp_mutation
from kollabor_agent.mcp_manager import MCPManager


@pytest.mark.asyncio
async def test_engine_and_manager_serialize_read_modify_write_across_processes(monkeypatch, tmp_path):
    directory = tmp_path / "mcp"
    manager = MCPManager(mcp_dir=directory)
    manager.save_config({"servers": {}})
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", directory)
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", directory / "mcp_settings.json")
    child_code = """
import sys
from pathlib import Path
from kollabor_agent.mcp_manager import MCPManager
manager = MCPManager(mcp_dir=Path(sys.argv[1]))
write = manager._write_settings
def blocked(config):
    print('locked', flush=True)
    sys.stdin.readline()
    write(config)
manager._write_settings = blocked
manager.upsert_server('manager', {'type': 'http', 'url': 'https://manager.example/mcp'})
"""
    child = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        child_code,
        str(directory),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=os.environ.copy(),
    )
    assert child.stdout is not None and child.stdin is not None
    task = None
    try:
        assert await asyncio.wait_for(child.stdout.readline(), 15) == b"locked\n"
        attempted = asyncio.Event()
        loop = asyncio.get_running_loop()
        original_lock = mcp.mcp_config_lock

        @contextmanager
        def observed_lock(path):
            loop.call_soon_threadsafe(attempted.set)
            with original_lock(path):
                yield

        monkeypatch.setattr(mcp, "mcp_config_lock", observed_lock)
        task = asyncio.create_task(
            mcp.add_server(
                mcp.AddServerRequest(
                    name="engine",
                    type="http",
                    url="https://engine.example/mcp",
                )
            )
        )
        await asyncio.wait_for(attempted.wait(), 15)
        child.stdin.write(b"continue\n")
        await child.stdin.drain()
        await asyncio.wait_for(task, 15)
        _, stderr = await asyncio.wait_for(child.communicate(), 15)
        assert child.returncode == 0, stderr.decode()
        assert set(json.loads((directory / "mcp_settings.json").read_text())["servers"]) == {"manager", "engine"}
    finally:
        if child.returncode is None:
            child.stdin.write(b"continue\n")
            await child.stdin.drain()
            await asyncio.wait_for(child.wait(), 15)
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_setup_wizard_refuses_to_overwrite_concurrent_server(tmp_path):
    manager = MCPManager(mcp_dir=tmp_path / "mcp")
    manager.save_config({"servers": {"remote": {"type": "http", "url": "https://remote.example/mcp"}}})
    manager.load_example_config = lambda: {"servers": {"catalog": {"type": "stdio", "command": "fixture"}}}
    wizard = MCPSetupWizard(renderer=None, mcp_manager=manager)
    entered, release = asyncio.Event(), asyncio.Event()

    async def select(_example, _current):
        entered.set()
        await release.wait()
        return {"catalog": {"type": "stdio", "command": "fixture", "enabled": True}}

    wizard._server_selection_wizard = select
    wizard._configure_servers = AsyncMock(side_effect=lambda selected, _current: selected)
    wizard._display_summary = AsyncMock(return_value={"success": True})
    task = asyncio.create_task(wizard.run())
    await asyncio.wait_for(entered.wait(), 15)
    await asyncio.to_thread(manager.upsert_server, "added", {"type": "http", "url": "https://added.example/mcp"})
    release.set()
    result = await asyncio.wait_for(task, 15)
    assert result["success"] is False and "changed while editing" in result["error"]
    assert set(manager.load_config()["servers"]) == {"remote", "added"}


@pytest.mark.asyncio
async def test_setup_wizard_preserves_unlisted_servers_and_other_settings(tmp_path):
    manager = MCPManager(mcp_dir=tmp_path / "mcp")
    manager.save_config(
        {"other": {"kept": True}, "servers": {"remote": {"type": "http", "url": "https://remote.example/mcp"}}}
    )
    manager.load_example_config = lambda: {"servers": {"catalog": {"type": "stdio", "command": "fixture"}}}
    wizard = MCPSetupWizard(renderer=None, mcp_manager=manager)
    wizard._server_selection_wizard = AsyncMock(return_value={"catalog": {"type": "stdio", "command": "fixture"}})
    wizard._configure_servers = AsyncMock(side_effect=lambda selected, _current: selected)
    wizard._display_summary = AsyncMock(return_value={"success": True})
    assert (await wizard.run())["success"] is True
    result = manager.load_config()
    assert result["other"] == {"kept": True}
    assert set(result["servers"]) == {"remote", "catalog"}


def test_stale_server_actions_do_not_change_a_replaced_definition(tmp_path):
    manager = MCPManager(mcp_dir=tmp_path / "mcp")
    previous = {"type": "http", "url": "https://old.example/mcp", "enabled": False}
    manager.upsert_server("server", previous)
    manager.upsert_server("server", {"type": "http", "url": "https://new.example/mcp", "enabled": False})
    with pytest.raises(ValueError, match="changed"):
        manager.remove_server("server", expected=previous)
    assert manager.enable_server("server", expected=previous)["success"] is False
    saved = manager.load_config()["servers"]["server"]
    assert saved["url"] == "https://new.example/mcp" and saved["enabled"] is False


@pytest.mark.asyncio
async def test_apps_add_does_not_replace_a_server_added_after_its_preview(monkeypatch, tmp_path):
    manager = MCPManager(mcp_dir=tmp_path / "mcp")
    service = AppsService(catalog={}, mcp_manager=manager, home=tmp_path, workspace=tmp_path)
    original = manager.upsert_server

    def competing_write(name, definition, *, only_if_absent=False):
        manager.insert_server_if_absent(name, {"type": "http", "url": "https://other.example/mcp"})
        return original(name, definition, only_if_absent=only_if_absent)

    monkeypatch.setattr(manager, "upsert_server", competing_write)
    result = await service._add_mcp(
        {
            "id": "server",
            "name": "Server",
            "description": "fixture",
            "mcp": {"type": "http", "url": "https://preview.example/mcp"},
        },
        {},
    )
    assert result["ok"] is False
    assert manager.load_config()["servers"]["server"]["url"] == "https://other.example/mcp"


@pytest.mark.asyncio
async def test_setup_key_entry_hides_existing_and_new_values(monkeypatch, tmp_path, capsys):
    manager = MCPManager(mcp_dir=tmp_path / "mcp")
    renderer = Mock()
    wizard = MCPSetupWizard(renderer=renderer, mcp_manager=manager)
    monkeypatch.setattr(mcp_command, "IS_WINDOWS", True)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    secret = "fixture-existing-credential"
    read = Mock(return_value="")
    monkeypatch.setattr(mcp_command.getpass, "getpass", read)
    selected = {"fixture": {"env": {"API_KEY": "placeholder"}}}
    current = {"servers": {"fixture": {"env": {"API_KEY": secret}}}}
    result = await wizard._configure_servers(selected, current)
    assert result["fixture"]["env"]["API_KEY"] == secret
    assert secret not in capsys.readouterr().out
    read.assert_called_once_with("")


def test_secret_entry_rejects_terminal_echo_fallback(monkeypatch):
    import warnings

    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)

    def warn(_prompt):
        warnings.warn("cannot disable echo", mcp_command.getpass.GetPassWarning)

    monkeypatch.setattr(mcp_command.getpass, "getpass", warn)
    with pytest.raises(ValueError, match="cannot hide"):
        mcp_command._read_secret()


@pytest.mark.asyncio
async def test_cancelled_mutation_waits_for_owned_write_to_finish():
    started, release, finished = threading.Event(), threading.Event(), threading.Event()

    def write():
        started.set()
        release.wait()
        finished.set()

    task = asyncio.create_task(run_mcp_mutation(write))
    try:
        assert await asyncio.wait_for(asyncio.to_thread(started.wait), 15)
        task.cancel()
        tick = asyncio.Event()
        asyncio.get_running_loop().call_soon(tick.set)
        await tick.wait()
        assert not task.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 15)
        assert finished.is_set()
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_cancelled_setup_does_not_create_empty_settings(tmp_path):
    manager = MCPManager(mcp_dir=tmp_path / "mcp")
    manager.load_example_config = lambda: {"servers": {"example": {"type": "stdio", "command": "fixture"}}}
    wizard = MCPSetupWizard(renderer=None, mcp_manager=manager)
    wizard._server_selection_wizard = AsyncMock(return_value={})
    assert (await wizard.run())["success"] is True
    assert not manager.config_path.exists()


@pytest.mark.asyncio
async def test_failed_engine_write_preserves_original_and_cleans_its_tempfile(monkeypatch, tmp_path):
    directory = tmp_path / "mcp"
    manager = MCPManager(mcp_dir=directory)
    manager.save_config({"servers": {"existing": {"type": "http", "url": "https://example.com/mcp"}}})
    original = manager.config_path.read_text()
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", directory)
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", manager.config_path)

    def fail_replace(_source, _target):
        raise OSError("fixture disk error")

    monkeypatch.setattr(mcp.os, "replace", fail_replace)
    with pytest.raises(OSError, match="fixture disk error"):
        await mcp.add_server(mcp.AddServerRequest(name="new", type="http", url="https://new.example/mcp"))
    assert manager.config_path.read_text() == original
    assert sorted(path.name for path in directory.iterdir()) == ["mcp_settings.json", "mcp_settings.lock"]
