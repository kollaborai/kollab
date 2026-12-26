"""A phone that pairs with the App Review computer finds the sample chat, also right after a clean start (#3581)."""

import importlib.util
import os
import sys
from pathlib import Path
from types import SimpleNamespace

from kollabor_engine.phone_link import PhoneLink, PhoneLinkHeldElsewhere

FOLDER = Path(__file__).resolve().parents[2] / "scripts" / "review_computer"
SPEC = importlib.util.spec_from_file_location(
    "review_computer_issue_3581", FOLDER / "review.py"
)
review = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(review)


def test_no_phone_comes_in_before_the_chat_is_there(monkeypatch, tmp_path):
    state, asked = tmp_path / ".kollab", []

    def lets_phones_in() -> bool:
        """The engine's own claim, which it needs before it answers any phone."""
        try:
            os.close(PhoneLink(object(), state / "phonelink")._claim_owner())
        except PhoneLinkHeldElsewhere:
            return False
        return True

    def engine(path, body=None, timeout=30):
        asked.append((path, lets_phones_in()))
        return {"session_id": "chat"}

    model = SimpleNamespace(
        Handler=object,
        ThreadingHTTPServer=lambda *_: SimpleNamespace(serve_forever=lambda: None),
    )
    monkeypatch.setitem(sys.modules, "demo_model", model)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(review, "STATE", state)
    monkeypatch.setattr(review, "PROJECT", tmp_path / "project")
    monkeypatch.setattr(review, "engine", engine)
    commands = SimpleNamespace(
        run=lambda *_, **__: None, Popen=lambda *_, **__: "engine"
    )
    monkeypatch.setattr(review, "subprocess", commands)
    monkeypatch.chdir(tmp_path)  # start_computer goes to the project

    assert review.start_computer() == ("engine", "chat")

    assert asked == [("/health", False), ("/sessions", False)]
    assert lets_phones_in(), "the door stays shut after the chat is there"
