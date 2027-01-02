"""Real candidate FastAPI engine/auth/inventory/input routes; explicit fake RPC boundary.

Never run engine lifespan: existing engine startup may enumerate host agents.
This fixture cannot start a model or call a real agent.
"""
from pathlib import Path
from types import SimpleNamespace
import os, json, socket
import uvicorn
from kollabor_engine import server, auth
import kollabor_engine.routes.stream as stream
import kollabor_plugins.registry as plugin_registry

scratch=Path(os.environ["MANUCRAFT_FIXTURE_DIR"]).resolve()
base=Path(os.environ["MANUCRAFT_CANDIDATE_HOST"]).resolve()
assert Path.home().resolve() == scratch/"home"
assert Path(os.environ["KOLLAB_CONFIG_DIR"]).resolve() == scratch/"home/.kollab"
assert Path(server.__file__).resolve().is_relative_to(base)
assert Path(plugin_registry.__file__).resolve().is_relative_to(base)
assert "KOLLAB_ENGINE_BYPASS_AUTH" not in os.environ
print("Real candidate engine and plugin registry imports verified", flush=True)
plugin_registry._bundled_plugins_dir=lambda:scratch/"bundles/plugins"

private_read = os.environ.get("MANUCRAFT_READONLY_WORKSPACE")

class Recorder:
    def __init__(self, session):
        self.session=session
    async def call(self, method, params, *, timeout=None):
        assert not private_read, "RPC is disabled in private read-only preview"
        assert method == "state.chat_stream.add_input", f"Unexpected RPC {method}"
        with (scratch/"rpc.jsonl").open("a") as record:
            record.write(json.dumps({"session":self.session,"method":method,"params":params})+"\n")
        return {"id":params["id"],"state":"queued"}

# No actual daemon process is launched. These are isolated queue recorders.
server._sessions={
    name:SimpleNamespace(session_id=name, device="", alive=True, workspace=(str(Path(private_read).resolve()) if private_read and name=="fixture-session" else str(scratch/folder)),
                         daemon=SimpleNamespace(rpc=Recorder(name)))
    for name, folder in (("fixture-session","workspace"),("other-fixture-session","other"))
}
# Only plugin-run spawn is substituted: subprocess executes actual native run
# drive/ClientTurnBroker/DisplayTap, with synthetic submit_human_input fixture.
import asyncio,sys,psutil
from kollabor_engine import plugin_agent_runs
children=[]
class SyntheticPool:
    async def spawn(self,session_id, *, profile,agent,workspace,base_env,**kwargs):
        assert session_id.startswith("plugin-")
        assert kwargs.get("solo") is True
        env={**base_env,"PYTHONPATH":os.environ["PYTHONPATH"],"CREATOR_SYNTHETIC_FIXTURE":str(scratch),"PYTHONDONTWRITEBYTECODE":"1"}
        if agent=="coder":
            assert profile is None
            assert Path(workspace).resolve().is_relative_to(scratch/"home/.kollab/plugin-data/create-plugin/creator-projects")
            child_name="creator-bundled-synthetic-native-daemon.py"
        else:
            import re
            assert agent=="panel-update" and profile=="synthetic-panel-profile"
            generated=json.loads((scratch/"generated-receipt.json").read_text())["id"]
            assert re.fullmatch(r"generated-[a-f0-9]{24}",generated)
            assert Path(workspace).resolve().is_relative_to(scratch/"home/.kollab/plugin-data"/(generated+"@dev")/"panel-agent-projects")
            assert base_env["KOLLAB_PLUGIN_RUN_TOOLS"] == "[]" and base_env["KOLLAB_PLUGIN_RUN_APPROVAL"] == "ask"
            env["PANEL_GENERATED_ID"]=generated
            child_name="creator-panel-update-synthetic-native-daemon.py"
        child=await asyncio.create_subprocess_exec(sys.executable,str(Path(__file__).with_name(child_name)),cwd=workspace,env=env,stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL)
        children.append(child)
        return SimpleNamespace(pid=child.pid,process_started_at=psutil.Process(child.pid).create_time())
    async def detach(self,session_id): pass
pool=SyntheticPool()
plugin_agent_runs.get_daemon_pool=lambda:pool
auth.generate_token()
app=server.create_app()
from kollabor_webui.server import create_app as create_web_app
app.mount("/fixture-web", create_web_app())
sock=socket.socket()
sock.bind(("127.0.0.1",0))
sock.listen()
(scratch/"engine-port").write_text(str(sock.getsockname()[1]))
print("Bound private fixture loopback HTTP",flush=True)
uvicorn.Server(uvicorn.Config(app,lifespan="off",log_level="warning")).run(sockets=[sock])
