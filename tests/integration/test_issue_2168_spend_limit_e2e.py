"""The spend limit with a real engine and a real agent whose model costs $1.05 a call (#2168).

The model is a small server in this file. The engine and the agent get a home, a hub folder and a project of their own,
so nothing here touches this computer's agents, its keyring or the internet. CI runs this file only in a pull request
that changes it. It takes about half a minute:

    python -m pytest tests/integration/test_issue_2168_spend_limit_e2e.py
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "ui_stack", REPO / "scripts" / "readme_shots" / "ui_stack.py"
)
ui_stack = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ui_stack)

PRICES = {
    "custom": {"dollar-model": {"prompt_per_million": 250, "completion_per_million": 0}}
}
USAGE = {"prompt_tokens": 4200, "completion_tokens": 10, "total_tokens": 4210}


def wait_for(what, ready, seconds=90):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if value := ready():
                return value
        except OSError, ValueError:  # the engine or the agent is still starting
            pass
        time.sleep(0.1)
    raise AssertionError(f"not after {seconds} seconds: {what}")


class Stack:
    """An engine, one agent and their model. The next ``tools`` answers run a command, so each needs another call."""

    profile = "dollar"

    def _profiles(self, _base: Path) -> dict:
        model = {
            "provider": "custom",
            "model": "dollar-model",
            "api_key": "local",
            "base_url": f"http://127.0.0.1:{self.model.server_port}/v1",
        }
        return {"dollar": model, "home-made": {**model, "model": "home-made-model"}}

    def __init__(self, base: Path) -> None:
        self.calls: list[str] = []
        self.replies: list[str] = []
        self.tools = 0
        self.model = self._start_model()
        self.state = base / "home" / ".kollab-dev" / ".kollab"
        self.state.mkdir(mode=0o700, parents=True)
        (self.state / "pricing.json").write_text(json.dumps(PRICES))
        (self.state / "config.json").write_text(
            json.dumps(
                {
                    "application": {"setup_completed": True},
                    "kollabor": {
                        "llm": {
                            "active_profile": self.profile,
                            "default_profile": self.profile,
                            "profiles": self._profiles(base),
                        }
                    },
                }
            )
        )
        env = ui_stack.stack_env(base / "home", REPO)
        env["KOLLAB_HUB_SOCKET_ROOT"] = str(ui_stack.hub_dir(base))
        self.port = ui_stack.free_port()
        self.log = base / "engine.log"
        with self.log.open("w") as log:
            subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    ui_stack.START_ENGINE,
                    "serve",
                    "--port",
                    str(self.port),
                ],
                cwd=base / "project",
                env=env,
                stdout=log,
                stderr=log,
                start_new_session=True,
            )
        wait_for("the engine", lambda: self.api("GET", "/health"))
        started = self.api(
            "POST",
            "/sessions",
            {"identity": "lapis", "workspace": str(base / "project")},
        )
        self.chat = f"/sessions/{started['session_id']}"

    def _start_model(self) -> ThreadingHTTPServer:
        stack = self

        class Model(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_POST(self):
                stack.calls.append(
                    self.rfile.read(int(self.headers["Content-Length"])).decode()
                )
                stack.tools -= 1
                text = (
                    "Working.\n<terminal>echo step</terminal>"
                    if stack.tools >= 0
                    else "Done."
                )
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for part in (
                    {
                        "choices": [
                            {
                                "index": 0,
                                "delta": {"role": "assistant", "content": text},
                            }
                        ]
                    },
                    {
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                        "usage": USAGE,
                    },
                ):
                    chunk = json.dumps(
                        {"id": "x", "object": "chat.completion.chunk", **part}
                    )
                    self.wfile.write(f"data: {chunk}\n\n".encode())
                self.wfile.write(b"data: [DONE]\n\n")

        server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    def _open(self, method, path, body, timeout):
        return urllib.request.urlopen(
            urllib.request.Request(
                f"http://127.0.0.1:{self.port}{path}",
                None if body is None else json.dumps(body).encode(),
                {
                    "Authorization": f"Bearer {(self.state / 'engine.token').read_text().strip()}",
                    "Content-Type": "application/json",
                },
                method=method,
            ),
            timeout=timeout,
        )

    def api(self, method, path, body=None):
        with self._open(method, path, body, 240) as reply:
            return json.load(reply)

    def say(self, text):
        """Send a message; what the engine answers until the turn ends goes to ``replies``."""

        def send():
            try:
                with self._open(
                    "POST", f"{self.chat}/message", {"content": text}, 600
                ) as reply:
                    self.replies.append(reply.read().decode())
            except urllib.error.HTTPError as error:
                print(f"not sent: {text!r}: {error.code} {error.read().decode()}")

        threading.Thread(target=send, daemon=True).start()

    def set_limit(self, dollars):
        return self.api("PUT", f"{self.chat}/spend-limit", {"limit_usd": dollars})

    @property
    def spend(self):
        return self.api("GET", self.chat)["spend_limit"]

    def logged(self, line):
        """How often the agent has written ``line`` into its own log."""
        logs = [
            path.read_text(errors="replace") for path in self.state.rglob("kollab.log")
        ]
        return sum(text.count(line) for text in logs)


@pytest.fixture(scope="module")
def stack():
    base = Path(
        tempfile.mkdtemp(prefix="spend-", dir="/tmp")
    ).resolve()  # short: the agent opens sockets below it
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
    yield stack
    stack.set_limit(None)
    stack.api("DELETE", f"{stack.chat}/history")
    stack.calls.clear()
    stack.replies.clear()
    stack.tools = 0


def test_a_paused_agent_stays_paused_over_a_restart_and_goes_on_after_a_raise(chat):
    chat.set_limit(1)
    chat.tools = 1
    chat.say("fix the test")
    wait_for("the pause", lambda: chat.spend["paused"])
    wait_for("the end of the reply", lambda: chat.replies)
    start = "Application startup complete"
    before, starts = chat.spend, chat.logged(start)
    chat.api("POST", f"{chat.chat}/restart-agent")
    wait_for("the agent's second start", lambda: chat.logged(start) == starts + 1)
    wait_for(
        "the engine's new connection", lambda: chat.api("GET", f"{chat.chat}/context")
    )
    assert chat.spend == before
    assert len(chat.calls) == 1
    chat.set_limit(20)
    wait_for("the rest of the turn", lambda: len(chat.calls) == 2)


def test_it_stops_at_the_limit_keeps_a_message_and_goes_on_after_a_raise(chat):
    assert chat.spend == {
        "limit_usd": None,
        "used_usd": 0.0,
        "price_known": True,
        "paused": False,
    }
    chat.set_limit(2)
    chat.tools = 9
    chat.say("fix the test")
    wait_for("the pause", lambda: chat.spend["paused"])
    assert len(chat.calls) == 2
    assert chat.spend["used_usd"] == pytest.approx(2.10)
    wait_for("the end of the reply", lambda: chat.replies)
    assert '"stop_reason": "spend_limit"' in chat.replies[0]

    chat.say("and the docs too")
    time.sleep(1.5)  # nothing may happen, so there is nothing to wait for
    assert len(chat.calls) == 2

    chat.set_limit(4)
    wait_for("the next pause", lambda: len(chat.calls) == 4 and chat.spend["paused"])
    assert "and the docs too" in chat.calls[2]

    chat.tools = 1
    chat.set_limit(None)
    wait_for(
        "the last answer",
        lambda: chat.api("GET", f"{chat.chat}/history")["history"][-1]["content"]
        == "Done.",
    )
    assert len(chat.calls) == 6


def test_a_new_chat_starts_at_zero_and_keeps_the_limit(chat):
    chat.set_limit(1)
    chat.say("hello")
    wait_for("the pause", lambda: chat.spend["paused"])
    chat.api("DELETE", f"{chat.chat}/history")
    wait_for("a new chat", lambda: chat.spend["used_usd"] == 0)
    assert chat.spend == {
        "limit_usd": 1,
        "used_usd": 0.0,
        "price_known": True,
        "paused": False,
    }
    chat.say("hello again")
    wait_for("its first call", lambda: len(chat.calls) == 2)


def test_a_model_without_a_price_waits_until_the_limit_is_off(chat):
    chat.set_limit(5)
    chat.api("POST", f"{chat.chat}/profile", {"name": "home-made"})
    try:
        wait_for("the pause", lambda: chat.spend["paused"])
        assert chat.spend["price_known"] is False
        chat.say("are you there")
        time.sleep(1.5)  # as above
        assert chat.calls == []
        chat.set_limit(None)
        wait_for("the answer", lambda: len(chat.calls) == 1)
    finally:
        chat.api("POST", f"{chat.chat}/profile", {"name": "dollar"})


@pytest.mark.parametrize("wrong", [0, 5.5, 1001, "5", True])
def test_a_wrong_limit_changes_nothing(chat, wrong):
    with pytest.raises(urllib.error.HTTPError) as refused:
        chat.set_limit(wrong)
    assert refused.value.code == 400
    assert chat.spend["limit_usd"] is None
