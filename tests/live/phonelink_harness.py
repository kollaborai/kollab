"""A real relay + PhoneLink host on scratch ports for browser proofs.

    HOME=<scratch> python tests/live/phonelink_harness.py <relay-port> <control-port> <scratch-dir>

The relay serves only the loader. The host serves the signed phone app and a
stub engine. Nothing here touches the real ~/.kollab, engine, or web UI.

KOLLAB_PHONELINK_ORIGIN replaces the relay's origin (https://relay.example). With
KOLLAB_PHONELINK_TLS=<folder holding cert.pem and key.pem> the relay also serves
https on that origin's port, so the phone app in the Android emulator can link
through https://relay.localhost:<port> (tests/live/phonelink_emulator.sh).
"""

import asyncio
import json
import os
import secrets
import shutil
import ssl
import struct
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import web
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from kollabor_engine import phone_link
from kollabor_engine.phone_link import PhoneLink

from plugins.hub import phone_portal, relay_service
from plugins.hub.relay_client import RelayClient

ORIGIN = os.environ.get("KOLLAB_PHONELINK_ORIGIN", "https://relay.example")
ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "packages/kollabor-webui/frontend/dist/phonelink"


async def main(relay_port: int, control_port: int, scratch: Path) -> None:
    scratch.mkdir(parents=True, exist_ok=True)
    app_dir = scratch / "app"
    shutil.copytree(DIST / "app", app_dir, dirs_exist_ok=True)
    phone_link.app_directory = lambda: app_dir
    phone_portal.static_directory = lambda: Path(
        os.environ.get("KOLLAB_TEST_LOADER_DIR", str(DIST / "loader"))
    )

    engine = FastAPI()
    synthetic_session_id = "synthetic-phone-history"
    terminal_token = secrets.token_urlsafe(32)
    phone_link.get_token = lambda: terminal_token
    tool_output = (
        "SYNTHETIC_TOOL_OUTPUT_START"
        + "x" * 90_000
        + "SYNTHETIC_TOOL_OUTPUT_END"
    )
    tool_output_revision = "a" * 64
    synthetic_rows = [
        {
            "id": f"synthetic-row-{index}",
            "seq": index,
            "kind": "input" if index % 2 == 0 else "reply",
            "role": "user" if index % 2 == 0 else "assistant",
            "turn_id": None,
            "status": "completed",
            "parts": [{
                "type": "text",
                "text": f"synthetic-history-{index:03d} " + ("fixture-data-" * 220),
            }],
            "created_at": "2026-01-01T00:00:00Z",
        }
        for index in range(220)
    ]
    synthetic_rows[-1]["parts"].append(
        {
            "type": "tool-call",
            "tool_call_id": "synthetic-tool-219",
            "tool_name": "read_file",
            "args": {"path": "synthetic.txt"},
            "result": None,
            "chat_stream_result_preview": {
                "kind": "chat-stream-tool-output-preview",
                "session_id": synthetic_session_id,
                "row_id": "synthetic-row-219",
                "tool_call_id": "synthetic-tool-219",
                "output_bytes": len(tool_output.encode("utf-8")),
                "output_chars": len(tool_output),
                "output_type": "text",
                "output_revision": tool_output_revision,
                "preview": tool_output[:1024],
            },
        }
    )
    metrics = {
        "phone_sessions": 0,
        "phone_app_requests": 0,
        "phone_app_completed": 0,
        "phone_app_errors": [],
        "command_reads": 0,
        "voice_mic_frames": 0,
        "voice_mic_nonzero": False,
        "voice_mic_nonzero_frames": 0,
        "voice_mic_silent_frames": 0,
        "voice_closes": 0,
        "chat_stream_starts": [],
        "row_reads": [],
        "tool_output_reads": [],
        "terminal_opens": 0,
        "terminal_active": 0,
    }
    @engine.get("/sessions")
    async def sessions():
        return {
            "sessions": [{
                "session_id": synthetic_session_id,
                "name": "Synthetic PhoneLink History",
                "history_length": len(synthetic_rows),
                "updated_at": "2026-01-01T00:00:00Z",
                "active": False,
                "workspace": str(scratch),
                "external": os.environ.get("KOLLAB_TEST_TERMINAL_AGENT") == "1",
            }],
            "network": {"device": "scratch", "remote": []},
            "offline": [],
            "hidden": [],
            "order": [synthetic_session_id],
            "order_revision": 0,
        }

    @engine.get("/sessions/{session_id}/stream")
    async def chat_stream(session_id: str, request: Request):
        if session_id != synthetic_session_id:
            return StreamingResponse(iter(()), status_code=404)
        latest = synthetic_rows[-50:]
        snapshot = {
            "seq": len(synthetic_rows) - 1,
            "conversation_uid": synthetic_session_id,
            "generation": "synthetic-generation-1",
            "type": "snapshot",
            "data": {
                "rows": latest,
                "next_seq": len(synthetic_rows),
                "older": str(len(synthetic_rows) - len(latest)),
                "turns": [],
                "inputs": [],
            },
        }
        metrics["chat_stream_starts"].append({
            "path": str(request.url),
            "rows": len(latest),
            "older": snapshot["data"]["older"],
        })

        async def events():
            yield f"data: {json.dumps(snapshot, separators=(',', ':'))}\n\n"
            while True:
                await asyncio.sleep(1)
                yield ": keepalive\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    @engine.get("/sessions/{session_id}/rows")
    async def older_rows(session_id: str, before: int = 0, limit: int = 50):
        if session_id != synthetic_session_id:
            return {"error": "unknown synthetic session"}
        end = max(0, min(before, len(synthetic_rows)))
        start = max(0, end - min(max(limit, 1), 100))
        page_rows = synthetic_rows[start:end]
        cursor = str(start) if start > 0 else None
        metrics["row_reads"].append(
            {"before": str(before), "items": len(page_rows), "older": cursor}
        )
        return {"rows": page_rows, "older": cursor}

    @engine.get("/sessions/{session_id}/chat-stream/rows/{row_id}/tool-output")
    async def chat_stream_tool_output(
        session_id: str,
        row_id: str,
        tool_call_id: str,
        output_revision: str,
        offset: int = 0,
        limit: int = 32_768,
    ):
        if (
            session_id != synthetic_session_id
            or row_id != "synthetic-row-219"
            or tool_call_id != "synthetic-tool-219"
            or output_revision != tool_output_revision
        ):
            return {"error": "unknown synthetic tool output"}
        start = max(0, min(offset, len(tool_output)))
        end = min(len(tool_output), start + min(max(limit, 1), 32_768))
        chunk = tool_output[start:end]
        metrics["tool_output_reads"].append(
            {"path": row_id, "bytes": len(chunk.encode("utf-8"))}
        )
        return {
            "row_id": row_id,
            "tool_call_id": tool_call_id,
            "output_revision": output_revision,
            "offset": start,
            "next_offset": end,
            "total_chars": len(tool_output),
            "output_type": "text",
            "content": chunk,
            "done": end >= len(tool_output),
        }

    @engine.get("/sessions/{session_id}/permissions")
    async def permissions(session_id: str):
        return {"pending_prompts": [], "approval_mode": "trust_all"}

    @engine.get("/sessions/{session_id}/commands")
    async def commands(session_id: str):
        metrics["command_reads"] += 1
        return {"session_id": session_id, "commands": [{"name": "voice", "description": "Voice"}]}

    voice_id = "11111111-2222-4333-8444-555555555555"
    voice_view = {
        "voice_session_id": voice_id, "control_session_id": synthetic_session_id,
        "conversation_session_id": synthetic_session_id, "agent_id": "scratch",
        "thread_id": None, "voice_provider_profile_id": "scratch", "voice_prompt_revision": "1",
        "state": "ready", "generation": 1, "detail": None, "retryable": False,
    }

    @engine.post("/sessions/{session_id}/voice")
    async def create_voice(session_id: str):
        return voice_view

    @engine.delete("/voice/sessions/{session_id}")
    async def stop_voice(session_id: str):
        return {**voice_view, "state": "stopped"}

    @engine.get("/voice/sessions/{session_id}/events")
    async def voice_events(session_id: str):
        async def events():
            sequence = 0
            while True:
                event = {
                    "schema_version": 1,
                    "event_id": f"scratch-speaking-{sequence}",
                    "event": "voice.state",
                    "voice_session_id": voice_id,
                    "turn_id": None,
                    "generation": 1,
                    "sequence": sequence,
                    "occurred_at_utc_ms": int(time.time() * 1000),
                    "payload": {"state": "speaking"},
                }
                yield f"data: {json.dumps(event)}\n\n"
                sequence += 1
                await asyncio.sleep(1)
        return StreamingResponse(events(), media_type="text/event-stream")

    @engine.get("/sessions/{session_id}/code/terminal/env")
    async def terminal_env(session_id: str):
        return {
            "success": True,
            "data": {"count": 0, "shell": "zsh", "hidden": {"secret": [], "kollab": [], "denied": []}},
        }

    @engine.websocket("/sessions/{session_id}/code/terminal")
    async def terminal(ws: WebSocket, session_id: str):
        await ws.accept()
        auth = await ws.receive_json()
        if session_id != synthetic_session_id or auth != {"type": "auth", "token": terminal_token}:
            await ws.close(code=4401)
            return
        opened = False
        try:
            while True:
                request = await ws.receive_json()
                if request.get("type") == "open" and not opened:
                    opened = True
                    metrics["terminal_opens"] += 1
                    metrics["terminal_active"] += 1
                    label = f"phone-terminal-{metrics['terminal_opens']}"
                    await ws.send_json({"type": "ready", "sessionId": label})
                    await ws.send_json({"type": "output", "seq": 0, "data": f"{label} ready\r\n"})
                elif request.get("type") == "close":
                    await ws.close()
                    return
        except WebSocketDisconnect:
            pass
        finally:
            if opened:
                metrics["terminal_active"] -= 1

    class ScratchVoiceBridge:
        async def send_mic(self, n, pcm):
            metrics["voice_mic_frames"] += 1
            nonzero = any(pcm)
            metrics["voice_mic_nonzero"] |= nonzero
            metrics["voice_mic_nonzero_frames"] += int(nonzero)
            metrics["voice_mic_silent_frames"] += int(not nonzero)

        def take_output(self):
            return struct.pack("<h", 5000) * 4800

        async def close(self):
            metrics["voice_closes"] += 1

    async def open_voice_bridge(session_id, generation):
        assert session_id == voice_id and generation == 1
        return ScratchVoiceBridge()


    # #3081: the engine's own PhoneLink and network Halt routes, so a linked phone's management
    # calls run the real handlers behind the real relay gate.
    from kollabor_engine.routes import panels as panel_routes
    from kollabor_engine.routes import phonelink as phonelink_routes

    engine.include_router(phonelink_routes.router)
    engine.include_router(panel_routes.network_router)

    @engine.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def anything(path: str):
        return []

    # The scratch host loads source packages, which may have no installed dist metadata.
    # Its phone has no saved app version, so use a deterministic test serial.
    phone_link._app_serial = lambda: 10**10 + 1
    manager = PhoneLink(engine, scratch / "phones", open_phone_bridge=open_voice_bridge)
    phone_app = manager._phone_app

    def trace_phone_app(identifier, path, *, gzip_css=False):
        metrics["phone_app_requests"] += 1
        try:
            response = phone_app(identifier, path, gzip_css=gzip_css)
        except Exception as exc:
            metrics["phone_app_errors"].append(f"{path}: {type(exc).__name__}: {exc}")
            raise
        metrics["phone_app_completed"] += 1
        return response

    manager._phone_app = trace_phone_app
    engine.state.phone_link = manager
    await manager.start()

    async def handle_phone_request(identifier, peer, method, payload):
        if method == "phone_session":
            metrics["phone_sessions"] += 1
        response = await manager._receive(identifier, peer, method, payload)
        return response



    async def network():
        return {"origin": ORIGIN, "network": "scratch", "device": "scratch"}

    async def ready(_):
        return True

    manager.network, manager.directory_ready = network, ready
    runner = web.AppRunner(relay_service.create_app(relay_service.RelayConfig(ORIGIN, "e" * 32, dev_in_memory=True)))
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", relay_port).start()
    if tls := os.environ.get("KOLLAB_PHONELINK_TLS"):
        if urlsplit(ORIGIN).port is None:
            raise SystemExit("KOLLAB_PHONELINK_TLS needs a port in KOLLAB_PHONELINK_ORIGIN")
        context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        context.load_cert_chain(Path(tls) / "cert.pem", Path(tls) / "key.pem")
        await web.TCPSite(runner, "127.0.0.1", urlsplit(ORIGIN).port, ssl_context=context).start()

    state: dict = {}

    async def offer(_request):
        identifier = secrets.token_hex(16)
        host = RelayClient(scratch, state_dir=scratch / "host" / identifier)
        host.set_request_handler(lambda peer, method, payload: handle_phone_request(identifier, peer, method, payload))
        host.add_peer_session_listener(lambda _: manager._invalidate(identifier))
        manager.records[identifier] = {
            "origin": ORIGIN, "name": "Scratch Phone", "key": "", "host": host.public_key, "seen": 0,
            "created": int(time.time()), "expires": int(time.time()) + 300,
            "network": "scratch",  # offer() writes it; revoke and expiry read it
        }
        manager.clients[identifier] = host
        import aiohttp

        http = aiohttp.ClientSession()
        socket = await http.ws_connect(f"http://127.0.0.1:{relay_port}/relay/v1/ws", protocols=["kollab-relay/1"])
        challenge = await socket.receive_json()
        host._session_id = secrets.token_hex(16)
        signed = relay_service._registration_message(
            ORIGIN, challenge["nonce"], host.public_key, host.state.room, host._session_id
        )
        await socket.send_json({"type": "register", "key": host.public_key, "room": host.state.room,
                                "session": host._session_id, "signature": host.sign(signed)})
        assert (await socket.receive_json())["type"] == "registered"
        host._set_peers(await socket.receive_json())
        host._state, host._ws, host._closed = "online", socket, False
        host.state.origin = ORIGIN

        async def read():
            async for message in socket:
                if message.type == aiohttp.WSMsgType.TEXT:
                    await host._handle_frame(json.loads(message.data))

        state[identifier] = asyncio.create_task(read())
        manager._persist()
        fragment = (
            f"v=1&id={identifier}&room={host.state.room}&host={host.public_key}"
            f"&expires={manager.records[identifier]['expires']}"
        )
        return web.json_response({"id": identifier, "fragment": fragment,
                                  "fingerprint": phone_link.host_fingerprint(host.public_key)})

    async def status(_request):
        return web.json_response(await manager.status())


    async def measurements(_request):
        return web.json_response(metrics)

    async def approve(_request):
        for phone in (await manager.status())["phones"]:
            for pending in phone["pending"]:
                return web.json_response(await manager.approve(phone["id"], pending["key"]))
        return web.json_response({"error": "nothing pending"}, status=409)

    async def revoke(request):
        return web.json_response(await manager.revoke(request.match_info["id"]))

    control = web.Application()
    control.add_routes([
        web.post("/offer", offer),
        web.get("/status", status),
        web.get("/metrics", measurements),
        web.post("/approve", approve),
        web.delete("/phones/{id}", revoke),
    ])
    control_runner = web.AppRunner(control)
    await control_runner.setup()
    await web.TCPSite(control_runner, "127.0.0.1", control_port).start()
    print("ready", flush=True)
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]), int(sys.argv[2]), Path(sys.argv[3])))
