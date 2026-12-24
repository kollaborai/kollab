"""Agent tools catalog and definition metadata routes for issue #2112."""

import json
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from kollabor_engine.server import create_app


@pytest_asyncio.fixture
async def client(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    workspace = home / "workspace"
    workspace.mkdir()
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as ac:
        ac.workspace = workspace
        ac.home = home
        yield ac


def write_agent(root: Path, name: str, prompt: str, metadata: dict) -> None:
    agent = root / name
    agent.mkdir(parents=True)
    (agent / "system_prompt.md").write_text(prompt, encoding="utf-8")
    (agent / "agent.json").write_text(json.dumps(metadata), encoding="utf-8")


@pytest.mark.asyncio
async def test_tools_route_lists_registered_tools_sorted_by_name(client):
    response = await client.get("/tools")

    assert response.status_code == 200
    body = response.json()
    names = [tool["name"] for tool in body["tools"]]
    assert names == sorted(names)
    assert body["count"] == len(body["tools"])
    file_read = next(tool for tool in body["tools"] if tool["name"] == "file-read")
    assert file_read["category"]
    assert file_read["description"]


@pytest.mark.asyncio
async def test_definition_reports_missing_tools_as_null_and_present_tools_as_list(client):
    agents = client.home / ".kollab" / "agents"
    write_agent(agents, "unset-tools", "Prompt", {"description": "No tools key"})
    write_agent(agents, "selected-tools", "Prompt", {"tools": ["file-read"]})

    missing = await client.get("/agents/bundles/unset-tools", params={"workspace": str(client.workspace)})
    present = await client.get("/agents/bundles/selected-tools", params={"workspace": str(client.workspace)})

    assert missing.status_code == 200
    assert missing.json()["tools"] is None
    assert present.status_code == 200
    assert present.json()["tools"] == ["file-read"]


@pytest.mark.asyncio
async def test_definition_rejects_non_list_tools(client):
    write_agent(client.home / ".kollab" / "agents", "bad-tools", "Prompt", {"tools": "file-read"})

    response = await client.get("/agents/bundles/bad-tools", params={"workspace": str(client.workspace)})

    assert response.status_code == 500
    assert response.json()["detail"] == "Agent tools must be a list of strings"
