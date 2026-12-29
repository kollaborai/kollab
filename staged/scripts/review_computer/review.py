#!/usr/bin/env python3
"""The App Review computer: a throwaway Kollab computer that pairs any phone holding its link.

compose.yml runs it. Commands:
  seed         connect to the relay, make the pairing link, save both in /seed
  run          start from /seed, and end when the computer needs a clean start
  healthcheck  exit 0 when a phone can pair
  link         print the pairing link
  qr           write the pairing link as a PNG QR code to stdout
"""

import contextlib
import fcntl
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

RELAY = "kollabor.ai"
DNS = "1.1.1.1"  # compose.yml gives the container the same one
REVIEWER = 10001  # user and group; compose.yml gives them the in-memory folder
SEED = Path("/seed")
STATE = Path.home() / ".kollab"
PROJECT = Path("/var/lib/kollab/project")
CLEAN_AFTER = 3600  # seconds since the phone last spoke
UNREADY_LIMIT = 180

CONFIG = {
    "application": {"setup_completed": True},
    "kollabor": {
        "updates": {"check_enabled": False},
        "llm": {
            "active_profile": "review-demo",
            "default_profile": "review-demo",
            "profiles": {
                "review-demo": {
                    "provider": "custom",
                    "model": "demo-model",
                    "base_url": "http://127.0.0.1:8765/v1",
                    "api_key": "local-demo-only",
                    "supports_tools": True,
                }
            },
        },
    },
}
README = "# App Review workspace\n\nTry chat, terminal and files here. Every start of this computer is a clean copy.\n"
CHECKOUT = "def total(subtotal, discount_percent=0):\n    return {}\n"


def close_network() -> None:
    """Let this container reach DNS and the relay, and nothing else. Fails without NET_ADMIN."""
    addresses = socket.getaddrinfo(RELAY, 443, socket.AF_INET, socket.SOCK_STREAM)
    relay = ", ".join(sorted({address[4][0] for address in addresses}))
    rules = f"""
    table inet review {{
      chain output {{
        type filter hook output priority 0; policy drop;
        oifname "lo" accept
        ct state established,related accept
        ip daddr {DNS} meta l4proto {{ tcp, udp }} th dport 53 accept
        ip daddr {{ {relay} }} tcp dport 443 accept
        reject
      }}
      chain input {{
        type filter hook input priority 0; policy drop;
        iifname "lo" accept
        ct state established,related accept
      }}
    }}
    """
    subprocess.run(["nft", "-f", "-"], input=rules, text=True, check=True)


def leave_root() -> None:
    """Become the reviewer. compose.yml's no-new-privileges makes this one-way."""
    os.setgroups([])
    os.setgid(REVIEWER)
    os.setuid(REVIEWER)


def engine(path: str, body: dict | None = None, timeout: float = 30) -> dict:
    token = (STATE / "engine.token").read_text(encoding="utf-8").strip()
    request = urllib.request.Request(
        "http://127.0.0.1:7433" + path,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read())


def wait_for(what: str, ready, seconds: int = 90):
    """The first true value of ``ready()``. Errors count as not ready yet."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        with contextlib.suppress(OSError, ValueError, KeyError, IndexError):
            if value := ready():
                return value
        time.sleep(1)
    raise SystemExit(f"{what} was not ready after {seconds} seconds")


def answer(_route: str, body: dict) -> str:
    """The agent's scripted model: each message gets one real command, then what its output says."""
    last = json.dumps(body["messages"][-1])
    if '"role": "tool"' in last or "tool result: [terminal]" in last.lower():
        return (
            "checkout.py has one change that is not committed: the total is now rounded to cents. Tap Session at the "
            "top, then Code Editor to read the file or Terminal to run your own commands.\n\n"
            "This is the App Review computer. Its answers come from a script, so every question gets this one."
        )
    return "I will check what changed in this project.\n<terminal>git diff</terminal>"


def start_computer() -> tuple[subprocess.Popen, str]:
    """The engine and one agent, in a small project with one uncommitted change. Returns the engine and the session."""
    sys.path.insert(0, "/opt/kollab/scripts/readme_shots")
    import demo_model

    STATE.mkdir(parents=True, exist_ok=True)
    (STATE / "config.json").write_text(json.dumps(CONFIG), encoding="utf-8")
    # The example MCP server that Kollab writes here needs npm, which this closed network cannot reach.
    (STATE / "mcp").mkdir(exist_ok=True)
    (STATE / "mcp" / "mcp_settings.json").write_text(json.dumps({"servers": {}}), encoding="utf-8")
    PROJECT.mkdir(parents=True, exist_ok=True)
    os.chdir(PROJECT)
    Path("README.md").write_text(README, encoding="utf-8")
    Path("checkout.py").write_text(CHECKOUT.format("subtotal - subtotal * discount_percent / 100"), encoding="utf-8")
    subprocess.run("git init -q -b main && git add . && git commit -q -m 'Add checkout total'", shell=True, check=True)
    Path("checkout.py").write_text(
        CHECKOUT.format("round(subtotal - subtotal * discount_percent / 100, 2)"), encoding="utf-8"
    )
    demo_model.answer = answer
    model = demo_model.ThreadingHTTPServer(("127.0.0.1", 8765), demo_model.Handler)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    # A phone opens the newest chat that the engine started, so the reviewer lands in this one. The engine lets no phone
    # in while somebody else holds this lock: a phone that waits for the computer would come before its chat (#3581).
    (STATE / "phonelink").mkdir(exist_ok=True)
    with open(STATE / "phonelink" / "owner.lock", "a") as door:
        fcntl.flock(door, fcntl.LOCK_EX)
        process = subprocess.Popen([sys.executable, "-m", "kollabor_engine", "serve", "--port", "7433"])
        wait_for("The engine", lambda: engine("/health"))
        chat = {"identity": "koordinator", "profile": "review-demo", "workspace": str(PROJECT)}
        session = engine("/sessions", chat, timeout=120)["session_id"]
    return process, session


def stop_everything(process: subprocess.Popen) -> None:
    """End every other process, so no file changes while it is copied."""
    os.kill(-1, signal.SIGTERM)
    process.wait(timeout=90)
    # What is left is the container's init and this script.
    wait_for("A clean stop", lambda: sum(entry.name.isdigit() for entry in Path("/proc").iterdir()) <= 2)


def seed() -> None:
    if any(SEED.iterdir()):
        raise SystemExit("/seed already holds a computer and its link. Remove the volume to make a new one.")
    process, session = start_computer()
    engine(f"/sessions/{session}/panels/connect/actions/new_network", {})
    wait_for("The relay connection", lambda: engine("/phonelink/refresh", {})["state"] == "ready")
    link = engine("/phonelink/review-invite", {"token": os.environ["KOLLAB_REVIEW_PAIRING_TOKEN"]})["link"]
    stop_everything(process)
    shutil.copytree(STATE, SEED / ".kollab", ignore=shutil.ignore_patterns("logs", "conversations", "engine.token"))
    (SEED / "link").write_text(link, encoding="utf-8")
    print(link)


def restart_reason(now: float, phones: list[dict], events: list[dict]) -> str | None:
    """Why the computer needs a clean start, or None. ``phones`` is the list in GET /phonelink."""
    # The engine gives the review link's row this name. Unpairing the phone removes the row, and the link with it.
    phone = next((phone for phone in phones if phone["name"] == "App Review"), None)
    if phone is None:
        return "the phone was unpaired"
    if phone["connected"]:
        return None
    # The link holds one phone at a time. The engine refuses another one every few seconds while it waits.
    refused = [event for event in events if event.get("cause") == "invitation_not_waiting" and now - event["at"] < 20]
    if len(refused) >= 4:
        return "another phone is waiting"
    # A phone that just linked has no last_seen until it connects.
    if phone["linked"] and phone["last_seen"] and now - phone["last_seen"] > CLEAN_AFTER:
        return "used and idle"
    return None


def run() -> None:
    if not (SEED / "link").exists():
        raise SystemExit("/seed is empty. Run the seed service first.")
    shutil.copytree(SEED / ".kollab", STATE, dirs_exist_ok=True)
    process, _session = start_computer()
    ready = time.monotonic()
    while process.poll() is None:
        time.sleep(5)
        clock = time.monotonic()
        try:
            status, events = engine("/phonelink"), engine("/phonelink/events")["events"]
            reason = restart_reason(time.time(), status["phones"], events)
        except (OSError, ValueError, KeyError) as error:
            status, reason = {}, None
            print("not ready:", type(error).__name__)
        if status.get("state") == "ready":
            ready = clock
        elif clock - ready > UNREADY_LIMIT:
            reason = "not ready"
        if reason:
            print("clean start:", reason)
            return
    raise SystemExit("the engine ended")


def healthcheck() -> None:
    raise SystemExit(engine("/phonelink")["state"] != "ready")


def link() -> None:
    print((SEED / "link").read_text(encoding="utf-8"))


def qr() -> None:
    import segno

    segno.make((SEED / "link").read_text(encoding="utf-8"), error="m").save(sys.stdout.buffer, kind="png", scale=8)


def main(arguments: list[str]) -> None:
    commands = {"seed": seed, "run": run, "healthcheck": healthcheck, "link": link, "qr": qr}
    if len(arguments) != 1 or arguments[0] not in commands:
        raise SystemExit(__doc__)
    if arguments[0] in ("seed", "run"):
        close_network()
    leave_root()
    commands[arguments[0]]()


if __name__ == "__main__":
    main(sys.argv[1:])
