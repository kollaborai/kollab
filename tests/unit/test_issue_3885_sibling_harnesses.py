"""Offline picker-discovery matrix for sibling ACP harnesses (#3885)."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from kollabor.llm import acp_discovery
from kollabor.llm.acp_bridge import ACPProfile


@pytest.fixture
def harness(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("SHELL", "/usr/bin/false")
    monkeypatch.setattr(acp_discovery, "_RESOLVE_TIMEOUT_SECONDS", 60.0)
    monkeypatch.setattr(acp_discovery, "_PROBE_TIMEOUT_SECONDS", 60.0)
    monkeypatch.setattr(acp_discovery, "_OPERATION_TIMEOUT_SECONDS", 60.0)
    monkeypatch.setattr(acp_discovery, "_cache", {})
    monkeypatch.setattr(acp_discovery, "_inflight", {})
    monkeypatch.setattr(acp_discovery, "_profile_semaphore", asyncio.Semaphore(2))
    state = SimpleNamespace(mode="ok", started=asyncio.Event(), release=asyncio.Event(),
                            instances=[], inventory={}, missing=False, duplicate=False)

    def resolve(profile, **_kwargs):
        if state.missing:
            raise FileNotFoundError("fixture executable absent")
        return tuple(profile.command), {"HOME": str(tmp_path)}, profile.cwd

    monkeypatch.setattr(ACPProfile, "resolve", resolve)

    class Runner:
        def __init__(self, profile, **kwargs):
            self.profile = profile
            self.current = ""
            self.closed = False
            self.switches = []
            self.kwargs = kwargs
            state.instances.append(self)

        async def start(self):
            state.started.set()
            if state.mode == "slow_start":
                await state.release.wait()
            if state.mode == "unavailable":
                raise RuntimeError("fixture startup failure")
            items = state.inventory[self.profile.env["CASE"]]
            self.current = next(iter(items), "")

        def advertised_config_options(self):
            items = state.inventory[self.profile.env["CASE"]]
            if state.mode == "empty":
                return []
            values = [{"value": value, "name": "same label"} for value in items]
            if state.duplicate and values:
                values.append(dict(values[0]))
            if self.profile.env["CASE"] == "local":
                values = [{"name": "group one", "options": values[:1]},
                          {"name": "group two", "options": values[1:]}]
            return [
                {"id": "model", "category": "model", "currentValue": self.current, "options": values},
                {"id": "thinking", "category": "thought_level", "currentValue": "",
                 "options": [{"value": v} for v in items.get(self.current, [])]},
            ]

        async def set_config_option(self, option_id, value):
            assert option_id == "model"
            self.switches.append(value)
            if state.mode == "slow_switch":
                state.started.set()
                await state.release.wait()
            if state.mode == "refuse":
                raise RuntimeError("fixture refused switch")
            if state.mode == "unconfirmed":
                return self.advertised_config_options()
            self.current = value
            return self.advertised_config_options()

        async def close(self):
            self.closed = True

    monkeypatch.setattr(acp_discovery, "ACPRunner", Runner)

    def profile(case, *, cwd=None, name=None):
        return SimpleNamespace(name=name or case, provider="acp", command=("fixture-" + case,),
                               cwd=str(cwd or tmp_path), workspace=None, env={"CASE": case}, pass_env=(),
                               mcp_servers=({"name": "never-start"},))

    state.profile = profile
    state.inventory = {
        "claude": {"allowed-alias": ["standard"], "allowed-route/model": ["extended"]},
        "open-a": {"provider-a/model": ["small"]},
        "open-b": {"provider-b/model": ["large"]},
        "antigravity": {"model-one": ["low", "high"], "model-two": ["medium"]},
        "local": {"custom/one": ["off"], "custom/two": ["slow", "fast"]},
    }
    return state


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["claude", "open-a", "antigravity", "local"])
async def test_unavailable_empty_and_recovery(harness, case):
    profile = harness.profile(case)
    harness.missing = True
    assert (await acp_discovery.discover_profile(profile)).status == "unavailable"
    assert not harness.instances
    harness.missing = False
    harness.mode = "unavailable"
    assert (await acp_discovery.discover_profile(profile)).status == "unavailable"
    assert harness.instances[-1].closed
    harness.mode = "empty"
    empty = await acp_discovery.discover_profile(profile, fresh=True)
    assert empty.status == "unavailable" and empty.options["models"] == []
    harness.mode = "ok"
    result = await acp_discovery.discover_profile(profile, fresh=True)
    assert result.status == "ready"
    assert result.options["models"] == list(harness.inventory[case])
    assert result.options["efforts_by_model"] == harness.inventory[case]
    assert all(r.closed and r.profile.mcp_servers == () for r in harness.instances)
    assert all(r.profile.cwd != profile.cwd and r.profile.workspace is None for r in harness.instances)


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["claude", "open-a", "antigravity", "local"])
async def test_slow_start_and_recovery_do_not_block_other_profiles(harness, case):
    harness.mode = "slow_start"
    slow = asyncio.create_task(acp_discovery.discover_profile(harness.profile(case)))
    await harness.started.wait()
    assert not slow.done()
    harness.mode = "ok"
    other = await acp_discovery.discover_profile(harness.profile("open-b"))
    assert other.status == "ready" and other.options["models"] == ["provider-b/model"]
    harness.release.set()
    assert (await slow).status == "ready"
    assert all(r.closed for r in harness.instances)


@pytest.mark.asyncio
async def test_claude_only_returns_advertised_allowed_aliases(harness):
    result = await acp_discovery.discover_profile(harness.profile("claude"))
    assert result.options["models"] == ["allowed-alias", "allowed-route/model"]
    assert harness.instances[0].switches == ["allowed-route/model"]


@pytest.mark.asyncio
async def test_opencode_contexts_do_not_share_cached_rows(harness, tmp_path):
    project_a, project_b = tmp_path / "project-a", tmp_path / "project-b"
    project_a.mkdir()
    project_b.mkdir()
    a = harness.profile("open-a", cwd=project_a, name="OpenCode")
    b = harness.profile("open-b", cwd=project_b, name="OpenCode")
    first, second = await asyncio.gather(acp_discovery.discover_profile(a), acp_discovery.discover_profile(b))
    assert first.options["models"] == ["provider-a/model"]
    assert second.options["models"] == ["provider-b/model"]
    assert len(harness.instances) == 2
    # These fixture inventories are injected via env. The scratch cwd does not prove real project config parity.
    assert all(r.profile.cwd not in {str(project_a), str(project_b)} for r in harness.instances)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["refuse", "unconfirmed"])
async def test_refused_switch_does_not_copy_previous_effort_and_recovers(harness, mode):
    profile = harness.profile("antigravity")
    harness.mode = mode
    partial = await acp_discovery.discover_profile(profile)
    assert partial.status == "partial"
    assert partial.options["efforts_by_model"] == {"model-one": ["low", "high"]}
    assert partial.options["unknown_effort_models"] == ["model-two"]
    harness.mode = "ok"
    recovered = await acp_discovery.discover_profile(profile, fresh=True)
    assert recovered.status == "ready"
    assert recovered.options["efforts_by_model"]["model-two"] == ["medium"]


@pytest.mark.asyncio
async def test_progress_publishes_names_before_delayed_effort(harness):
    harness.mode = "slow_switch"
    progress = []
    published = asyncio.Event()
    def publish(outcome):
        progress.append(outcome)
        published.set()
    token = acp_discovery._progress_publisher.set(publish)
    try:
        task = asyncio.create_task(acp_discovery.discover_profile(harness.profile("local")))
        await published.wait()
        assert progress[0].options["models"] == ["custom/one", "custom/two"]
        assert not task.done()
        harness.release.set()
        result = await task
        assert result.options["efforts_by_model"] == harness.inventory["local"]
    finally:
        acp_discovery._progress_publisher.reset(token)


@pytest.mark.asyncio
async def test_duplicate_grouped_model_ids_are_deduplicated(harness):
    harness.duplicate = True
    result = await acp_discovery.discover_profile(harness.profile("local"))
    assert result.status == "ready"
    assert result.options["models"] == ["custom/one", "custom/two"]
    assert result.options["efforts_by_model"] == harness.inventory["local"]


@pytest.mark.asyncio
async def test_identical_opencode_launches_keep_project_cache_keys_separate(harness, tmp_path):
    project_a, project_b = tmp_path / "a", tmp_path / "b"
    project_a.mkdir()
    project_b.mkdir()
    a = harness.profile("open-a", cwd=project_a, name="OpenCode")
    b = harness.profile("open-a", cwd=project_b, name="OpenCode")
    first = await acp_discovery.discover_profile(a)
    second = await acp_discovery.discover_profile(b)
    assert first.options == second.options
    assert len(harness.instances) == 2
    # Both use scratch cwd: key isolation does not establish real project inventory.
    assert all(r.profile.cwd not in {str(project_a), str(project_b)} for r in harness.instances)
