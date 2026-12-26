import asyncio
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from kollabor_engine import media_store
from kollabor_engine.routes import artifacts, mcp, media, plugins, prompts


async def _assert_canary_runs_during(operation):
    canary_ran = False

    def canary():
        nonlocal canary_ran
        canary_ran = True

    asyncio.get_running_loop().call_soon(canary)
    result = await operation
    assert canary_ran
    return result


@pytest.mark.asyncio
async def test_read_artifact_does_not_block_event_loop(tmp_path, monkeypatch):
    path = tmp_path / "artifact.output"
    path.write_bytes(b"artifact")
    original_read_bytes = Path.read_bytes
    original_stat = Path.stat

    def slow_read_bytes(self):
        if self == path:
            time.sleep(0.08)
        return original_read_bytes(self)

    def slow_stat(self, *args, **kwargs):
        if self == path:
            time.sleep(0.08)
        return original_stat(self, *args, **kwargs)

    monkeypatch.setattr(artifacts, "_artifact_path", lambda *_: path)
    monkeypatch.setattr(Path, "read_bytes", slow_read_bytes)
    monkeypatch.setattr(Path, "stat", slow_stat)

    result = await _assert_canary_runs_during(
        artifacts.read_artifact("session", path.name)
    )
    assert result == {
        "session_id": "session",
        "ref": path.name,
        "truncated": False,
        "content": "artifact",
    }


@pytest.mark.asyncio
async def test_list_artifacts_does_not_block_event_loop(tmp_path, monkeypatch):
    output = tmp_path / "result.output"
    output.write_text("result")
    original_glob = Path.glob

    def slow_glob(self, pattern):
        if self == tmp_path:
            time.sleep(0.08)
        return original_glob(self, pattern)

    monkeypatch.setattr(artifacts, "_artifact_roots", lambda _: (tmp_path,))
    monkeypatch.setattr(Path, "glob", slow_glob)

    result = await _assert_canary_runs_during(artifacts.list_artifacts("session"))
    assert result["artifacts"][0]["ref"] == "result.output"


@pytest.mark.asyncio
async def test_get_media_does_not_block_event_loop(monkeypatch, tmp_path):
    ref = "20261208-123456-abcd"
    media_path = tmp_path / "media" / "session" / f"{ref}.png"
    media_path.parent.mkdir(parents=True)
    media_path.touch()

    def slow_open_media(*_args, **_kwargs):
        time.sleep(0.08)
        return b"image", "image/png"

    monkeypatch.setattr(media_store, "open_media", slow_open_media)
    monkeypatch.setattr(media, "_media_dirs", lambda: [tmp_path])

    response = await _assert_canary_runs_during(
        media.get_media(ref)
    )
    assert response.body == b"image"
    assert response.media_type == "image/png"


@pytest.mark.asyncio
async def test_list_media_does_not_block_event_loop(monkeypatch, tmp_path):
    def slow_list_for(*_args):
        time.sleep(0.08)
        return [{"ref": "image", "ts": 1}]

    monkeypatch.setattr(media, "session_scopes", lambda *_: [(tmp_path, "session")])
    monkeypatch.setattr(media_store, "list_for", slow_list_for)
    monkeypatch.setattr(
        "kollabor_engine.server.get_session_registry", lambda: {"session": None}
    )

    result = await _assert_canary_runs_during(media.list_media("session"))
    assert result["media"] == [{"ref": "image", "ts": 1}]


@pytest.mark.asyncio
async def test_plugin_engine_load_does_not_block_event_loop(monkeypatch, tmp_path):
    plugin_file = tmp_path / "engine.py"
    plugin_file.write_text(
        "from fastapi import APIRouter\n"
        "def create(context):\n"
        "    return APIRouter()\n"
    )
    original_read_bytes = Path.read_bytes

    def slow_read_bytes(self):
        if self == plugin_file:
            time.sleep(0.08)
        return original_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", slow_read_bytes)
    dispatcher = plugins.PluginDispatcher(plugins.PluginEventHub(), plugins.PluginTokenStore())
    context = SimpleNamespace(root=tmp_path)

    loaded = await _assert_canary_runs_during(
        dispatcher._load(context, "revision", "engine.py:create")
    )
    await dispatcher._close(loaded)


@pytest.mark.asyncio
async def test_get_library_section_does_not_block_event_loop(monkeypatch, tmp_path):
    section_file = tmp_path / "section.md"
    section_file.write_text("prompt text")
    original_read_text = Path.read_text

    def slow_read_text(self, *args, **kwargs):
        if self == section_file:
            time.sleep(0.08)
        return original_read_text(self, *args, **kwargs)

    section = SimpleNamespace(source_path=str(section_file))
    walker = object()
    monkeypatch.setattr(prompts, "library_store", lambda: SimpleNamespace(get_override=lambda *_: None))
    monkeypatch.setattr(prompts, "_defaults_section", lambda *_: section)
    monkeypatch.setattr(prompts, "get_walker", lambda: walker)
    monkeypatch.setattr(prompts, "count_tokens", lambda content: len(content.split()))
    monkeypatch.setattr(Path, "read_text", slow_read_text)

    result = await _assert_canary_runs_during(
        prompts.get_library_section(prompts.DEFAULTS_LIBRARY, "section")
    )
    assert result["content"] == "prompt text"
    assert result["tokens"] == 2


@pytest.mark.asyncio
async def test_list_mcp_servers_does_not_block_event_loop(monkeypatch):
    def slow_load_config():
        time.sleep(0.08)
        return {"servers": {"local": {"enabled": True}}}

    monkeypatch.setattr(mcp, "_load_mcp_config", slow_load_config)

    result = await _assert_canary_runs_during(mcp.list_servers())
    assert set(result["servers"]) == {"local"}
    assert result["servers"]["local"]["enabled"] is True


@pytest.mark.asyncio
async def test_plugin_vendor_scan_does_not_block_event_loop(monkeypatch, tmp_path):
    import threading

    from kollabor_plugins import registry

    loop = asyncio.get_running_loop()
    canary_ran = threading.Event()

    def slow_vendor_scan(_root):
        loop.call_soon_threadsafe(canary_ran.set)
        time.sleep(0.08)
        assert canary_ran.is_set()
        return None, set()

    monkeypatch.setattr(registry, "_prepare_vendor", slow_vendor_scan)
    plugin_file = tmp_path / "engine.py"
    plugin_file.write_text(
        "from fastapi import APIRouter\n"
        "def create(context):\n"
        "    return APIRouter()\n"
    )
    dispatcher = plugins.PluginDispatcher(
        plugins.PluginEventHub(), plugins.PluginTokenStore()
    )

    loaded = await dispatcher._load(
        SimpleNamespace(root=tmp_path), "revision", "engine.py:create"
    )
    await dispatcher._close(loaded)
