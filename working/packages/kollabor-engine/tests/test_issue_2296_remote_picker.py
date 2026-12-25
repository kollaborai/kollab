"""#2296: the model picker of an agent on another computer lists that computer's own choices.

The agent's folder exists only on the other computer, so the engine here cannot read it
(``folder_or_400`` answered 400 and the picker said "The full model list did not load").
A pick is applied by the agent's own daemon, so its rows come from that daemon too.
"""

from types import SimpleNamespace

import kollabor_engine.routes.profiles as profiles_route
import kollabor_engine.server as server
import pytest
from fastapi import HTTPException

ROWS = {
    "choices": [{"profile": "far", "provider": "openai", "model": "far-model", "effort": ""}],
    "discovery": {},
}


class _DaemonState:
    """The remote session's state: its RPCs reach the daemon on the other computer."""

    def __init__(self, answer=ROWS):
        self.answer = answer
        self.asked: list[bool] = []

    async def list_model_choices(self, refresh: bool = False):
        self.asked.append(refresh)
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer


def _registry(monkeypatch, **sessions):
    monkeypatch.setattr(server, "get_session_registry", lambda: sessions)


@pytest.mark.asyncio
async def test_a_remote_session_lists_the_other_computers_own_choices(monkeypatch):
    state = _DaemonState()
    _registry(monkeypatch, s1=SimpleNamespace(device="other", alive=True, state=state))

    answer = await profiles_route.list_choices(workspace="/only/on/the/other/computer", session="s1", refresh=True)

    assert answer == ROWS
    assert state.asked == [True]  # Retry probes again over there


@pytest.mark.asyncio
async def test_an_unknown_session_is_404(monkeypatch):
    _registry(monkeypatch)

    with pytest.raises(HTTPException) as caught:
        await profiles_route.list_choices(session="gone")

    assert caught.value.status_code == 404


@pytest.mark.asyncio
async def test_a_daemon_that_cannot_answer_is_502(monkeypatch):
    state = _DaemonState(answer=RuntimeError("method not found"))
    _registry(monkeypatch, s1=SimpleNamespace(device="other", alive=True, state=state))

    with pytest.raises(HTTPException) as caught:
        await profiles_route.list_choices(session="s1")

    assert caught.value.status_code == 502
