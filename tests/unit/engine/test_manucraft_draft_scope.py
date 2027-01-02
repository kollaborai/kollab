"""Disposable actual-manucraft data route checks; no live session or approval."""
import hashlib
import json
import os
from pathlib import Path
import shutil

import pytest
from test_plugin_workspace_session_capability import (
    _prepare_host, _client, _set_registry_record, _plugin_auth, USER, ROOT,
)
from kollabor_plugins.packages import files_sha256


@pytest.mark.skipif("MANUCRAFT_DRAFT_PLUGIN" not in os.environ, reason="needs a ManuCraft folder to copy")
def test_draft_route_exact_body_local_grants_and_workspace(tmp_path, monkeypatch):
    state = _prepare_host(tmp_path, monkeypatch, granted=["workspace:read", "workspace:draft"])
    plugin = state["home"] / "plugins/manucraft"
    source = Path.home()  # HOME has already been replaced by fixture.
    # Test plugin candidate copied from explicit, nonprivate source in test environment.
    real = Path(os.environ["MANUCRAFT_DRAFT_PLUGIN"])
    manifest = json.loads((plugin/"kollab-plugin.json").read_text())
    manifest.update(uses=["workspace:read", "workspace:draft"], engine="python/manucraft_engine.py:make_router")
    (plugin/"kollab-plugin.json").write_text(json.dumps(manifest))
    shutil.copytree(real/"src", plugin/"src", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(real/"python/manucraft_engine.py", plugin/"python/manucraft_engine.py")
    _set_registry_record(state["registry_path"], files_sha256=files_sha256(plugin))
    for workspace in [state["workspace_a"], state["workspace_b"]]:
        for p in [".manucraft", "manuscript"]:
            shutil.copytree(real/"fixtures/disposable-example"/p, workspace/p)
    before = {p: p.read_bytes() for workspace in [state["workspace_a"], state["workspace_b"]] for p in workspace.rglob("*") if p.is_file()}

    def mint(client, path, raw, session="session-a", headers=USER, **extra):
        return client.post(f"{ROOT}/workspace-view", json={"session_id":session, "view_id":"book", "method":"POST", "path":path,
            "capability":"workspace:draft", "body_sha256":hashlib.sha256(raw).hexdigest(), **extra}, headers=headers)

    def send(client, route, payload, session="session-a"):
        raw=json.dumps(payload).encode()
        minted=mint(client,route,raw,session)
        assert minted.status_code == 200, minted.text
        return client.post(f"{ROOT}/api/{route}", content=raw, headers={**USER,"X-Kollab-Workspace-View":minted.json()["nonce"]})

    with _client() as client:
        body={"chapterId":"chapter-01", "manifestVersion":hashlib.sha256((state["workspace_a"]/".manucraft/config.json").read_bytes()).hexdigest(), "indexVersion":None}
        base=send(client,"draft/base",body)
        assert base.status_code == 200, base.text
        payload={"chapterId":"chapter-01","base":base.json(),"requestId":"start","confirmed":True,"text":"Synthetic author draft"}
        raw=json.dumps(payload).encode()
        assert client.post(f"{ROOT}/api/draft/start", content=raw,headers=USER).status_code == 403
        generic = _plugin_auth(state["home"])
        assert mint(client,"draft/start",raw,headers=generic).status_code == 401
        assert mint(client,"draft/start",raw,headers={**USER,"X-Kollab-Plugin-Remote":"1"}).status_code == 403
        assert mint(client,"draft/start",raw,capability="workspace:read").status_code == 422
        # Revocation (e.g. dismissed selected view) before any actual route call.
        nonce=mint(client,"draft/start",raw).json()["nonce"]
        client.delete(f"{ROOT}/workspace-view/{nonce}",headers=USER)
        assert client.post(f"{ROOT}/api/draft/start",content=raw,headers={**USER,"X-Kollab-Workspace-View":nonce}).status_code == 403
        assert not (state["workspace_a"]/".manucraft/drafts").exists()
        nonce=mint(client,"draft/start",raw).json()["nonce"]
        assert client.post(f"{ROOT}/api/draft/start", content=raw+b" ",headers={**USER,"X-Kollab-Workspace-View":nonce}).status_code == 403
        assert send(client,"draft/start",payload,"session-b").status_code == 409
        nonce=mint(client,"draft/start",raw).json()["nonce"]
        _set_registry_record(state["registry_path"],granted=["workspace:read"])
        assert client.post(f"{ROOT}/api/draft/start",content=raw,headers={**USER,"X-Kollab-Workspace-View":nonce}).status_code == 403
        _set_registry_record(state["registry_path"],granted=["workspace:read","workspace:draft"])
        assert send(client,"draft/start",{**payload,"confirmed":False}).status_code == 422
        assert not (state["workspace_a"]/".manucraft/drafts").exists()
        started=send(client,"draft/start",payload)
        assert started.status_code == 200, started.text
        saved=send(client,"draft/save",{**payload,"expectedVersion":started.json()["version"],"requestId":"save","text":"Synthetic revision"})
        assert saved.status_code == 200, saved.text
        restored=send(client,"draft/restore",{k:v for k,v in {**payload,"expectedVersion":saved.json()["version"],"revisionVersion":started.json()["version"],"requestId":"restore"}.items() if k!="text"})
        assert restored.status_code == 200,restored.text
        assert restored.json()["text"] == payload["text"]
        assert send(client,"draft/open",{"chapterId":"chapter-01"}).json()==restored.json()
        assert send(client,"draft/open",{"chapterId":"chapter-01"},"session-b").json() is None
    assert all(p.read_bytes() == content for p,content in before.items())
