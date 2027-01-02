"""Catalog discovery uses the configured Codex context (#3885)."""
from __future__ import annotations

import json
import sys
from types import SimpleNamespace

import pytest

from kollabor.llm import acp_discovery
from kollabor.llm.acp_bridge import ACPProfile


@pytest.fixture(autouse=True)
def _allow_loaded_test_hosts(monkeypatch):
    from kollabor.llm import codex_catalog

    monkeypatch.setattr(acp_discovery, "_RESOLVE_TIMEOUT_SECONDS", 60.0)
    monkeypatch.setattr(acp_discovery, "_CONTEXT_CHECK_TIMEOUT_SECONDS", 60.0)
    monkeypatch.setattr(codex_catalog, "_TIMEOUT", 60.0)


@pytest.mark.asyncio
@pytest.mark.parametrize("config_text", [None, "", "# comment only\n", "hide_agent_reasoning = true\n"])
async def test_nine_models_use_one_native_catalog_without_switches(monkeypatch, tmp_path, config_text):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("SHELL", "/usr/bin/false")
    if config_text is not None:
        config = tmp_path / ".codex/config.toml"
        config.parent.mkdir()
        config.write_text(config_text)
    models = [f"model-{index}" for index in range(9)]
    efforts = {name: (["low", "high"] if index % 2 else ["medium"]) for index, name in enumerate(models)}
    package = tmp_path / "node_modules/@agentclientprotocol/codex-acp"
    package.mkdir(parents=True)
    adapter = package / "adapter"
    adapter.write_text("#!/bin/sh\nexit 0\n")
    adapter.chmod(0o755)
    (package / "package.json").write_text(json.dumps({
        "name": "@agentclientprotocol/codex-acp", "version": "2.5.0", "bin": {"codex-acp": "adapter"},
    }))
    log = tmp_path / "catalog.jsonl"
    cli = tmp_path / "codex"
    layers = ([{"name": {"type": "user", "file": str(tmp_path / ".codex/config.toml"), "profile": None},
                "version": "fixture", "config": {}}] if config_text is not None else [])
    cli.write_text(f'''#!{sys.executable}
import json, os, sys
with open(os.environ["FIXTURE_LOG"], "a") as f: f.write("start\\n")
for line in sys.stdin:
    request = json.loads(line)
    with open(os.environ["FIXTURE_LOG"], "a") as f: f.write(request.get("method", "") + "\\n")
    if "id" not in request: continue
    method = request.get("method")
    if method == "initialize": result = {{"userAgent": "fixture"}}
    elif method == "configRequirements/read": result = {{"requirements": None}}
    elif method == "config/read": result = {{"config": {{}}, "layers": {layers!r}}}
    elif method == "account/read": result = {{"account": {{"type": "chatgpt"}}}}
    elif method == "model/list":
        names = {models!r}
        levels = {efforts!r}
        cursor = request.get("params", {{}}).get("cursor")
        selected = names[5:] + [names[0]] if cursor else names[:5]
        result = {{"data": [{{"id": name, "model": name, "hidden": False,
                    "supportedReasoningEfforts": [{{"reasoningEffort": v}} for v in levels[name]]}}
                   for name in selected], "nextCursor": None if cursor else "next"}}
    else: result = {{}}
    print(json.dumps({{"id": request["id"], "result": result}}), flush=True)
''')
    cli.chmod(0o755)
    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin", "CODEX_PATH": str(cli), "FIXTURE_LOG": str(log)}
    monkeypatch.setattr(ACPProfile, "resolve", lambda self, **kwargs: ((str(adapter),), env, str(tmp_path)))
    monkeypatch.setattr(acp_discovery, "_cache", {})
    monkeypatch.setattr(acp_discovery, "_inflight", {})
    starts = []

    class ACPFallback:
        def __init__(self, *_args, **_kwargs):
            starts.append(1)
            self.current = models[0]
        async def start(self):
            pass
        def advertised_config_options(self):
            return [
                {"id": "model", "category": "model", "currentValue": self.current,
                 "options": [{"value": name} for name in models]},
                {"id": "effort", "category": "thought_level", "currentValue": efforts[self.current][0],
                 "options": [{"value": level} for level in efforts[self.current]]},
            ]
        async def set_config_option(self, _option_id, value):
            self.current = value
            return self.advertised_config_options()
        async def close(self):
            pass

    monkeypatch.setattr(acp_discovery, "ACPRunner", ACPFallback)
    profile = SimpleNamespace(name="Codex", provider="acp", command=("codex-acp",), cwd=str(tmp_path),
                              workspace=None, env={}, pass_env=())
    result = await acp_discovery.discover_profile(profile)
    assert result.status == "ready"
    assert result.options["models"] == models
    assert result.options["efforts_by_model"] == efforts
    assert starts == []
    assert log.read_text().splitlines() == [
        "start", "initialize", "initialized", "configRequirements/read", "config/read", "account/read",
        "model/list", "model/list", "account/read", "configRequirements/read", "config/read"
    ]


def test_native_identity_requires_exact_adapter_and_unmodified_context(tmp_path):
    from kollabor.llm import codex_catalog

    package = tmp_path / "node_modules/@agentclientprotocol/codex-acp"
    package.mkdir(parents=True)
    adapter = package / "adapter"
    adapter.write_text("#!/bin/sh\nexit 0\n")
    adapter.chmod(0o755)
    (package / "package.json").write_text(json.dumps({
        "name": "@agentclientprotocol/codex-acp", "version": "2.5.0", "bin": {"codex-acp": "adapter"},
    }))
    cli = tmp_path / "codex"
    cli.write_text("#!/bin/sh\nexit 0\n")
    cli.chmod(0o755)
    env = {"HOME": str(tmp_path), "CODEX_PATH": str(cli)}
    assert codex_catalog.eligible((str(adapter),), env) == str(cli)
    assert codex_catalog.eligible((str(cli),), env) is None
    assert codex_catalog.eligible((str(adapter), "--custom"), env) is None
    assert codex_catalog.eligible((str(adapter),), {**env, "MODEL_PROVIDER": "custom"}) is None
    assert codex_catalog.eligible((str(adapter),), {**env, "CODEX_CONFIG": "{}"}) is None
    assert codex_catalog.eligible((str(adapter),), {**env, "DEFAULT_AUTH_REQUEST": "{}"}) is None
    config = tmp_path / ".codex/config.toml"
    config.parent.mkdir()
    config.write_text('model = "configured"\n')
    assert codex_catalog.eligible((str(adapter),), env) is None
    config.write_text("# comment\n")
    assert codex_catalog.eligible((str(adapter),), env) == str(cli)
    (config.parent / "requirements.toml").write_text("# managed\n")
    assert codex_catalog.eligible((str(adapter),), env) is None


@pytest.mark.asyncio
async def test_signed_out_catalog_clears_existing_partial_and_never_falls_back(monkeypatch):
    from kollabor.llm import codex_catalog

    async def signed_out(*_args):
        raise codex_catalog.AuthenticationRequired()
    monkeypatch.setattr(codex_catalog, "eligible", lambda *_args: "/fixture/codex")
    monkeypatch.setattr(codex_catalog, "context_marker", lambda *_args: "fixture-context")
    monkeypatch.setattr(codex_catalog, "read", signed_out)
    async def unexpected_fallback(*_args):
        pytest.fail("authentication refusal must not start another adapter")
    monkeypatch.setattr(acp_discovery, "_discover_resolved", unexpected_fallback)
    profile = ACPProfile.from_dict("fixture", {"command": ["codex-acp"]})
    result = await acp_discovery._discover_catalog_or_acp(profile, ("fixture",), {}, None)
    assert result.status == "unavailable"
    assert result.message == acp_discovery._AUTH_FAILED_MESSAGE
    monkeypatch.setattr(acp_discovery, "_warm", {})
    old = acp_discovery._outcome("partial", models=["old"], more=True)
    acp_discovery._store("fixture", "same", old)
    acp_discovery._store("fixture", "same", result)
    assert acp_discovery._warm["fixture"].outcome.options["models"] == []


@pytest.mark.asyncio
async def test_unsupported_catalog_uses_one_acp_fallback(monkeypatch):
    from kollabor.llm import codex_catalog

    async def unsupported(*_args):
        raise codex_catalog.UnsupportedCatalog()
    calls = []
    async def fallback(*_args):
        calls.append(1)
        return acp_discovery._outcome("ready", models=["fallback"])
    monkeypatch.setattr(codex_catalog, "eligible", lambda *_args: "/fixture/codex")
    monkeypatch.setattr(codex_catalog, "context_marker", lambda *_args: "fixture-context")
    monkeypatch.setattr(codex_catalog, "read", unsupported)
    monkeypatch.setattr(acp_discovery, "_discover_resolved", fallback)
    profile = ACPProfile.from_dict("fixture", {"command": ["codex-acp"]})
    result = await acp_discovery._discover_catalog_or_acp(profile, ("fixture",), {}, None)
    assert result.options["models"] == ["fallback"]
    assert calls == [1]


@pytest.mark.asyncio
async def test_repeated_cursor_is_rejected_and_process_is_reaped(tmp_path):
    from kollabor.llm import codex_catalog

    cli = tmp_path / "codex"
    pidfile = tmp_path / "pid"
    cli.write_text(f'''#!{sys.executable}
import json, os, sys
with open(os.environ["PID_FILE"], "w") as f: f.write(str(os.getpid()))
for line in sys.stdin:
    request = json.loads(line)
    if "id" not in request: continue
    method = request.get("method")
    if method == "configRequirements/read": result = {{"requirements": None}}
    elif method == "config/read": result = {{"config": {{}}, "layers": []}}
    elif method == "account/read": result = {{"account": {{"type": "chatgpt"}}}}
    elif method == "model/list": result = {{"data": [], "nextCursor": "repeat"}}
    else: result = {{}}
    print(json.dumps({{"id": request["id"], "result": result}}), flush=True)
''')
    cli.chmod(0o755)
    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin", "PID_FILE": str(pidfile)}
    with pytest.raises(codex_catalog.UnsupportedCatalog):
        await codex_catalog.read(str(cli), env)
    import os
    with pytest.raises(ProcessLookupError):
        os.kill(int(pidfile.read_text()), 0)


@pytest.mark.asyncio
async def test_cancelled_native_catalog_reaps_owned_process(monkeypatch, tmp_path):
    import asyncio

    from kollabor.llm import codex_catalog

    cli = tmp_path / "codex"
    cli.write_text(f'''#!{sys.executable}
import json, sys
for line in sys.stdin:
    request = json.loads(line)
    if "id" not in request: continue
    method = request.get("method")
    if method == "configRequirements/read": result = {{"requirements": None}}
    elif method == "config/read": result = {{"config": {{}}, "layers": []}}
    elif method == "account/read": result = {{"account": {{"type": "chatgpt"}}}}
    elif method == "model/list":
        print(json.dumps({{"method": "fixture/ready"}}), flush=True)
        continue
    else: result = {{}}
    print(json.dumps({{"id": request["id"], "result": result}}), flush=True)
''')
    cli.chmod(0o755)
    entered = asyncio.Event()
    processes = []
    create_process = asyncio.create_subprocess_exec

    async def capture_process(*args, **kwargs):
        process = await create_process(*args, **kwargs)
        processes.append(process)
        original_readline = process.stdout.readline
        async def tracked_readline():
            line = await original_readline()
            if b"fixture/ready" in line:
                entered.set()
            return line
        process.stdout.readline = tracked_readline
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", capture_process)
    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}
    task = asyncio.create_task(codex_catalog.read(str(cli), env))
    await asyncio.wait_for(entered.wait(), timeout=30)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(processes) == 1
    assert processes[0].returncode is not None


@pytest.mark.asyncio
async def test_warm_picker_shows_models_before_effort_switch_finishes(monkeypatch, tmp_path):
    import asyncio

    entered, release = asyncio.Event(), asyncio.Event()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("SHELL", "/usr/bin/false")
    monkeypatch.setattr(acp_discovery, "_cache", {})
    monkeypatch.setattr(acp_discovery, "_inflight", {})
    monkeypatch.setattr(acp_discovery, "_warm", {})
    monkeypatch.setattr(acp_discovery, "_warm_tasks", {})
    monkeypatch.setattr(ACPProfile, "resolve", lambda self, **kwargs: ((sys.executable,), {}, str(tmp_path)))

    class Runner:
        def __init__(self, *_args, **_kwargs):
            self.current = "alpha"
        async def start(self):
            pass
        def advertised_config_options(self):
            return [
                {"id": "model", "category": "model", "currentValue": self.current,
                 "options": [{"value": "alpha"}, {"value": "beta"}]},
                {"id": "effort", "category": "thought_level", "options": [{"value": "high"}]},
            ]
        async def set_config_option(self, _option, value):
            entered.set()
            await release.wait()
            self.current = value
            return self.advertised_config_options()
        async def close(self):
            pass

    monkeypatch.setattr(acp_discovery, "ACPRunner", Runner)
    profile = SimpleNamespace(name="fixture", provider="acp", command=(sys.executable,), cwd=str(tmp_path),
                              workspace=None, env={}, pass_env=())
    acp_discovery.warm_in_background([profile])
    try:
        await asyncio.wait_for(entered.wait(), timeout=30)
        partial = acp_discovery.known_outcomes([profile])["fixture"]
        assert partial.status == "partial" and partial.more
        assert partial.options["models"] == ["alpha", "beta"]
        assert partial.options["efforts_by_model"] == {"alpha": ["high"]}
    finally:
        release.set()
        await acp_discovery.stop_warming()


@pytest.mark.asyncio
async def test_unknown_and_empty_efforts_are_distinct_and_hidden_models_are_ignored(tmp_path):
    from kollabor.llm import codex_catalog

    cli = tmp_path / "codex"
    cli.write_text(f'''#!{sys.executable}
import json, sys
for line in sys.stdin:
    request = json.loads(line)
    if "id" not in request: continue
    method = request.get("method")
    if method == "configRequirements/read": result = {{"requirements": None}}
    elif method == "config/read": result = {{"config": {{}}, "layers": []}}
    elif method == "account/read": result = {{"account": {{"type": "chatgpt"}}}}
    elif method == "model/list": result = {{"data": [
        {{"id": "unknown"}}, {{"id": "none", "supportedReasoningEfforts": []}},
        {{"id": "hidden", "hidden": True, "supportedReasoningEfforts": []}}], "nextCursor": None}}
    else: result = {{}}
    print(json.dumps({{"id": request["id"], "result": result}}), flush=True)
''')
    cli.chmod(0o755)
    models, efforts, unknown = await codex_catalog.read(str(cli), {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"})
    assert models == ["unknown", "none"]
    assert efforts == {"none": []}
    assert unknown == ["unknown"]


@pytest.mark.asyncio
async def test_refused_catalog_clears_old_rows_without_acp_fallback(monkeypatch):
    from kollabor.llm import codex_catalog

    async def refused(*_args):
        raise codex_catalog.CatalogRefused()
    async def unexpected_fallback(*_args):
        pytest.fail("a refusal is not an unsupported method")
    monkeypatch.setattr(codex_catalog, "eligible", lambda *_args: "/fixture/codex")
    monkeypatch.setattr(codex_catalog, "context_marker", lambda *_args: "fixture-context")
    monkeypatch.setattr(codex_catalog, "read", refused)
    monkeypatch.setattr(acp_discovery, "_discover_resolved", unexpected_fallback)
    profile = ACPProfile.from_dict("fixture", {"command": ["codex-acp"]})
    outcome = await acp_discovery._discover_catalog_or_acp(profile, ("fixture",), {}, None)
    monkeypatch.setattr(acp_discovery, "_warm", {})
    acp_discovery._store("fixture", "same", acp_discovery._outcome("ready", models=["old"]))
    acp_discovery._store("fixture", "same", outcome)
    assert outcome.status == "unavailable"
    assert acp_discovery._warm["fixture"].outcome.options["models"] == []


@pytest.mark.asyncio
async def test_account_change_during_catalog_discards_the_result(tmp_path):
    from kollabor.llm import codex_catalog

    cli = tmp_path / "codex"
    cli.write_text(f'''#!{sys.executable}
import json, sys
accounts = iter(["one", "two"])
for line in sys.stdin:
    request = json.loads(line)
    if "id" not in request: continue
    method = request.get("method")
    if method == "configRequirements/read": result = {{"requirements": None}}
    elif method == "config/read": result = {{"config": {{}}, "layers": []}}
    elif method == "account/read": result = {{"account": {{"type": "chatgpt", "email": next(accounts)}}}}
    elif method == "model/list": result = {{"data": [{{"id": "model", "supportedReasoningEfforts": []}}],
                                             "nextCursor": None}}
    else: result = {{}}
    print(json.dumps({{"id": request["id"], "result": result}}), flush=True)
''')
    cli.chmod(0o755)
    with pytest.raises(codex_catalog.CatalogRefused):
        await codex_catalog.read(str(cli), {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"})


@pytest.mark.asyncio
async def test_equivalent_aliases_share_native_probe_and_one_cancel_does_not_stop_other(monkeypatch, tmp_path):
    import asyncio

    from kollabor.llm import codex_catalog

    entered, release, both_keys = asyncio.Event(), asyncio.Event(), asyncio.Event()
    calls, keys = [], []
    original_key = acp_discovery._native_context_key
    def tracked_key(*args):
        key = original_key(*args)
        keys.append(key)
        if len(keys) == 2:
            both_keys.set()
        return key
    async def catalog(*_args):
        calls.append(1)
        entered.set()
        await release.wait()
        return ["model"], {"model": ["high"]}, []
    monkeypatch.setattr(codex_catalog, "eligible", lambda *_args: "/fixture/codex")
    monkeypatch.setattr(codex_catalog, "context_marker", lambda *_args: "fixture-context")
    monkeypatch.setattr(codex_catalog, "read", catalog)
    monkeypatch.setattr(acp_discovery, "_native_inflight", {})
    monkeypatch.setattr(acp_discovery, "_native_context_key", tracked_key)
    first = ACPProfile.from_dict("first", {"command": ["codex-acp"], "cwd": str(tmp_path)})
    second = ACPProfile.from_dict("second", {"command": ["codex-acp"], "cwd": str(tmp_path)})
    env = {"HOME": str(tmp_path)}
    scope_token = acp_discovery._native_scope.set("fixture-scope")
    a = asyncio.create_task(acp_discovery._discover_catalog_or_acp(first, ("adapter",), env, None))
    b = asyncio.create_task(acp_discovery._discover_catalog_or_acp(second, ("adapter",), env, None))
    try:
        await asyncio.wait_for(entered.wait(), timeout=30)
        await asyncio.wait_for(both_keys.wait(), timeout=30)
        assert next(iter(acp_discovery._native_inflight.values())).waiters == 2
        a.cancel()
        with pytest.raises(asyncio.CancelledError):
            await a
        release.set()
        outcome = await b
        assert calls == [1]
        assert outcome.options["models"] == ["model"]
    finally:
        release.set()
        await asyncio.gather(a, b, return_exceptions=True)
        acp_discovery._native_scope.reset(scope_token)


def test_native_context_never_shares_across_home_workspace_or_arguments(tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    first = ACPProfile.from_dict("first", {"command": ["codex-acp"], "cwd": str(tmp_path)})
    second = ACPProfile.from_dict("second", {"command": ["codex-acp"], "cwd": str(tmp_path)})
    different_workspace = ACPProfile.from_dict("third", {"command": ["codex-acp"], "cwd": str(other)})
    unscoped = acp_discovery._native_context_key(first, ("adapter",), {"HOME": str(tmp_path)})
    assert unscoped != acp_discovery._native_context_key(second, ("adapter",), {"HOME": str(tmp_path)})
    token = acp_discovery._native_scope.set("scope-one")
    try:
        cache_key = acp_discovery._context_key(first, ("adapter",), {"HOME": str(tmp_path)}, str(tmp_path))
        base = acp_discovery._native_context_key(first, ("adapter",), {"HOME": str(tmp_path)})
        assert base == acp_discovery._native_context_key(second, ("adapter",), {"HOME": str(tmp_path)})
        assert base != acp_discovery._native_context_key(first, ("adapter",), {"HOME": str(other)})
        assert base != acp_discovery._native_context_key(different_workspace, ("adapter",), {"HOME": str(tmp_path)})
        assert base != acp_discovery._native_context_key(first, ("adapter", "--other"), {"HOME": str(tmp_path)})
        other_scope = acp_discovery._native_scope.set("scope-two")
        try:
            assert base != acp_discovery._native_context_key(first, ("adapter",), {"HOME": str(tmp_path)})
            assert cache_key != acp_discovery._context_key(first, ("adapter",), {"HOME": str(tmp_path)}, str(tmp_path))
        finally:
            acp_discovery._native_scope.reset(other_scope)
    finally:
        acp_discovery._native_scope.reset(token)


@pytest.mark.asyncio
async def test_cancel_during_spawn_reaps_the_process(monkeypatch, tmp_path):
    import asyncio

    from kollabor.llm import codex_catalog

    cli = tmp_path / "codex"
    cli.write_text(f"#!{sys.executable}\nimport sys\nfor line in sys.stdin: pass\n")
    cli.chmod(0o755)
    started, release = asyncio.Event(), asyncio.Event()
    processes = []
    original = asyncio.create_subprocess_exec

    async def delayed_spawn(*args, **kwargs):
        process = await original(*args, **kwargs)
        processes.append(process)
        started.set()
        await release.wait()
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", delayed_spawn)
    task = asyncio.create_task(codex_catalog.read(str(cli), {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}))
    await asyncio.wait_for(started.wait(), timeout=30)
    task.cancel()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(processes) == 1
    assert processes[0].returncode is not None


@pytest.mark.asyncio
async def test_discovery_drops_cached_models_when_config_or_account_file_changes(monkeypatch, tmp_path):
    from kollabor.llm import codex_catalog

    package = tmp_path / "node_modules/@agentclientprotocol/codex-acp"
    package.mkdir(parents=True)
    adapter = package / "adapter"
    adapter.write_text("#!/bin/sh\nexit 0\n")
    adapter.chmod(0o755)
    (package / "package.json").write_text(json.dumps({
        "name": "@agentclientprotocol/codex-acp", "version": "2.5.0", "bin": {"codex-acp": "adapter"},
    }))
    cli = tmp_path / "codex"
    cli.write_text("#!/bin/sh\nexit 0\n")
    cli.chmod(0o755)
    home = tmp_path / ".codex"
    home.mkdir()
    config = home / "config.toml"
    config.write_text("# initial\n")
    auth = home / "auth.json"
    auth.write_text("fixture A")
    env = {"HOME": str(tmp_path), "CODEX_PATH": str(cli)}
    monkeypatch.setattr(ACPProfile, "resolve", lambda self, **kwargs: ((str(adapter),), env, str(tmp_path)))
    monkeypatch.setattr(acp_discovery, "_cache", {})
    monkeypatch.setattr(acp_discovery, "_inflight", {})
    monkeypatch.setattr(acp_discovery, "_native_inflight", {})
    calls = []
    async def catalog(*_args):
        calls.append(1)
        model = f"model-{len(calls)}"
        return [model], {model: []}, []
    async def fallback(*_args):
        return acp_discovery._outcome("ready", models=["fallback"])
    monkeypatch.setattr(codex_catalog, "read", catalog)
    monkeypatch.setattr(acp_discovery, "_discover_resolved", fallback)
    profile = SimpleNamespace(name="fixture", provider="acp", command=("codex-acp",), cwd=str(tmp_path),
                              workspace=None, env={}, pass_env=())
    first = await acp_discovery.discover_profile(profile)
    config.write_text("hide_agent_reasoning = true\n")
    second = await acp_discovery.discover_profile(profile)
    auth.write_text("fixture B changed")
    third = await acp_discovery.discover_profile(profile)
    config.write_text('model = "custom"\n')
    fourth = await acp_discovery.discover_profile(profile)
    assert [row.options["models"] for row in (first, second, third, fourth)] == [
        ["model-1"], ["model-2"], ["model-3"], ["fallback"]
    ]
    assert len(calls) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("surface", ["engine", "daemon"])
async def test_picker_surfaces_invalidate_changed_codex_context_without_launching_tools(monkeypatch, tmp_path, surface):
    import asyncio
    import os
    import subprocess
    import threading
    from pathlib import Path

    from kollabor_engine.routes import profiles as profiles_route

    import kollabor_ai.loadout_manager as loadout_manager_module
    from kollabor.llm import codex_catalog
    from kollabor.state.local import LocalStateService

    home = tmp_path / ".codex"
    home.mkdir()
    config = home / "config.toml"
    config.write_text("# initial\n")
    auth = home / "auth.json"
    auth.write_text("fixture only")
    codex = SimpleNamespace(name="codex", provider="acp", command=("codex-acp",), env={"HOME": str(tmp_path)})
    other = SimpleNamespace(name="other", provider="acp", command=("other-tool",), env={})
    profiles = [codex, other]

    class Manager:
        def provider_profiles(self):
            return profiles
        async def refresh_catalogs(self):
            return {}
        def list_choices(self, discovered):
            return [{"profile": name, "model": model} for name, options in discovered.items()
                    for model in options["models"]]

    manager = Manager()
    class Catalogs:
        settled = True
        def ensure(self, _manager):
            return asyncio.get_running_loop().create_future()
    monkeypatch.setattr(profiles_route, "_picker_manager", lambda _workspace: manager)
    monkeypatch.setattr(profiles_route, "_catalogs", Catalogs())
    monkeypatch.setattr(loadout_manager_module, "LoadoutManager", lambda *_args, **_kwargs: manager)
    monkeypatch.setattr(acp_discovery, "_warm", {})
    monkeypatch.setattr(acp_discovery, "_warm_tasks", {})
    monkeypatch.setattr(acp_discovery, "_warm_context", {})
    monkeypatch.setattr(acp_discovery, "_context_generation", {})
    monkeypatch.setattr(acp_discovery, "_context_blocked", set())
    monkeypatch.setattr(acp_discovery, "_context_flights", {})
    monkeypatch.setattr(acp_discovery, "launch_fingerprint", lambda profile: profile.name)
    monkeypatch.setattr(acp_discovery, "warm_in_background", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(acp_discovery, "warming_enabled", lambda: True)
    def no_process(*_args, **_kwargs):
        pytest.fail("reading picker availability must not launch a process")
    monkeypatch.setattr(subprocess, "Popen", no_process)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", no_process)
    original_open = Path.open
    def no_auth_read(path, *args, **kwargs):
        if path == auth:
            pytest.fail("authentication file contents must not be read")
        return original_open(path, *args, **kwargs)
    monkeypatch.setattr(Path, "open", no_auth_read)
    worker_threads = []
    original_marker = codex_catalog.home_marker
    def tracked_marker(env):
        worker_threads.append(threading.get_ident())
        return original_marker(env)
    monkeypatch.setattr(codex_catalog, "home_marker", tracked_marker)
    await acp_discovery.validate_warm_context(profiles)
    acp_discovery._store("codex", "codex", acp_discovery._outcome("ready", models=["old-codex"]))
    acp_discovery._store("other", "other", acp_discovery._outcome("ready", models=["other-model"]))
    service = LocalStateService(None, SimpleNamespace())
    async def request():
        return await profiles_route.list_choices() if surface == "engine" else await service.list_model_choices()
    before = await request()
    assert {row["model"] for row in before["choices"]} == {"old-codex", "other-model"}
    config.write_text("hide_agent_reasoning = true\n")
    after_config = await request()
    assert {row["model"] for row in after_config["choices"]} == {"other-model"}
    acp_discovery._store("codex", "codex", acp_discovery._outcome("ready", models=["new-codex"]))
    info = auth.stat()
    os.utime(auth, ns=(info.st_atime_ns, info.st_mtime_ns + 1_000_000_000))
    after_login_change = await request()
    assert {row["model"] for row in after_login_change["choices"]} == {"other-model"}
    assert worker_threads and all(thread != threading.get_ident() for thread in worker_threads)


@pytest.mark.asyncio
async def test_overlapping_context_checks_never_expose_old_rows_or_remove_other_provider(monkeypatch):
    import asyncio
    import threading

    codex = SimpleNamespace(name="codex", provider="acp", command=("codex-acp",), env={})
    other = SimpleNamespace(name="other", provider="acp", command=("other",), env={})
    profiles = [codex, other]
    monkeypatch.setattr(acp_discovery, "_warm", {})
    monkeypatch.setattr(acp_discovery, "_warm_tasks", {})
    monkeypatch.setattr(acp_discovery, "_warm_context", {acp_discovery._context_cache_key("", "codex"): "old"})
    monkeypatch.setattr(acp_discovery, "_context_generation", {})
    monkeypatch.setattr(acp_discovery, "_context_blocked", set())
    monkeypatch.setattr(acp_discovery, "_context_flights", {})
    monkeypatch.setattr(acp_discovery, "launch_fingerprint", lambda profile: profile.name)
    acp_discovery._store("codex", "codex", acp_discovery._outcome("ready", models=["old"]))
    acp_discovery._store("other", "other", acp_discovery._outcome("ready", models=["keep"]))
    entered, release, both_inputs = threading.Event(), threading.Event(), asyncio.Event()
    inputs = []
    def key(profile):
        inputs.append(profile.name)
        if len(inputs) == 2:
            both_inputs.set()
        return "same-input"
    def marker(_profile):
        entered.set()
        release.wait(30)
        return True, "new"
    monkeypatch.setattr(acp_discovery, "_context_inputs", key)
    monkeypatch.setattr(acp_discovery, "_profile_home_marker", marker)
    first = asyncio.create_task(acp_discovery.validate_warm_context(profiles))
    second = None
    try:
        assert await asyncio.to_thread(entered.wait, 30)
        second = asyncio.create_task(acp_discovery.validate_warm_context(profiles))
        await asyncio.wait_for(both_inputs.wait(), timeout=30)
        release.set()
        await asyncio.gather(first, second)
        results = acp_discovery.known_outcomes(profiles)
        assert results["codex"].options["models"] == []
        assert results["other"].options["models"] == ["keep"]
    finally:
        release.set()
        await asyncio.gather(first, *([second] if second is not None else []), return_exceptions=True)


@pytest.mark.asyncio
async def test_managed_requirements_use_acp_without_listing_native_models(tmp_path):
    from kollabor.llm import codex_catalog

    cli = tmp_path / "codex"
    log = tmp_path / "methods"
    cli.write_text(f'''#!{sys.executable}
import json, sys
for line in sys.stdin:
    request = json.loads(line)
    with open({str(log)!r}, "a") as file: file.write(str(request.get("method")) + "\\n")
    if "id" not in request: continue
    if request.get("method") == "configRequirements/read":
        result = {{"requirements": {{"featureRequirements": {{"restricted": True}}}}}}
    else: result = {{}}
    print(json.dumps({{"id": request["id"], "result": result}}), flush=True)
''')
    cli.chmod(0o755)
    with pytest.raises(codex_catalog.UnsupportedCatalog):
        await codex_catalog.read(str(cli), {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"})
    assert "model/list" not in log.read_text().splitlines()


@pytest.mark.asyncio
@pytest.mark.parametrize("layer", [
    {"type": "mdm"},
    {"type": "user", "file": "/fixture/unexpected/config.toml"},
])
async def test_untrusted_config_layer_uses_acp_without_listing_native_models(tmp_path, layer):
    from kollabor.llm import codex_catalog

    cli = tmp_path / "codex"
    log = tmp_path / "methods"
    cli.write_text(f'''#!{sys.executable}
import json, sys
for line in sys.stdin:
    request = json.loads(line)
    with open({str(log)!r}, "a") as file: file.write(str(request.get("method")) + "\\n")
    if "id" not in request: continue
    method = request.get("method")
    if method == "configRequirements/read": result = {{"requirements": None}}
    elif method == "config/read": result = {{"config": {{}}, "layers": [
        {{"name": {layer!r}, "config": {{"model": "policy-model"}}}}]}}
    else: result = {{}}
    print(json.dumps({{"id": request["id"], "result": result}}), flush=True)
''')
    cli.chmod(0o755)
    with pytest.raises(codex_catalog.UnsupportedCatalog):
        await codex_catalog.read(str(cli), {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"})
    assert "model/list" not in log.read_text().splitlines()


@pytest.mark.asyncio
async def test_slow_context_check_is_bounded_and_shared_without_blocking_other_provider(monkeypatch):
    import asyncio
    import threading

    codex = SimpleNamespace(name="codex", provider="acp", command=("codex-acp",), env={})
    other = SimpleNamespace(name="other", provider="acp", command=("other",), env={})
    profiles = [codex, other]
    monkeypatch.setattr(acp_discovery, "_warm", {})
    monkeypatch.setattr(acp_discovery, "_warm_tasks", {})
    monkeypatch.setattr(acp_discovery, "_warm_context", {acp_discovery._context_cache_key("", "codex"): "old"})
    monkeypatch.setattr(acp_discovery, "_context_generation", {})
    monkeypatch.setattr(acp_discovery, "_context_blocked", set())
    monkeypatch.setattr(acp_discovery, "_context_flights", {})
    monkeypatch.setattr(acp_discovery, "_CONTEXT_CHECK_TIMEOUT_SECONDS", 0)
    monkeypatch.setattr(acp_discovery, "launch_fingerprint", lambda profile: profile.name)
    acp_discovery._store("codex", "codex", acp_discovery._outcome("ready", models=["old"]))
    acp_discovery._store("other", "other", acp_discovery._outcome("ready", models=["keep"]))
    entered, release = threading.Event(), threading.Event()
    calls = []
    def blocked(_profile):
        calls.append(1)
        entered.set()
        release.wait(30)
        return True, "new"
    monkeypatch.setattr(acp_discovery, "_profile_home_marker", blocked)
    try:
        await acp_discovery.validate_warm_context(profiles)
        assert await asyncio.to_thread(entered.wait, 30)
        await acp_discovery.validate_warm_context(profiles)
        results = acp_discovery.known_outcomes(profiles)
        assert results["codex"].options["models"] == []
        assert results["other"].options["models"] == ["keep"]
        assert calls == [1]
        assert acp_discovery._context_cache_key("", "codex") in acp_discovery._context_blocked
    finally:
        release.set()
        tasks = [flight[1] for flight in acp_discovery._context_flights.values()]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)


@pytest.mark.asyncio
async def test_shutdown_cancels_owned_context_and_native_tasks(monkeypatch):
    import asyncio

    entered = asyncio.Event()
    async def pending():
        entered.set()
        await asyncio.Event().wait()
    context = asyncio.create_task(pending())
    native = asyncio.create_task(pending())
    monkeypatch.setattr(acp_discovery, "_warm_tasks", {})
    monkeypatch.setattr(acp_discovery, "_context_flights", {"codex": ("fixture", context)})
    monkeypatch.setattr(acp_discovery, "_native_inflight", {"fixture": acp_discovery._NativeFlight(native)})
    monkeypatch.setattr(acp_discovery, "_context_generation", {})
    monkeypatch.setattr(acp_discovery, "_context_blocked", set())
    monkeypatch.setattr(acp_discovery, "_warm_context", {})
    await asyncio.wait_for(entered.wait(), timeout=30)
    await acp_discovery.stop_warming()
    assert context.cancelled() and native.cancelled()
    assert not acp_discovery._context_flights and not acp_discovery._native_inflight


@pytest.mark.asyncio
async def test_completed_context_check_is_not_reused_for_a_later_picker_request(monkeypatch):
    import asyncio

    profile = SimpleNamespace(name="codex", provider="acp", command=("codex-acp",), env={})
    async def old_marker():
        return True, "old"
    finished = asyncio.create_task(old_marker())
    await finished
    monkeypatch.setattr(acp_discovery, "_warm", {})
    monkeypatch.setattr(acp_discovery, "_warm_tasks", {})
    monkeypatch.setattr(acp_discovery, "_warm_context", {acp_discovery._context_cache_key("", "codex"): "old"})
    monkeypatch.setattr(acp_discovery, "_context_generation", {})
    monkeypatch.setattr(acp_discovery, "_context_blocked", set())
    monkeypatch.setattr(
        acp_discovery, "_context_flights", {acp_discovery._context_cache_key("", "codex"): ("same-input", finished)}
    )
    monkeypatch.setattr(acp_discovery, "_context_inputs", lambda _profile: "same-input")
    monkeypatch.setattr(acp_discovery, "_profile_home_marker", lambda _profile: (True, "new"))
    monkeypatch.setattr(acp_discovery, "launch_fingerprint", lambda p: p.name)
    acp_discovery._store("codex", "codex", acp_discovery._outcome("ready", models=["old-model"]))
    await acp_discovery.validate_warm_context([profile])
    assert acp_discovery.known_outcomes([profile])["codex"].options["models"] == []


@pytest.mark.asyncio
async def test_unrelated_absolute_wrapper_never_waits_for_codex_context_check(monkeypatch, tmp_path):
    profile = SimpleNamespace(name="custom", provider="acp", command=(str(tmp_path / "wrapper"),), env={})
    monkeypatch.setattr(acp_discovery, "_warm", {})
    monkeypatch.setattr(acp_discovery, "launch_fingerprint", lambda p: p.name)
    acp_discovery._store("custom", "custom", acp_discovery._outcome("ready", models=["kept"]))
    def unexpected(_profile):
        pytest.fail("a generic wrapper must not wait on Codex identity checks")
    monkeypatch.setattr(acp_discovery, "_profile_home_marker", unexpected)
    assert not await acp_discovery.validate_warm_context([profile])
    assert acp_discovery.known_outcomes([profile])["custom"].options["models"] == ["kept"]


def test_context_check_key_does_not_expose_workspace_or_profile_names():
    key = acp_discovery._context_cache_key("/fixture/private-workspace", "private-profile")
    assert "private-workspace" not in repr(key)
    assert "private-profile" not in repr(key)
    assert key != acp_discovery._context_cache_key("/fixture/other-workspace", "private-profile")
    assert "private-workspace" not in repr(acp_discovery._warm_key("/fixture/private-workspace", "private-profile"))


@pytest.mark.asyncio
async def test_policy_change_during_catalog_discards_the_result(tmp_path):
    from kollabor.llm import codex_catalog

    cli = tmp_path / "codex"
    cli.write_text(f'''#!{sys.executable}
import json, sys
requirements = iter([None, {{"allowedModelProviders": ["other"]}}])
for line in sys.stdin:
    request = json.loads(line)
    if "id" not in request: continue
    method = request.get("method")
    if method == "configRequirements/read": result = {{"requirements": next(requirements)}}
    elif method == "config/read": result = {{"config": {{}}, "layers": []}}
    elif method == "account/read": result = {{"account": {{"type": "chatgpt"}}}}
    elif method == "model/list": result = {{"data": [{{"id": "model", "supportedReasoningEfforts": []}}],
                                             "nextCursor": None}}
    else: result = {{}}
    print(json.dumps({{"id": request["id"], "result": result}}), flush=True)
''')
    cli.chmod(0o755)
    with pytest.raises(codex_catalog.CatalogRefused):
        await codex_catalog.read(str(cli), {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"})
