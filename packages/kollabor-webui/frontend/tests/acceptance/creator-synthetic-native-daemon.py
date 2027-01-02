"""Synthetic native provider boundary for testing actual retained plugin-run broker.
No provider, no credentials, no tool invocation. Real child PID/daemon drive/table.
"""
import asyncio,json,os
from pathlib import Path
from types import SimpleNamespace
from kollabor import plugin_run
from kollabor_config import plugin_runs
from kollabor_tui.display_tap import DisplayTap,publish_semantic

guard=plugin_runs.guard_from_env()
assert guard and guard.path.is_relative_to(Path.home())
scratch=Path(os.environ["CREATOR_SYNTHETIC_FIXTURE"]).resolve()
assert Path.home().resolve()==scratch/"home"
assert Path.cwd().resolve().is_relative_to(scratch/"home/.kollab/plugin-data/create-plugin@dev/creator-projects")
assert not any(os.environ.get(k) for k in ("OPENAI_API_KEY","ANTHROPIC_API_KEY","KOLLAB_ENGINE_BYPASS_AUTH"))
tap=DisplayTap()
permissions=SimpleNamespace(use_saved_approvals=True)
scopes=[]
async def notify(): pass
llm=SimpleNamespace(conversation_history=[],is_processing=False,
    tool_executor=SimpleNamespace(set_run_tool_scope=lambda v:scopes.append(("native",v)),_notify_scope_change=notify),
    mcp_integration=SimpleNamespace(set_run_tool_scope=lambda v:scopes.append(("mcp",v))))
services={"permission_manager":permissions,"display_tap":tap}
bus=SimpleNamespace(get_service=services.get,register_service=services.__setitem__)
async def mode(value,persist):
    assert value=="CONFIRM_ALL" and persist is False
app=SimpleNamespace(llm_service=llm,event_bus=bus,_local_state_service=SimpleNamespace(set_approval_mode=mode))
correlation=None
async def submit(brief,*,request_id,**kwargs):
    global correlation
    assert permissions.use_saved_approvals is False and scopes[-2:]==[("native",["file-read","file-grep","file-glob","file-create","file-edit"]),("mcp",["file-read","file-grep","file-glob","file-create","file-edit"])]
    if correlation is None:
        # Decode the exact original correlation embedded by Creator, not an invented target.
        for line in brief.splitlines():
            if line.startswith('{"version":1,"type":"create-plugin.builder-result"'):
                correlation=json.loads(line)["correlation"];break
        assert correlation
        result={"outcome":"question","question":{"questionId":"synthetic-question","label":"Priority","prompt":"Synthetic fixture: What should this panel prioritize?","inputKind":"text","validation":{"minLength":1,"maxLength":120}}}
    else:
        assert brief=="Prioritize synthetic totals."
        result={"outcome":"complete","result":{"summary":"Synthetic native result: prioritize synthetic totals."}}
    output={"version":1,"type":"create-plugin.builder-result","correlation":correlation,**result}
    llm.conversation_history.extend([{"role":"user","content":brief},{"role":"assistant","content":json.dumps(output)}])
    g=plugin_runs.guard_from_env()
    assert g.run_id==request_id
    g.add(5,5,model="synthetic-fixture",provider="synthetic")
    with (scratch/"creator-turns.jsonl").open("a") as f:
        f.write(json.dumps({"pid":os.getpid(),"request_id":request_id,"session":g.row()["session_id"],"outcome":result["outcome"]})+"\n")
    publish_semantic(tap,"turn_complete",stop_reason="end_turn")
    return {"status":"accepted"}
llm.submit_human_input=submit
asyncio.run(plugin_run.drive(app))
