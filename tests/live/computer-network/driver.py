"""Drive the #1844 live proof: two folders on one computer, one engine, the real relay.

Run by proof.sh inside its private namespace; exits non-zero on any failed step.
"""
import json, os, pathlib, sys, time
import httpx

H = os.environ["HOME"]
BASE = "http://127.0.0.1:" + os.environ.get("KOLLAB_LIVE_ENGINE_PORT", "7494")
log = lambda *a: print(time.strftime("%H:%M:%S"), *a, flush=True)


def token():
    p = pathlib.Path(H, ".kollab", "engine.token")
    for _ in range(120):
        if p.exists() and p.read_text().strip():
            return p.read_text().strip()
        time.sleep(0.5)
    sys.exit("no engine token")


c = httpx.Client(base_url=BASE, timeout=180)
for _ in range(120):
    try:
        c.get("/health"); break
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
    r = c.get(f"/sessions/{sid}/panels/connect")
    return r.json()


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
    r = c.post(f"/sessions/{sid}/panels/connect/actions/{action}", json={})
    body = r.json()
    log("action", action.split(":")[0], r.status_code, body.get("ok"), body.get("message"))
    return body


def summary(p):
    return {row["label"]: row["value"] for row in p.get("summary") or []}


home = session(f"{H}/folder-home")
proj = session(f"{H}/folder-proj")
wait_panel(home, lambda p: p.get("toolbar_actions"), "home hub up")
started = act(home, "new_network")
p = wait_panel(home, lambda p: summary(p).get("Connection") == "Connected", "home connected")
log("home summary", summary(p))
p = wait_panel(proj, lambda p: any(a["id"].startswith("use_computer_network") for a in p.get("toolbar_actions") or []), "use offered")
log("proj notice:", p.get("notice"))
log("proj buttons:", [a["label"] for a in p["toolbar_actions"]])
use = next(a for a in p["toolbar_actions"] if a["id"].startswith("use_computer_network"))
t0 = time.time()
result = act(proj, use["id"])
log(f"join took {time.time() - t0:.1f}s")
p = wait_panel(proj, lambda p: summary(p).get("Connection") == "Connected", "proj connected")
log("proj summary", summary(p))
p = wait_panel(home, lambda p: summary(p).get("Agents On Other Devices", "None") != "None", "home sees proj agents", 120)
log("home sees", summary(p).get("Agents On Other Devices"), "| config from:", summary(p).get("Config From"))
p = wait_panel(proj, lambda p: summary(p).get("Agents On Other Devices", "None") != "None", "proj sees home agents", 120)
log("proj sees", summary(p).get("Agents On Other Devices"), "| config from:", summary(p).get("Config From"))
time.sleep(20)
log("proj after 20s", {k: v for k, v in summary(panel(proj)).items() if k in ("Connection", "Config From", "Agents On Other Devices")})
ok = result.get("ok") and result.get("message", "").startswith("Joined ")
log("RESULT", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
