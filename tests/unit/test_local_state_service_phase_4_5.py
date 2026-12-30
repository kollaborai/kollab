"""Unit tests for phase 4.5 LocalStateService additions.

Covers:
  - get_active_agent / list_agents / set_agent / clear_agent
  - list_skills / activate_skill / deactivate_skill
  - get_system_prompt / set_system_prompt

All tests use mock services so we don't need to boot a real llm_service.
The goal is to prove the wrapper logic (parameter validation, error
envelopes, snapshot shape, lock acquisition path) is correct -- the
real integration behavior is exercised by the tmux smoke test matrix
in step 10.
"""

from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from kollabor.state import (
    AgentListSnapshot,
    AgentSnapshot,
    LocalStateService,
    ProfileSnapshot,
    SessionStats,
    SkillInfo,
    SkillListSnapshot,
    SystemPromptSnapshot,
)
from kollabor.state.interface import ProfileActivationError
from kollabor.state.remote import _raise_for_error


def _make_skill(
    name: str, description: str = "", content: str = "", source: str = "bundled"
) -> MagicMock:
    """Build a skill mock matching kollabor_agent.agent_manager.Skill shape."""
    skill = MagicMock()
    skill.name = name
    skill.description = description
    skill.content = content
    skill.source = source
    return skill


def _make_agent(
    *,
    name: str = "tech-dude",
    description: str = "test agent",
    profile: str = "",
    source: str = "bundled",
    default_skills: list[str] | None = None,
    active_skills: list[str] | None = None,
    skills: dict | None = None,
    system_prompt: str = "",
) -> MagicMock:
    """Build an AgentRuntime-shaped mock."""
    agent = MagicMock()
    agent.name = name
    agent.description = description
    agent.profile = profile
    agent.source = source
    agent.default_skills = default_skills or []
    agent.active_skills = active_skills or []
    agent.skills = skills or {}
    agent.system_prompt = system_prompt
    # load_skill / unload_skill return True by default
    agent.load_skill = MagicMock(return_value=True)
    agent.unload_skill = MagicMock(return_value=True)
    return agent


def _make_agent_manager(
    *,
    active: MagicMock | None = None,
    registry: dict[str, MagicMock] | None = None,
) -> MagicMock:
    """Build an AgentManager-shaped mock."""
    mgr = MagicMock()
    mgr.get_active_agent = MagicMock(return_value=active)
    mgr._active_agent_name = active.name if active else ""
    mgr.get_agent_names = MagicMock(return_value=list((registry or {}).keys()))
    mgr.get_agent = MagicMock(side_effect=lambda name: (registry or {}).get(name))
    mgr.list_agents = MagicMock(return_value=list((registry or {}).values()))

    def _set_active(name: str) -> bool:
        if not registry or name not in registry:
            return False
        mgr._active_agent_name = name
        mgr.get_active_agent.return_value = registry[name]
        return True

    mgr.set_active_agent = MagicMock(side_effect=_set_active)
    mgr.clear_active_agent = MagicMock(
        side_effect=lambda: setattr(mgr, "_active_agent_name", "")
    )
    return mgr


def _make_llm_service(*, with_inject: bool = True) -> MagicMock:
    """Build an llm_service mock with the canonical injection primitive."""
    llm = MagicMock()
    llm.conversation_history = []
    llm.rebuild_system_prompt = MagicMock(return_value=None)
    llm.system_prompt = ""
    if with_inject:
        llm.inject_system_message = MagicMock(return_value=None)
    else:
        # Simulate a build that doesn't have inject_system_message; the
        # fallback path should then append directly to conversation_history.
        if hasattr(llm, "inject_system_message"):
            del llm.inject_system_message
    return llm


class TestSessionStatsProducer(unittest.IsolatedAsyncioTestCase):
    async def test_get_session_stats_preserves_cache_counters(self) -> None:
        llm = _make_llm_service()
        llm.session_stats = {
            "cache_read_tokens": 11,
            "cache_creation_tokens": 7,
            "total_cache_read_tokens": 111,
            "total_cache_creation_tokens": 77,
        }
        llm.conversation_manager = SimpleNamespace(current_session_id="sess-1")
        svc = LocalStateService(llm_service=llm, profile_manager=MagicMock())

        stats = await svc.get_session_stats()

        self.assertIsInstance(stats, SessionStats)
        self.assertEqual(stats.cache_read_tokens, 11)
        self.assertEqual(stats.cache_creation_tokens, 7)
        self.assertEqual(stats.total_cache_read_tokens, 111)
        self.assertEqual(stats.total_cache_creation_tokens, 77)

    async def test_get_session_stats_maps_each_metric_from_llm_service_producer(
        self,
    ) -> None:
        producer_stats = {
            "messages": 17,
            "input_tokens": 21_007,
            "input_tokens_estimated": True,
            "output_tokens": 703,
            "total_input_tokens": 77_777,
            "total_output_tokens": 888,
            "cache_read_tokens": 32_000,
            "cache_creation_tokens": 3_301,
            "total_cache_read_tokens": 123_456,
            "total_cache_creation_tokens": 4_321,
            "thinking_duration": 2.5,
            "cost_usd": 0.0042,
            "total_cost_usd": 0.042,
            "acp_usage": {"input_tokens": 31, "output_tokens": 41},
        }
        llm = _make_llm_service()
        llm.session_stats = producer_stats
        llm.conversation_manager = SimpleNamespace(
            current_session_id="producer-session-17"
        )
        svc = LocalStateService(llm_service=llm, profile_manager=MagicMock())

        snapshot = await svc.get_session_stats()

        for field, expected in producer_stats.items():
            with self.subTest(field=field):
                self.assertEqual(getattr(snapshot, field), expected)
        self.assertEqual(snapshot.session_id, "producer-session-17")


class TestListCommands(unittest.IsolatedAsyncioTestCase):
    async def test_projects_visible_registry_metadata_for_clients(self) -> None:
        command = SimpleNamespace(
            name="mcp",
            description="Show MCP server status",
            aliases=("servers",),
            category=SimpleNamespace(value="system"),
            plugin_name="system",
            icon="plug",
            mode=SimpleNamespace(value="instant"),
            enabled=True,
            hidden=False,
            subcommands=(
                SimpleNamespace(
                    name="status",
                    args="[server]",
                    description="Show one server",
                ),
            ),
        )

        class Registry:
            def get_all_commands(self):
                return [command]

        class EventBus:
            def get_service(self, name: str):
                return Registry() if name == "command_registry" else None

        service = LocalStateService(
            llm_service=None,
            profile_manager=MagicMock(),
            event_bus=EventBus(),
        )

        self.assertEqual(
            await service.list_commands(),
            [
                {
                    "name": "mcp",
                    "description": "Show MCP server status",
                    "aliases": ["servers"],
                    "category": "system",
                    "plugin": "system",
                    "icon": "plug",
                    "mode": "instant",
                    "enabled": True,
                    "parameters": [],
                    "subcommands": [
                        {
                            "name": "status",
                            "args": "[server]",
                            "description": "Show one server",
                        }
                    ],
                    "panel": "apps",
                    "screen": "Apps",
                    "surfaces": "web",
                }
            ],
        )

    async def test_parameter_choices_are_available_to_web_command_palette(self) -> None:
        command = SimpleNamespace(
            name="example",
            description="Choose a mode",
            aliases=(),
            category=SimpleNamespace(value="system"),
            plugin_name="system",
            icon="",
            mode=SimpleNamespace(value="instant"),
            enabled=True,
            parameters=(
                SimpleNamespace(
                    name="mode",
                    type="choice",
                    description="Select an execution mode",
                    required=True,
                    default="safe",
                    choices=["safe", "fast"],
                    validation=None,
                ),
            ),
            subcommands=(),
        )

        class Registry:
            def get_all_commands(self):
                return [command]

        class EventBus:
            def get_service(self, name: str):
                return Registry() if name == "command_registry" else None

        service = LocalStateService(
            llm_service=None,
            profile_manager=MagicMock(),
            event_bus=EventBus(),
        )

        result = await service.list_commands()

        self.assertEqual(result[0]["parameters"], [
            {
                "name": "mode",
                "type": "choice",
                "description": "Select an execution mode",
                "required": True,
                "choices": ["safe", "fast"],
                "default": "safe",
            }
        ])


# === MCP global enable ===


class TestMcpGlobalEnabled(unittest.IsolatedAsyncioTestCase):
    async def test_get_mcp_state_is_empty_when_global_mcp_is_disabled(self) -> None:
        llm = _make_llm_service()
        llm.config = MagicMock()
        llm.config.get.return_value = False
        llm.mcp_integration = SimpleNamespace(
            server_connections={"github": SimpleNamespace(initialized=True)},
            tool_registry={"repo_search": {"server": "github"}},
        )
        svc = LocalStateService(
            llm_service=llm,
            profile_manager=MagicMock(),
        )

        snap = await svc.get_mcp_state()

        self.assertEqual(snap.total_servers, 0)
        self.assertEqual(snap.total_tools, 0)
        self.assertEqual(snap.connected_servers, 0)

    async def test_reload_mcp_servers_shutdowns_when_global_mcp_is_disabled(
        self,
    ) -> None:
        llm = _make_llm_service()
        llm.config = MagicMock()
        llm.config.get.return_value = False
        mcp = SimpleNamespace(
            mcp_servers={"github": {"enabled": True}},
            shutdown=AsyncMock(),
        )
        llm.mcp_integration = mcp
        svc = LocalStateService(
            llm_service=llm,
            profile_manager=MagicMock(),
        )

        summary = await svc.reload_mcp_servers()

        mcp.shutdown.assert_awaited_once()
        self.assertTrue(summary["disabled"])
        self.assertEqual(summary["reconnected"], 0)


class TestSetActiveProfileOAuthRefresh(unittest.IsolatedAsyncioTestCase):
    async def test_reloads_profile_registry_before_reporting_missing_profile(self) -> None:
        """A token created after daemon startup must be activatable via RPC."""
        profile = SimpleNamespace(
            name="openai-oauth",
            provider="openai_responses",
            model="gpt-5.4",
            base_url="https://chatgpt.com/backend-api/codex",
            api_key="token",
            extra_headers={},
            auth_type="oauth",
        )
        manager = MagicMock(
            spec=[
                "set_active_profile",
                "get_active_profile",
                "get_profile_names",
                "get_profile",
                "reload",
            ]
        )
        manager.set_active_profile.side_effect = [False, True]
        manager.get_active_profile.return_value = profile
        manager.get_profile_names.return_value = ["default", "openai-oauth"]
        manager.reload = MagicMock()

        svc = LocalStateService(llm_service=None, profile_manager=manager)

        snapshot = await svc.set_active_profile("openai-oauth", persist=False)

        manager.reload.assert_called_once_with()
        self.assertEqual(snapshot.name, "openai-oauth")
        self.assertTrue(snapshot.is_active)


class TestSetActiveProfileProviderReady(unittest.IsolatedAsyncioTestCase):
    async def test_waits_for_request_provider_reinitialize(self) -> None:
        """The RPC must not return while the old request provider is active."""
        profile = SimpleNamespace(
            name="openrouter",
            provider="openrouter",
            model="tencent/hy3:free",
            base_url="https://openrouter.ai/api/v1",
            supports_tools=True,
            temperature=0.7,
        )
        manager = MagicMock()
        manager.set_active_profile.return_value = True
        manager.get_active_profile.return_value = profile
        api_service = SimpleNamespace(reinitialize_provider=AsyncMock(return_value=True))
        llm = SimpleNamespace(api_service=api_service)

        svc = LocalStateService(llm_service=llm, profile_manager=manager)

        snapshot = await svc.set_active_profile("openrouter", persist=False)

        api_service.reinitialize_provider.assert_awaited_once_with(profile)
        self.assertEqual(snapshot.name, "openrouter")

    async def test_stale_failure_does_not_restore_over_later_successful_switch(self) -> None:
        """A failed in-flight activation must not undo a newer profile choice."""
        profiles = {
            name: SimpleNamespace(
                name=name,
                provider="openai",
                model="gpt-4o-mini",
                base_url="https://api.openai.com/v1",
                supports_tools=True,
                temperature=0.7,
            )
            for name in ("prior", "failed", "later")
        }
        active = {"profile": profiles["prior"]}
        manager = MagicMock()
        manager.get_profile.side_effect = profiles.get
        manager.get_active_profile.side_effect = lambda: active["profile"]
        selected: list[tuple[str, bool]] = []

        def select_profile(name: str, *, persist: bool) -> bool:
            selected.append((name, persist))
            active["profile"] = profiles[name]
            return True

        manager.set_active_profile.side_effect = select_profile
        failure_started = asyncio.Event()
        finish_failure = asyncio.Event()
        reinitialized: list[str] = []

        async def reinitialize_provider(profile):
            reinitialized.append(profile.name)
            if profile.name == "failed":
                failure_started.set()
                await finish_failure.wait()
                return False
            return True

        api_service = SimpleNamespace(reinitialize_provider=reinitialize_provider)
        svc = LocalStateService(
            llm_service=SimpleNamespace(api_service=api_service),
            profile_manager=manager,
        )

        failed_switch = asyncio.create_task(
            svc.set_active_profile("failed", persist=False)
        )
        await asyncio.wait_for(failure_started.wait(), timeout=1)
        await svc.set_active_profile("later", persist=False)
        self.assertIs(active["profile"], profiles["later"])

        finish_failure.set()
        with self.assertRaises(ProfileActivationError) as caught:
            await failed_switch

        self.assertFalse(caught.exception.previous_profile_restored)
        self.assertIs(active["profile"], profiles["later"])
        self.assertEqual(reinitialized, ["failed", "later"])
        self.assertEqual(selected, [("failed", False), ("later", False)])


class TestRemoteStateProfileActivationErrors(unittest.TestCase):
    def test_reconstructs_typed_profile_activation_error(self) -> None:
        with self.assertRaises(ValueError) as caught:
            _raise_for_error(
                {
                    "error": "provider activation failed",
                    "error_code": "profile_activation_failed",
                    "previous_profile_restored": True,
                }
            )

        self.assertEqual(type(caught.exception).__name__, "ProfileActivationError")
        self.assertTrue(caught.exception.previous_profile_restored)


# === Agents ===


class TestGetActiveAgent(unittest.IsolatedAsyncioTestCase):
    async def test_returns_empty_when_no_agent_manager(self) -> None:
        svc = LocalStateService(
            llm_service=_make_llm_service(),
            profile_manager=MagicMock(),
            agent_manager=None,
        )
        snap = await svc.get_active_agent()
        self.assertEqual(snap.name, "")
        self.assertFalse(snap.is_active)

    async def test_returns_snapshot_from_manager(self) -> None:
        agent = _make_agent(
            name="backend",
            description="backend engineer",
            profile="claude",
            default_skills=["tdd"],
            active_skills=["tdd", "code-review"],
            skills={
                "tdd": _make_skill("tdd"),
                "code-review": _make_skill("code-review"),
                "docs": _make_skill("docs"),
            },
        )
        mgr = _make_agent_manager(active=agent)
        svc = LocalStateService(
            llm_service=_make_llm_service(),
            profile_manager=MagicMock(),
            agent_manager=mgr,
        )
        snap = await svc.get_active_agent()
        self.assertEqual(snap.name, "backend")
        self.assertEqual(snap.description, "backend engineer")
        self.assertEqual(snap.profile, "claude")
        self.assertTrue(snap.is_active)
        self.assertEqual(sorted(snap.available_skills), ["code-review", "docs", "tdd"])
        self.assertEqual(sorted(snap.active_skills), ["code-review", "tdd"])
        self.assertEqual(snap.default_skills, ["tdd"])

    async def test_empty_agent_manager_returns_empty_snapshot(self) -> None:
        mgr = _make_agent_manager(active=None)
        svc = LocalStateService(
            llm_service=_make_llm_service(),
            profile_manager=MagicMock(),
            agent_manager=mgr,
        )
        snap = await svc.get_active_agent()
        self.assertEqual(snap.name, "")
        self.assertFalse(snap.is_active)


class TestListAgents(unittest.IsolatedAsyncioTestCase):
    async def test_list_agents_marks_active(self) -> None:
        alice = _make_agent(name="alice")
        bob = _make_agent(name="bob")
        mgr = _make_agent_manager(active=alice, registry={"alice": alice, "bob": bob})
        svc = LocalStateService(
            llm_service=_make_llm_service(),
            profile_manager=MagicMock(),
            agent_manager=mgr,
        )
        listing = await svc.list_agents()
        self.assertIsInstance(listing, AgentListSnapshot)
        self.assertEqual(listing.active, "alice")
        names = {a.name for a in listing.agents}
        self.assertEqual(names, {"alice", "bob"})
        actives = [a for a in listing.agents if a.is_active]
        self.assertEqual(len(actives), 1)
        self.assertEqual(actives[0].name, "alice")

    async def test_list_agents_no_manager(self) -> None:
        svc = LocalStateService(
            llm_service=_make_llm_service(),
            profile_manager=MagicMock(),
            agent_manager=None,
        )
        listing = await svc.list_agents()
        self.assertEqual(listing.active, "")
        self.assertEqual(listing.agents, [])


class TestSetAgent(unittest.IsolatedAsyncioTestCase):
    async def test_set_agent_success(self) -> None:
        alice = _make_agent(name="alice")
        bob = _make_agent(name="bob")
        mgr = _make_agent_manager(active=alice, registry={"alice": alice, "bob": bob})
        llm = _make_llm_service()
        svc = LocalStateService(
            llm_service=llm, profile_manager=MagicMock(), agent_manager=mgr
        )
        snap = await svc.set_agent("bob")
        self.assertEqual(snap.name, "bob")
        self.assertTrue(snap.is_active)
        mgr.set_active_agent.assert_called_with("bob")
        llm.rebuild_system_prompt.assert_called_once()

    async def test_set_agent_unknown_raises(self) -> None:
        alice = _make_agent(name="alice")
        mgr = _make_agent_manager(active=alice, registry={"alice": alice})
        svc = LocalStateService(
            llm_service=_make_llm_service(),
            profile_manager=MagicMock(),
            agent_manager=mgr,
        )
        with self.assertRaises(ValueError) as cm:
            await svc.set_agent("nonexistent")
        self.assertIn("agent not found", str(cm.exception))

    async def test_set_agent_empty_name_raises(self) -> None:
        svc = LocalStateService(
            llm_service=_make_llm_service(),
            profile_manager=MagicMock(),
            agent_manager=_make_agent_manager(),
        )
        with self.assertRaises(ValueError):
            await svc.set_agent("")
        with self.assertRaises(ValueError):
            await svc.set_agent("   ")

    async def test_set_agent_no_manager_raises(self) -> None:
        svc = LocalStateService(
            llm_service=_make_llm_service(),
            profile_manager=MagicMock(),
            agent_manager=None,
        )
        with self.assertRaises(ValueError):
            await svc.set_agent("alice")

    async def test_set_agent_handles_async_rebuild(self) -> None:
        """rebuild_system_prompt may be async. Verify we await it."""
        alice = _make_agent(name="alice")
        mgr = _make_agent_manager(active=alice, registry={"alice": alice})
        llm = _make_llm_service()
        rebuild_mock = AsyncMock()
        llm.rebuild_system_prompt = rebuild_mock
        svc = LocalStateService(
            llm_service=llm, profile_manager=MagicMock(), agent_manager=mgr
        )
        await svc.set_agent("alice")
        rebuild_mock.assert_awaited_once()


class TestClearAgent(unittest.IsolatedAsyncioTestCase):
    async def test_clear_agent_returns_previous_snapshot(self) -> None:
        alice = _make_agent(name="alice")
        mgr = _make_agent_manager(active=alice, registry={"alice": alice})
        llm = _make_llm_service()
        svc = LocalStateService(
            llm_service=llm, profile_manager=MagicMock(), agent_manager=mgr
        )
        snap = await svc.clear_agent()
        # Returned snapshot is the agent that was cleared, marked inactive.
        self.assertEqual(snap.name, "alice")
        self.assertFalse(snap.is_active)
        mgr.clear_active_agent.assert_called_once()
        llm.rebuild_system_prompt.assert_called_once()

    async def test_clear_agent_when_none_active(self) -> None:
        mgr = _make_agent_manager(active=None)
        svc = LocalStateService(
            llm_service=_make_llm_service(),
            profile_manager=MagicMock(),
            agent_manager=mgr,
        )
        snap = await svc.clear_agent()
        self.assertEqual(snap.name, "")
        self.assertFalse(snap.is_active)


# === Skills ===


class TestListSkills(unittest.IsolatedAsyncioTestCase):
    async def test_list_skills_for_active_agent(self) -> None:
        agent = _make_agent(
            name="coder",
            active_skills=["tdd"],
            skills={
                "tdd": _make_skill("tdd", "Test-driven development", "body1"),
                "refactor": _make_skill("refactor", "Refactor code", "body2"),
            },
        )
        mgr = _make_agent_manager(active=agent, registry={"coder": agent})
        svc = LocalStateService(
            llm_service=_make_llm_service(),
            profile_manager=MagicMock(),
            agent_manager=mgr,
        )
        snap = await svc.list_skills()
        self.assertIsInstance(snap, SkillListSnapshot)
        self.assertEqual(snap.agent_name, "coder")
        names = {s.name for s in snap.skills}
        self.assertEqual(names, {"tdd", "refactor"})
        tdd = next(s for s in snap.skills if s.name == "tdd")
        self.assertTrue(tdd.active)
        self.assertEqual(tdd.description, "Test-driven development")
        self.assertEqual(tdd.content_length, len("body1"))
        refactor = next(s for s in snap.skills if s.name == "refactor")
        self.assertFalse(refactor.active)

    async def test_list_skills_for_named_agent(self) -> None:
        alice = _make_agent(
            name="alice",
            active_skills=[],
            skills={"tdd": _make_skill("tdd")},
        )
        bob = _make_agent(
            name="bob",
            skills={"docs": _make_skill("docs")},
        )
        mgr = _make_agent_manager(active=alice, registry={"alice": alice, "bob": bob})
        svc = LocalStateService(
            llm_service=_make_llm_service(),
            profile_manager=MagicMock(),
            agent_manager=mgr,
        )
        snap = await svc.list_skills("bob")
        self.assertEqual(snap.agent_name, "bob")
        self.assertEqual([s.name for s in snap.skills], ["docs"])

    async def test_list_skills_unknown_agent(self) -> None:
        mgr = _make_agent_manager(active=None, registry={})
        svc = LocalStateService(
            llm_service=_make_llm_service(),
            profile_manager=MagicMock(),
            agent_manager=mgr,
        )
        snap = await svc.list_skills("nonexistent")
        self.assertEqual(snap.agent_name, "nonexistent")
        self.assertEqual(snap.skills, [])


class TestActivateSkill(unittest.IsolatedAsyncioTestCase):
    async def test_activate_calls_injection_primitive(self) -> None:
        agent = _make_agent(
            name="coder",
            active_skills=[],
            skills={"tdd": _make_skill("tdd", "TDD skill", "tdd body content")},
        )
        mgr = _make_agent_manager(active=agent, registry={"coder": agent})
        llm = _make_llm_service()
        svc = LocalStateService(
            llm_service=llm, profile_manager=MagicMock(), agent_manager=mgr
        )
        snap = await svc.activate_skill("tdd")
        # The agent's load_skill was called
        agent.load_skill.assert_called_with("tdd")
        # inject_system_message was called with something containing the skill body
        self.assertTrue(llm.inject_system_message.called)
        call_args = llm.inject_system_message.call_args
        body = call_args[0][0]
        self.assertIn("tdd", body)
        self.assertIn("tdd body content", body)
        self.assertIn("loaded", body)
        # The returned snapshot has up-to-date state
        self.assertIsInstance(snap, SkillListSnapshot)

    async def test_activate_unknown_skill_raises(self) -> None:
        agent = _make_agent(
            name="coder",
            skills={"tdd": _make_skill("tdd")},
        )
        mgr = _make_agent_manager(active=agent, registry={"coder": agent})
        svc = LocalStateService(
            llm_service=_make_llm_service(),
            profile_manager=MagicMock(),
            agent_manager=mgr,
        )
        with self.assertRaises(ValueError) as cm:
            await svc.activate_skill("nonexistent")
        self.assertIn("skill not found", str(cm.exception))

    async def test_activate_without_active_agent_raises(self) -> None:
        mgr = _make_agent_manager(active=None)
        svc = LocalStateService(
            llm_service=_make_llm_service(),
            profile_manager=MagicMock(),
            agent_manager=mgr,
        )
        with self.assertRaises(ValueError) as cm:
            await svc.activate_skill("tdd")
        self.assertIn("no active agent", str(cm.exception))

    async def test_activate_empty_name_raises(self) -> None:
        svc = LocalStateService(
            llm_service=_make_llm_service(),
            profile_manager=MagicMock(),
            agent_manager=_make_agent_manager(),
        )
        with self.assertRaises(ValueError):
            await svc.activate_skill("")
        with self.assertRaises(ValueError):
            await svc.activate_skill("   ")

    async def test_activate_fallback_appends_to_history(self) -> None:
        """When llm_service has no inject_system_message, activation
        should fall back to appending directly to conversation_history."""
        agent = _make_agent(
            name="coder",
            active_skills=[],
            skills={"tdd": _make_skill("tdd", "TDD", "body content")},
        )
        mgr = _make_agent_manager(active=agent, registry={"coder": agent})
        llm = _make_llm_service(with_inject=False)
        svc = LocalStateService(
            llm_service=llm, profile_manager=MagicMock(), agent_manager=mgr
        )
        # Should not raise even without the canonical primitive.
        await svc.activate_skill("tdd")
        # Verify the skill loaded on the agent and history got one entry
        agent.load_skill.assert_called_with("tdd")
        self.assertEqual(len(llm.conversation_history), 1)


class TestDeactivateSkill(unittest.IsolatedAsyncioTestCase):
    async def test_deactivate_success(self) -> None:
        agent = _make_agent(
            name="coder",
            active_skills=["tdd"],
            skills={"tdd": _make_skill("tdd")},
        )
        mgr = _make_agent_manager(active=agent, registry={"coder": agent})
        llm = _make_llm_service()
        svc = LocalStateService(
            llm_service=llm, profile_manager=MagicMock(), agent_manager=mgr
        )
        snap = await svc.deactivate_skill("tdd")
        agent.unload_skill.assert_called_with("tdd")
        # inject called with unloaded marker
        self.assertTrue(llm.inject_system_message.called)
        call_args = llm.inject_system_message.call_args
        body = call_args[0][0]
        self.assertIn("unloaded", body)
        self.assertIsInstance(snap, SkillListSnapshot)

    async def test_deactivate_not_active_raises(self) -> None:
        agent = _make_agent(
            name="coder",
            active_skills=[],
            skills={"tdd": _make_skill("tdd")},
        )
        mgr = _make_agent_manager(active=agent, registry={"coder": agent})
        svc = LocalStateService(
            llm_service=_make_llm_service(),
            profile_manager=MagicMock(),
            agent_manager=mgr,
        )
        with self.assertRaises(ValueError) as cm:
            await svc.deactivate_skill("tdd")
        self.assertIn("not active", str(cm.exception))

    async def test_deactivate_empty_name_raises(self) -> None:
        svc = LocalStateService(
            llm_service=_make_llm_service(),
            profile_manager=MagicMock(),
            agent_manager=_make_agent_manager(),
        )
        with self.assertRaises(ValueError):
            await svc.deactivate_skill("")


# === System prompt ===


class TestGetSystemPrompt(unittest.IsolatedAsyncioTestCase):
    async def test_returns_empty_when_no_llm_service(self) -> None:
        svc = LocalStateService(
            llm_service=None, profile_manager=MagicMock(), agent_manager=None
        )
        snap = await svc.get_system_prompt()
        self.assertIsInstance(snap, SystemPromptSnapshot)
        self.assertEqual(snap.content, "")
        self.assertEqual(snap.size_chars, 0)

    async def test_reads_from_system_prompt_attribute(self) -> None:
        llm = _make_llm_service()
        llm.system_prompt = "You are a test assistant."
        # Make sure get_current_system_prompt is not present so we fall
        # through to the attribute reader.
        if hasattr(llm, "get_current_system_prompt"):
            del llm.get_current_system_prompt
        # Also remove _cli_system_prompt_file so source detection picks
        # "default" rather than "file"
        if hasattr(llm, "_cli_system_prompt_file"):
            del llm._cli_system_prompt_file
        svc = LocalStateService(
            llm_service=llm, profile_manager=MagicMock(), agent_manager=None
        )
        snap = await svc.get_system_prompt()
        self.assertEqual(snap.content, "You are a test assistant.")
        self.assertEqual(snap.size_chars, len("You are a test assistant."))


class TestSetSystemPrompt(unittest.IsolatedAsyncioTestCase):
    async def test_set_via_attribute_assign(self) -> None:
        # Use a bare class (not MagicMock) so hasattr only returns True
        # for attributes we explicitly define, forcing the set_system_prompt
        # code path to fall through to the attribute-assign branch.
        class _BareLlm:
            system_prompt = ""

            def rebuild_system_prompt(self) -> None:
                return None

        llm = _BareLlm()
        svc = LocalStateService(
            llm_service=llm, profile_manager=MagicMock(), agent_manager=None
        )
        snap = await svc.set_system_prompt(
            "New prompt content", source="file", path="/tmp/p.md"
        )
        self.assertEqual(snap.source, "file")
        self.assertEqual(snap.path, "/tmp/p.md")
        self.assertEqual(snap.content, "New prompt content")
        self.assertEqual(snap.size_chars, len("New prompt content"))
        # The attribute was actually set on the llm service
        self.assertEqual(llm.system_prompt, "New prompt content")

    async def test_set_via_set_system_prompt_content_method(self) -> None:
        """When llm_service has a set_system_prompt_content method,
        the state service should prefer that over raw attribute assignment."""
        calls: list[str] = []

        class _LlmWithMethod:
            def set_system_prompt_content(self, content: str) -> None:
                calls.append(content)

            def rebuild_system_prompt(self) -> None:
                return None

        llm = _LlmWithMethod()
        svc = LocalStateService(
            llm_service=llm, profile_manager=MagicMock(), agent_manager=None
        )
        snap = await svc.set_system_prompt("via method", source="inline")
        self.assertEqual(snap.content, "via method")
        self.assertEqual(calls, ["via method"])

    async def test_empty_content_raises(self) -> None:
        svc = LocalStateService(
            llm_service=_make_llm_service(),
            profile_manager=MagicMock(),
            agent_manager=None,
        )
        with self.assertRaises(ValueError):
            await svc.set_system_prompt("")
        with self.assertRaises(ValueError):
            await svc.set_system_prompt("   \n\n   ")

    async def test_oversize_content_raises(self) -> None:
        svc = LocalStateService(
            llm_service=_make_llm_service(),
            profile_manager=MagicMock(),
            agent_manager=None,
        )
        huge = "x" * (1_048_577)  # 1 MB + 1 byte
        with self.assertRaises(ValueError) as cm:
            await svc.set_system_prompt(huge)
        self.assertIn("too large", str(cm.exception))

    async def test_non_string_content_raises(self) -> None:
        svc = LocalStateService(
            llm_service=_make_llm_service(),
            profile_manager=MagicMock(),
            agent_manager=None,
        )
        with self.assertRaises(ValueError):
            await svc.set_system_prompt(12345)  # type: ignore[arg-type]

    async def test_no_llm_service_raises(self) -> None:
        svc = LocalStateService(
            llm_service=None, profile_manager=MagicMock(), agent_manager=None
        )
        with self.assertRaises(ValueError):
            await svc.set_system_prompt("prompt")


# === Snapshot round-trips (wire safety) ===


class TestSnapshotRoundTrips(unittest.TestCase):
    """Ensure the new snapshot DTOs survive to_dict / from_dict."""

    def test_agent_snapshot_round_trip(self) -> None:
        original = AgentSnapshot(
            name="coder",
            description="writes code",
            profile="claude",
            active_skills=["tdd"],
            available_skills=["tdd", "refactor"],
            default_skills=["tdd"],
            is_active=True,
            source="bundled",
        )
        data = original.to_dict()
        restored = AgentSnapshot.from_dict(data)
        self.assertEqual(restored, original)

    def test_agent_list_snapshot_round_trip(self) -> None:
        original = AgentListSnapshot(
            active="alice",
            agents=[
                AgentSnapshot(name="alice", is_active=True),
                AgentSnapshot(name="bob", is_active=False),
            ],
        )
        data = original.to_dict()
        restored = AgentListSnapshot.from_dict(data)
        self.assertEqual(restored.active, "alice")
        self.assertEqual(len(restored.agents), 2)
        self.assertEqual(restored.agents[0].name, "alice")

    def test_skill_info_round_trip(self) -> None:
        original = SkillInfo(
            name="tdd",
            description="Test-driven development",
            active=True,
            source="bundled",
            content_length=512,
        )
        data = original.to_dict()
        restored = SkillInfo.from_dict(data)
        self.assertEqual(restored, original)

    def test_skill_list_snapshot_round_trip(self) -> None:
        original = SkillListSnapshot(
            agent_name="coder",
            skills=[
                SkillInfo(name="tdd", active=True),
                SkillInfo(name="refactor", active=False),
            ],
        )
        data = original.to_dict()
        restored = SkillListSnapshot.from_dict(data)
        self.assertEqual(restored.agent_name, "coder")
        self.assertEqual(len(restored.skills), 2)

    def test_system_prompt_snapshot_round_trip(self) -> None:
        original = SystemPromptSnapshot(
            source="file",
            path="/tmp/prompt.md",
            content="Be helpful.",
            size_chars=len("Be helpful."),
            rendered_tags=["project_tree"],
        )
        data = original.to_dict()
        restored = SystemPromptSnapshot.from_dict(data)
        self.assertEqual(restored, original)


if __name__ == "__main__":
    unittest.main()


class TestSystemInfoVoice(unittest.IsolatedAsyncioTestCase):
    """The web mic reads voice mode from the daemon's system snapshot."""

    async def test_system_info_reports_voice_mode(self) -> None:
        voice = SimpleNamespace(status=lambda: {"requested": True, "running": False})

        class EventBus:
            def get_service(self, name: str):
                return voice if name == "voice_plugin" else None

        svc = LocalStateService(
            llm_service=None, profile_manager=MagicMock(), event_bus=EventBus()
        )

        snap = await svc.get_system_info()

        self.assertTrue(snap.voice_requested)
        self.assertFalse(snap.voice_running)
        # The engine reads it through the RPC wire format.
        wire = type(snap).from_dict(snap.to_dict())
        self.assertTrue(wire.voice_requested)

    async def test_system_info_without_voice_plugin_reports_off(self) -> None:
        class EventBus:
            def get_service(self, name: str):
                return None

        svc = LocalStateService(
            llm_service=None, profile_manager=MagicMock(), event_bus=EventBus()
        )

        snap = await svc.get_system_info()

        self.assertFalse(snap.voice_requested)
        self.assertFalse(snap.voice_running)


class TestSetActiveProfileACP(unittest.IsolatedAsyncioTestCase):
    async def test_acp_activation_uses_orchestrator_and_skips_native_reinit(self):
        profile = SimpleNamespace(name="claude-code", provider="acp", command=("fake",))
        manager = MagicMock()
        manager.set_active_profile.return_value = True
        manager.get_profile.return_value = profile
        manager.get_active_profile.side_effect = [
            SimpleNamespace(name="native", provider="openai"), profile
        ]
        orchestrator = SimpleNamespace(close=AsyncMock(), start=AsyncMock())
        bus = SimpleNamespace(get_service=lambda name: orchestrator if name == "acp_orchestrator" else None)
        api = SimpleNamespace(reinitialize_provider=AsyncMock())
        svc = LocalStateService(
            llm_service=SimpleNamespace(api_service=api),
            profile_manager=manager,
            event_bus=bus,
        )
        svc._profile_to_snapshot = lambda value, **kwargs: ProfileSnapshot(name=value.name)
        snapshot = await svc.set_active_profile("claude-code")
        orchestrator.close.assert_awaited_once()
        orchestrator.start.assert_awaited_once_with(profile)
        api.reinitialize_provider.assert_not_awaited()
        self.assertEqual(snapshot.name, "claude-code")
