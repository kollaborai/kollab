"""The chat stream test registry must not leak into engine routes."""

from kollabor_engine import server

from test_chat_stream_routes import _install_client


def test_chat_stream_registry_isolated_and_restored(monkeypatch):
    original_sessions = server._sessions

    _client, session = _install_client(monkeypatch, bypass_auth=True)

    assert server._sessions == {"s1": session}
    assert server._sessions is not original_sessions

    monkeypatch.undo()
    assert server._sessions is original_sessions
