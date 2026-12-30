"""The spend limit with a real engine and a real agent that runs a program like Claude Code or Codex (#3559).

The program is a small script in this file. Like Claude Code it says at the end of a turn what its process has cost so
far, $1.05 more each time; ``silent`` makes it say nothing, like Codex. CI runs this file only in a pull request that
changes it. It takes about a minute:

    python -m pytest tests/integration/test_issue_3559_acp_spend_limit_e2e.py
"""

from __future__ import annotations

import importlib.util
import json
import os
import secrets
import shutil
import sys
import tempfile
import time
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "spend_2168", Path(__file__).with_name("test_issue_2168_spend_limit_e2e.py"))
spend_2168 = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(spend_2168)
ui_stack, wait_for = spend_2168.ui_stack, spend_2168.wait_for

PROGRAM = '''
import json, pathlib, sys, threading
folder = pathlib.Path(sys.argv[1]); spent = 0.0; stop = threading.Event(); lock = threading.Lock()

def send(value):
    with lock:
        print(json.dumps({"jsonrpc": "2.0", **value}), flush=True)

def update(kind, **fields):
    send({"method": "session/update", "params": {"sessionId": "one", "update": {"sessionUpdate": kind, **fields}}})

def answer(ident, text):
    global spent
    spent += 1.05
    with (folder / "said.jsonl").open("a") as said:
        said.write(json.dumps(text) + "\\n")
    reply = "Working. " if "take your time" in text else "Done."
    update("agent_message_chunk", content={"type": "text", "text": reply})
    if not (folder / "silent").exists():
        update("usage_update", used=100, size=200000, cost={"amount": spent, "currency": "USD"})
    reason = "end_turn"
    if "take your time" in text and stop.wait(60):
        reason = "cancelled"
    send({"id": ident, "result": {"stopReason": reason}})

for line in sys.stdin:
    message = json.loads(line); method, ident = message.get("method"), message.get("id")
    if method == "initialize":
        send({"id": ident, "result": {"protocolVersion": 1, "agentInfo": {"name": "stand-in", "version": "1"},
              "agentCapabilities": {"loadSession": False, "promptCapabilities": {}}}})
    elif method == "session/new":
        send({"id": ident, "result": {"sessionId": "one"}})
    elif method == "session/prompt":
        stop.clear()
        text = " ".join(part.get("text", "") for part in message["params"]["prompt"])
        threading.Thread(target=answer, args=(ident, text), daemon=True).start()
    elif method == "session/cancel":
        stop.set()
    elif ident is not None and method:
        send({"id": ident, "error": {"code": -32601, "message": "method not found"}})
'''


class Stack(spend_2168.Stack):
    profile = "stand-in"

    def _profiles(self, base):
        self.base = base
        (base / "program.py").write_text(PROGRAM)
        return {"stand-in": {"provider": "acp", "command": [sys.executable, str(base / "program.py"), str(base)]}}

    @property
    def said(self) -> list[str]:
        """Every prompt that reached the program, in order."""
        path = self.base / "said.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def heard(self, text) -> bool:
        return any(text in prompt for prompt in self.said)

    def put(self, text) -> None:
        """Send a message like the chat page: with an id, so it can go out again until a restarted agent has it."""
        body = {"id": secrets.token_hex(8), "text": text}
        wait_for(f"the agent has {text!r}", lambda: self.api("POST", f"{self.chat}/inputs", body))


@pytest.fixture(scope="module")
def stack():
    base = Path(tempfile.mkdtemp(prefix="spend-", dir="/tmp")).resolve()  # short: the agent opens sockets below it
    running = None
    try:
        running = Stack(base)
        yield running
    finally:
        ui_stack.signal_all(os.kill, ui_stack.stack_pids(base), 2)
        if running:
            running.model.shutdown()
        shutil.rmtree(ui_stack.hub_dir(base), ignore_errors=True)
        shutil.rmtree(base, ignore_errors=True)


@pytest.fixture
def chat(stack):
    """An empty chat of the same agent, without a limit."""
    (stack.base / "silent").unlink(missing_ok=True)
    stack.set_limit(None)
    stack.api("DELETE", f"{stack.chat}/history")
    wait_for("an empty chat", lambda: stack.spend["used_usd"] == 0)
    (stack.base / "said.jsonl").unlink(missing_ok=True)
    stack.replies.clear()
    return stack


def test_it_stops_after_the_turn_that_reached_the_limit_and_goes_on_after_a_raise(chat):
    chat.set_limit(1)
    chat.say("fix the test")
    wait_for("the pause", lambda: chat.spend["paused"])
    assert chat.spend["used_usd"] == pytest.approx(1.05)
    wait_for("the end of the reply", lambda: chat.replies)
    assert '"stop_reason": "end_turn"' in chat.replies[0]

    chat.say("and the docs too")
    time.sleep(2.5)  # nothing may happen, so there is nothing to wait for
    assert not chat.heard("and the docs too")

    chat.set_limit(20)
    wait_for("the answer to it", lambda: chat.spend["used_usd"] == pytest.approx(2.10))
    assert chat.heard("and the docs too")
    assert not chat.heard("Continue where you stopped.")


def test_a_turn_that_goes_on_is_cut_and_goes_on_before_what_waits(chat):
    chat.set_limit(1)
    chat.say("fix it and take your time")
    wait_for("the end of the reply", lambda: chat.replies)
    assert '"stop_reason": "spend_limit"' in chat.replies[0]
    history = chat.api("GET", f"{chat.chat}/history")["history"]
    assert "Working." in history[-1]["content"]

    chat.say("and the docs too")
    time.sleep(2.5)  # as above
    assert len(chat.said) == 1

    chat.set_limit(20)
    wait_for("both answers", lambda: chat.spend["used_usd"] == pytest.approx(3.15))
    assert "Continue where you stopped." in chat.said[1]
    assert "and the docs too" in chat.said[2]


def test_a_paused_chat_stays_paused_over_a_restart_and_counts_on(chat):
    chat.set_limit(1)
    chat.say("hello")
    wait_for("the end of the reply", lambda: chat.replies)
    wait_for("the pause", lambda: chat.spend["paused"])
    start = "ACP session mode:"  # the agent's program is up
    before, starts = chat.spend, chat.logged(start)
    chat.api("POST", f"{chat.chat}/restart-agent")
    # Once for the empty chat of a new process, and again when that has loaded the old chat.
    wait_for("the program's start for the old chat", lambda: chat.logged(start) == starts + 2)
    assert chat.spend == before
    chat.put("are you there")
    time.sleep(2.5)  # as above
    assert not chat.heard("are you there")
    chat.set_limit(20)
    wait_for("the cost of the new process on top", lambda: chat.spend["used_usd"] == pytest.approx(2.10))


def test_a_new_chat_while_a_message_waits_starts_at_zero_and_keeps_the_limit(chat):
    chat.set_limit(1)
    chat.say("hello")
    wait_for("the pause", lambda: chat.spend["paused"])
    chat.say("this one waits")
    time.sleep(1.5)
    chat.api("DELETE", f"{chat.chat}/history")
    wait_for("a new chat", lambda: chat.spend["used_usd"] == 0)
    assert chat.spend["limit_usd"] == 1 and not chat.spend["paused"]
    chat.say("hello again")
    wait_for("its answer", lambda: chat.spend["used_usd"] == pytest.approx(1.05))
    assert chat.heard("hello again")


def test_a_program_that_names_no_cost_has_no_known_price(chat):
    (chat.base / "silent").touch()
    chat.say("hello")
    wait_for("the end of the reply", lambda: chat.replies)
    wait_for("an unknown price", lambda: chat.spend["price_known"] is False)
    assert not chat.spend["paused"]
    chat.set_limit(5)
    assert chat.spend["paused"]
    chat.say("are you there")
    time.sleep(2.5)  # as above
    assert not chat.heard("are you there")
    chat.set_limit(None)
    wait_for("the answer", lambda: chat.heard("are you there"))
