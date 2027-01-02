"""Explicit review and retained-run lifecycle for shipped Creator."""
import json

import pytest
from fastapi.testclient import TestClient
from kollabor_engine import server
from kollabor_webui.server import create_app

from kollabor_plugins import registry
from kollabor_plugins.bundled_approval import CREATOR_USES, approved_bundle, review_bundle, set_bundle_approval
from kollabor_plugins.packages import _read_registry


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    monkeypatch.delenv("KOLLAB_ENGINE_BYPASS_AUTH", raising=False)
    monkeypatch.setattr(server, "validate_token", lambda token: token == "full-user-token")
    root = tmp_path / "bundles" / "create-plugin"
    (root / "web/dist").mkdir(parents=True)
    (root / "python").mkdir()
    (root / "web/dist/index.js").write_text("export default function setup() {}")
    (root / "python/engine.py").write_text(
        'from fastapi import APIRouter\ndef make_router(ctx):\n'
        '    r=APIRouter()\n'
        '    @r.get("/status")\n'
        '    def status(): return {"id":ctx.id,"grants":sorted(ctx.secrets.grants)}\n'
        '    @r.post("/made")\n'
        '    def generate(): return {"authorized":True}\n'
        '    return r\n'
    )
    (root / "kollab-plugin.json").write_text(json.dumps({
        "format":1,"id":"create-plugin","builtin":True,"name":"Create Plugin",
        "description":"Synthetic","version":"0.0.1","kollab":">=0.0.1",
        "engine":"python/engine.py:make_router","uses":CREATOR_USES,
        "web":{"entry":"web/dist/index.js"},
        "contributes":{"menu":[{"id":"creator","label":"Create Plugin","open":{"page":"studio"}}],
                       "pages":[{"id":"studio","title":"Studio"}]}
    }))
    monkeypatch.setattr(registry, "_bundled_plugins_dir", lambda: root.parent)
    return home / ".kollab", root

def test_review_then_revoke_and_revision_change(fixture):
    home, root = fixture
    client = TestClient(server.create_app(), client=("127.0.0.1", 1234))
    h = {"Authorization":"Bearer full-user-token"}
    web = TestClient(create_app(), base_url="http://localhost", client=("127.0.0.1", 1234))
    url = "/plugins/create-plugin/builtin-review"
    status = "/plugins/create-plugin/api/status"
    assert client.get(status,headers=h).status_code != 200
    assert web.get("/plugins/create-plugin/web/index.js").status_code == 404
    assert client.get(url).status_code in (401,403)
    assert client.post("/plugins/create-plugin/enable?kind=built-in",headers=h).status_code == 409
    reviewed = client.get(url,headers=h)
    assert reviewed.status_code == 200, reviewed.text
    digest = reviewed.json()["files_sha256"]
    assert (
        client.post(
            url,
            headers=h,
            json={
                "files_sha256": digest,
                "grants": [*CREATOR_USES, "agents:unattended"],
            },
        ).status_code
        == 409
    )
    assert (
        client.post(
            url,
            headers={**h, "X-Kollab-Plugin-Remote": "1"},
            json={"files_sha256": digest, "grants": CREATOR_USES},
        ).status_code
        == 403
    )
    assert client.post(url,headers=h,json={"files_sha256":digest,"grants":CREATOR_USES}).status_code == 200
    assert client.get(status,headers=h).json() == {"id":"create-plugin","grants":sorted(CREATOR_USES)}
    assert web.get("/plugins/create-plugin/web/index.js").status_code == 200
    # This is a disposable fixture-generated plugin bearer, never a user token.
    plugin_token = (home/"plugin-data/create-plugin/run/token").read_text().strip()
    ph = {"Authorization":"Bearer "+plugin_token}
    assert client.get(status,headers=ph).status_code == 200
    assert client.get(url,headers=ph).status_code in (401,403)
    assert client.post(url,headers=ph,json={"files_sha256":digest,"grants":CREATOR_USES}).status_code in (401,403)
    assert client.post("/plugins/create-plugin/disable?kind=built-in",headers=ph).status_code in (401,403)
    generation="/plugins/create-plugin/api/made"
    assert client.post(generation,headers=h,json={}).json()=={"authorized":True}
    assert client.post(generation,headers=ph,json={}).status_code==403
    assert client.post(generation,headers={**h,"X-Kollab-Plugin-Remote":"1"},json={}).status_code==403
    assert (
        client.post(
            "/plugins/create-plugin/agents",
            headers=h,
            json={"folder": "/synthetic", "brief": "fixture"},
        ).status_code
        == 403
    )
    body={"folder":str(root),"brief":"fixture","approval":"ask","allow_resume":True,"tools":[]}
    denied=client.post("/plugins/create-plugin/agents",headers=h,json=body)
    assert denied.status_code == 403 and "disposable project" in denied.text
    for tools in (["shell"], ["file-read"], None):
        denied=client.post("/plugins/create-plugin/agents",headers=h,json={**body,"tools":tools})
        assert denied.status_code == 403 and "no tools" in denied.text
    assert client.post("/plugins/create-plugin/remove",headers=h,json={}).status_code == 404
    (root / "web/dist/index.js").write_text("export default function changed() {}")
    assert client.get(status,headers=h).status_code != 200
    assert web.get("/plugins/create-plugin/web/index.js").status_code == 404
    assert client.post(url,headers=h,json={"files_sha256":digest,"grants":CREATOR_USES}).status_code == 409
    assert client.post("/plugins/create-plugin/disable?kind=built-in",headers=h).status_code == 200
    assert not _read_registry(home/"plugins.json")["bundled_approvals"]

def test_retained_launch_blocks_revoke_and_approval(fixture):
    home, _ = fixture
    _, _, digest=review_bundle(home,_read_registry(home/"plugins.json"),"create-plugin")
    set_bundle_approval(home,"create-plugin",digest=digest,grants=CREATOR_USES)
    p=home/"plugin-data/create-plugin/run/runs.json"
    p.write_text(json.dumps({"runs":[{"status":"cancelled","pid":0,"launch_pending":True}]}))
    with pytest.raises(ValueError,match="confirmed exit"):
        set_bundle_approval(home,"create-plugin",digest=None,grants=[])
    with pytest.raises(ValueError,match="confirmed exit"):
        set_bundle_approval(home,"create-plugin",digest=digest,grants=CREATOR_USES)
    p.write_text(json.dumps({"runs":[{"status":"cancelled","pid":0,"launch_pending":False}]}))
    set_bundle_approval(home,"create-plugin",digest=None,grants=[])
    with pytest.raises(ValueError):
        approved_bundle(home,_read_registry(home/"plugins.json"),"create-plugin")

def test_collision_or_shadow_denies_review(fixture):
    home, root = fixture
    _, _, digest=review_bundle(home,_read_registry(home/"plugins.json"),"create-plugin")
    set_bundle_approval(home,"create-plugin",digest=digest,grants=CREATOR_USES)
    record=_read_registry(home/"plugins.json")
    record["dev"]["create-plugin"]=str(root)
    (home/"plugins.json").write_text(json.dumps(record))
    with pytest.raises(ValueError,match="shadowed"):
        approved_bundle(home,_read_registry(home/"plugins.json"),"create-plugin")
    record["dev"].clear()
    record["plugins"]["create-plugin"]={"enabled":True}
    (home/"plugins.json").write_text(json.dumps(record))
    with pytest.raises(ValueError,match="shadowed"):
        approved_bundle(home,_read_registry(home/"plugins.json"),"create-plugin")
