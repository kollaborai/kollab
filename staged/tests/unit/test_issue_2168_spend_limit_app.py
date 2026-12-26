"""The app gives each agent its spend limit, and changing the limit or the model wakes what waited (#2168)."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio

from kollabor.llm.llm_coordinator import LLMService
from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor.state.remote import RemoteStateService
from kollabor_events.data_models import ConversationMessage

KNOWN, UNKNOWN = ("openai", "gpt-4o"), ("my-server", "home-made-model")


class Rpc:
    """The daemon's handlers, called the way a client's socket would."""

    def __init__(self, state):
        self.handlers = {}
        register_state_handlers(SimpleNamespace(register=self.handlers.__setitem__), state)

    async def call(self, name, params=None, timeout=None):
        return await self.handlers[name](params or {})


@pytest_asyncio.fixture
async def app(tmp_path, monkeypatch):
    monkeypatch.setattr("kollabor.llm.llm_coordinator.get_project_data_dir", lambda: tmp_path)
    config = MagicMock()
    config.get.side_effect = lambda _key, default=None: default
    bus = MagicMock()
    bus.emit_with_hooks = AsyncMock(return_value={})
    hub = SimpleNamespace(_identity=SimpleNamespace(identity="lapis"))
    bus.get_service.side_effect = lambda name: hub if name == "hub_plugin" else None
    llm = LLMService(config=config, event_bus=bus, renderer=MagicMock())
    llm.api_service = SimpleNamespace(current_request_task=None, _provider=None)
    use = lambda name: llm.api_service.__dict__.update(effective_provider_type=name[0], effective_model=name[1])  # noqa: E731
    use(KNOWN)
    calls = []

    async def model_call(*_args, **_kwargs):
        calls.append([row.content for row in llm.conversation_history])
        llm.conversation_history.append(ConversationMessage(role="assistant", content="done"))
        llm._queue_processor.turn_completed = True

    llm._queue_processor._execute_llm_turn_inner = model_call
    events = []
    monkeypatch.setattr(
        "kollabor_tui.display_tap.publish_semantic", lambda _bus, name, **fields: events.append((name, fields)),
    )
    state = LocalStateService(llm, None, event_bus=bus)
    yield SimpleNamespace(llm=llm, hub=hub, use=use, calls=calls, events=events, state=state, folder=tmp_path)
    for task in asyncio.all_tasks() - {asyncio.current_task()}:
        task.cancel()


async def cut_turn(app):
    """A turn that the $1 limit ended after a tool."""
    app.llm.session_stats["total_cost_usd"] = 1.2
    app.llm.spend_limit.set(1)
    app.llm.conversation_history.extend([
        ConversationMessage(role="user", content="fix it"), ConversationMessage(role="tool", content="result"),
    ])
    await app.llm._queue_processor.continue_conversation("parent")
    assert app.calls == []


async def until(condition):
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.01)


@pytest.mark.asyncio
async def test_the_limit_belongs_to_the_agent_and_its_model(app):
    limit = app.llm.spend_limit
    assert app.llm._queue_processor.spend_limit is limit
    assert await app.state.set_spend_limit(5) == {
        "limit_usd": 5, "used_usd": 0.0, "price_known": True, "paused": False,
    }
    app.hub._identity.identity = "opal"
    assert limit.limit_usd is None, "another agent's limit"
    app.hub._identity.identity = "lapis"
    app.use(UNKNOWN)
    assert await app.state.get_spend_limit() == {
        "limit_usd": 5, "used_usd": 0.0, "price_known": False, "paused": True,
    }


@pytest.mark.asyncio
async def test_an_agent_without_a_name_has_no_limit(app):
    app.hub._identity = None
    assert app.llm.spend_limit.limit_usd is None
    with pytest.raises(ValueError):
        await app.state.set_spend_limit(5)
    assert list(app.folder.glob("spend-limits.json")) == []


@pytest.mark.asyncio
async def test_a_restarting_agent_knows_its_limit_before_the_hub_is_ready(app):
    """The saved chat opens in that moment, and the page hears the limit with it."""
    app.llm.spend_limit.set(7)
    app.llm.event_bus.get_service.side_effect = {"state_service": app.state}.get
    app.state.set_context_identity("lapis")
    app.state._publish_spend_limit()
    assert app.events[-1] == ("spend_limit", {
        "state": {"limit_usd": 7, "used_usd": 0.0, "price_known": True, "paused": False},
    })


@pytest.mark.asyncio
async def test_a_local_agent_without_hub_can_set_its_spend_limit(app):
    app.hub._identity = None
    app.llm.event_bus.get_service.side_effect = {"state_service": app.state}.get
    app.state._agent_manager = SimpleNamespace(active_agent_name="coder")

    assert await app.state.set_spend_limit(5) == {
        "limit_usd": 5, "used_usd": 0.0, "price_known": True, "paused": False,
    }


@pytest.mark.asyncio
async def test_a_client_sets_and_reads_it(app):
    client = RemoteStateService(Rpc(app.state))
    assert (await client.set_spend_limit(20))["limit_usd"] == 20
    assert (await client.get_spend_limit())["limit_usd"] == 20
    assert (await client.set_spend_limit(None))["limit_usd"] is None
    for wrong in (True, 5.5, 0, 1001, "5"):
        with pytest.raises(ValueError):
            await client.set_spend_limit(wrong)
    assert app.events[-1] == (
        "spend_limit", {"state": {"limit_usd": None, "used_usd": 0.0, "price_known": True, "paused": False}},
    )


@pytest.mark.asyncio
async def test_a_raised_limit_goes_on_with_the_cut_turn(app):
    await cut_turn(app)
    await app.state.set_spend_limit(5)
    await until(lambda: app.calls)
    assert app.calls == [["fix it", "result"]]


@pytest.mark.asyncio
async def test_another_model_goes_on_too(app):
    await cut_turn(app)
    app.llm.session_stats["total_cost_usd"] = 0.2
    app.use(UNKNOWN)
    await asyncio.sleep(0.05)
    assert app.calls == []
    app.use(KNOWN)
    await until(lambda: app.calls)


@pytest.mark.asyncio
async def test_a_new_chat_starts_at_zero_and_keeps_the_limit(app):
    await cut_turn(app)
    app.llm.session_stats["total_estimated_cost_usd"] = 0.4
    await app.state.restart_session()
    assert app.events[-1] == (
        "spend_limit", {"state": {"limit_usd": 1, "used_usd": 0.0, "price_known": True, "paused": False}},
    )
    await asyncio.sleep(1.2)
    assert app.calls == [], "the old turn does not go on in the new chat"


@pytest.mark.asyncio
async def test_a_lower_limit_or_a_stopped_turn_starts_nothing(app):
    """A turn that a person stopped ends with a tool's result too. A new limit must not start it again."""
    app.llm.session_stats["total_cost_usd"] = 1.2
    app.llm.conversation_history.append(ConversationMessage(role="tool", content="cancelled"))
    for usd in (1, 5, None):
        await app.state.set_spend_limit(usd)
        await asyncio.sleep(0.02)
    assert app.calls == []
