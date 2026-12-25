"""ACP sessions expose the same spend state as other sessions."""

from types import SimpleNamespace

from kollabor_engine.session import EngineSession


def test_acp_session_exposes_spend_limit():
    session = EngineSession("s-3559", SimpleNamespace(name="claude", provider="acp", model=""))
    state = {"limit_usd": 1, "used_usd": 0.5, "price_known": True, "paused": False}
    session.spend_limit = state
    assert session.to_dict()["spend_limit"] == state
