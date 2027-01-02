import asyncio
import time
from types import SimpleNamespace

import pytest
from kollabor_config import plugin_runs
from kollabor_plugins.agent_runs import Refused, check_request
from kollabor_engine import plugin_agent_runs


def seed(path, **overrides):
    row = dict(run_id="first", session_id="plugin-synthetic", status="running",
               pid=123, started_at=4, created_at=time.time(), deadline=time.time()+600,
               input=4, output=6, max_tokens=100, allow_resume=True, revision="rev",
               folder="/synthetic", approval="ask", tools=["file-read"], labels={},
               brief="fixture")
    row.update(overrides)
    plugin_runs.add_row(path,row)
    plugin_runs.finish_row(path,"first","done",wait_for_resume=True,final_text="question")
    return row


def test_opt_in_preserves_approval_and_tools():
    body={"brief":"fixture","folder":"/synthetic","allow_resume":True,"tools":["file-read"]}
    assert check_request("creator",{"agents"},body)["allow_resume"]
    for change in ({"approval":"trust_all"},{"tools":None},{"secrets":["secret"]}):
        with pytest.raises(Refused):
            check_request("creator",{"agents","agents:unattended","secret:secret"},{**body,**change})
    with pytest.raises(Refused):
        check_request("creator",{"agents:unattended"},body)


def test_resume_atomic_same_session_and_retry(tmp_path):
    p=tmp_path/"runs.json"; seed(p)
    receipt=plugin_runs.resume_row(p,"first","second","answer:1","reply","rev")
    assert receipt=={"run_id":"second","session_id":"plugin-synthetic"}
    assert plugin_runs.resume_row(p,"first","different","answer:1","reply","rev")==receipt
    with pytest.raises(plugin_runs.RunEnded):
        plugin_runs.resume_row(p,"first","third","answer:1","different","rev")
    with pytest.raises(plugin_runs.RunEnded):
        plugin_runs.resume_row(p,"first","third","answer:2","reply","rev")
    row=plugin_runs.read_row(p,"second")
    assert (row["pid"],row["started_at"],row["max_tokens"],row["approval"],row["tools"])==(123,4,90,"ask",["file-read"])
    assert plugin_runs.claim_successor(p,"first",pid=123,started_at=4)=="second"
    assert plugin_runs.claim_successor(p,"first",pid=123,started_at=4) is None


def test_resume_expired_wrong_revision_close_or_cancel(tmp_path):
    p=tmp_path/"runs.json"; seed(p)
    with pytest.raises(plugin_runs.RunEnded):
        plugin_runs.resume_row(p,"first","next","id","answer","other-rev")
    plugin_runs.release_retained(p,"first")
    assert plugin_runs.read_row(p,"first")["status"]=="done"
    with pytest.raises(plugin_runs.RunEnded):
        plugin_runs.resume_row(p,"first","next","id","answer","rev")
    q=tmp_path/"other.json"; seed(q)
    r=plugin_runs.resume_row(q,"first","second","id","answer","rev")
    with pytest.raises(plugin_runs.RunEnded):
        plugin_runs.cancel_current(q,"first")
    plugin_runs.cancel_current(q,"second")
    assert plugin_runs.read_row(q,"second")["status"]=="cancelled"
    assert plugin_runs.claim_successor(q,"first",pid=123,started_at=4) is None


def test_waiting_retains_concurrency_slot(tmp_path):
    p=tmp_path/"runs.json"; seed(p)
    with pytest.raises(plugin_runs.RunEnded):
        plugin_runs.add_row(p,{"run_id":"other","status":"running"},max_running=1)

@pytest.mark.asyncio
async def test_daemon_retains_same_app_and_runs_exactly_one_answer(monkeypatch,tmp_path):
    from kollabor import plugin_run
    p=tmp_path/"runs.json"
    row=dict(run_id="first",session_id="plugin-synthetic",status="running",pid=0,
             started_at=None,created_at=time.time(),deadline=time.time()+60,
             input=0,output=0,max_tokens=100,allow_resume=True,revision="rev",
             folder="/synthetic",approval="ask",tools=["file-read"],labels={},
             brief="question request")
    plugin_runs.add_row(p,row)
    monkeypatch.setenv(plugin_runs.RUN_FILE_ENV,str(p))
    monkeypatch.setenv(plugin_runs.RUN_ID_ENV,"first")
    monkeypatch.setenv("KOLLAB_PLUGIN_RUN_APPROVAL","trust_all") # retained path must force ask
    monkeypatch.setattr(plugin_run.signal,"raise_signal",lambda _:None)
    async def notify(): pass
    calls=[]; approvals=[]; tools=[]
    async def set_mode(mode, persist): approvals.append((mode,persist))
    permissions=SimpleNamespace(use_saved_approvals=True)
    from kollabor_tui.display_tap import DisplayTap, publish_semantic
    tap=DisplayTap()
    llm=SimpleNamespace(conversation_history=[],is_processing=False,
        tool_executor=SimpleNamespace(set_run_tool_scope=lambda v:tools.append(("native",v)),_notify_scope_change=notify),
        mcp_integration=SimpleNamespace(set_run_tool_scope=lambda v:tools.append(("mcp",v))))
    services={"permission_manager":permissions,"display_tap":tap}
    bus=SimpleNamespace(get_service=services.get,register_service=services.__setitem__)
    app=SimpleNamespace(llm_service=llm,_local_state_service=SimpleNamespace(set_approval_mode=set_mode),
                        event_bus=bus)
    async def submit(brief, *, request_id, **kwargs):
        guard=plugin_runs.guard_from_env()
        assert guard.run_id==request_id
        calls.append((request_id,brief,id(app)))
        llm.conversation_history.extend([{"role":"user","content":brief},{"role":"assistant","content":"question" if request_id=="first" else "answer result"}])
        guard.add(10,5)
        # An unrelated terminal event cannot satisfy this turn.
        publish_semantic(tap,"turn_complete",request_id="unrelated",stop_reason="error")
        publish_semantic(tap,"turn_complete",stop_reason="end_turn")
        return {"status":"accepted"}
    llm.submit_human_input=submit
    async def until(predicate):
        async with asyncio.timeout(3):
            while not predicate(): await asyncio.sleep(.01)
    task=asyncio.create_task(plugin_run.drive(app))
    try:
        await until(lambda:plugin_runs.read_row(p,"first").get("awaiting_resume"))
        first=plugin_runs.read_row(p,"first")
        assert first["result"]["final_text"]=="question"
        assert not task.done()
        receipt=plugin_runs.resume_row(p,"first","second","answer:1","user reply","rev")
        assert plugin_runs.resume_row(p,"first","third","answer:1","user reply","rev")==receipt
        await until(lambda:plugin_runs.read_row(p,"second").get("awaiting_resume"))
        second=plugin_runs.read_row(p,"second")
        assert second["result"]["final_text"]=="answer result"
        assert second["max_tokens"]==85
        assert second["pid"]==first["pid"]
        assert len(calls)==2 and calls[1][1]=="user reply"
        assert approvals==[("CONFIRM_ALL",False),("CONFIRM_ALL",False)]
        assert tools==[("native",["file-read"]),("mcp",["file-read"])]*2
        assert permissions.use_saved_approvals is False
        plugin_runs.release_retained(p,"second",strict=True)
        await asyncio.wait_for(task,3)
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)


def test_interactive_scope_denies_generic_remote_and_duplicate_auth(monkeypatch):
    from kollabor_engine.routes import plugins as route
    from kollabor_engine import server
    monkeypatch.setattr(server,"validate_token",lambda token: token=="full-test-token")
    base={"type":"http","method":"POST","client":("127.0.0.1",1),
          "headers":[(b"authorization",b"Bearer full-test-token")]}
    assert route._interactive_scope(base,"creator",False)["plugin_id"]=="creator"
    assert route._interactive_scope(base,"creator",True) is None
    assert route._interactive_scope({**base,"client":("192.0.2.1",1)},"creator",False) is None
    assert route._interactive_scope({**base,"headers":[(b"authorization",b"Bearer plugin-token")]},"creator",False) is None
    assert route._interactive_scope({**base,"headers":base["headers"]*2},"creator",False) is None
    assert route._interactive_scope({**base,"method":"GET"},"creator",False) is None
    assert route._interactive_scope({**base,"headers":base["headers"]+[(b"x-kollab-workspace-view",b"lease")]}, "creator",False) is None


def test_cancel_confirmation_fences_process_exit(monkeypatch,tmp_path):
    context=SimpleNamespace(data=tmp_path)
    p=tmp_path/"run"/"runs.json"; seed(p)
    alive=True
    monkeypatch.setattr(plugin_agent_runs,"_pid_matches_start_time",lambda *a:alive)
    monkeypatch.setattr(plugin_agent_runs,"confirmed_run_exit",lambda row:not alive)
    killed=[]
    monkeypatch.setattr(plugin_agent_runs,"_stop_process",lambda row:killed.append(row["run_id"]))
    accepted=plugin_agent_runs.cancel_run(context,"first")
    assert accepted["status"]=="cancelled" and not accepted["cancellation_confirmed"]
    assert killed==["first"]
    alive=False
    assert plugin_agent_runs.get_run(context,"first")["cancellation_confirmed"]

@pytest.mark.asyncio
async def test_engine_resume_has_no_session_selector_or_spawn(monkeypatch,tmp_path):
    p=tmp_path/"data"/"run"/"runs.json"
    seed(p,folder=str(tmp_path))
    ctx=SimpleNamespace(id="creator@dev", data=tmp_path/"data", root=tmp_path/"plugin",
                        manifest={"uses":["agents"]},secrets=SimpleNamespace(grants={"agents"}),
                        settings=SimpleNamespace(get=lambda:{"max_tokens_per_day":100}))
    monkeypatch.setattr(plugin_agent_runs,"files_sha256",lambda _:"rev")
    monkeypatch.setattr(plugin_agent_runs,"_pid_matches_start_time",lambda *args:True)
    monkeypatch.setattr(plugin_agent_runs,"folder_or_400",lambda p:p)
    def bad_spawn(*a,**k): pytest.fail("Continuation must not spawn another daemon")
    monkeypatch.setattr(plugin_agent_runs,"get_daemon_pool",bad_spawn)
    response=await plugin_agent_runs.resume_run(ctx,previous_run_id="first",answer_text="reply",idempotency_key="answer:1",used_today=0)
    assert response["session_id"]=="plugin-synthetic"
    assert (await plugin_agent_runs.resume_run(ctx,previous_run_id="first",answer_text="reply",idempotency_key="answer:1",used_today=1000))==response
    with pytest.raises(TypeError):
        await plugin_agent_runs.resume_run(ctx,previous_run_id="first",answer_text="reply",idempotency_key="answer:2",used_today=0,session_id="other")
    with pytest.raises(Refused):
        await plugin_agent_runs.resume_run(ctx,previous_run_id="first",answer_text="changed",idempotency_key="answer:1",used_today=0)

def test_actual_dispatcher_accepts_only_local_full_user_answer(monkeypatch,tmp_path):
    import json
    from fastapi.testclient import TestClient
    from kollabor_engine import server, auth
    from kollabor_plugins.packages import files_sha256
    home=tmp_path/"home"
    config=home/".kollab"
    root=config/"plugins"/"creator-probe"
    root.mkdir(parents=True)
    monkeypatch.setenv("HOME",str(home))
    monkeypatch.setenv("KOLLAB_CONFIG_DIR",str(config))
    monkeypatch.setenv("KOLLAB_NO_KEYRING","1")
    monkeypatch.delenv("KOLLAB_ENGINE_BYPASS_AUTH",raising=False)
    monkeypatch.setattr(server,"_sessions",{})
    full=auth.generate_token()
    (root/"kollab-plugin.json").write_text(json.dumps({"id":"creator-probe","name":"Creator probe","format":1,
        "version":"0.0.1","kollab":">=0.36.0","engine":"entry.py:make_router","uses":["agents"]}))
    (root/"entry.py").write_text('''from fastapi import APIRouter, HTTPException
from kollabor_plugins.agent_runs import Refused
def make_router(ctx):
    router=APIRouter()
    @router.get("/who")
    def who(): return {"id":ctx.id}
    @router.post("/answer")
    async def answer(body:dict):
        try: return await ctx.agents.resume(**body)
        except Refused as exc: raise HTTPException(exc.status,str(exc))
    return router
''')
    rev=files_sha256(root)
    (config/"plugins.json").write_text(json.dumps({"plugins":{"creator-probe":{"enabled":True,
        "granted":["agents"],"files_sha256":rev}},"dev":{}}))
    run=config/"plugin-data"/"creator-probe"/"run"/"runs.json"
    seed(run,revision=rev,folder=str(tmp_path))
    monkeypatch.setattr(plugin_agent_runs,"_pid_matches_start_time",lambda *a:True)
    monkeypatch.setattr(plugin_agent_runs,"folder_or_400",lambda p:p)
    app=server.create_app()
    headers={"Authorization":f"Bearer {full}"}
    # No engine lifespan or real daemon.
    client=TestClient(app, client=("127.0.0.1",50000))
    prefix="/plugins/creator-probe/api"
    try:
        assert client.get(prefix+"/who",headers=headers).status_code==200
        scoped=(run.parent/"token").read_text().strip()
        answer={"previous_run_id":"first","answer_text":"reply","idempotency_key":"answer:1"}
        denied=client.post(prefix+"/answer",json=answer,headers={"Authorization":f"Bearer {scoped}"})
        assert denied.status_code==403,denied.text
        assert len(plugin_runs.all_rows(run))==1
        remote=client.post(prefix+"/answer",json=answer,headers={**headers,"X-Kollab-Plugin-Remote":"1"})
        assert remote.status_code==403,remote.text
        accepted=client.post(prefix+"/answer",json=answer,headers=headers)
        assert accepted.status_code==200,accepted.text
        assert accepted.json()["session_id"]=="plugin-synthetic"
        assert client.post(prefix+"/answer",json=answer,headers=headers).json()==accepted.json()
        assert len(plugin_runs.all_rows(run))==2
    finally:
        client.close()

@pytest.mark.parametrize("state",["cancelled","closed","expired","spawning"])
def test_package_cleanup_requires_retained_daemon_exit(monkeypatch,tmp_path,state):
    import json
    from kollabor_engine.routes import plugins as routes
    from kollabor_plugins import settings, packages
    config=tmp_path/".kollab"
    monkeypatch.setenv("HOME",str(tmp_path))
    context=SimpleNamespace(id="creator-probe",data=config/"plugin-data"/"creator-probe",manifest={"services":{}})
    p=context.data/"run"/"runs.json"
    seed(p)
    if state=="cancelled":
        plugin_runs.cancel_current(p,"first")
    elif state in {"closed","expired"}:
        plugin_runs.release_retained(p,"first")
        if state=="expired":
            plugin_runs._change(p,lambda rows:(rows[0].update(finished_at=time.time()-900),True))
    else:
        plugin_runs.cancel_current(p,"first")
        # An unsettled launch is not confirmed stopped even after grace.
        plugin_runs._change(p,lambda rows:(rows[0].update(pid=0,started_at=None,spawning=True,created_at=time.time()-900),True))
    (config/"plugins.json").write_text(json.dumps({"plugins":{context.id:{"enabled":True}},"dev":{}}))
    operations=[]
    monkeypatch.setattr(settings,"set_enabled",lambda *args:operations.append(("disable",args)))
    monkeypatch.setattr(packages,"remove_package",lambda *args,**kwargs:operations.append(("remove",kwargs["purge"])))
    alive=True
    monkeypatch.setattr(plugin_agent_runs,"_pid_matches_start_time",lambda *a:alive)
    # The stricter gate is introduced by the fix; use a fake exact process.
    class Process:
        def __init__(self,pid):
            if not alive: raise plugin_agent_runs.psutil.NoSuchProcess(pid)
        def is_running(self): return True
        def create_time(self): return 4
        def status(self): return "sleeping"
    monkeypatch.setattr(plugin_agent_runs.psutil,"Process",Process)
    monkeypatch.setattr(plugin_agent_runs,"_stop_process",lambda _:None)
    with pytest.raises(ValueError):
        routes._set_package_enabled(context,False)
    with pytest.raises(ValueError):
        routes._remove_package_checked(context,True)
    assert operations==[]
    assert plugin_agent_runs._lingering(p)==1
    with pytest.raises(plugin_runs.RunEnded):
        plugin_runs.add_row(p,{"run_id":"unrelated","status":"running"},max_running=1,
                            occupies_slot=plugin_agent_runs._occupies_slot)
    alive=False
    if state=="spawning":
        with pytest.raises(ValueError):
            routes._remove_package_checked(context,True)
        plugin_runs.set_process(p,"first",0,None)
    assert plugin_agent_runs._lingering(p)==0
    routes._set_package_enabled(context,False)
    routes._remove_package_checked(context,True)
    assert operations[-1]==("remove",True)

def test_confirmed_exit_never_treats_process_access_denied_as_dead(monkeypatch):
    import psutil
    row={"run_id":"r","status":"done","pid":123,"started_at":4}
    def denied(pid):
        raise psutil.AccessDenied(pid)
    monkeypatch.setattr(psutil,"Process",denied)
    assert not plugin_runs.confirmed_process_exit(row)
    assert not plugin_runs.confirmed_process_exit({**row,"pid":0,"started_at":None,"launch_pending":True})
    assert not plugin_runs.confirmed_process_exit({**row,"pid":0,"started_at":None,"spawning":True})
    class Reused:
        def __init__(self,pid): pass
        def create_time(self): return 10
    monkeypatch.setattr(psutil,"Process",Reused)
    assert plugin_runs.confirmed_process_exit(row)
