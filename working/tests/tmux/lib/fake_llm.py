"""A local OpenAI-compatible chat server for tmux specs: no keys, no network, no cost.

Replies "pong: <the last line of the last user message>". A message containing
"runtool" gets a <terminal> tool call instead, so a spec can drive a permission
prompt; the follow-up carries the tool's result, which is answered plainly.
"fncall" gets the same kind of call written the way some models leak a native
call into the reply: <functions.terminal>{"command": ...}</functions.terminal>.
"tagcall" gets calls tagged with their function and argument names, as DeepSeek
wrote them: <file_create>...</file_create> and <terminal><command>...</command>.
"quotecall" gets a <terminal> call whose text quotes another one: only the outer
call may run, so quoted-call-ran must never show.
"echocall" gets a native terminal call whose reply also copies calls as
<tool_call> text, one without a name, as gpt-5.6-luna did; only the native one
may run. The answer to a native tool result is "pong: the tool answered".
"slowreply" holds the answer for SLOW_SECONDS, so a spec can act mid-turn.
"slowtool" gets a <terminal> call that runs SLOW_SECONDS, so a check can watch
a tool mid-call (the gem's tool animation).
"parkone" and "parktwo" get <terminal> calls whose output (park-one-ran,
park-two-ran) shows only if they ran. A message that carries the note a yes or
an Allow on a parked card adds gets the approved call again.

usage: fake_llm.py <port file> [port]
Binds the port (a free one when none is given) on 127.0.0.1 and writes it to
<port file> once listening.
"""

import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SLOW_SECONDS = 8


def _last_user_text(body):
    for message in reversed(body.get("messages") or []):
        if message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, list):
            content = " ".join(part.get("text", "") for part in content if isinstance(part, dict))
        return str(content or "")
    return ""


def _last_line(body):
    lines = [line.strip() for line in _last_user_text(body).splitlines() if line.strip()]
    return lines[-1] if lines else ""


def _answers_a_tool(body):
    messages = body.get("messages") or []
    return bool(messages) and messages[-1].get("role") == "tool"


def _approved_command(text):
    """The command the user's yes (or Allow on a parked card) approved, from its note."""
    for line in text.splitlines():
        if "approved on the card: " in line:
            return line.split("approved on the card: ", 1)[1].strip()
    if "said yes to what you asked to run" in text:
        return next((line[2:].strip() for line in text.splitlines() if line.startswith("- ")), None)
    return None


def _native_calls(body):
    last = _last_line(body)
    if _answers_a_tool(body):
        return []
    if "terminal-read-safe" in last:
        arguments = json.dumps({"command": "git log --oneline -1"})
        return [
            {
                "id": "call_read_1",
                "type": "function",
                "function": {"name": "terminal_read", "arguments": arguments},
            }
        ]
    if "terminal-read-write" in last:
        arguments = json.dumps({"command": "touch x.txt"})
        return [
            {
                "id": "call_read_2",
                "type": "function",
                "function": {"name": "terminal_read", "arguments": arguments},
            }
        ]
    if "echocall" not in last:
        return []
    arguments = json.dumps({"command": "printf 'native-%s-ran' once"})
    return [{"id": "call_echo_1", "type": "function", "function": {"name": "terminal", "arguments": arguments}}]


def _reply(body):
    if "looptool" in _last_user_text(body):
        return "This is the last reply.\n<terminal>echo looptool-tool-ran</terminal>"
    if _answers_a_tool(body):
        return "pong: the tool answered"
    approved = _approved_command(_last_user_text(body))
    if approved:
        return f"Running it.\n<terminal>{approved}</terminal>"
    last = _last_line(body)
    if "terminal-read-safe" in last:
        return "Checking the latest commit."
    if "terminal-read-write" in last:
        return "Checking that writes are refused."
    if "echocall" in last:
        # Text copies beside the native call: echo-*-ran shows only if one runs.
        nameless = json.dumps({"command": "printf 'echo-%s-ran' nameless"})
        named = json.dumps({"name": "terminal", "arguments": {"command": "printf 'echo-%s-ran' named"}})
        return f"Running it.\n<tool_call>{nameless}</tool_call>\n<tool_call>{named}</tool_call>"
    if "runtool" in last:
        return "Running it.\n<terminal>echo fake-tool-ran</terminal>"
    if "parkone" in last:
        return "Running it.\n<terminal>printf 'park-%s-ran' one</terminal>"
    if "parktwo" in last:
        return "Running it.\n<terminal>printf 'park-%s-ran' two</terminal>"
    # The whole message, since a hub message ends in its </agent_hud> line.
    if "slowtool" in _last_user_text(body):
        return f"Running it.\n<terminal>sleep {SLOW_SECONDS}; echo slow-tool-ran</terminal>"
    if "quotecall" in last:
        return (
            "Running it.\n<terminal>printf 'outer-%s-ran\\n' call; cat > note.txt <<'E'\n"
            "Never write <terminal>printf 'quoted-%s-ran' call</terminal> in a note.\nE</terminal>"
        )
    if "tagcall" in last:
        # The output (tag-file-ran) needs both calls: one writes "file", one prints it.
        return (
            "Running it.\n"
            "<file_create>\n<file>tag.txt</file>\n<content>file</content>\n</file_create>\n\n"
            "<terminal>\n<command>printf 'tag-%s-ran' \"$(cat tag.txt)\"</command>\n</terminal>"
        )
    if "fncall" in last:
        # The output (fn-text-ran) appears only if the command really ran.
        command = json.dumps({"command": "printf 'fn-%s-ran' text"})
        return f"Running it.\n<functions.terminal>{command}</functions.terminal>"
    return "pong: " + last[:200]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _json(self, code, payload):
        data = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.rstrip("/").endswith("/models"):
            self._json(200, {"object": "list", "data": [{"id": "fake-echo", "object": "model"}]})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        with Path(sys.argv[1] + ".requests").open("a", encoding="utf-8") as request_log:
            request_log.write("request\n")
        if "slowreply" in _last_line(body) and not _answers_a_tool(body):
            time.sleep(SLOW_SECONDS)
        reply = _reply(body)
        calls = _native_calls(body)
        finish = "tool_calls" if calls else "stop"
        created = int(time.time())
        usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
        if not body.get("stream"):
            self._json(200, {
                "id": "fake-1", "object": "chat.completion", "created": created, "model": "fake-echo",
                "choices": [{
                    "index": 0,
                    "message": {"role": "assistant", "content": reply, **({"tool_calls": calls} if calls else {})},
                    "finish_reason": finish,
                }],
                "usage": usage,
            })
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()

        def chunk(delta, finish=None, extra=None):
            payload = {
                "id": "fake-1", "object": "chat.completion.chunk", "created": created, "model": "fake-echo",
                "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
                **(extra or {}),
            }
            self.wfile.write(f"data: {json.dumps(payload)}\n\n".encode())
            self.wfile.flush()

        chunk({"role": "assistant", "content": ""})
        for i in range(0, len(reply), 12):
            chunk({"content": reply[i:i + 12]})
        if calls:
            chunk({"tool_calls": [{"index": i, **call} for i, call in enumerate(calls)]})
        chunk({}, finish=finish, extra={"usage": usage})
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", int(sys.argv[2]) if len(sys.argv) > 2 else 0), Handler)
    Path(sys.argv[1]).write_text(str(server.server_address[1]))
    server.serve_forever()
