"""The engine remembers the chat that is open now, not the agent's first one (#3592)."""

from types import SimpleNamespace

import pytest
from kollabor_engine.session import EngineSession


@pytest.fixture
def session(tmp_path):
    session = EngineSession(session_id="lapis", profile=None, workspace=str(tmp_path))
    session._disk_conversation_dir = lambda: tmp_path
    session.conversation_id = "first"
    session.saved = []
    session.on_persistence_changed = lambda changed: session.saved.append(changed.conversation_id)

    async def get_conversation(**_kwargs):
        return {"messages": [], "session_id": "second"}

    state = SimpleNamespace(get_conversation=get_conversation)
    session.daemon = SimpleNamespace(state=state, fan_out=lambda _event: None)
    return session


@pytest.mark.asyncio
async def test_the_engine_keeps_the_id_of_the_chat_that_is_open_now(session, tmp_path):
    (tmp_path / "second.jsonl").write_text("{}\n")

    await session.refresh_history()
    await session.refresh_history()

    assert session.conversation_id == "second"
    assert session.saved == ["second"]


@pytest.mark.asyncio
async def test_a_chat_without_a_history_file_does_not_replace_one_that_can_be_opened_again(session):
    await session.refresh_history()

    assert session.conversation_id == "first"
    assert session.saved == []
