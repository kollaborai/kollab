"""The plugin staging helper runs isolated when the engine does (#3052)."""

import json
import sys
from types import SimpleNamespace

import pytest
from kollabor_engine import plugin_jobs


class _Proc:
    returncode = 0
    pid = 1

    async def communicate(self, _payload=None):
        return json.dumps({"ok": True, "result": {}, "preview": {}}).encode(), b""


async def _argv(monkeypatch, isolated: int) -> list[str]:
    seen: list[str] = []

    async def fake_exec(*argv, **_kw):
        seen.extend(argv)
        return _Proc()

    monkeypatch.setattr(sys, "flags", SimpleNamespace(isolated=isolated))
    monkeypatch.setattr(plugin_jobs.asyncio, "create_subprocess_exec", fake_exec)
    await plugin_jobs.PluginJobs._run_staging("https://example.invalid/p.git", plugin_jobs.Path("stage"))
    return seen


@pytest.mark.asyncio
async def test_isolated_engine_stages_isolated(monkeypatch):
    argv = await _argv(monkeypatch, 1)
    assert argv[1:3] == ["-I", "-B"]
    assert argv[-2:] == ["-m", "kollabor_engine.plugin_stage"]


@pytest.mark.asyncio
async def test_plain_engine_keeps_plain_helper(monkeypatch):
    argv = await _argv(monkeypatch, 0)
    assert "-I" not in argv
