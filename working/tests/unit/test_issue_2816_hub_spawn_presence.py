"""hub_spawn must not report success before the identity joins the roster (#2816)."""

from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from plugins.hub.plugin import HubPlugin


class _Presence:
    def __init__(self):
        self.identities = set()

    def scan_all_presence(self):
        return [SimpleNamespace(identity=name) for name in self.identities]


class _ChangeFeed:
    def __init__(self):
        self.released = []

    def get_claims(self, identity=None):
        return {"claims": {}}

    def claim(self, identity, path, task):
        return {"status": "claimed"}

    def release(self, identity, path):
        self.released.append((identity, path))
        return {"status": "released"}


class _Orchestrator:
    async def spawn(self, **kwargs):
        return True


class _EventBus:
    def __init__(self):
        self.orchestrator = SimpleNamespace(orchestrator=_Orchestrator())
        self.profile_manager = SimpleNamespace(
            active_profile_name="openai-oauth",
            get_profile=lambda _name: SimpleNamespace(
                provider="openai", get_provider=lambda: "openai"
            ),
        )
        self.agent_manager = SimpleNamespace(
            get_agent=lambda _name: SimpleNamespace(profile="")
        )

    def get_service(self, name):
        return {
            "agent_orchestrator": self.orchestrator,
            "agent_manager": self.agent_manager,
            "profile_manager": self.profile_manager,
        }.get(name)


class TestHubSpawnPresence(IsolatedAsyncioTestCase):
    async def test_spawn_tool_marks_missing_roster_identity_as_failure(self):
        plugin = HubPlugin(event_bus=_EventBus())
        plugin._identity = SimpleNamespace(identity="koordinator", profile="openai-oauth")
        plugin._presence = _Presence()
        plugin._change_feed = _ChangeFeed()
        persona = SimpleNamespace(name="beryl", agent="coder")

        with (
            patch.object(HubPlugin, "SPAWN_PRESENCE_TIMEOUT_SECONDS", 0.01),
            patch("plugins.hub.plugin.find_persona", return_value=None),
            patch("plugins.hub.plugin.roster_personas", return_value=[persona]),
        ):
            result = await plugin._handle_hub_spawn_tool(
                {
                    "id": "spawn-1",
                    "type": "hub_spawn",
                    "input": {"name": "coder", "type": "coder", "task": "inspect"},
                }
            )

        self.assertFalse(result.success)
        self.assertIn("beryl", result.error)

    async def test_spawn_reports_failure_and_releases_reservation_when_child_never_joins(self):
        plugin = HubPlugin(event_bus=_EventBus())
        plugin._identity = SimpleNamespace(identity="koordinator", profile="openai-oauth")
        plugin._presence = _Presence()
        plugin._change_feed = _ChangeFeed()
        persona = SimpleNamespace(name="beryl", agent="coder")

        with (
            patch.object(HubPlugin, "SPAWN_PRESENCE_TIMEOUT_SECONDS", 0.01),
            patch("plugins.hub.plugin.find_persona", return_value=None),
            patch("plugins.hub.plugin.roster_personas", return_value=[persona]),
        ):
            result = await plugin._handle_spawn_command(
                {"name": "coder", "task": "inspect", "agent_type_override": "coder"}
            )

        self.assertIn("error", result.lower())
        self.assertIn("beryl", result)
        self.assertIn("coder", result)
        self.assertEqual(
            plugin._change_feed.released, [("beryl", "hub_identity:beryl")]
        )

    async def test_spawn_timeout_returns_and_logs_captured_startup_output(self):
        plugin = HubPlugin(event_bus=_EventBus())
        plugin._identity = SimpleNamespace(identity="koordinator", profile="openai-oauth")
        plugin._presence = _Presence()
        plugin._change_feed = _ChangeFeed()
        plugin._get_orchestrator().orchestrator.capture_output = (
            lambda _identity, _lines: "BOOT FAILURE: missing config"
        )
        persona = SimpleNamespace(name="beryl", agent="coder")

        with (
            patch.object(
                HubPlugin, "SPAWN_PRESENCE_TIMEOUT_SECONDS", 0.01, create=True
            ),
            patch("plugins.hub.plugin.find_persona", return_value=None),
            patch("plugins.hub.plugin.roster_personas", return_value=[persona]),
            patch("plugins.hub.plugin.logger.error") as log_error,
        ):
            result = await plugin._handle_spawn_command(
                {"name": "coder", "task": "inspect", "agent_type_override": "coder"}
            )

        self.assertIn("BOOT FAILURE: missing config", result)
        self.assertIn("error", result.lower())
        log_error.assert_called_once()
        self.assertIn("BOOT FAILURE: missing config", str(log_error.call_args))
