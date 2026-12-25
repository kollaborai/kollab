"""Drive the lone opt-out live proof (#2238, #2271) on the real relay.

folder-home starts a network, so it is the only machine that counts. Do Not
Count Here on it must be refused and leave it counting; then folder-proj must
still join with Use This Computer's Network. Before the #2238 fix the opt-out
was accepted and the join was never offered. Run by proof.sh inside its private
namespace; exits non-zero on any failed step.
"""
import json
import os
import pathlib
import sys
import time

import httpx

from plugins.hub.network_control import NO_COUNT_REFUSAL

H = os.environ["HOME"]
PORT = int(os.environ.get("KOLLAB_LIVE_ENGINE_PORT", "7496"))
CONFIRM_PROMPT = "Confirm this action"


def log(*args):
    print(time.strftime("%H:%M:%S"), *args, flush=True)


def token():
    p = pathlib.Path(H, ".kollab", "engine.token")
    for _ in range(120):
        if p.exists() and p.read_text().strip():
            return p.read_text().strip()
        time.sleep(0.5)
    sys.exit("no engine token")


c = httpx.Client(base_url=f"http://127.0.0.1:{PORT}", timeout=180)
for _ in range(120):
    try:
        c.get("/health")
        break
    except Exception:
        time.sleep(0.5)
c.headers["Authorization"] = "Bearer " + token()


def session(folder):
    r = c.post("/sessions", json={"workspace": folder})
    log("create", folder, r.status_code)
    body = r.json()
    sid = body.get("session_id") or body.get("id")
    assert sid, body
    return sid


def panel(sid):
    return c.get(f"/sessions/{sid}/panels/connect").json()


def summary(p):
    return {row["label"]: row["value"] for row in p.get("summary") or []}


def wait_panel(sid, ok, what, limit=90):
    end = time.time() + limit
    while time.time() < end:
        p = panel(sid)
        if ok(p):
            return p
        time.sleep(1)
    log("TIMEOUT", what, json.dumps(p)[:600])
    sys.exit(1)


def act(sid, action):
    body = c.post(f"/sessions/{sid}/panels/connect/actions/{action}", json={}).json()
    log("action", action.split(":")[0], body.get("ok"), body.get("message"))
    return body


def halt(folder, action=None):
    """The engine's Halt and Resume panel for a folder; an action is sent as confirmed, like the page does."""
    url = "/network/halt/connect-halt" + (f"/actions/{action}" if action else "")
    if action:
        return c.post(url, params={"folder": folder}, json={"confirmed": True}).json()
    return c.get(url, params={"folder": folder}).json()


home_dir, proj_dir = f"{H}/folder-home", f"{H}/folder-proj"
home, proj = session(home_dir), session(proj_dir)
wait_panel(home, lambda p: p.get("toolbar_actions"), "home hub up")
act(home, "new_network")
p = wait_panel(home, lambda p: summary(p).get("Connection") == "Connected", "home connected")
log("home state:", summary(p).get("Network State"))

body = halt(home_dir, "no_count")
message = str(body.get("message") or body.get("errors"))
log("Do Not Count Here: ok =", body.get("ok"), "|", message)
refused = body.get("ok") is False and body.get("message") == NO_COUNT_REFUSAL
this_machine = summary(halt(home_dir)).get("This Machine")
log("This Machine after:", this_machine)

p = wait_panel(
    proj,
    lambda p: any(a["id"].startswith("use_computer_network") for a in p.get("toolbar_actions") or []),
    "use offered",
)
use = next(a for a in p["toolbar_actions"] if a["id"].startswith("use_computer_network"))
result = act(proj, use["id"])
joined = bool(result.get("ok")) and str(result.get("message", "")).startswith("Joined ")
log("lone opt-out refused", "PASS" if refused and this_machine == "Counts" else "FAIL")
log("one-click join after it", "PASS" if joined else "FAIL")
sys.exit(0 if refused and this_machine == "Counts" and joined else 1)
