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
import re
generated_id=os.environ["PANEL_GENERATED_ID"]
assert re.fullmatch(r"generated-[a-f0-9]{24}",generated_id)
assert Path.cwd().resolve().is_relative_to(scratch/"home/.kollab/plugin-data"/(generated_id+"@dev")/"panel-agent-projects")
assert not any(os.environ.get(k) for k in ("OPENAI_API_KEY","ANTHROPIC_API_KEY","KOLLAB_ENGINE_BYPASS_AUTH"))
from kollabor_agent.agent_manager import Agent
from kollabor_agent.tool_executor import ToolExecutor
from kollabor_agent.mcp_integration import MCPIntegration
agent=Agent.from_directory(Path.cwd()/".kollab/agents/panel-update",source="local")
assert agent and agent.name=="panel-update" and agent.tools==[] and agent.vault_enabled is False and not agent.skills
executor=ToolExecutor(mcp_integration=None,event_bus=None);executor.set_bundle_scope(agent.tools)
integration=MCPIntegration(agent_manager=SimpleNamespace(get_active_agent=lambda:agent))
tap=DisplayTap();permissions=SimpleNamespace(use_saved_approvals=True);scopes=[]
def native_scope(value):
    executor.set_run_tool_scope(value);assert value==[] and executor._check_bundle_scope("file_read") is not None and executor._check_bundle_scope("shell") is not None;scopes.append(("native",value))
def mcp_scope(value):
    integration.set_run_tool_scope(value);assert value==[] and integration._get_bundle_tool_list()==[] and not (integration._get_registry_tools() or []);scopes.append(("mcp",value))
async def notify(): pass
llm=SimpleNamespace(conversation_history=[],is_processing=False,tool_executor=SimpleNamespace(set_run_tool_scope=native_scope,_notify_scope_change=notify),mcp_integration=SimpleNamespace(set_run_tool_scope=mcp_scope))
services={"permission_manager":permissions,"display_tap":tap};bus=SimpleNamespace(get_service=services.get,register_service=services.__setitem__)
async def mode(value,persist): assert value=="CONFIRM_ALL" and persist is False
app=SimpleNamespace(llm_service=llm,event_bus=bus,_local_state_service=SimpleNamespace(set_approval_mode=mode))
correlation=None
async def submit(brief,*,request_id,**kwargs):
    global correlation
    assert not permissions.use_saved_approvals and scopes[-2:]==[("native",[]),("mcp",[])]
    if correlation is None:
        correlation=json.loads(brief.split("Complete shape:\n")[1].split("\nQuestion shape:")[0])["correlation"]
        result={"outcome":"question","question":{"id":"synthetic-question","prompt":"What milestone should this panel prioritize?"}}
    else:
        assert brief=="Synthetic validation only"
        result={"outcome":"complete","output":{"summary":"Synthetic native result: validation only"}}
    output={"version":1,"type":"panel-update-result","correlation":correlation,**result}
    llm.conversation_history.extend([{"role":"user","content":brief},{"role":"assistant","content":json.dumps(output)}]);g=plugin_runs.guard_from_env();assert g.run_id==request_id;g.add(5,5,model="synthetic-fixture",provider="synthetic")
    with (scratch/"native-turns.jsonl").open("a") as f:f.write(json.dumps({"pid":os.getpid(),"request_id":request_id,"session":g.row()["session_id"],"outcome":result["outcome"],"scope":scopes[-2:],"ask":True,"local_agent":agent.name,"vault_enabled":agent.vault_enabled})+"\n")
    publish_semantic(tap,"turn_complete",stop_reason="end_turn");return {"status":"accepted"}
llm.submit_human_input=submit
asyncio.run(plugin_run.drive(app))
