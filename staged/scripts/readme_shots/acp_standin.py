"""A deterministic, credential-free ACP harness for the README demo."""

from __future__ import annotations

import asyncio
import json
import sys
import uuid
from pathlib import Path
from typing import Any


class StandIn:
    def __init__(self, role: str) -> None:
        self.role = role
        self.writer: Any = None
        self.session_id = ""
        self.cwd = Path.cwd()
        self.counter = 0
        self.completed = False

    def send(self, value: dict[str, Any]) -> None:
        self.writer.write(json.dumps(value, separators=(",", ":")) + "\n")
        self.writer.flush()

    def update(self, update: dict[str, Any]) -> None:
        self.send({"jsonrpc": "2.0", "method": "session/update", "params": {
            "sessionId": self.session_id, "update": update,
        }})

    async def handle(self, msg: dict[str, Any]) -> bool:
        method, params, ident = msg.get("method"), msg.get("params", {}), msg.get("id")
        if method == "initialize":
            self.send({"jsonrpc": "2.0", "id": ident, "result": {
                "protocolVersion": 1,  # what the rest of this file speaks, whatever Kollab offers first
                "agentInfo": {"name": "README Demo Harness", "version": "1.0"},
                "agentCapabilities": {"loadSession": False, "promptCapabilities": {}},
            }})
        elif method == "session/new":
            self.session_id = uuid.uuid4().hex
            self.cwd = Path(str(params.get("cwd") or Path.cwd()))
            self.send({"jsonrpc": "2.0", "id": ident, "result": {"sessionId": self.session_id}})
        elif method == "session/prompt":
            await self.prompt(params)
            self.send({"jsonrpc": "2.0", "id": ident, "result": {"stopReason": "end_turn"}})
        elif method == "session/cancel":
            if ident is not None:
                self.send({"jsonrpc": "2.0", "id": ident, "result": {}})
        elif ident is not None:
            self.send({"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": "method not found"}})
        return method != "exit"

    def tool(
        self,
        title: str,
        kind: str,
        output: Any,
        raw_input: Any = None,
        content: list[dict[str, Any]] | None = None,
        locations: list[dict[str, str]] | None = None,
    ) -> None:
        self.counter += 1
        call_id = f"demo-{self.role}-{self.counter}"
        payload = {"toolCallId": call_id, "title": title, "kind": kind,
                   "status": "in_progress", "rawInput": raw_input or {}}
        if locations:
            payload["locations"] = locations
        self.update({"sessionUpdate": "tool_call", **payload})
        update = {"sessionUpdate": "tool_call_update", "toolCallId": call_id,
                  "title": title, "status": "completed", "rawOutput": output}
        if content is not None:
            update["content"] = content
        self.update(update)

    async def prompt(self, params: dict[str, Any]) -> None:
        prompt = params.get("prompt") or []
        text = " ".join(
            str(part.get("text", "")) for part in prompt if isinstance(part, dict)
        ) if isinstance(prompt, list) else str(prompt)
        # The Hub starts an ACP session with its identity prompt. A successful
        # turn needs a response; an empty one is reported as an unanswered request.
        if text.startswith(f"You are {self.role}, an agent on the Kollab mesh."):
            self.update({"sessionUpdate": "agent_message_chunk", "content": {
                "type": "text", "text": "Ready.",
            }})
            return
        if self.role != "claude" or self.completed or "find and fix the checkout rounding bug" not in text.lower():
            return
        self.completed = True
        cwd = self.cwd
        self.tool("Read shop/cart.py", "read", "Read the cart subtotal implementation.",
                  {"path": "shop/cart.py"}, locations=[{"path": "shop/cart.py"}])
        self.tool("Read tests/test_cart.py", "read", "Read the checkout expectations and coupon case.",
                  {"path": "tests/test_cart.py"}, locations=[{"path": "tests/test_cart.py"}])
        self.tool("python -m unittest -v 2>&1 | tail -30", "execute",
                  "Ran 5 tests.\nFAILED (failures=1)",
                  {"command": "python -m unittest -v 2>&1 | tail -30"})
        self.tool("Read shop/checkout.py", "read", "Found discount_for rounding down with integer division.",
                  {"path": "shop/checkout.py"}, locations=[{"path": "shop/checkout.py"}])
        target = cwd / "shop" / "checkout.py"
        source = target.read_text(encoding="utf-8")
        old = "return subtotal * percent // 100"
        new = "return subtotal * percent / 100"
        if old not in source and new not in source:
            raise RuntimeError("expected checkout implementation was not found")
        if old in source:
            target.write_text(source.replace(old, new), encoding="utf-8")
        diff = [{"type": "diff", "path": "shop/checkout.py", "oldText": old, "newText": new}]
        self.tool("Edit shop/checkout.py", "edit", {"message": "Updated discount_for."},
                  {"path": "shop/checkout.py", "edit": "discount_for"}, content=diff,
                  locations=[{"path": "shop/checkout.py"}])
        self.tool("python -m unittest 2>&1 | tail -4", "execute",
                  "Ran 5 tests.\nOK", {"command": "python -m unittest 2>&1 | tail -4"})
        answer = (
            "Fixed discount_for in shop/checkout.py:9. Changed // to / so the coupon "
            "keeps fractional dollars. The suite passes: 5 of 5 tests."
        )
        for offset in range(0, len(answer), 28):
            self.update({"sessionUpdate": "agent_message_chunk", "content": {
                "type": "text", "text": answer[offset:offset + 28],
            }})


async def main() -> None:
    role = sys.argv[1]
    agent = StandIn(role)
    agent.writer = sys.stdout
    while line := sys.stdin.readline():
        try:
            keep_running = await agent.handle(json.loads(line))
            if not keep_running:
                break
        except Exception as exc:  # ACP stdout stays protocol-only.
            print(f"stand-in error: {type(exc).__name__}", file=sys.stderr, flush=True)


if __name__ == "__main__":
    asyncio.run(main())
