"""Host-owned, session-scoped workspace capability tests for plugin routers."""

from __future__ import annotations

import hashlib
import json
import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient


def _plugin_engine_source() -> str:
    return """import asyncio
from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

class ChapterBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    chapterId: str
    expectedManifestVersion: str
    expectedIndexVersion: str | None = None

def make_router(ctx):
    router = APIRouter()

    @router.get("/workspace")
    def workspace(session_id: str | None = None):
        scope = ctx.workspace_sessions.resolve(session_id)
        scope.assert_binding(ctx.id, scope.session_id)
        marker = (scope.workspace_root / "marker.txt").read_text(encoding="utf-8")
        return {"plugin_id": scope.plugin_id, "session_id": scope.session_id, "marker": marker}

    @router.post("/chapter")
    def chapter(body: ChapterBody):
        scope = ctx.workspace_sessions.resolve()
        scope.assert_binding(ctx.id, scope.session_id)
        marker = (scope.workspace_root / "marker.txt").read_text(encoding="utf-8")
        return {
            "plugin_id": scope.plugin_id,
            "session_id": scope.session_id,
            "marker": marker,
            "chapterId": body.chapterId,
            "expectedManifestVersion": body.expectedManifestVersion,
            "expectedIndexVersion": body.expectedIndexVersion,
        }

    task = None
    resume = asyncio.Event()

    @router.get("/background")
    async def background():
        nonlocal task
        scope = ctx.workspace_sessions.resolve()
        async def later():
            await resume.wait()
            try:
                ctx.workspace_sessions.resolve()
                return "leaked"
            except Exception as exc:
                return getattr(exc, "code", "unexpected error")
        task = asyncio.create_task(later())
        return {"marker": (scope.workspace_root / "marker.txt").read_text()}

    @router.get("/background-result")
    async def background_result():
        resume.set()
        return {"result": await task}

    return router
"""


def _prepare_host(
    tmp_path: Path,
    monkeypatch,
    *,
    granted: list[str] | None = None,
    enabled: bool = True,
    declared: bool = True,
):
    import kollabor_engine.server as server

    from kollabor_plugins import registry
    from kollabor_plugins.packages import files_sha256

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    monkeypatch.delenv("KOLLAB_ENGINE_BYPASS_AUTH", raising=False)
    monkeypatch.setattr(
        server, "validate_token", lambda token: token == "full-user-token"
    )

    @asynccontextmanager
    async def fixture_lifespan(app):
        # No host discovery, process scans, model/daemon start, or user-agent lifecycle.
        yield
        await app.state.plugin_dispatcher.shutdown()

    monkeypatch.setattr(server, "_engine_lifespan", fixture_lifespan)
    home = tmp_path / ".kollab"
    plugin_root = home / "plugins" / "manucraft"
    plugin_root.parent.mkdir(parents=True, exist_ok=True)
    source = Path(__file__).resolve().parents[3] / "bundles" / "plugins" / "hello"
    shutil.copytree(source, plugin_root)
    manifest_path = plugin_root / "kollab-plugin.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest.update(
        {
            "id": "manucraft",
            "engine": "python/engine.py:make_router",
            "uses": ["workspace:read"] if declared else [],
            "contributes": {"views": [{"id": "book", "label": "Book"}]},
        }
    )
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    engine_path = plugin_root / "python" / "engine.py"
    engine_path.parent.mkdir(parents=True, exist_ok=True)
    engine_path.write_text(_plugin_engine_source(), encoding="utf-8")

    registry_path = home / "plugins.json"
    record = {
        "enabled": enabled,
        "files_sha256": files_sha256(plugin_root),
        "granted": list(granted or []),
    }
    registry_path.write_text(
        json.dumps({"plugins": {"manucraft": record}, "dev": {}}), encoding="utf-8"
    )
    monkeypatch.setattr(
        registry,
        "plugin_entries",
        lambda: [
            {
                "id": "manucraft",
                "kind": "installed",
                "state": "ok",
                "error": None,
                "services": [],
            }
        ],
    )

    sessions = {}
    monkeypatch.setattr(server, "get_session_registry", lambda: sessions)
    workspace_a = tmp_path / "workspace-a"
    workspace_b = tmp_path / "workspace-b"
    workspace_a.mkdir()
    workspace_b.mkdir()
    marker_a = workspace_a / "marker.txt"
    marker_b = workspace_b / "marker.txt"
    marker_a.write_text("fixture-a", encoding="utf-8")
    marker_b.write_text("fixture-b", encoding="utf-8")
    sessions.update(
        {
            "session-a": SimpleNamespace(
                session_id="session-a",
                device="",
                alive=True,
                workspace=str(workspace_a),
            ),
            "session-b": SimpleNamespace(
                session_id="session-b",
                device="",
                alive=True,
                workspace=str(workspace_b),
            ),
            "remote-session": SimpleNamespace(
                session_id="remote-session",
                device="laptop-remote",
                alive=True,
                workspace=str(workspace_a),
            ),
            "stale-session": SimpleNamespace(
                session_id="stale-session",
                device="",
                alive=False,
                workspace=str(workspace_a),
            ),
            "no-workspace-session": SimpleNamespace(
                session_id="no-workspace-session", device="", alive=True, workspace=None
            ),
        }
    )

    return {
        "home": home,
        "registry_path": registry_path,
        "workspace_a": workspace_a,
        "workspace_b": workspace_b,
        "marker_a": marker_a,
        "marker_b": marker_b,
        "sessions": sessions,
    }


def _set_registry_record(registry_path: Path, **updates) -> None:
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    registry["plugins"]["manucraft"].update(updates)
    registry_path.write_text(json.dumps(registry), encoding="utf-8")


def _plugin_auth(home: Path) -> dict[str, str]:
    token_path = home / "plugin-data" / "manucraft" / "run" / "token"
    token = token_path.read_text(encoding="utf-8").strip()
    assert token
    return {"Authorization": f"Bearer {token}"}


def _assert_error(response, status_code: int, code: str) -> None:
    assert response.status_code == status_code
    assert response.json() == {
        "error": {"code": code, "message": response.json()["error"]["message"]}
    }
    assert response.json()["error"]["message"]


USER = {"Authorization": "Bearer full-user-token"}
ROOT = "/plugins/manucraft"


def _client():
    from kollabor_engine.server import create_app
    return TestClient(create_app(), client=("127.0.0.1", 8001))


def _mint(client, session_id="session-a", *, path="workspace", method="GET", view_id="book", headers=USER):
    return client.post(f"{ROOT}/workspace-view", json={
        "session_id":session_id, "view_id":view_id, "method":method, "path":path
    }, headers=headers)


def _headers(client, **kwargs):
    minted = _mint(client, **kwargs)
    assert minted.status_code == 200, minted.text
    return {**USER, "X-Kollab-Workspace-View": minted.json()["nonce"]}


def test_selected_view_reads_one_workspace_once_and_generic_token_cannot_choose(tmp_path, monkeypatch):
    state = _prepare_host(tmp_path, monkeypatch, granted=["workspace:read"])
    hashes = {p:hashlib.sha256(p.read_bytes()).hexdigest() for p in (state["marker_a"], state["marker_b"])}
    with _client() as client:
        assert _mint(client, headers={}).status_code == 401
        _assert_error(client.get(f"{ROOT}/api/workspace", headers=USER), 403, "workspace_view_scope_required")
        generic = _plugin_auth(state["home"])
        assert _mint(client, "session-b", headers=generic).status_code == 401
        _assert_error(client.get(f"{ROOT}/api/workspace?session_id=session-b", headers=generic), 403, "workspace_view_scope_required")
        scoped = _headers(client)
        # Even a valid view nonce is insufficient with a background plugin bearer.
        assert client.get(f"{ROOT}/api/workspace", headers={**generic,"X-Kollab-Workspace-View":scoped["X-Kollab-Workspace-View"]}).status_code == 403
        assert client.get(f"{ROOT}/api/workspace?session_id=session-b", headers=scoped).status_code == 403
        result = client.get(f"{ROOT}/api/workspace", headers=scoped)
        assert result.status_code == 200, result.text
        assert result.json()["session_id"] == "session-a"
        assert result.json()["marker"] == "fixture-a"
        assert str(state["workspace_a"]) not in result.text
        assert client.get(f"{ROOT}/api/workspace", headers=scoped).status_code == 403
        # The host can select another book explicitly; paths supplied as query values are ignored.
        path = "workspace?workspace=forged-other"
        other = _headers(client, session_id="session-b", path=path)
        assert client.get(f"{ROOT}/api/{path}", headers=other).json()["marker"] == "fixture-b"
        chapter = _headers(client, session_id="session-b", path="chapter", method="POST")
        assert client.get(f"{ROOT}/api/chapter", headers=chapter).status_code == 403
        assert client.post(f"{ROOT}/api/chapter", headers=chapter, json={
            "chapterId":"fixture", "expectedManifestVersion":"v1", "expectedIndexVersion":"v2"
        }).json()["marker"] == "fixture-b"
    assert {p:hashlib.sha256(p.read_bytes()).hexdigest() for p in hashes} == hashes


def test_declaration_grant_locality_expiry_revoke_and_session_identity(tmp_path, monkeypatch):
    state = _prepare_host(tmp_path, monkeypatch, granted=["workspace:read"])
    from kollabor_engine.routes import plugins
    with _client() as client:
        assert _mint(client, view_id="undeclared").status_code == 403
        assert _mint(client, headers={**USER,"X-Kollab-Plugin-Remote":"1"}).status_code == 403
        for session_id,status,code in [
            ("missing",404,"session_not_found"), ("remote-session",403,"remote_session"),
            ("stale-session",409,"session_not_live"), ("no-workspace-session",409,"session_has_no_workspace")
        ]:
            _assert_error(_mint(client, session_id), status, code)
        revoked = _headers(client)
        assert client.delete(f"{ROOT}/workspace-view/{revoked['X-Kollab-Workspace-View']}",headers=USER).status_code == 200
        assert client.get(f"{ROOT}/api/workspace",headers=revoked).status_code == 403
        expired = _headers(client)
        client.app.state.plugin_dispatcher.workspace_views[expired["X-Kollab-Workspace-View"]].expires = plugins.time.monotonic() - 1
        assert client.get(f"{ROOT}/api/workspace",headers=expired).status_code == 403
        changed = _headers(client)
        previous = state["sessions"]["session-a"]
        state["sessions"]["session-a"] = SimpleNamespace(session_id="session-a", device="", alive=True, workspace=previous.workspace)
        _assert_error(client.get(f"{ROOT}/api/workspace",headers=changed),409,"workspace_view_changed")
        state["sessions"]["session-a"] = previous
        changed = _headers(client)
        previous.workspace = str(state["workspace_b"])
        _assert_error(client.get(f"{ROOT}/api/workspace",headers=changed),409,"workspace_view_changed")
        previous.workspace = str(state["workspace_a"])
        revoked = _headers(client)
        _set_registry_record(state["registry_path"], granted=[])
        _assert_error(client.get(f"{ROOT}/api/workspace",headers=revoked),403,"workspace_read_not_granted")
        _assert_error(_mint(client),403,"workspace_read_not_granted")
        _set_registry_record(state["registry_path"], enabled=False)
        assert _mint(client).status_code == 403


def test_workspace_requires_declared_capability(tmp_path, monkeypatch):
    _prepare_host(tmp_path, monkeypatch, granted=["workspace:read"], declared=False)
    with _client() as client:
        _assert_error(_mint(client),403,"workspace_read_not_declared")


def test_scope_is_inactive_in_inherited_background_task_after_dispatch(tmp_path, monkeypatch):
    _prepare_host(tmp_path,monkeypatch,granted=["workspace:read"])
    with _client() as client:
        headers = _headers(client,path="background")
        assert client.get(f"{ROOT}/api/background",headers=headers).json()["marker"] == "fixture-a"
        assert client.get(f"{ROOT}/api/background-result",headers=USER).json()["result"] == "workspace_view_scope_required"


def test_changed_approved_revision_denies_old_nonce(tmp_path, monkeypatch):
    state = _prepare_host(tmp_path,monkeypatch,granted=["workspace:read"])
    from kollabor_plugins.packages import files_sha256
    with _client() as client:
        old = _headers(client)
        plugin_root = state["home"] / "plugins" / "manucraft"
        path = plugin_root / "python" / "engine.py"
        path.write_text(path.read_text() + "\n# new approved revision\n",encoding="utf-8")
        _set_registry_record(state["registry_path"],files_sha256=files_sha256(plugin_root))
        assert client.get(f"{ROOT}/api/workspace",headers=old).status_code == 403
        current = _headers(client)
        assert client.get(f"{ROOT}/api/workspace",headers=current).json()["marker"] == "fixture-a"


def test_workspace_scope_rejects_reuse_for_another_plugin_or_session(tmp_path):
    from kollabor_plugins.context import (
        PluginWorkspaceSessionError,
        WorkspaceSessionScope,
    )

    scope = WorkspaceSessionScope("manucraft", "session-a", tmp_path / "workspace-a")
    assert scope.plugin_id == "manucraft"
    assert scope.session_id == "session-a"
    assert scope.workspace_root == tmp_path / "workspace-a"
    assert str(tmp_path / "workspace-a") not in repr(scope)

    for plugin_id, session_id in (
        ("other-plugin", "session-a"),
        ("manucraft", "session-b"),
    ):
        try:
            scope.assert_binding(plugin_id, session_id)
        except PluginWorkspaceSessionError as exc:
            assert exc.status_code == 403
            assert exc.code == "workspace_scope_mismatch"
        else:
            raise AssertionError(
                "A workspace scope must not be reused for another plugin or session"
            )
