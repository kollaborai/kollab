"""A chat that began with New Chat has its own history file, so a restarted agent finds it (#3592)."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio

from kollabor.llm.session_manager import SessionManager
from kollabor.state.local import LocalStateService
from kollabor_ai.conversation_logger import KollaborConversationLogger
from kollabor_ai.conversation_manager import ConversationManager
from kollabor_events.data_models import ConversationMessage
from plugins.hub.plugin import HubPlugin


class Agent:
    """One run of an agent: its real conversation manager, history file writer and state service."""

    def __init__(self, folder: Path) -> None:
        config = SimpleNamespace(_conversations_dir=folder, get=lambda _key, default=None: default)
        self.writer = KollaborConversationLogger(folder)
        self.manager = ConversationManager(config, self.writer)
        self.model = SimpleNamespace(session_id=self.writer.session_id)
        self.model.set_session_id = lambda value: setattr(self.model, "session_id", value)
        self.history: list[ConversationMessage] = []
        prompt = SimpleNamespace(build=lambda: "the system prompt")
        session = SessionManager(self.writer, self.manager, config, None, self.model, prompt)
        self.state = LocalStateService(
            SimpleNamespace(
                conversation_manager=self.manager,
                conversation_logger=self.writer,
                api_service=self.model,
                conversation_history=self.history,
                _initialize_conversation=lambda: session.initialize_conversation(self.history, self.add),
            ),
            None,
        )

    def add(self, message: ConversationMessage) -> None:
        self.history.append(message)
        self.manager.add_message(message.role, message.content, metadata=message.metadata)

    async def start(self) -> "Agent":
        await self.state._llm_service._initialize_conversation()
        await self.writer.log_conversation_start()
        return self

    async def say(self, text: str) -> None:
        self.add(ConversationMessage(role="user", content=text))
        await self.writer.log_user_message(text)

    @property
    def said(self) -> list[str]:
        return [m.content for m in self.history if not m.metadata.get("system_initialization")]


def rows(folder: Path, chat: str) -> list[dict]:
    return [json.loads(line) for line in (folder / f"{chat}.jsonl").read_text().splitlines()]


@pytest_asyncio.fixture
async def agent(tmp_path):
    agent = await Agent(tmp_path).start()
    await agent.say("first chat")
    return agent


@pytest.mark.asyncio
async def test_new_chat_takes_the_file_and_the_model_connection_along(agent):
    first = agent.manager.current_session_id
    await agent.state.restart_session()

    assert agent.manager.current_session_id != first
    assert agent.writer.session_id == agent.manager.current_session_id
    assert agent.model.session_id == agent.manager.current_session_id


@pytest.mark.asyncio
async def test_a_restarted_agent_opens_the_chat_that_began_with_new_chat(agent, tmp_path):
    await agent.state.restart_session()
    await agent.say("second chat")

    restarted = await Agent(tmp_path).start()
    await restarted.state.resume_conversation(agent.manager.current_session_id)

    assert restarted.said == ["second chat"]


@pytest.mark.asyncio
async def test_each_chat_is_only_in_its_own_file_and_starts_like_a_new_agents(agent, tmp_path):
    first = agent.manager.current_session_id
    start = [row["type"] for row in rows(tmp_path, first)[:2]]
    await agent.state.restart_session()
    await agent.say("second chat")
    second = agent.manager.current_session_id

    assert [row["type"] for row in rows(tmp_path, second)[:2]] == start
    assert "second chat" not in (tmp_path / f"{first}.jsonl").read_text()
    assert "first chat" not in (tmp_path / f"{second}.jsonl").read_text()


@pytest.mark.asyncio
async def test_the_hub_record_follows_the_open_chat(monkeypatch):
    plugin = HubPlugin()
    writer = SimpleNamespace(session_file=Path("second.jsonl"))
    plugin.event_bus = SimpleNamespace(
        get_service=lambda name: SimpleNamespace(conversation_logger=writer) if name == "llm_service" else None
    )
    plugin._identity = SimpleNamespace(session_log="first.jsonl")
    published = []

    def heartbeat():
        published.append(plugin._identity.session_log)
        raise asyncio.CancelledError  # one beat is enough

    plugin._presence = SimpleNamespace(heartbeat=heartbeat)
    plugin._refresh_presence_model = lambda: None
    await plugin._heartbeat_loop(0)

    assert published == ["second.jsonl"]
