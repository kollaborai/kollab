"""Chat images and the Gallery find what an agent's daemon stored (#1919).

An agent opened in another folder than the engine's own keeps its sent images and spilled tool
outputs in its workspace project folder, keyed by its conversation id. The routes used to look only
in the engine's folder under the engine session id, so the list came back empty and every image 404ed.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from kollabor_engine.media_store import bind_queue_handoff, save, save_queue_handoff_media
from kollabor_engine.routes import artifacts, web_queue
from kollabor_engine.server import create_app, get_session_registry
from kollabor_engine.session import EngineSession

from kollabor_agent.tool_output_budget import session_output_dirname
from kollabor_config.config_utils import get_project_data_dir
from kollabor_rpc import RpcHandlerError

PNG = "data:image/png;base64,AQID"
JPEG = "data:image/jpeg;base64,BAUF"


@pytest_asyncio.fixture
async def client():
    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as ac:
        yield ac


def _register(session_id: str, workspace: Path, conversation_id: str) -> EngineSession:
    session = EngineSession(
        session_id=session_id,
        profile=SimpleNamespace(name="fake", model="fake-model", provider="custom"),
        workspace=str(workspace),
    )
    session.conversation_id = conversation_id
    get_session_registry()[session_id] = session
    return session


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch):
    """A repo folder that is not the engine's own (the test's cwd), with one registered agent."""
    # A route module first imported while another test patched the registry keeps that stale
    # binding, so pin the real registry the way test_web_queue_routes.py does.
    monkeypatch.setattr(artifacts, "get_session_registry", get_session_registry)
    monkeypatch.setattr(web_queue, "get_session_registry", get_session_registry)
    folder = tmp_path / "repo"
    folder.mkdir()
    assert get_project_data_dir(folder) != get_project_data_dir()
    _register("sess-ws", folder, "conv-ws")
    yield folder
    get_session_registry().pop("sess-ws", None)
    get_session_registry().pop("sess-other", None)


def workspace_conversations(folder: Path) -> Path:
    return get_project_data_dir(folder) / "conversations"


class TestWorkspaceMedia:
    async def test_lists_images_the_daemon_stored_in_its_workspace(
        self, client: AsyncClient, workspace: Path
    ) -> None:
        refs = [save(workspace_conversations(workspace), "conv-ws", url).ref for url in (PNG, JPEG)]

        response = await client.get("/media", params={"session_id": "sess-ws"})

        assert response.status_code == 200
        assert [entry["ref"] for entry in response.json()["media"]] == refs

    async def test_serves_an_image_stored_in_a_session_workspace(
        self, client: AsyncClient, workspace: Path
    ) -> None:
        record = save(workspace_conversations(workspace), "conv-ws", PNG)

        response = await client.get(f"/media/{record.ref}")

        assert response.status_code == 200
        assert response.content == bytes([1, 2, 3])
        assert response.headers["content-type"].startswith("image/png")

    async def test_images_the_engine_saved_itself_still_list_with_the_daemon_ones(
        self, client: AsyncClient, workspace: Path
    ) -> None:
        own = save(get_project_data_dir() / "conversations", "sess-ws", PNG).ref
        daemon = save(workspace_conversations(workspace), "conv-ws", JPEG).ref

        response = await client.get("/media", params={"session_id": "sess-ws"})

        assert sorted(entry["ref"] for entry in response.json()["media"]) == sorted([own, daemon])

    async def test_another_session_does_not_see_these_images(
        self, client: AsyncClient, workspace: Path, tmp_path: Path
    ) -> None:
        save(workspace_conversations(workspace), "conv-ws", PNG)
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        _register("sess-other", elsewhere, "conv-other")

        response = await client.get("/media", params={"session_id": "sess-other"})

        assert response.json()["media"] == []

    async def test_a_session_without_a_conversation_yet_lists_nothing(
        self, client: AsyncClient, workspace: Path
    ) -> None:
        get_session_registry()["sess-ws"].conversation_id = ""

        response = await client.get("/media", params={"session_id": "sess-ws"})

        assert response.status_code == 200
        assert response.json()["media"] == []


class TestWorkspaceArtifacts:
    def _spill(self, workspace: Path) -> None:
        root = (
            workspace_conversations(workspace)
            / "tool_outputs"
            / session_output_dirname("conv-ws")
        )
        root.mkdir(parents=True)
        (root / "big-result.output").write_text("spilled text")

    async def test_lists_and_reads_outputs_spilled_in_the_session_workspace(
        self, client: AsyncClient, workspace: Path
    ) -> None:
        self._spill(workspace)

        listed = await client.get("/sessions/sess-ws/artifacts")
        assert [entry["ref"] for entry in listed.json()["artifacts"]] == ["big-result.output"]

        read = await client.get("/sessions/sess-ws/artifacts/big-result.output")
        assert read.status_code == 200
        assert read.json()["content"] == "spilled text"

    async def test_another_session_does_not_see_these_outputs(
        self, client: AsyncClient, workspace: Path, tmp_path: Path
    ) -> None:
        self._spill(workspace)
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        _register("sess-other", elsewhere, "conv-other")

        listed = await client.get("/sessions/sess-other/artifacts")

        assert listed.json()["artifacts"] == []
        missing = await client.get("/sessions/sess-other/artifacts/big-result.output")
        assert missing.status_code == 404


# A real 1x1 PNG: queue handoff storage checks image bytes.
TINY_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c6360f8cfc0f01f0005000201a5f645400000000049454e44ae426082"
)


class TestWorkspaceQueueAttachment:
    """The chat bubble's image comes from the queue route; after the daemon releases the item
    it falls back to the durable copy, which lives in the session workspace."""

    async def test_falls_back_to_the_copy_in_the_session_workspace(
        self, client: AsyncClient, workspace: Path
    ) -> None:
        async def released(_method, _params, *, timeout=None):
            raise RpcHandlerError("attachment no longer staged", "attachment not found")

        get_session_registry()["sess-ws"].daemon = SimpleNamespace(
            rpc=SimpleNamespace(call=released)
        )
        folder = workspace_conversations(workspace)
        refs = save_queue_handoff_media(
            folder, "conv-ws", request_id="req-1", attachments=(("att-1", "image/png", TINY_PNG),)
        )
        bind_queue_handoff(
            folder, "conv-ws", request_id="req-1", history_row_uuid="row-1", source_media_refs=refs
        )

        response = await client.get(
            "/sessions/sess-ws/web-message-queue/items/req-1/attachments/att-1",
            params={"conversation_uid": "uid-1"},
        )

        assert response.status_code == 200
        assert response.content == TINY_PNG
        assert response.headers["content-type"].startswith("image/png")
