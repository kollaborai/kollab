"""Loadout and job route contract for issue #2250."""

from __future__ import annotations

from copy import deepcopy

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from kollabor_ai.profile_manager import LLMProfile


class _Config:
    def __init__(self, values):
        self.values = deepcopy(values)
        self.writes = []

    def get(self, path, default=None):
        node = self.values
        for segment in path.split("."):
            if not isinstance(node, dict) or segment not in node:
                return default
            node = node[segment]
        return node

    def save_keys(self, changes, save_target=None):
        self.writes.append((dict(changes), save_target))
        for path, value in changes.items():
            node = self.values
            segments = path.split(".")
            for segment in segments[:-1]:
                node = node.setdefault(segment, {})
            node[segments[-1]] = value
        return True

    def save_key(self, path, value, save_target=None):
        return self.save_keys({path: value}, save_target=save_target)


class _Profiles:
    def __init__(self):
        self.profiles = {
            "primary": LLMProfile(
                name="primary", provider="openai", model="gpt-primary", api_key="secret"
            ),
            "secondary": LLMProfile(
                name="secondary", provider="anthropic", model="claude-secondary", api_key="other-secret"
            ),
        }

    def get_profile(self, name):
        return self.profiles.get(name)

    def list_profiles(self):
        return list(self.profiles.values())


def _saved_loadout(model="gpt-fast"):
    return {
        "provider_profile": "primary",
        "model": model,
        "effort": "high",
        "temperature": 0.2,
        "max_tokens": 500,
        "description": "quick replies",
        "compaction_threshold_k": 80,
    }


@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    config = _Config({"kollabor": {"llm": {
        "loadouts": {"existing": _saved_loadout()},
        "jobs": {
            "default": {"use": "existing", "fallback": ""},
            "voice": {"use": "", "fallback": "existing"},
            "utility": {"use": "", "fallback": ""},
        },
    }}})
    profiles = _Profiles()

    import kollabor_engine.routes.loadouts as loadout_routes
    import kollabor_engine.server as server
    from kollabor_engine.server import create_app

    monkeypatch.setattr(loadout_routes, "_get_config", lambda: config)
    monkeypatch.setattr(loadout_routes, "_get_profile_manager", lambda: profiles)
    monkeypatch.setattr(server, "_wire_voice", lambda _app, _port: None)
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client, config, profiles


@pytest.mark.asyncio
async def test_get_loadouts_returns_only_explicit_rows_without_secrets(api):
    client, _, _ = api

    response = await client.get("/loadouts")

    assert response.status_code == 200
    assert response.json() == {
        "loadouts": [{
            "name": "existing",
            "provider_profile": "primary",
            "model": "gpt-fast",
            "effort": "high",
            "temperature": 0.2,
            "max_tokens": 500,
            "compaction_threshold_k": 80,
            "description": "quick replies",
        }],
        "count": 1,
    }
    assert "secret" not in response.text


@pytest.mark.asyncio
async def test_post_loadout_creates_an_explicit_profile_pick(api):
    client, _, _ = api

    response = await client.post("/loadouts", json={
        "name": "new-pick", "provider_profile": "secondary", "model": "claude-sonnet",
        "effort": "max", "description": "new explicit row",
    })

    assert response.status_code == 201
    assert response.json()["name"] == "new-pick"
    assert response.json()["provider_profile"] == "secondary"
    assert response.json()["model"] == "claude-sonnet"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"name": "missing-provider", "model": "gpt"}, "provider_profile"),
        ({"name": "   ", "provider_profile": "primary", "model": "gpt"}, "name"),
        ({"name": "existing", "provider_profile": "primary", "model": "gpt"}, "name"),
    ],
)
async def test_post_loadout_reports_field_named_errors(api, payload, field):
    client, _, _ = api

    response = await client.post("/loadouts", json=payload)

    assert response.status_code == 400
    assert field in str(response.json()["detail"])


@pytest.mark.asyncio
async def test_put_loadout_updates_an_explicit_row_and_rejects_unknown_names(api):
    client, _, _ = api

    updated = await client.put("/loadouts/existing", json={"model": "gpt-updated"})
    missing = await client.put("/loadouts/missing", json={"model": "gpt"})

    assert updated.status_code == 200
    assert updated.json()["model"] == "gpt-updated"
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_put_loadout_names_a_missing_provider_field(api):
    client, _, _ = api

    response = await client.put("/loadouts/existing", json={"provider_profile": "absent"})

    assert response.status_code == 400
    assert "provider_profile" in str(response.json()["detail"])


@pytest.mark.asyncio
async def test_delete_loadout_clears_all_jobs_that_reference_it(api):
    client, config, _ = api

    response = await client.delete("/loadouts/existing")

    assert response.status_code == 200
    assert response.json() == {
        "deleted": "existing",
        "cleared": ["default.use", "voice.fallback"],
    }
    assert config.get("kollabor.llm.loadouts") == {}
    assert config.get("kollabor.llm.jobs.default.use") == ""
    assert config.get("kollabor.llm.jobs.voice.fallback") == ""
    assert (await client.delete("/loadouts/missing")).status_code == 404


@pytest.mark.asyncio
async def test_get_jobs_returns_all_jobs_and_put_updates_a_subset(api):
    client, config, _ = api

    listed = await client.get("/jobs")
    updated = await client.put("/jobs", json={"voice": {"use": "existing"}})

    assert listed.status_code == 200
    assert listed.json() == {
        "default": {"use": "existing", "fallback": ""},
        "voice": {"use": "", "fallback": "existing"},
        "utility": {"use": "", "fallback": ""},
    }
    assert updated.status_code == 200
    assert updated.json()["voice"] == {"use": "existing", "fallback": "existing"}
    assert config.get("kollabor.llm.jobs.voice.use") == "existing"


@pytest.mark.asyncio
async def test_put_jobs_names_unknown_profile_field_and_unknown_job(api):
    client, _, _ = api

    missing = await client.put("/jobs", json={"default": {"fallback": "absent"}})
    unknown_job = await client.put("/jobs", json={"research": {"use": "existing"}})

    assert missing.status_code == 400
    assert "default.fallback" in str(missing.json()["detail"])
    assert unknown_job.status_code == 400
    assert "research" in str(unknown_job.json()["detail"])


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["post", "put"])
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_tokens", -1),
        ("max_tokens", 0),
        ("max_tokens", True),
        ("max_tokens", 1.5),
        ("temperature", "hot"),
        ("temperature", True),
        ("compaction_threshold_k", 0),
        ("compaction_threshold_k", "8"),
    ],
)
async def test_loadout_writes_reject_invalid_numbers(api, method, field, value):
    client, _, _ = api

    if method == "post":
        response = await client.post(
            "/loadouts",
            json={"name": "numbers", "provider_profile": "primary", "model": "gpt", field: value},
        )
    else:
        response = await client.put("/loadouts/existing", json={field: value})
    rows = {row["name"]: row for row in (await client.get("/loadouts")).json()["loadouts"]}

    assert response.status_code == 400
    assert field in str(response.json()["detail"])
    assert "numbers" not in rows
    assert rows["existing"][field] != value
