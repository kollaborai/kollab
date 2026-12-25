"""A callback service starts only with private credentials and no access log."""

import asyncio
import logging
import os
import socket

import httpx
import pytest
import uvicorn
from kollabor_engine.mcp_callback_mailbox import create_callback_app
from kollabor_engine.mcp_callback_runner import main, read_service_secret

SECRET = "T" * 43


@pytest.fixture
def secret_file(tmp_path):
    path = tmp_path / "service-secret"
    path.write_text(SECRET + "\n")
    path.chmod(0o600)
    return path


@pytest.mark.skipif(not hasattr(os, "O_NOFOLLOW"), reason="The service runner requires no-follow file access")
def test_runner_uses_private_file_loopback_and_disables_access_logs(secret_file, monkeypatch, caplog):
    monkeypatch.setenv("KOLLAB_MCP_CALLBACK_SERVICE_SECRET_FILE", str(secret_file))
    monkeypatch.setenv("KOLLAB_MCP_CALLBACK_PORT", "19436")
    observed = {}
    monkeypatch.setattr("uvicorn.run", lambda app, **kwargs: observed.update(app=app, **kwargs))
    main()
    assert observed["host"] == "127.0.0.1" and observed["port"] == 19436
    assert observed["access_log"] is False and observed["proxy_headers"] is False
    assert SECRET not in str(observed) and SECRET not in caplog.text


@pytest.mark.skipif(not hasattr(os, "O_NOFOLLOW"), reason="The service runner requires no-follow file access")
def test_secret_file_rejects_permissive_links_and_invalid_content(secret_file, tmp_path):
    assert read_service_secret(secret_file) == SECRET
    secret_file.chmod(0o644)
    with pytest.raises(ValueError):
        read_service_secret(secret_file)
    secret_file.chmod(0o600)
    link = tmp_path / "link"
    link.symlink_to(secret_file)
    with pytest.raises(ValueError):
        read_service_secret(link)
    extra = tmp_path / "hardlink"
    os.link(secret_file, extra)
    with pytest.raises(ValueError):
        read_service_secret(secret_file)
    invalid = tmp_path / "invalid"
    invalid.write_text("not-a-secret")
    invalid.chmod(0o600)
    with pytest.raises(ValueError):
        read_service_secret(invalid)
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo, 0o600)
    with pytest.raises(ValueError):
        read_service_secret(fifo)


@pytest.mark.skipif(not hasattr(os, "O_NOFOLLOW"), reason="The service runner requires no-follow file access")
@pytest.mark.parametrize("port", ["0", "65536", "invalid"])
def test_invalid_configuration_never_starts_the_service(secret_file, monkeypatch, port):
    monkeypatch.setenv("KOLLAB_MCP_CALLBACK_SERVICE_SECRET_FILE", str(secret_file))
    monkeypatch.setenv("KOLLAB_MCP_CALLBACK_PORT", port)
    monkeypatch.setattr("uvicorn.run", lambda *_args, **_kwargs: pytest.fail("service started"))
    with pytest.raises(SystemExit) as error:
        main()
    assert SECRET not in str(error.value)


@pytest.mark.asyncio
async def test_local_runtime_completes_callback_without_an_access_log(caplog):
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.WARNING, logger="httpx")
    ready = asyncio.Event()

    class Server(uvicorn.Server):
        async def startup(self, sockets=None):
            try:
                await super().startup(sockets=sockets)
            finally:
                ready.set()

    app = create_callback_app(SECRET)
    config = uvicorn.Config(app, host="127.0.0.1", port=0, access_log=False, proxy_headers=False, log_level="warning")
    server = Server(config)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            await ready.wait()
            if task.done():
                await task
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as client:
                headers = {"Authorization": f"Bearer {SECRET}"}
                generation = (await client.post("/v1/generation", json={}, headers=headers)).json()["generation"]
                headers["X-Kollab-Mailbox-Generation"] = generation
                body = {"state": "S" * 43, "secret": "R" * 43}
                assert (await client.post("/v1/arm", json=body, headers=headers)).status_code == 201
                page = await client.get("/callback", params={"state": body["state"], "code": "synthetic-code"})
                assert page.status_code == 200 and "synthetic-code" not in page.text
                result = await client.post("/v1/poll", json=body, headers=headers)
                assert result.json()["code"] == "synthetic-code"
            for value in (SECRET, body["state"], body["secret"], "synthetic-code"):
                assert value not in caplog.text
        finally:
            server.should_exit = True
            await task
