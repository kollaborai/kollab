"""Fixtures shared by several tests/unit modules."""

import gc
import os
import warnings

import pytest

from kollabor_config import config_utils
from plugins.hub import halt_runtime, presence, relay_client
from tests.unit.test_relay_agent_bridge import bridges  # noqa: F401

_REAL_CONFIG_DIR = config_utils.get_config_directory()


@pytest.fixture(autouse=True)
def _stable_runtime_channel(monkeypatch):
    """Use stable defaults unless a test explicitly selects dev."""
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "stable")


@pytest.fixture(autouse=True)
def _fresh_halt_launch_entry():
    """Each test starts with no launch entry (#642).

    halt_runtime.capture_entry keeps the first argv and environment it sees for the
    whole process. A test that boots without its own argv pins the runner's, and a
    later test then reads that stale launch instead of its own.
    """
    halt_runtime.ENTRY.clear()
    yield
    halt_runtime.ENTRY.clear()


@pytest.fixture(autouse=True)
def _no_live_agents_from_unit_tests(monkeypatch):
    """No unit test reaches an agent running on this computer.

    live_agents_on_machine() reads the real ~/.kollab presence, and a "machine" or
    "network" broadcast sends to every live agent it lists: three broadcast tests
    sent "shipped phase B" and "stand down" into the live proofs' sessions and any
    chat open here. A test with its own config directory (where_home) reads that.
    """
    real = presence.live_agents_on_machine

    def guarded():
        if config_utils.get_config_directory() == _REAL_CONFIG_DIR:
            return []
        return real()

    monkeypatch.setattr(presence, "live_agents_on_machine", guarded)


@pytest.fixture
def unthrottled_relay(monkeypatch):
    """Lift the relay client's send budget (20 burst, 8/s) for in-process meshes.

    Several nodes handshake and sync back to back on one loop, which spends far more
    frames per real second than any device does; a fast run drains the bucket and the
    refused sends fail the test on timing alone. The limiter has its own tests.
    """
    monkeypatch.setattr(relay_client, "SEND_BURST", 1e9)
    monkeypatch.setattr(relay_client, "SEND_RATE_PER_SECOND", 1e9)


@pytest.fixture(autouse=True)
def _private_hub_socket_folder(monkeypatch):
    """Hub sockets a unit test makes or sweeps live in its own /tmp folder.

    Tests keep the repo as their project, so they shared the live agents'
    /tmp/kollabor-hub/<hash> folder: a full run on 2026-10-19 deleted every live
    agent's socket and cut the web UI off from them.
    """
    import shutil
    import tempfile
    from pathlib import Path

    folder = tempfile.mkdtemp(
        dir=None if os.name == "nt" else "/tmp", prefix="kh-"
    )  # short: unix socket limit
    monkeypatch.setattr(presence, "SOCKET_DIR_ROOT", Path(folder))
    yield
    shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture(autouse=True)
def _private_acp_options(monkeypatch, tmp_path_factory):
    """ACP runners remember their harness options in a throwaway file, never ~/.kollab's."""
    from kollabor_ai import acp_options

    path = tmp_path_factory.mktemp("acp") / "options.json"
    monkeypatch.setattr(acp_options, "_path", lambda: path)


@pytest.fixture(autouse=True)
def _private_prompt_compositions(monkeypatch, tmp_path_factory):
    """Prompt renders read a throwaway library and role folder, never ~/.kollab's."""
    folder = tmp_path_factory.mktemp("prompt-compositions")
    monkeypatch.setenv("KOLLAB_PROMPT_LIBRARIES_DIR", str(folder / "libraries"))
    monkeypatch.setenv("KOLLAB_PROMPT_ROLES_DIR", str(folder / "roles"))


@pytest.fixture
def no_unclosed_resources():
    """Fail when a test leaves a ResourceWarning-producing resource unclosed."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ResourceWarning)
        gc.collect()  # what earlier tests on this worker left is not this test's leak
    yield
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ResourceWarning)
        gc.collect()
    messages = [
        str(warning.message)
        for warning in caught
        if issubclass(warning.category, ResourceWarning)
    ]
    assert not messages, "resources left unclosed: " + "; ".join(messages)
