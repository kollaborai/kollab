"""A restarted callback process rejects messages for its predecessor."""

import asyncio
import hashlib
import json
import sys

import httpx
import pytest

SERVICE = "T" * 43
STATE = "S" * 43
SECRET = "R" * 43
SCRIPT = r'''
import asyncio, json, os, socket, sys
import uvicorn
from kollabor_engine.mcp_callback_mailbox import create_callback_app

async def main():
    ready = asyncio.Event()
    class Server(uvicorn.Server):
        async def startup(self, sockets=None):
            try:
                await super().startup(sockets=sockets)
            finally:
                ready.set()
    app = create_callback_app("T" * 43)
    config = uvicorn.Config(app, host="127.0.0.1", port=0, access_log=False, proxy_headers=False, log_level="warning")
    server = Server(config)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        task = asyncio.create_task(server.serve(sockets=[listener]))
        await ready.wait()
        if task.done():
            await task
        print(json.dumps({"port": listener.getsockname()[1]}), flush=True)
        await asyncio.to_thread(sys.stdin.readline)
        os._exit(0)
asyncio.run(main())
'''


async def start_service():
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-c", SCRIPT, stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    assert process.stdout is not None
    try:
        message = await asyncio.wait_for(process.stdout.readline(), 30)
        return process, json.loads(message)["port"]
    except BaseException:
        if process.stdin is not None and process.returncode is None:
            process.stdin.write(b"\n")
            await process.stdin.drain()
        await asyncio.wait_for(process.wait(), 30)
        raise


async def stop_service(process):
    if process.returncode is None:
        assert process.stdin is not None
        process.stdin.write(b"\n")
        await process.stdin.drain()
        process.stdin.close()
    assert await asyncio.wait_for(process.wait(), 30) == 0


@pytest.mark.asyncio
async def test_abrupt_service_exit_changes_generation_and_blocks_delayed_requests():
    first, first_port = await start_service()
    second = None
    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{first_port}") as client:
            auth = {"Authorization": f"Bearer {SERVICE}"}
            response = await client.post("/v1/generation", json={}, headers=auth)
            assert response.status_code == 200
            generation = response.json()["generation"]
            previous = {**auth, "X-Kollab-Mailbox-Generation": generation}
            payload = {"state": STATE, "secret": SECRET}
            assert (await client.post("/v1/arm", json=payload, headers=previous)).status_code == 201
        await stop_service(first)
        second, second_port = await start_service()
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{second_port}") as client:
            response = await client.post("/v1/generation", json={}, headers=auth)
            assert response.status_code == 200 and response.json()["generation"] != generation
            cleanup = {"state_digest": hashlib.sha256(STATE.encode()).hexdigest()}
            assert (await client.post("/v1/abandon", json=cleanup, headers=previous)).status_code == 409
            assert (await client.post("/v1/arm", json=payload, headers=previous)).status_code == 409
    finally:
        if first.returncode is None:
            await stop_service(first)
        if second is not None:
            await stop_service(second)
