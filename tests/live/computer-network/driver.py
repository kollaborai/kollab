"""Drive the #1844 live proof on the real relay.

Computer 1 (HOME, one engine): folder-home starts a network, folder-proj joins
it with one click from its second chat (#3888). Computer 2 (HOME2, its own
engine and /tmp): folder-desk
joins by a code from folder-home and must list folder-proj's agents under
computer 1, in folder row folder-proj. Run by proof.sh inside its private
namespace; exits non-zero on any failed step. Join codes are never printed.
"""
import json
import os
import pathlib
import re
import sys
import time

import httpx

from plugins.hub.relay_owner import WorkspaceRelayOwner

H = os.environ["HOME"]
H2 = os.environ["KOLLAB_LIVE_HOME2"]
PORT = int(os.environ.get("KOLLAB_LIVE_ENGINE_PORT", "7494"))

def log(*args):
    print(time.strftime("%H:%M:%S"), *args, flush=True)


def token(home):
    p = pathlib.Path(home, ".kollab", "engine.token")
    for _ in range(120):
        if p.exists() and p.read_text().strip():
            return p.read_text().strip()
        time.sleep(0.5)
    sys.exit("no engine token")


def engine(home, port):
    client = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=180)
    for _ in range(120):
        try:
            client.get("/health")
            break
        except Exception:
            time.sleep(0.5)
    client.headers["Authorization"] = "Bearer " + token(home)
    return client


c = engine(H, PORT)
c2 = engine(H2, PORT + 1)


def session(folder, c=c):
    r = c.post("/sessions", json={"workspace": folder})
    log("create", folder, r.status_code)
    body = r.json()
    sid = body.get("session_id") or body.get("id")
    assert sid, body
    return sid


def panel(sid, c=c):
    r = c.get(f"/sessions/{sid}/panels/connect")
    return r.json()


def wait_panel(sid, ok, what, limit=90, c=c):
    end = time.time() + limit
    while time.time() < end:
        p = panel(sid, c)
        if ok(p):
            return p
        time.sleep(1)
    log("TIMEOUT", what, json.dumps(p)[:600])
    sys.exit(1)


def act(sid, action, payload=None, c=c, name="connect"):
    r = c.post(f"/sessions/{sid}/panels/{name}/actions/{action}", json=payload or {})
    body = r.json()
    log("action", action.split(":")[0], r.status_code, body.get("ok"), body.get("message"))
    return body


def summary(p):
    return {row["label"]: row["value"] for row in p.get("summary") or []}


home = session(f"{H}/folder-home")
project_folder = f"{H}/folder-proj"
proj_owner = session(project_folder)
wait_panel(home, lambda p: p.get("toolbar_actions"), "home hub up")
started = act(home, "new_network")
p = wait_panel(home, lambda p: summary(p).get("Connection") == "Connected", "home connected")
log("home summary", summary(p))
wait_panel(
    proj_owner,
    lambda p: any(
        a["id"].startswith("use_computer_network")
        for a in p.get("toolbar_actions") or []
    ),
    "use offered",
)
proj = session(project_folder)
assert proj != proj_owner
p = wait_panel(
    proj,
    lambda p: any(a["id"].startswith("use_computer_network") for a in p.get("toolbar_actions") or []),
    "use offered in the second chat",
)
relay_owner = WorkspaceRelayOwner(pathlib.Path(project_folder)).owner()
owner_pid = c.get(f"/sessions/{proj_owner}").json()["daemon_pid"]
sibling_pid = c.get(f"/sessions/{proj}").json()["daemon_pid"]
assert relay_owner and relay_owner["pid"] == owner_pid and owner_pid != sibling_pid
log("verified distinct joining chats; clicking from the non-owner")
log("proj notice:", p.get("notice"))
log("proj buttons:", [a["label"] for a in p["toolbar_actions"]])
use = next(a for a in p["toolbar_actions"] if a["id"].startswith("use_computer_network"))
t0 = time.time()
result = act(proj, use["id"])
log(f"join took {time.time() - t0:.1f}s")
p = wait_panel(proj, lambda p: summary(p).get("Connection") == "Connected", "proj connected")
log("proj summary", summary(p))
wait_panel(proj_owner, lambda p: summary(p).get("Connection") == "Connected", "owner chat connected")
log("both joining chats connected")
p = wait_panel(
    home,
    lambda p: summary(p).get("Agents On Other Devices", "None") != "None",
    "home sees proj agents",
    120,
)
log("home sees", summary(p).get("Agents On Other Devices"), "| config from:", summary(p).get("Config From"))
p = wait_panel(
    proj,
    lambda p: summary(p).get("Agents On Other Devices", "None") != "None",
    "proj sees home agents",
    120,
)
log("proj sees", summary(p).get("Agents On Other Devices"), "| config from:", summary(p).get("Config From"))
time.sleep(20)
log(
    "proj after 20s",
    {
        k: v
        for k, v in summary(panel(proj)).items()
        if k in ("Connection", "Config From", "Agents On Other Devices")
    },
)
joined = result.get("ok") and result.get("message", "").startswith("Joined ")
log("one-click join", "PASS" if joined else "FAIL")

# -- computer 2 joins by code and must group folder-proj under computer 1 ------
desk = session(f"{H2}/folder-desk", c2)
wait_panel(desk, lambda p: p.get("toolbar_actions"), "desk hub up", c=c2)
code = act(home, "new_code")["reveal"]["value"]  # never printed
sent = act(desk, "finish", {"values": {"domain": "kollabor.ai", "code": code}}, c=c2, name="connect-join")
del code
p = wait_panel(home, lambda p: p.get("rows"), "home sees desk's request")
act(home, "accept", {"enrollment_id": p["rows"][0]["id"]})
poll = sent.get("poll")
while poll:
    time.sleep(2)
    poll = act(desk, poll["action"], poll["payload"], c=c2, name="connect-join").get("poll")
wait_panel(desk, lambda p: summary(p).get("Connection") == "Connected", "desk connected", c=c2)


def tree():
    return c2.get("/sessions").json().get("network") or {}


def grouped(net):
    for block in net.get("networks") or []:
        for dev in block.get("devices") or []:
            rows = {ws.get("label", ""): ws.get("agents") or [] for ws in dev.get("workspaces") or []}
            if rows.get("folder-proj") and any(a for label, a in rows.items() if label != "folder-proj"):
                return dev
    return None


end, dev, net = time.time() + 150, None, {}
while time.time() < end and dev is None:
    net = tree()
    dev = grouped(net)
    if dev is None:
        time.sleep(3)
shape = [
    (
        d.get("device"),
        [
            (w.get("label"), [a.get("handle") for a in w.get("agents") or []])
            for w in d.get("workspaces") or []
        ],
    )
    for b in net.get("networks") or [] for d in b.get("devices") or []
]
log("desk sees", shape)
leak = re.search(r"\b[0-9a-f]{64}\b", json.dumps(net))
log("grouping", "PASS" if dev else "FAIL", "| key in tree:", bool(leak))
ok = joined and dev is not None and not leak
log("RESULT", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
