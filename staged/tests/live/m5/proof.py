"""Live proof of one ChatGPT login on three machines (#3085). Docker host only.

    python3 tests/live/m5/proof.py [--keep] [--no-build]

See README.md for the rows. Exit 0 only when every row passes.
"""

import json
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RIG = Path(__file__).resolve().parent
REPO = RIG.parents[2]
HARNESS = REPO / "tests/docker/kill_switch"
IMAGE, NET, SUBNET, DOMAIN = "kollab-m5:dev", "m5-net", "10.231.85.0/24", "relay.m5.test"
IPS = {"relay": 10, "openai": 11, "mac": 21, "server": 22, "third": 23}
MACHINES = ("mac", "server", "third")
LIMIT = 4 * 3600  # seconds after which a container stops by itself: SIGKILL and --keep leave it behind
LIFE, AGE = 600, 300  # W is 60 s; it begins 240 s after a token is made, and the login expires after 300 s
WORK = Path(tempfile.mkdtemp(prefix="m5.", dir=Path.home()))
ROWS: list[tuple[str, bool, str]] = []
CODES: list[str] = []


def ip(name: str) -> str:
    return SUBNET.replace("0/24", str(IPS[name]))


def run(*args, check=True, timeout=300, text=None) -> str:
    done = subprocess.run(args, capture_output=True, text=True, timeout=timeout, input=text)
    if check and done.returncode:
        said = done.stderr[-600:] + done.stdout[-600:]
        raise RuntimeError(f"{' '.join(args[:4])}... exited {done.returncode}: {said}")
    return done.stdout + (done.stderr if not check else "")


def on(machine: str, *args, **kwargs) -> str:
    return run("docker", "exec", "-w", "/root/work", f"m5-{machine}", *args, **kwargs)


def rpc(machine: str, method: str, params: dict) -> dict:
    return json.loads(on(machine, "python", "/harness/proxy.py", "rpc", method, json.dumps(params)))


def proxy(machine: str, op: str, args: dict | None = None):
    return json.loads(on(machine, "python", "/harness/proxy.py", op, json.dumps(args or {})))


def connect(machine: str, command: str) -> str:
    return json.dumps(rpc(machine, "state.hub_connect", {"command": command}), ensure_ascii=False)


def peek(machine: str) -> dict:
    return json.loads(on(machine, "python", "/rig/peek.py"))


def openai(what: str = "log") -> list:
    return json.loads(run("docker", "exec", "m5-openai", "python", "/rig/fake_openai.py", "ctl", what))


def refreshes(*machines: str, what: str = "refresh") -> int:
    wanted = {ip(name) for name in machines or MACHINES}
    return sum(entry["what"] == what and entry["from"] in wanted for entry in openai())


def login(machine: str, identity: str = "person") -> str:
    openai(f"set?identity={identity}")
    run("docker", "exec", "-t", f"m5-{machine}", "kollab", "--login", "openai")
    return peek(machine)["digest"]


def plug(machine: str, there: bool) -> None:
    extra = ["--ip", ip(machine)] if there else []
    run("docker", "network", "connect" if there else "disconnect", *extra, NET, f"m5-{machine}")


def say(text: str) -> None:
    print(time.strftime("%H:%M:%S"), text, flush=True)


def row(name: str, passed: bool, note: object = "") -> bool:
    ROWS.append((name, passed, str(note)))
    say(f"  {'PASS' if passed else 'FAIL'}  {name}  {note}")
    return passed


def until(check, seconds: float, every: float = 3):
    end = time.monotonic() + seconds
    while True:
        value = check()
        if value or time.monotonic() > end:
            return value
        time.sleep(every)


def same(*machines: str) -> bool:
    digests = {peek(machine)["digest"] for machine in machines}
    return len(digests) == 1 and "" not in digests


def dns() -> list[str]:
    """The host's real resolver: a custom docker network cannot reach a loopback stub."""
    upstream = Path("/run/systemd/resolve/resolv.conf")
    found = re.search(r"^nameserver (\S+)", upstream.read_text(), re.M) if upstream.exists() else None
    return ["--dns", found.group(1)] if found else []


def start() -> None:
    down()
    if "--no-build" not in sys.argv:
        say(f"building {IMAGE}")
        run("docker", "build", "-q", "-f", str(HARNESS / "Dockerfile"), "-t", IMAGE, str(REPO), timeout=1800)
    run("docker", "network", "create", "--subnet", SUBNET, NET)
    certs = WORK / "certs"
    certs.mkdir()
    mounts = ["-v", f"{HARNESS}:/harness:ro", "-v", f"{RIG}:/rig:ro", "-v", f"{certs}:/certs"]

    def container(name: str, *args: str, alias: tuple[str, ...] = (), env: tuple[str, ...] = ()) -> None:
        aliases = [part for host in alias for part in ("--network-alias", host)]
        variables = [part for item in env for part in ("-e", item)]
        run(
            "docker", "run", "-d", "--init", "--name", f"m5-{name}", "--hostname", name, "--network", NET,
            "--ip", ip(name), *dns(), *aliases, *variables, *mounts, IMAGE, "timeout", str(LIMIT), *args,
        )

    container(
        "relay", "sh", "-c",
        f"python /harness/tls_proxy.py {DOMAIN} 8078 /certs & exec kollab relay serve --domain {DOMAIN} --port 8078",
        alias=(DOMAIN,),
    )
    container(
        "openai", "python", "/rig/fake_openai.py", "serve", "/certs/openai",
        alias=("auth.openai.com", "chatgpt.com"), env=(f"M5_TOKEN_AGE={AGE}",),
    )
    until(lambda: (certs / "ca.pem").exists() and (certs / "openai/bundle.pem").exists(), 60, 1)
    for name in MACHINES:
        container(name, "sleep", "infinity", env=(
            "KOLLAB_NO_KEYRING=1", "TERM=xterm-256color", "SSL_CERT_FILE=/certs/openai/bundle.pem",
            f"KOLLAB_LOGIN_LIFETIME_SECONDS={LIFE}",
        ))
        config = {
            "application": {"setup_completed": True},
            "kollabor": {"updates": {"auto_update_enabled": False}, "permissions": {"approval_mode": "trust_all"}},
            "plugins": {"hub": {
                "endpoint_tls_ca": "/certs/ca.pem", "discovery_private_origins": {"*": [SUBNET]},
                "relay_device_name": name,
            }},
        }
        run(
            "docker", "exec", "-i", f"m5-{name}", "sh", "-c",
            "mkdir -p /root/.kollab /root/work && touch /root/.kollab/connect-guide-seen && "
            "cat > /root/.kollab/config.json", text=json.dumps(config),
        )


def join(machine: str, decision: str):
    code = proxy("mac", "offer", {"domain": DOMAIN}).get("code", "")
    assert re.match(r"[0-9A-Z]{4}-[0-9A-Z]{4}", code), "the mac gave no join code"
    CODES.append(code)
    rpc(machine, "state.hub_enroll", {"domain": DOMAIN, "code": code})

    def request():
        rows = proxy("mac", "snapshot").get("requests") or []
        return next((item["enrollment_id"] for item in rows), "")

    enrollment = until(request, 60)
    assert enrollment, f"the mac never saw {machine}'s request"
    return proxy("mac", "decide", {"enrollment_id": enrollment, "decision": decision})


def turn(machine: str) -> str:
    return on(machine, "sh", "-c", "echo ping | timeout 150 kollab -p --llm openai-oauth", check=False, timeout=200)


def device(name: str) -> str:
    """The full device name `/connect status` shows for this machine."""
    return re.search(rf"this device ({name}[\w-]*)", connect(name, "status")).group(1)


def scenario() -> None:
    say("a login on the mac, shared while the server joins")
    first = login("mac")
    for name in MACHINES:
        on(name, "sh", "-c", "kollab --detached >/dev/null 2>&1")
    time.sleep(10)
    connect("mac", DOMAIN)
    time.sleep(6)
    said = join("server", "share")
    row("share at accept", not said, said)
    got = until(lambda: peek("server")["digest"] == first, 60)
    seen = peek("server")
    row("server holds the same login, 0600", bool(got) and seen["mode"] == "0o600", seen)
    answer = turn("server")
    row("server runs a ChatGPT turn", "pong for person" in answer, answer.strip()[-200:])

    say("a machine accepted without the login, then shared with")
    join("third", "accept")
    until(lambda: "third" in connect("mac", "status"), 60)
    time.sleep(20)
    row("accept alone shares nothing", peek("third")["digest"] == "", peek("third"))
    third = device("third")
    own = login("third", "somebody-else")
    refused = connect("mac", f"share {third}")
    kept = "different ChatGPT account" in refused and peek("third")["digest"] == own
    row("another account keeps its login", kept, refused)
    on("third", "python", "/rig/peek.py", "forget")
    shared = connect("mac", f"share {third}")
    until(lambda: same(*MACHINES), 60)
    row("/connect share", "login shared with" in shared and same(*MACHINES), shared)

    say("a window with everyone online")
    before = refreshes()
    until(lambda: refreshes() > before, LIFE - AGE + 60)
    caught_up = until(lambda: same(*MACHINES), 60)
    time.sleep(30)
    row("one refresh, by the mac", refreshes() == refreshes("mac") == before + 1, openai()[-3:])
    row("everyone follows within 60 s", bool(caught_up) and peek("server")["digest"] != first)

    say("the mac is gone")
    count, by_mac = refreshes(), refreshes("mac")
    plug("mac", False)
    until(lambda: refreshes() > count, LIFE - AGE + 60)
    time.sleep(20)
    makers = {peek("server")["made_by"], peek("third")["made_by"]}
    row("one other machine refreshes once", refreshes() == count + 1 and same("server", "third"), makers)
    plug("mac", True)
    back = until(lambda: same(*MACHINES), 150)
    row("the mac comes back and only follows", bool(back) and refreshes() == count + 1 and refreshes("mac") == by_mac)

    say("the directory is down through the window")
    count = refreshes()
    run("docker", "stop", "-t", "3", "m5-relay")
    time.sleep(LIFE - AGE + 10)
    row("no refresh while it is down", refreshes() == count)
    run("docker", "start", "m5-relay")
    # A holder that was on the roster and silent blocks the refresher for 10 minutes.
    until(lambda: refreshes() > count, 720)
    settled = until(lambda: same(*MACHINES), 90)
    time.sleep(20)
    row("exactly one after it returns", bool(settled) and refreshes() == count + 1, openai()[-3:])

    say("the mac comes back with an expired login and nobody answers")
    count, earlier = refreshes(), peek("mac").get("told", [])
    # The relay stops with them: devices that drop together lock its room (#3366).
    run("docker", "stop", "-t", "3", "m5-relay")
    for name in MACHINES:
        plug(name, False)
    time.sleep(LIFE - AGE + 10)
    run("docker", "start", "m5-relay")
    plug("mac", True)
    told = until(lambda: [mark for mark in peek("mac").get("told", []) if mark not in earlier], 150)
    one_line = len(told or []) == 1 and told[0].startswith("expired:")
    row("no refresh, and the one line", refreshes() == count and one_line, told)
    plug("server", True)
    plug("third", True)
    until(lambda: refreshes() > count, 720)
    settled = until(lambda: same(*MACHINES), 120)
    time.sleep(20)
    row("one refresh once they are back", bool(settled) and refreshes() == count + 1, openai()[-3:])

    say("two programs on one machine refresh at the same moment")
    count = refreshes()
    force = ["docker", "exec", "m5-mac", "python", "/rig/peek.py", "refresh", str(time.time() + 15)]
    pair = [subprocess.Popen(force, stdout=subprocess.PIPE, text=True) for _ in range(2)]
    results = sorted(json.loads(each.communicate(timeout=90)[0])["status"] for each in pair)
    row("one refresh request", refreshes() == count + 1 and results == ["newer", "ok"], results)
    until(lambda: same(*MACHINES), 60)

    say("a lost machine is revoked, then a new login")
    plug("third", False)
    time.sleep(45)
    revoked = connect("mac", f"revoke {third} --here-only")
    connect("server", f"revoke {third} --here-only")
    row("revoke says who still holds it", "still holds the ChatGPT login" in revoked, revoked[-330:])
    lost = peek("third")["digest"]
    count = refreshes("mac", "server")
    fresh = login("mac")
    moved = until(lambda: peek("server")["digest"] == fresh, 60)
    plug("third", True)
    row("the new login reaches the server", bool(moved))
    time.sleep(2 * (LIFE - AGE) + 20)
    calm = refreshes("mac", "server") == count + 2 and same("mac", "server") and not refreshes(what="refresh_refused")
    row("two windows, two refreshes, nobody signed out", calm, openai()[-4:])
    row("the lost machine never gets it", peek("third")["digest"] not in {peek("mac")["digest"], fresh}, lost)

    say("logout and leave")
    on("server", "python", "/rig/peek.py", "logout")
    login("mac")
    time.sleep(40)
    row("logout keeps the next login out", peek("server")["digest"] == "" and peek("server")["off"])
    fresh = login("server")
    joined = until(lambda: peek("mac")["digest"] == fresh, 90)
    row("a login there takes part again", bool(joined), peek("mac"))
    left = connect("server", "leave")
    row("leave drops the copy", "login stays with the network" in left and peek("server")["digest"] == "", left)
    row("the mac keeps the login", peek("mac")["digest"] == fresh)


def leaks() -> None:
    secrets = openai("tokens") + CODES
    evidence = WORK / "evidence"
    evidence.mkdir()
    for name in (*MACHINES, "relay"):
        # Everything a machine wrote, except the login files themselves.
        with (evidence / f"{name}.tar").open("wb") as out:
            pack = ["tar", "-C", "/root", "--exclude=.kollab/oauth", "-cf", "-", "."]
            subprocess.run(["docker", "exec", f"m5-{name}", *pack], stdout=out, stderr=subprocess.DEVNULL)
        (evidence / f"{name}-screen.txt").write_text(run("docker", "logs", f"m5-{name}", check=False))
        if name != "relay":
            agents = re.findall(r"^\s+([\w.-]+) \*", on(name, "kollab", "--hub", "status", check=False), re.M)
            panes = [on(name, "kollab", "--hub", "capture", agent, "2000", check=False) for agent in agents]
            (evidence / f"{name}-pane.txt").write_text("".join(panes) + connect(name, "status"))
    found = run("grep", "-rlaF", "-f", "-", str(evidence), check=False, text="\n".join(secrets)).strip()
    size = sum(path.stat().st_size for path in evidence.iterdir())
    searched = f"{len(secrets)} secrets, {size} bytes searched"
    row("no token or code anywhere", not found and size > 100_000, found or searched)


def down() -> None:
    # Not --rm: the proof stops the relay and starts it again.
    run("docker", "rm", "-f", *(f"m5-{name}" for name in IPS), check=False)
    run("docker", "network", "rm", NET, check=False)


def prove() -> None:
    try:
        start()
        scenario()
    except Exception as exc:  # noqa: BLE001 - a broken step is a failed proof, with its evidence kept
        row("the proof ran to the end", False, f"{type(exc).__name__}: {exc}")
    try:
        leaks()
    except Exception as exc:  # noqa: BLE001
        row("no token or code anywhere", False, f"{type(exc).__name__}: {exc}")


def on_signals(handler) -> None:
    for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGALRM):
        signal.signal(number, handler)


def end(number: int, _frame) -> None:
    """The first signal ends the proof through its cleanup, and a later one does not cut that short."""
    on_signals(signal.SIG_IGN)
    # Python drops an exception that comes while it runs a finalizer, and every `subprocess.run` leaves one behind. So
    # this comes again each second until the cleanup has begun.
    signal.signal(signal.SIGALRM, lambda *_: end(number, None))
    signal.alarm(1)
    sys.exit(128 + number)


def main() -> int:
    on_signals(end)
    try:
        try:
            prove()
        finally:
            on_signals(signal.SIG_IGN)  # a signal that comes before this line still leads to the cleanup below
    finally:
        on_signals(signal.SIG_IGN)  # again, for a signal that came right before the line above
        if "--keep" not in sys.argv:
            down()
    failed = [name for name, passed, _ in ROWS if not passed]
    say(f"{len(ROWS) - len(failed)}/{len(ROWS)} rows pass. Evidence: {WORK}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
