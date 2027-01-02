"""Distinct workspace review lease: exact selected view, body, grant, local auth."""
import hashlib,json
from pathlib import Path
from test_plugin_workspace_session_capability import _prepare_host,_set_registry_record,_client,USER,ROOT,_plugin_auth
from kollabor_plugins.packages import files_sha256


def fixture(tmp_path,monkeypatch,grants):
    info=_prepare_host(tmp_path,monkeypatch,granted=grants)
    root=info['home']/"plugins/manucraft";p=root/'kollab-plugin.json';m=json.loads(p.read_text());m['uses']=['workspace:read','workspace:review','agents'];m['contributes']['views']=[{'id':'book-workspace','label':'Book'}];p.write_text(json.dumps(m));(root/'python/engine.py').write_text('''from fastapi import APIRouter
async def make_unused(): pass
def make_router(ctx):
    router=APIRouter()
    @router.post('/review/start')
    async def start(body:dict):
        scope=ctx.workspace_sessions.resolve_review()
        result=await ctx.agents.run(brief='synthetic',folder=body['folder'],agent='panel-update',loadout='fixture',tools=[],approval='ask',allow_resume=True)
        return {'marker':(scope.workspace_root/'marker.txt').read_text(),'run':result}
    @router.post('/review/status')
    def status(body:dict):
        scope=ctx.workspace_sessions.resolve();return {'marker':(scope.workspace_root/'marker.txt').read_text()}
    return router
''');_set_registry_record(info['registry_path'],files_sha256=files_sha256(root));(info['home']/"plugin-data/manucraft/panel-agent-projects/fixture").mkdir(parents=True);info['folder']=str(info['home']/"plugin-data/manucraft/panel-agent-projects/fixture");return info


def mint(client,body,session='session-a',view='book-workspace',headers=USER,path='review/start'):
    return client.post(ROOT+'/workspace-review',json={'session_id':session,'view_id':view,'method':'POST','path':path,'body_sha256':hashlib.sha256(body).hexdigest()},headers=headers)


def test_review_exact_body_one_use_and_read_never_elevates(tmp_path,monkeypatch):
    info=fixture(tmp_path,monkeypatch,['workspace:read','workspace:review','agents']);calls=[]
    from kollabor_engine import plugin_agent_runs
    async def run(ctx,request,used_today):calls.append(request);return {'run_id':'fixture','session_id':'plugin-fixture'}
    monkeypatch.setattr(plugin_agent_runs,'start_run',run)
    b=json.dumps({'folder':info['folder']},separators=(',',':')).encode();path=ROOT+'/api/review/start'
    with _client() as c:
        assert c.post(path,content=b,headers=USER).status_code==403
        assert c.post(ROOT+'/workspace-view',json={'session_id':'session-a','view_id':'book-workspace','method':'POST','path':'review/start'},headers=USER).status_code==403
        assert mint(c,b,view='wrong').status_code==403
        assert mint(c,b,headers={**USER,'X-Kollab-Plugin-Remote':'1'}).status_code==403
        assert mint(c,b,session='remote-session').status_code==403
        assert mint(c,b,session='stale-session').status_code==409
        n=mint(c,b).json()['nonce'];h={**USER,'X-Kollab-Workspace-View':n,'Content-Type':'application/json'}
        assert c.post(path,content=b+b' ',headers=h).status_code==403
        assert c.post(path,content=b,headers=h).status_code==403
        assert calls==[]
        n=mint(c,b,session='session-b').json()['nonce'];h={**USER,'X-Kollab-Workspace-View':n,'Content-Type':'application/json'}
        result=c.post(path,content=b,headers=h);assert result.status_code==200,result.text;assert result.json()['marker']=='fixture-b';assert len(calls)==1
        assert c.post(path,content=b,headers=h).status_code==403
        assert mint(c,b,headers=_plugin_auth(info['home'])).status_code in (401,403)
        n=mint(c,b).json()['nonce'];info['sessions']['session-a'].workspace=str(info['workspace_b']);h={**USER,'X-Kollab-Workspace-View':n,'Content-Type':'application/json'};assert c.post(path,content=b,headers=h).status_code==409;assert len(calls)==1


def test_review_requires_separate_grant_but_reader_still_works(tmp_path,monkeypatch):
    info=fixture(tmp_path,monkeypatch,['workspace:read','agents']);b=b'{}'
    with _client() as c:
        assert mint(c,b).status_code==403
        n=c.post(ROOT+'/workspace-view',json={'session_id':'session-a','view_id':'book-workspace','method':'POST','path':'review/status'},headers=USER).json()['nonce'];r=c.post(ROOT+'/api/review/status',json={},headers={**USER,'X-Kollab-Workspace-View':n});assert r.json()['marker']=='fixture-a'


def test_combined_declared_review_and_draft_remain_separate(tmp_path, monkeypatch):
    """The two write-capable UI surfaces must never share an authorization."""
    info = fixture(tmp_path, monkeypatch, ["workspace:read", "workspace:review", "workspace:draft", "agents"])
    plugin = info["home"] / "plugins/manucraft"
    manifest_file = plugin / "kollab-plugin.json"
    manifest = json.loads(manifest_file.read_text())
    manifest["uses"].append("workspace:draft")
    manifest_file.write_text(json.dumps(manifest))
    _set_registry_record(info["registry_path"], files_sha256=files_sha256(plugin))
    raw = b"{}"
    body = {"session_id": "session-a", "view_id": "book-workspace", "method": "POST",
            "body_sha256": hashlib.sha256(raw).hexdigest()}
    with _client() as client:
        assert client.post(ROOT + "/workspace-review", json={**body, "path": "draft/base"}, headers=USER).status_code == 403
        assert client.post(ROOT + "/workspace-view", json={**body, "path": "review/start", "capability": "workspace:draft"}, headers=USER).status_code == 403
        assert client.post(ROOT + "/workspace-view", json={**body, "path": "draft/base", "capability": "workspace:draft"}, headers=USER).status_code == 200
        assert mint(client, raw).status_code == 200
        _set_registry_record(info["registry_path"], granted=["workspace:read", "workspace:review", "agents"])
        assert mint(client, raw).status_code == 200
        assert client.post(ROOT + "/workspace-view", json={**body, "path": "draft/base", "capability": "workspace:draft"}, headers=USER).status_code == 403
        _set_registry_record(info["registry_path"], granted=["workspace:read", "workspace:draft", "agents"])
        assert mint(client, raw).status_code == 403
        assert client.post(ROOT + "/workspace-view", json={**body, "path": "draft/base", "capability": "workspace:draft"}, headers=USER).status_code == 200
