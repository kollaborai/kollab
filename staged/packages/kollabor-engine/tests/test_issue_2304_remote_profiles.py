"""#2304: Session settings of an agent on another computer list that computer's profiles.

A pick there is applied by the agent's own daemon against its own profiles, so the
chips come from that daemon too, not from this engine's profile list.
"""

from types import SimpleNamespace

import kollabor_engine.routes.profiles as profiles_route
import kollabor_engine.server as server
import pytest
from fastapi import HTTPException

from kollabor.state.snapshots import ProfileListSnapshot, ProfileSnapshot

FAR = ProfileListSnapshot(
    active="far",
    profiles=[
        ProfileSnapshot(
            name="far",
            model="far-model",
            provider="openai",
            endpoint="https://far.example/v1?key=hidden",
            is_active=True,
        )
    ],
)


class _DaemonState:
    def __init__(self, answer=FAR):
        self.answer = answer

    async def list_profiles(self):
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer


def _registry(monkeypatch, **sessions):
    monkeypatch.setattr(server, "get_session_registry", lambda: sessions)


@pytest.mark.asyncio
async def test_a_remote_session_lists_the_other_computers_profiles(monkeypatch):
    _registry(monkeypatch, s1=SimpleNamespace(device="other", alive=True, state=_DaemonState()))

    answer = await profiles_route.list_profiles(session="s1")

    assert answer["active"] == "far"
    assert [(p["name"], p["model"], p["provider"]) for p in answer["profiles"]] == [("far", "far-model", "openai")]
    assert "hidden" not in str(answer), "the other computer's endpoint is not sent to the browser"


@pytest.mark.asyncio
async def test_an_unknown_or_stopped_session_is_refused(monkeypatch):
    _registry(monkeypatch, stopped=SimpleNamespace(device="other", alive=False, state=_DaemonState()))

    with pytest.raises(HTTPException) as unknown:
        await profiles_route.list_profiles(session="gone")
    with pytest.raises(HTTPException) as stopped:
        await profiles_route.list_profiles(session="stopped")

    assert (unknown.value.status_code, stopped.value.status_code) == (404, 409)


@pytest.mark.asyncio
async def test_a_daemon_that_cannot_answer_is_502(monkeypatch):
    _registry(monkeypatch, s1=SimpleNamespace(device="other", alive=True, state=_DaemonState(RuntimeError("down"))))

    with pytest.raises(HTTPException) as caught:
        await profiles_route.list_profiles(session="s1")

    assert caught.value.status_code == 502
