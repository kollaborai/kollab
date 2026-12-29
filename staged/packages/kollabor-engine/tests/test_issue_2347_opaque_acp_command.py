"""Launch inputs are write-only; responses carry one whole-command marker."""

import json

import pytest
import pytest_asyncio
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from kollabor_engine.routes import profiles

from kollabor_ai import LLMProfile, ProfileManager

MASK = ["••••••••"]


@pytest.mark.parametrize("command", [
    ["runner", "--access-token=not-for-api-response"],
    ["runner", "--config-file", "/private/config.toml"],
    ["runner", "-access-token=secret-value"],
    ["runner", "--authorization=Bearer private-auth-value"],
    ["runner", "--client-assertion=private-signed-assertion"],
    ["runner", "--private-key", "-private-material"],
    ["runner", "--model", "Bearer private-auth-material"],
    ["runner", "--model", "violet-rail-5029"],
    ["runner", "--log-level=info", "--temperature", "1.000123456789"],
    ["runner", "--effort", " high\tprivate-value"],
    ["runner", "-private-material", "--private-material"],
    ["/private/command-material", "private-positional-material"],
])
def test_no_launch_token_is_interpreted_as_public_metadata(command):
    response = profiles._redacted_profile_dict(
        LLMProfile(name="harness", provider="acp", command=tuple(command))
    )

    assert response["acp_command"] == MASK
    assert response["acp_adapter"] == "ACP adapter configured"
    assert "command" not in response
    encoded = json.dumps(response)
    assert all(token not in encoded for token in command)
    assert profiles._restore_masked_acp_arguments(MASK, command) == command


@pytest.mark.parametrize("command", [
    ["••••••••", "--extra"],
    ["runner", "--token=••••••••"],
])
def test_partial_mask_edits_are_refused(command):
    with pytest.raises(HTTPException) as caught:
        profiles._restore_masked_acp_arguments(command, ["runner", "saved-value"])
    assert caught.value.status_code == 422


@pytest_asyncio.fixture
async def api(monkeypatch):
    from kollabor_engine.server import create_app

    class Manager(ProfileManager):
        def __init__(self):
            self.profile = LLMProfile(
                name="harness", provider="acp",
                command=("runner", "--model", "private-model-value"),
                env={"RUNNER_TOKEN": "saved-environment-value"},
            )
            self._profiles = {"harness": self.profile}
            self._active_profile_name = "default"
            self._invalid_profile_errors = {}

        def save_profile_values_to_config(self, _profile):
            return True

    manager = Manager()
    monkeypatch.setattr(profiles, "_get_profile_manager", lambda: manager)
    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        yield client, manager


@pytest.mark.asyncio
async def test_connection_check_resolves_whole_saved_command_and_environment(api, monkeypatch):
    from kollabor.llm import acp_bridge

    client, manager = api
    launches = []

    class Runner:
        def __init__(self, profile, **_kwargs):
            launches.append(profile)

        async def start(self):
            pass

        async def close(self):
            pass

    monkeypatch.setattr(acp_bridge, "ACPRunner", Runner)
    response = await client.post("/profiles/check", json={
        "name": "renamed", "provider": "acp", "profile_name": "harness",
        "command": MASK, "env": {"OVERRIDE": "new-value"},
    })
    assert response.status_code == 200
    assert response.json()["success"] is True
    assert list(launches[0].command) == list(manager.profile.command)
    assert launches[0].env == {**manager.profile.env, "OVERRIDE": "new-value"}
    assert "private-model-value" not in response.text


@pytest.mark.asyncio
async def test_marker_without_saved_command_is_rejected_before_launch(api, monkeypatch):
    from kollabor.llm import acp_bridge

    client, _manager = api

    def unexpected_runner(*_args, **_kwargs):
        pytest.fail("an unresolved marker reached process launch")

    monkeypatch.setattr(acp_bridge, "ACPRunner", unexpected_runner)
    response = await client.post("/profiles/check", json={
        "name": "new", "provider": "acp", "command": MASK,
    })
    assert response.status_code == 422


def test_explicit_command_replacement_preserves_exact_input():
    replacement = ["new-runner", "--model", "new-model"]
    assert profiles._restore_masked_acp_arguments(
        replacement, ["old-runner", "saved-value"]
    ) == replacement


@pytest.mark.asyncio
async def test_replacement_and_unchanged_edits_keep_launch_inputs_private(api):
    client, manager = api
    replacement = ["replacement-runner", "--mode", "replacement-value"]
    response = await client.put("/profiles/harness", json={"command": replacement})
    assert response.status_code == 200
    assert response.json()["acp_command"] == MASK
    assert list(manager.get_profile("harness").command) == replacement
    unchanged = await client.put("/profiles/harness", json={"command": MASK})
    assert unchanged.status_code == 200
    assert list(manager.get_profile("harness").command) == replacement
    assert "replacement-value" not in unchanged.text


@pytest.mark.asyncio
async def test_create_cannot_persist_a_mask_marker_as_a_command(api):
    client, manager = api
    response = await client.post("/profiles", json={
        "name": "new", "provider": "acp", "command": MASK,
    })
    assert response.status_code == 422
    assert manager.get_profile("new") is None
