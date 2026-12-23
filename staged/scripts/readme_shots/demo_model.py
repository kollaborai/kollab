"""Local OpenAI-compatible scripted model used by the README screenshot run."""

from __future__ import annotations

import json
import os
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

STATE = {"stage": 0, "lapis_replied": False}


def text_of(message: dict) -> str:
    content = message.get("content") or ""
    if isinstance(content, list):
        return " ".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    return str(content)


def answer(route: str, body: dict) -> str:
    messages = body.get("messages") or []
    last = messages[-1] if messages else {}
    text = text_of(last)
    result = last.get("role") == "tool" or "tool result: [terminal]" in text.lower()
    if (not STATE["lapis_replied"] and not result
            and "review the uncommitted checkout diff" in text.lower()):
        STATE["lapis_replied"] = True
        return ('Reviewed the diff: "return subtotal * percent // 100" changes to '
                '"return subtotal * percent / 100". One line changed. Approve.')
    if route.endswith("/koordinator/v1"):
        stage = STATE["stage"]
        suite = "<terminal>python -m unittest 2>&1 | grep -E '^(FAIL|AssertionError|Ran|FAILED|OK)'</terminal>"
        if stage == 0 and "checkout test" in text.lower() and not result:
            STATE["stage"] = 1
            return "I’ll run the checkout suite first.\n" + suite
        if stage == 1 and result:
            STATE["stage"] = 2
            return ("The coupon test exposes a rounding bug. Claude Code CLI will fix it.\n"
                    '<hub_msg to="claude" wait="true">Find and fix the checkout rounding bug in shop/checkout.py, '
                    "then run the tests. Report the result.</hub_msg>")
        if stage == 2 and "[hub:claude->koordinator]" in text:
            STATE["stage"] = 3
            return "Claude is done. Checking what changed before the review.\n<terminal>git diff</terminal>"
        if stage == 3 and result:
            STATE["stage"] = 4
            return ('Git Diff confirms one changed line. Lapis will review the patch.\n'
                    '<hub_msg to="lapis" wait="true">Review the uncommitted checkout diff and report whether '
                    "the rounding fix is correct.</hub_msg>")
        if stage == 4 and "[hub:lapis->koordinator]" in text:
            STATE["stage"] = 5
            return "Review complete. I’m running the suite again.\n" + suite
        if stage == 5 and result:
            STATE["stage"] = 6
            match = re.search(r"Ran (\d+) tests?", text)
            passed = bool(re.search(r"^\s*OK\b", text, re.M)) and "FAILED" not in text
            if passed:
                count = match.group(1) if match else "5"
                return (f"Done. All {count} checkout tests pass.\n"
                        "- Claude Code CLI: fixed coupon rounding\n- Lapis: reviewed the diff")
            return "The checkout suite still has a failure."
    # Keep the screenshot model silent outside its story unless the hosted
    # review workspace explicitly opts into its short canned response.
    if os.environ.get("KOLLAB_DEMO_REVIEW_WORKSPACE") != "1":
        return ""
    if result:
        return "The review workspace is ready. You can inspect checkout.py in Files or run it in Terminal."
    return (
        "This is the scripted App Review workspace. I can explain the small "
        "checkout.py example; you can also inspect it in Files or try commands in Terminal."
    )


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args) -> None:
        return

    def reply(self, code: int, payload: dict) -> None:
        data = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path == "/status":
            return self.reply(200, STATE)
        if self.path.endswith("/models"):
            return self.reply(200, {"object": "list", "data": [{"id": "demo-model", "object": "model"}]})
        return self.reply(404, {"error": "not found"})

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        route = urlparse(self.path).path.rsplit("/chat/completions", 1)[0]
        content = answer(route, body)
        created = int(time.time())
        response = {"id": "demo", "object": "chat.completion", "created": created, "model": "demo-model",
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": content},
                                 "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 1800, "completion_tokens": max(8, len(content) // 4),
                              "total_tokens": 1800 + len(content) // 4}}
        if not body.get("stream"):
            return self.reply(200, response)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()

        def chunk(delta: dict, finish: str | None = None, usage: dict | None = None) -> None:
            payload = {"id": "demo", "object": "chat.completion.chunk", "created": created,
                       "model": "demo-model", "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
            if usage is not None:
                payload["usage"] = usage
            self.wfile.write(f"data: {json.dumps(payload)}\n\n".encode())
            self.wfile.flush()

        chunk({"role": "assistant", "content": ""})
        # Deliver the deterministic response in one chunk so partially streamed
        # tool markup does not flash on screen during the recording.
        chunk({"content": content})
        chunk({}, "stop", response["usage"])
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
