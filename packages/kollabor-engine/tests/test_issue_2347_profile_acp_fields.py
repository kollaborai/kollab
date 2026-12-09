"""ACP command and environment fields on the /profiles API (#2347)."""

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from kollabor_ai import LLMProfile, ProfileManager


class _Manager(ProfileManager):
    """Use real profile mutation logic without writing a user's config."""

    def __init__(self):
        self._profiles = {
            "direct": LLMProfile(name="direct", provider="openai", model="gpt-test"),
            "source-harness": LLMProfile(
                name="source-harness",
                provider="acp",
                command=("runner", "--profile", "stored"),
                env={"RUNNER_HOME": "private-path"},
            ),
        }
        self._active_profile_name = "default"
        self._invalid_profile_errors = {}

    def save_profile_values_to_config(self, profile):
        return True


@pytest_asyncio.fixture
async def api(monkeypatch):
    import kollabor_engine.routes.profiles as profile_routes
    from kollabor_engine.server import create_app

    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    manager = _Manager()
    monkeypatch.setattr(profile_routes, "_get_profile_manager", lambda: manager)
    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        yield client, manager


@pytest.mark.asyncio
async def test_acp_command_and_env_round_trip_without_returning_secrets(api):
    client, manager = api
    secret_argument = "token-value-must-not-leak"
    secret_env = "environment-value-must-not-leak"
    response = await client.post(
        "/profiles",
        json={
            "name": "harness",
            "provider": "acp",
            "api_key": "profile-api-key-must-not-leak",
            "command": [
                "codex-acp",
                "--profile",
                "work",
                "--prefix",
                "/home/private/ACP_COMMAND_PATH_SENTINEL",
                "--token",
                secret_argument,
                "--api-key=inline-key-must-not-leak",
                "sk-live-key-must-not-leak",
            ],
            "env": {"CODEX_HOME": secret_env},
        },
    )

    assert response.status_code == 201, response.text
    created = response.json()
    assert created["acp_command"] == [
        "codex-acp",
        "--profile",
        "••••••••",
        "--prefix",
        "••••••••",
        "--token",
        "••••••••",
        "--api-key=••••••••",
        "••••••••",
    ]
    assert "command" not in created
    assert created["env_keys"] == ["CODEX_HOME"]
    assert "env" not in created
    assert secret_argument not in response.text
    assert secret_env not in response.text
    assert "inline-key-must-not-leak" not in response.text
    assert "sk-live-key-must-not-leak" not in response.text
    assert "ACP_COMMAND_PATH_SENTINEL" not in response.text
    assert "profile-api-key-must-not-leak" not in response.text
    assert "api_key" not in created
    assert manager.get_profile("harness").env == {"CODEX_HOME": secret_env}

    read_response = await client.get("/profiles/harness")
    listed_response = await client.get("/profiles")
    for returned in (read_response, listed_response):
        assert returned.status_code == 200
        assert secret_argument not in returned.text
        assert secret_env not in returned.text
        assert "inline-key-must-not-leak" not in returned.text
        assert "sk-live-key-must-not-leak" not in returned.text
    assert read_response.json()["acp_command"][2] == "••••••••"
    assert "command" not in read_response.json()
    assert read_response.json()["env_keys"] == ["CODEX_HOME"]
    assert "env" not in read_response.json()
    harness_row = next(
        profile for profile in listed_response.json()["profiles"] if profile["name"] == "harness"
    )
    assert "env" not in harness_row
    assert "command" not in harness_row
    assert harness_row["acp_command"][2] == "••••••••"

    update = await client.put(
        "/profiles/harness",
        json={
            "command": [
                "codex-acp",
                "--profile",
                "review",
                "--token",
                "••••••••",
            ]
        },
    )
    assert update.status_code == 200, update.text
    assert update.json()["acp_command"] == [
        "codex-acp",
        "--profile",
        "••••••••",
        "--token",
        "••••••••",
    ]
    assert "command" not in update.json()
    assert manager.get_profile("harness").command[4] == secret_argument
    assert manager.get_profile("harness").env == {"CODEX_HOME": secret_env}

    add_variable = await client.put(
        "/profiles/harness", json={"env": {"RUNNER_LOG": "trace"}}
    )
    assert add_variable.status_code == 200, add_variable.text
    assert manager.get_profile("harness").env == {
        "CODEX_HOME": secret_env,
        "RUNNER_LOG": "trace",
    }
    remove_variable = await client.put(
        "/profiles/harness", json={"env_remove": ["CODEX_HOME"]}
    )
    assert remove_variable.status_code == 200, remove_variable.text
    assert remove_variable.json()["env_keys"] == ["RUNNER_LOG"]
    assert "command" not in remove_variable.json()
    assert "trace" not in remove_variable.text
    assert manager.get_profile("harness").env == {"RUNNER_LOG": "trace"}


@pytest.mark.asyncio
async def test_command_is_acp_only_and_must_not_be_empty(api):
    client, _manager = api

    non_acp = await client.put("/profiles/direct", json={"command": ["ignored"]})
    assert non_acp.status_code == 400
    assert "command" in non_acp.json()["detail"].lower()

    empty = await client.post(
        "/profiles", json={"name": "empty", "provider": "acp", "command": []}
    )
    assert empty.status_code == 400
    assert "command" in empty.json()["detail"].lower()


@pytest.mark.asyncio
async def test_check_provider_refuses_non_http_urls_before_request(api, monkeypatch):
    import kollabor_engine.routes.profiles as profile_routes

    client, _manager = api
    requested = []

    class UnexpectedClient:
        def __init__(self, *args, **kwargs):
            requested.append((args, kwargs))

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, *_args, **_kwargs):
            requested.append((_args, _kwargs))
            raise AssertionError("invalid URL reached the network client")

    monkeypatch.setattr(profile_routes.httpx, "AsyncClient", UnexpectedClient)
    for url in ("file:///etc/passwd", "ftp://x", "http://"):
        response = await client.post(
            "/profiles/check",
            json={"name": "invalid", "provider": "custom", "base_url": url},
        )
        assert response.status_code == 200, response.text
        assert response.json() == {
            "success": False,
            "message": "Enter an http or https address.",
            "models": [],
        }
    assert requested == []


@pytest.mark.asyncio
async def test_copying_an_acp_profile_keeps_its_command_and_environment(api):
    client, manager = api

    copied = await client.post(
        "/profiles", json={"name": "copied-harness", "copy_from": "source-harness"}
    )

    assert copied.status_code == 201, copied.text
    assert copied.json()["acp_command"] == ["runner", "--profile", "••••••••"]
    assert "command" not in copied.json()
    assert copied.json()["env_keys"] == ["RUNNER_HOME"]
    assert manager.get_profile("copied-harness").env == {"RUNNER_HOME": "private-path"}
