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
                "protocolVersion": params.get("protocolVersion", 1),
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

    def tool(self, title: str, kind: str, output: str, raw_input: Any = None) -> None:
        self.counter += 1
        call_id = f"demo-{self.role}-{self.counter}"
        payload = {"toolCallId": call_id, "title": title, "kind": kind,
                   "status": "in_progress", "rawInput": raw_input or {}}
        self.update({"sessionUpdate": "tool_call", **payload})
        self.update({"sessionUpdate": "tool_call_update", "toolCallId": call_id,
                     "status": "completed", "rawOutput": output})

    async def prompt(self, params: dict[str, Any]) -> None:
        cwd = self.cwd
        if self.role == "claude":
            self.tool("Search checkout tests", "search", "Found the coupon rounding test.", {"query": "coupon"})
            self.tool("Read shop/checkout.py", "read", "Reviewed discount_for and checkout_total.",
                      {"path": "shop/checkout.py"})
            self.tool("Read tests/test_cart.py", "read", "Confirmed the expected fractional discount.",
                      {"path": "tests/test_cart.py"})
            target = cwd / "shop" / "checkout.py"
            source = target.read_text(encoding="utf-8")
            old = "return subtotal * percent // 100"
            new = "return round(subtotal * percent / 100, 2)"
            if old not in source and new not in source:
                raise RuntimeError("expected checkout implementation was not found")
            if old in source:
                target.write_text(source.replace(old, new), encoding="utf-8")
            self.tool("Edit shop/checkout.py", "edit", "Preserve cents in percentage discounts.",
                      {"path": "shop/checkout.py", "edit": "discount_for"})
            self.tool("Run checkout tests", "execute", "All checkout tests pass.", {"command": "python -m unittest"})
            answer = "Fixed coupon rounding in shop/checkout.py. The checkout suite passes."
        else:
            self.tool("Search changed files", "search", "Found the checkout change.", {"query": "git diff"})
            self.tool("Read the checkout diff", "read", "Verified fractional cents are retained.",
                      {"path": "shop/checkout.py"})
            answer = "Reviewed the checkout diff. The rounding change is correct and the scope is one file."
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
