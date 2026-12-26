"""#2975: Cancel ends a voice setup and its installer, unless another chat waits for the same setup."""

import asyncio
import os
import tempfile
from pathlib import Path

import pytest
from kollabor_voice import client as client_module
from kollabor_voice import file_lock
from kollabor_voice.client import VoiceClient
from kollabor_voice.service import VoiceService

pytestmark = pytest.mark.skipif(os.name != "posix", reason="the local voice service needs macOS or Linux")


async def until(condition, seconds=30):
    async with asyncio.timeout(seconds):
        while not condition():
            await asyncio.sleep(0.05)


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.fixture
def setup_root(monkeypatch):
    """A voice folder whose installer, a stand-in for uv, would run for a minute. It writes its process id first."""
    with tempfile.TemporaryDirectory(prefix="kv-", dir="/tmp") as directory:
        root, tools = Path(directory, "voice"), Path(directory, "bin")
        tools.mkdir()
        uv = tools / "uv"
        pid = f'"{directory}/installer"'
        uv.write_text(f"#!/bin/sh\necho $$ > {pid}.new\nmv {pid}.new {pid}\nexec sleep 60\n")
        uv.chmod(0o755)
        monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("HOME", directory)
        monkeypatch.setattr(client_module, "SETUP_WANTED_SECONDS", 2.0, raising=False)
        yield root


def setup_ended(root):
    """The setup process holds this lock until it exits."""
    with (root / "service.lock").open("a+") as lock:
        if not file_lock.try_lock(lock.fileno()):
            return False
        file_lock.unlock(lock.fileno())
        return True


async def start(root):
    task = asyncio.create_task(VoiceClient(root).ensure(lambda state: None))
    pid_file = root.parent / "installer"
    await until(pid_file.exists)
    return task, int(pid_file.read_text())


@pytest.mark.asyncio
async def test_cancel_ends_the_setup_and_its_installer(setup_root):
    task, installer = await start(setup_root)
    task.cancel()
    await until(lambda: setup_ended(setup_root) and not alive(installer))
    assert not (setup_root / "setup.json").exists(), "a cancelled setup leaves no old step behind"


@pytest.mark.asyncio
async def test_a_setup_another_chat_waits_for_goes_on(setup_root):
    first, installer = await start(setup_root)
    second = asyncio.create_task(VoiceClient(setup_root).ensure(lambda state: None))
    await asyncio.sleep(0.2)
    first.cancel()
    await asyncio.sleep(4)  # twice the time after which nobody waits
    assert alive(installer) and not setup_ended(setup_root)
    second.cancel()
    await until(lambda: setup_ended(setup_root) and not alive(installer))


@pytest.mark.asyncio
async def test_the_service_ends_its_downloads_when_nobody_waits(tmp_path, monkeypatch):
    from kollabor_voice.control import want_setup

    service = VoiceService(tmp_path, while_wanted=0.3)
    ended = asyncio.Event()
    monkeypatch.setattr(service, "end_process", ended.set)
    service.progress(state="downloading", detail="whisper-base / model.bin")
    task = asyncio.create_task(service.end_unwanted_setup())
    for _ in range(6):
        want_setup(tmp_path)
        await asyncio.sleep(0.1)
    assert not ended.is_set(), "someone still waits"
    await asyncio.wait_for(ended.wait(), 10)
    await task
    assert not (tmp_path / "setup.json").exists()


@pytest.mark.asyncio
async def test_a_ready_or_claimed_service_stays(tmp_path, monkeypatch):
    for case in ("ready", "error", "claimed"):
        service = VoiceService(tmp_path, while_wanted=0.1)
        monkeypatch.setattr(service, "end_process", lambda: pytest.fail(f"{case}: the service ended"))
        service.progress(state="downloading" if case == "claimed" else case, detail="x")
        if case == "claimed":
            service.owner = {"client_id": "a chat"}
        await asyncio.wait_for(service.end_unwanted_setup(), 10)
