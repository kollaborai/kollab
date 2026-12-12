"""A network halt end to end on the Windows runner: two homes over a local relay.

Two throwaway homes (win-a, win-b) join a local relay (``kollab relay serve`` behind a
throwaway-CA TLS front). Separate installations prevent a machine-wide process sweep
from stopping the other home or relay before the halt reaches them over the network.
A halt from win-a stops win-b's agent, and a resume win-b proposes and win-a confirms
restarts launches held during the halt. This runs only on CI.
"""

import _thread
import argparse
import asyncio
import contextlib
import datetime
import faulthandler
import importlib
import ipaddress
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = ""
RELAY_PORT = 18778
TLS_PORT = 443
AGENT_ONLINE = re.compile(r"^\s+(?P<name>\S+).*\bpid=(?P<pid>\d+)", re.MULTILINE)


def _shared_smoke_tools():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    return importlib.import_module("scripts.windows_halt_smoke")


def smoke_env(**extra: str) -> dict[str, str]:
    """This environment minus any binary identity, which would make one kollab act as another."""
    return _shared_smoke_tools().smoke_env(**extra)


def kollab_state_dir(home: Path, runtime_channel: str | None = None) -> Path:
    """Return the state root Kollab uses for this home's launched runtime channel."""
    return _shared_smoke_tools().kollab_state_dir(home, runtime_channel)


def isolated_kollab(venv: Path) -> str:
    """Install the workspace in its own environment so another install's halt cannot sweep it."""
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("uv is required to create the isolated smoke environments")
    env = smoke_env(UV_PROJECT_ENVIRONMENT=str(venv))
    env.pop("VIRTUAL_ENV", None)
    subprocess.run(
        [uv, "sync", "--frozen", "--all-packages"],
        cwd=ROOT,
        env=env,
        check=True,
        timeout=600,
    )
    executable = venv / "Scripts" / "kollab.exe"
    if not executable.is_file():
        raise RuntimeError(f"isolated kollab executable was not installed: {executable}")
    return str(executable)


def assert_distinct_installs(kollabs: dict[str, str]) -> None:
    """Verify each role's actual interpreter prefix before any destructive smoke step."""
    prefixes = {}
    for name, kollab in kollabs.items():
        python = Path(kollab).parent / "python.exe"
        result = subprocess.run(
            [str(python), "-c", "import sys; print(sys.prefix)"],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        prefixes[name] = os.path.normcase(os.path.realpath(result.stdout.strip()))
    if len(set(prefixes.values())) != len(prefixes):
        raise RuntimeError(f"smoke roles must use distinct installations: {prefixes}")
    print(f"isolated installation prefixes: {json.dumps(prefixes)}")


def waiter_records(home: Path, runtime_channel: str | None = None) -> list[Path]:
    """Find halted launches in the global or project-scoped presence directory."""
    root = kollab_state_dir(home, runtime_channel)
    return list((root / "hub" / "presence").glob("halted-*.json")) + list(
        (root / "projects").glob("*/hub/presence/halted-*.json")
    )


def status_online(kollab: str, project: Path, env: dict[str, str]) -> bool:
    """Print `kollab --hub status` and say whether an agent is online in it."""
    status = subprocess.run(
        [kollab, "--hub", "status"],
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    print(status.stdout.rstrip() or f"(no output, exit {status.returncode})")
    return any(
        not m["name"].startswith("halted-")
        for m in AGENT_ONLINE.finditer(status.stdout)
    )


def start_agent(
    kollab: str, project: Path, env: dict[str, str], log: Path
) -> subprocess.Popen:
    """Launch `kollab --detached`: it starts a detached child and exits; under a halt that child is the waiter."""
    with log.open("ab") as stream:
        return subprocess.Popen(
            [kollab, "--detached"],
            cwd=project,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=stream,
            stderr=stream,
        )


# Before #1744 the whole smoke took about 2.5 minutes on a hosted runner.
WATCHDOG_SECONDS = 600


def arm_watchdog(seconds: float, interrupt=_thread.interrupt_main, out=None) -> threading.Timer:
    """Past `seconds`, print every thread's stack and interrupt the smoke.

    The interrupt lands in main()'s error path, which prints the agent and relay logs and
    stops every process the smoke started, so a hang ends with evidence instead of a lost runner.
    """

    def fire() -> None:
        stream = out or sys.stderr
        print(f"windows relay halt smoke: still running after {seconds:.0f}s; thread stacks:", file=stream, flush=True)
        faulthandler.dump_traceback(file=stream, all_threads=True)
        stream.flush()
        interrupt()

    timer = threading.Timer(seconds, fire)
    timer.daemon = True
    timer.start()
    return timer


def wait_until(check, timeout: float, what: str, why=None) -> None:
    """Poll `check` every 2 s until it is true; past `timeout`, name what never happened."""
    deadline = time.monotonic() + timeout
    while not check():
        if time.monotonic() > deadline:
            raise SystemExit(
                f"windows relay halt smoke: not within {timeout:.0f}s: {what}\n{why() if why else ''}"
            )
        time.sleep(2)


def relay_port_open() -> bool:
    """A refused connection means the newly started relay is not ready yet."""
    try:
        with socket.create_connection(("127.0.0.1", RELAY_PORT), 3):
            return True
    except OSError:
        return False


def _presence_line(record: Path) -> str:
    try:
        data = json.loads(record.read_text())
        return (
            f"  {record}: pid={data.get('pid')} project={data.get('project')!r}"
            f" socket={data.get('socket_path')!r} keys={sorted(data)[:12]}"
        )
    except (OSError, ValueError) as exc:
        return f"  {record}: unreadable ({exc})"


def presence_dump(home: Path, runtime_channel: str | None = None) -> str:
    """What the presence folders hold, to debug a socket that never shows up."""
    root = kollab_state_dir(home, runtime_channel)
    lines = [f"  presence folders under {root}:"]
    for record in sorted((root / "hub" / "presence").glob("*.json"))[:4]:
        lines.append(_presence_line(record))
    for record in sorted((root / "projects").glob("*/hub/presence/*.json"))[
        :4
    ]:
        lines.append(_presence_line(record))
    if len(lines) == 1:
        lines.append("  (empty or missing)")
    return "\n".join(lines)


def encoder_proof(name: str, project: Path, env: dict[str, str]) -> None:
    """#439 proof from this runner: the exact encoder string, before and after the
    drive-colon fix, next to the real folder names the daemon wrote under projects/."""
    code = (
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, sys.argv[3])\n"
        "from kollabor_config.config_utils import encode_project_path\n"
        "workspace, home = Path(sys.argv[1]), Path(sys.argv[2])\n"
        "resolved = str(workspace.resolve())\n"
        "before_fix = resolved.replace('/', '_').replace(chr(92), '_').lstrip('_')\n"
        "projects_dir = Path(sys.argv[4]) / 'projects'\n"
        "folders = sorted(os.listdir(projects_dir)) if projects_dir.is_dir() else []\n"
        "print(json.dumps({'resolved_workspace': resolved,\n"
        " 'encode_project_path_after_fix': encode_project_path(workspace),\n"
        " 'old_encoder_before_fix': before_fix, 'real_projects_folders': folders}))\n"
    )
    home = Path(env.get("USERPROFILE") or env.get("HOME"))
    state_dir = kollab_state_dir(home, env.get("KOLLAB_RUNTIME_CHANNEL"))
    done = subprocess.run(
        [sys.executable, "-c", code, str(project), str(home), str(ROOT), str(state_dir)],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    print(f"encoder proof {name}: {done.stdout.strip() or done.stderr.strip()}")


# ------------------------------------------------------------- hub sockets


def socket_answers(sock_path: str, timeout: float = 2.0) -> bool:
    """Bind-return is not serving: the endpoint must answer a local IPC connect.

    Under a busy startup loop the first handshake can land seconds after the
    socket file exists (#692), so a presence row whose socket never answers
    must not release the presence wait.
    """
    if os.name == "nt":
        from kollabor_config import local_ipc

        try:
            local_ipc.connect_blocking(sock_path, timeout).close()
            return True
        except (ConnectionRefusedError, OSError, TimeoutError):
            return False
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(sock_path)
        return True
    except OSError:
        return False
    finally:
        s.close()


def folder_socket(home: Path, project: Path, runtime_channel: str | None = None) -> str | None:
    """This home's live daemon socket for `project`, read straight from the presence folder."""
    if (
        os.name == "nt"
    ):  # os.kill(pid, 0) on Windows is TerminateProcess, not a liveness probe
        from kollabor_config.proc_ctl import pid_alive
    else:

        def pid_alive(pid: int) -> bool:
            os.kill(pid, 0)
            return True

    wanted = os.path.normcase(os.path.realpath(project))
    root = kollab_state_dir(home, runtime_channel)
    records = sorted((root / "hub" / "presence").glob("*.json"))
    records += sorted((root / "projects").glob("*/hub/presence/*.json"))
    for record in records:
        try:
            data = json.loads(record.read_text())
            if not pid_alive(int(data["pid"])):
                continue
        except OSError, ValueError, KeyError:
            continue
        recorded = data.get("project")
        if (
            recorded
            and os.path.normcase(os.path.realpath(recorded)) == wanted
            and data.get("socket_path")
            and socket_answers(data["socket_path"])
        ):
            return data["socket_path"]
    return None


async def open_stream(path: str):
    """A hub socket stream: local_ipc on nt (loopback + endpoint file), a unix socket elsewhere."""
    if os.name == "nt":
        from kollabor_config import local_ipc

        return await local_ipc.connect(
            path
        )  # connect() is async: awaiting returns (reader, writer)
    return await asyncio.open_unix_connection(path)


async def rpc(path: str, method: str, params: dict, timeout: float = 90) -> dict:
    """One `rpc_request` over a hub socket, the proxy.py harness op."""
    reader, writer = await open_stream(path)
    request = {
        "action": "rpc_request",
        "request_id": f"rs{time.monotonic_ns()}",
        "method": method,
        "params": params,
        "timeout": timeout,
    }
    writer.write((json.dumps(request) + "\n").encode())
    await writer.drain()
    reply = json.loads(await asyncio.wait_for(reader.readline(), timeout + 10))
    writer.close()
    # the payload is under "result"; keep the envelope when the daemon answered an error
    return reply["result"] if reply.get("result") is not None else reply


async def cproxy(path: str, op: str, args: dict, timeout: float = 40) -> dict:
    """One connect_proxy op over a hub socket (offer, decide, snapshot)."""
    from plugins.hub.messenger import AgentMessenger

    return await AgentMessenger.request_connect_proxy(path, op, args, timeout=timeout)


async def halt_act(
    home: Path,
    project: Path,
    action: str,
    payload: dict,
    runtime_channel: str = "stable",
) -> dict:
    """One halt op for `project` through its halt listener when one runs, else its live owner."""
    from plugins.hub.halt_context import HaltContext

    with as_home(home, runtime_channel):
        return await HaltContext(
            str(project), kollab_state_dir(home, runtime_channel)
        ).hub_halt_act(
            action, payload
        )


@contextlib.contextmanager
def as_home(home: Path, runtime_channel: str = "stable"):
    """Run in-process halt calls as the machine at ``home``: the relay owner record is found through it."""
    variables = (
        "HOME",
        "USERPROFILE",
        "KOLLAB_RUNTIME_CHANNEL",
        "KOLLAB_RUNTIME_ORIGINAL_HOME",
    )
    saved = {key: os.environ.get(key) for key in variables}
    os.environ["HOME"] = os.environ["USERPROFILE"] = str(home)
    os.environ["KOLLAB_RUNTIME_CHANNEL"] = runtime_channel
    os.environ["KOLLAB_RUNTIME_ORIGINAL_HOME"] = str(home)
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


async def halt_members(
    home: Path, project: Path, runtime_channel: str = "stable"
) -> list:
    from plugins.hub.halt_context import HaltContext

    with as_home(home, runtime_channel):
        return await HaltContext(
            str(project), kollab_state_dir(home, runtime_channel)
        ).hub_halt_members()


def halt_diagnostics(
    home: Path, project: Path, runtime_channel: str = "stable"
) -> str:
    """Report whether the listener owns a live link without printing private state."""
    from plugins.hub.halt_runtime import read_halt, sock_call

    root = kollab_state_dir(home, runtime_channel)
    try:
        scopes = len(read_halt(root).get("scopes") or {})
    except Exception as exc:  # diagnostics must not hide the smoke's original failure
        scopes = type(exc).__name__
    try:
        reply = asyncio.run(sock_call({"op": "status", "folder": str(project)}, root, timeout=5))
        status = {
            "ok": reply.get("ok"),
            "no_link": reply.get("no_link"),
            "error": reply.get("error"),
            "online": len(reply.get("online") or []),
            "acked": len(reply.get("acked") or []),
        }
    except Exception as exc:
        status = {"error_type": type(exc).__name__}
    return json.dumps({"scopes": scopes, "listener": status})


def confirm_resume_when_visible(
    home: Path,
    project: Path,
    order: str,
    *,
    timeout: float = 120,
    runtime_channel: str = "stable",
) -> dict:
    """Wait for the peer's proposal to reach this listener, then confirm it once."""
    from plugins.hub.halt_context import HaltUnavailable

    deadline = time.monotonic() + timeout
    while True:
        try:
            operation = (
                halt_act(
                    home,
                    project,
                    "confirm_resume",
                    {"confirmed": True, "hash": order},
                    runtime_channel,
                )
                if runtime_channel != "stable"
                else halt_act(
                    home,
                    project,
                    "confirm_resume",
                    {"confirmed": True, "hash": order},
                )
            )
            result = asyncio.run(operation)
        except HaltUnavailable as exc:
            if str(exc) != "no single open proposal matches that hash":
                raise
            if time.monotonic() > deadline:
                raise SystemExit("resume proposal did not reach win-a before the deadline") from exc
            time.sleep(2)
            continue
        if result.get("halt_error") or result.get("error"):
            raise SystemExit(f"resume confirmation refused: {json.dumps(result)[:400]}")
        return result


def start_listener(kollab: str, project: Path, env: dict[str, str]) -> None:
    """Run `kollab --halt-listener` for this home; a halted machine's halt ops go through it."""
    subprocess.Popen(
        [kollab, "--halt-listener"],
        cwd=project,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


# ------------------------------------------------------------- the TLS front


def make_certs(host: str, out: Path) -> None:
    """A throwaway CA and leaf for `host`, the tls_proxy.py proof recipe."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    now = datetime.datetime.now(datetime.UTC)
    ca_key, key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(
        ec.SECP256R1()
    )
    ca_name = x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, "windows relay smoke CA")]
    )
    ca = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=2))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(False, False, False, False, False, True, True, False, False),
            critical=True,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )
    leaf = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)]))
        .issuer_name(ca_name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=2))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False
        )
        .add_extension(
            x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    out.mkdir(parents=True, exist_ok=True)
    (out / "ca.pem").write_bytes(ca.public_bytes(pem))
    (out / "cert.pem").write_bytes(leaf.public_bytes(pem))
    (out / "key.pem").write_bytes(
        key.private_bytes(
            pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )


async def _pipe(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except ConnectionError, OSError:
        pass
    finally:
        writer.close()


async def _tls_front(certs: Path, address: str) -> None:
    """TLS on the runner's private address in front of the relay's plain HTTP port.

    The relay itself speaks plain HTTP on a loopback port (plugins/hub/relay_selfhost.py
    serve() mounts a plain TCPSite), but discovery is https-only (plugins/hub/dns/
    discovery.py normalizes every origin to https and dials wss), so this smoke fronts
    it exactly the way tests/docker/kill_switch/tls_proxy.py does.
    """
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain(certs / "cert.pem", certs / "key.pem")

    async def handle(_reader, down):  # start_server passes (reader, writer)
        try:
            up = await asyncio.open_connection("127.0.0.1", RELAY_PORT)
        except OSError:
            down.close()
            return
        await asyncio.gather(_pipe(_reader, up[1]), _pipe(up[0], down))

    server = await asyncio.start_server(handle, address, TLS_PORT, ssl=ctx)
    async with server:
        await server.serve_forever()


def discovery_address() -> tuple[str, str]:
    """Use real DNS and a private interface, as discovery ignores hosts and forbids loopback."""
    import dns.resolver

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(
            ("8.8.8.8", 53)
        )  # selects the outbound interface; sends no packet
        address = probe.getsockname()[0]
    ip = ipaddress.ip_address(address)
    if not ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
        raise RuntimeError(f"runner has no usable private IPv4 address: {address}")
    domain = f"{address}.sslip.io"
    answers = {
        str(record)
        for record in dns.resolver.resolve(domain, "A", lifetime=5, search=False)
    }
    if answers != {address}:
        raise RuntimeError(f"discovery DNS mismatch for {domain}: {sorted(answers)}")
    return address, domain


def kill_home_processes(home: Path) -> None:
    """End every process whose environment names this throwaway home as USERPROFILE."""
    import psutil

    from kollabor_config import proc_ctl

    for proc in psutil.process_iter(["pid", "environ"]):
        try:
            if proc.info["pid"] != os.getpid() and (proc.info.get("environ") or {}).get(
                "USERPROFILE"
            ) == str(home):
                proc_ctl.kill_tree(proc.info["pid"], proc_ctl.HARD)
        except Exception:
            pass


# ------------------------------------------------------------- the smoke


async def join_networks(
    home_a: Path,
    home_b: Path,
    project_a: Path,
    project_b: Path,
    runtime_channel_a: str = "stable",
    runtime_channel_b: str = "stable",
) -> None:
    """Steps 4-6: win-a attaches, offers a code; win-b enrolls, win-a accepts; win-b joins."""
    sock_a = folder_socket(home_a, project_a, runtime_channel_a)
    print(f"step 4: win-a attaches to {DOMAIN}")
    reply = await rpc(sock_a, "state.hub_connect", {"command": DOMAIN}, timeout=180)
    print(f"connect: {json.dumps(reply)[:400]}")

    async def offered() -> dict | None:
        try:
            result = await cproxy(sock_a, "offer", {"domain": DOMAIN})
        except Exception as exc:  # offer only works once the network is attached: retry
            print(f"offer retry: {type(exc).__name__}: {exc}")
            return None
        return (
            result
            if result.get("status") == "offered"
            else print(f"offer: {json.dumps(result)[:200]}") or None
        )

    code = None
    deadline = time.monotonic() + 180
    while code is None:
        result = await offered()
        if result:
            code = result["code"]
            print(
                f"step 5: offer accepted, code minted (expires {result.get('expires_at', '?')})"
            )
        elif time.monotonic() > deadline:
            raise SystemExit("windows relay halt smoke: win-a never offered a code")
        else:
            await asyncio.sleep(2)

    sock_b = folder_socket(home_b, project_b, runtime_channel_b)
    submitted = await rpc(sock_b, "state.hub_enroll", {"domain": DOMAIN, "code": code})
    receipt = (
        submitted.get("receipt_id") if submitted.get("status") == "pending" else None
    )
    if not receipt:
        raise SystemExit(
            f"win-b enrollment not submitted: {json.dumps(submitted)[:400]}"
        )
    print(f"step 5: win-b submitted the code, receipt {receipt}")

    # the request reaches win-a through the relay, so it shows up a moment after the submit
    snapshot, requests = {}, []
    deadline = time.monotonic() + 60
    while not requests and time.monotonic() < deadline:
        snapshot = await cproxy(sock_a, "snapshot", {})
        requests = snapshot.get("requests") or []
        if not requests:
            await asyncio.sleep(2)
    if not requests:
        raise SystemExit(
            f"win-a sees no pending enrollment: {json.dumps(snapshot)[:400]}"
        )
    enrollment_id = requests[0].get("enrollment_id")
    decided = await cproxy(
        sock_a, "decide", {"enrollment_id": enrollment_id, "decision": "accept"}
    )
    print(
        f"step 5: win-a accepted enrollment {enrollment_id}: {json.dumps(decided)[:200]}"
    )

    deadline = time.monotonic() + 180
    while True:
        status = await rpc(sock_b, "state.hub_enroll_status", {"receipt_id": receipt})
        if status.get("status") == "approved":
            print(f"step 6: win-b joined: {status.get('detail', '')}")
            return
        if status.get("status") != "pending" or time.monotonic() > deadline:
            raise SystemExit(f"win-b never joined: {json.dumps(status)[:400]}")
        await asyncio.sleep(2)


def relay_halt_smoke(
    kollabs: dict[str, str], homes: dict, projects: dict, envs: dict, logs: dict
) -> None:
    """Steps 4-9: join, halt the network from win-a, resume it win-b to win-a's confirmation."""

    def online(name: str) -> bool:
        return status_online(kollabs[name], projects[name], envs[name])

    def channel(name: str) -> str:
        return envs[name].get("KOLLAB_RUNTIME_CHANNEL", "stable")

    def halted(name: str) -> list[Path]:
        return waiter_records(homes[name], channel(name))

    def held(name: str) -> bool:
        from plugins.hub.halt_runtime import read_halt

        root = kollab_state_dir(homes[name], channel(name))
        return bool(read_halt(root).get("scopes"))

    launch_a = start_agent(kollabs["a"], projects["a"], envs["a"], logs["a"])
    print(f"step 4: win-a --detached: exit {launch_a.wait(timeout=60)}")
    wait_until(
        lambda: folder_socket(homes["a"], projects["a"], channel("a")) is not None,
        90,
        "win-a's daemon socket",
        why=lambda: presence_dump(homes["a"], channel("a")),
    )
    encoder_proof("win-a", projects["a"], envs["a"])
    wait_until(lambda: online("a"), 90, "win-a's agent online in `kollab --hub status`")

    print("step 5: win-b --detached (its hub socket carries the enrollment)")
    start_agent(kollabs["b"], projects["b"], envs["b"], logs["b"]).wait(timeout=60)
    wait_until(
        lambda: folder_socket(homes["b"], projects["b"], channel("b")) is not None,
        90,
        "win-b's daemon socket",
        why=lambda: presence_dump(homes["b"], channel("b")),
    )
    encoder_proof("win-b", projects["b"], envs["b"])
    asyncio.run(
        join_networks(
            homes["a"], homes["b"], projects["a"], projects["b"],
            channel("a"), channel("b"),
        )
    )
    wait_until(lambda: online("b"), 90, "win-b's agent online after joining")

    # win-a's roster learns win-b over the relay after the join, not at the moment win-b says "joined"
    members: list = []

    def two_machines() -> bool:
        nonlocal members
        members = asyncio.run(halt_members(homes["a"], projects["a"], channel("a")))
        return isinstance(members, list) and len(members) >= 2

    wait_until(two_machines, 90, "win-a's member list names two machines", why=lambda: json.dumps(members)[:400])
    if not isinstance(members, list) or len(members) < 2:
        raise SystemExit(
            f"the network lists fewer than two machines: {json.dumps(members)[:400]}"
        )
    # rows carry device names, not "win-b": the machine that is not the founder is win-b
    other = next(
        (
            row.get("machine")
            for row in members
            if not row.get("founder") and row.get("machine")
        ),
        None,
    )
    if not other:
        raise SystemExit(
            f"win-a's member list names no win-b machine: {json.dumps(members)[:400]}"
        )
    print(
        f"step 7: naming win-b's machine as bootstrap {other[:12]} (a halt needs two counting machines)"
    )
    confirmed = asyncio.run(
        halt_act(
            homes["a"],
            projects["a"],
            "make_bootstrap",  # the founder names the second counting machine; it cannot confirm its own admittee
            {"confirmed": True, "machine": other},
            channel("a"),
        )
    )
    if confirmed.get("halt_error") or confirmed.get("error"):
        raise SystemExit(f"make_bootstrap refused: {json.dumps(confirmed)[:400]}")
    counted = asyncio.run(halt_members(homes["a"], projects["a"], channel("a")))
    counted_b = any(row.get("machine") == other and row.get("counts") for row in counted)
    assert counted_b, f"win-b still does not count: {json.dumps(counted)[:400]}"

    halted_a = asyncio.run(
        halt_act(
            homes["a"],
            projects["a"],
            "halt",
            {"confirmed": True, "reason": "windows relay smoke"},
            channel("a"),
        )
    )
    print(f"step 7: win-a halted the network: {json.dumps(halted_a)[:200]}")
    if halted_a.get("halt_error") or halted_a.get("error"):
        raise SystemExit(f"the network halt was refused: {json.dumps(halted_a)[:400]}")
    wait_until(
        lambda: held("b"),
        120,
        "win-b recorded the halt received from win-a",
        why=lambda: f"win-a: {halt_diagnostics(homes['a'], projects['a'], channel('a'))}; "
        f"win-b: {halt_diagnostics(homes['b'], projects['b'], channel('b'))}",
    )
    wait_until(
        lambda: not online("a") and not online("b"),
        90,
        "both machines' agents stopped after the halt",
    )
    # Existing agents are stopped; a waiter appears only when a new launch meets a halt.
    for name in ("a", "b"):
        start_agent(kollabs[name], projects[name], envs[name], logs[name]).wait(timeout=60)
        wait_until(lambda: bool(halted(name)), 60, f"win-{name}'s halted launch waiter")
        assert not online(name), f"win-{name}'s launch ran while halted"

    print(
        "step 8: resume proposed from win-b, confirmed by win-a, both through their halt listeners"
    )
    start_listener(kollabs["b"], projects["b"], envs["b"])
    start_listener(kollabs["a"], projects["a"], envs["a"])
    wait_until(
        lambda: (
            kollab_state_dir(homes["b"], channel("b")) / "private" / "halt.sock"
        ).exists(),
        60,
        "win-b's halt listener socket",
    )
    wait_until(
        lambda: (
            kollab_state_dir(homes["a"], channel("a")) / "private" / "halt.sock"
        ).exists(),
        60,
        "win-a's halt listener socket",
    )
    proposal = asyncio.run(
        halt_act(
            homes["b"], projects["b"], "propose_resume", {"confirmed": True}, channel("b")
        )
    )
    print(f"step 8: win-b proposed resume: {json.dumps(proposal)[:200]}")
    order = proposal.get("hash") or ""
    if not order:
        raise SystemExit(
            f"win-b's resume proposal carries no hash: {json.dumps(proposal)[:400]}"
        )

    confirmed = confirm_resume_when_visible(
        homes["a"], projects["a"], order, runtime_channel=channel("a")
    )
    print(f"step 8: win-a confirmed the resume: {json.dumps(confirmed)[:200]}")

    wait_until(
        lambda: online("a") and online("b") and not halted("a") and not halted("b"),
        120,
        "both waiters restarted after the resume",
    )
    print(
        "passed windows relay halt smoke: the network halt stopped both machines and the resume restarted them"
    )


def main() -> int:
    global DOMAIN
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--kollab",
        default=shutil.which("kollab"),
        help="the kollab to smoke (default: on PATH)",
    )
    args = parser.parse_args()
    if os.environ.get("GITHUB_ACTIONS") != "true":
        print(
            "refusing: this smoke halts every kollab of this install on the machine; it runs only on a CI runner"
        )
        return 2
    if os.name != "nt":
        print(
            "refusing: this smoke proves the Windows paths; run it on the windows-smoke workflow"
        )
        return 2
    if not args.kollab:
        print("no kollab on PATH; pass --kollab PATH")
        return 2
    args.kollab = os.path.abspath(args.kollab)
    arm_watchdog(WATCHDOG_SECONDS)
    address, DOMAIN = discovery_address()
    print(f"discovery DNS: {DOMAIN} -> {address}")

    sys.path.insert(0, str(ROOT))
    base = Path(tempfile.mkdtemp(prefix="kollab-relay-smoke-"))
    homes, projects, envs, logs = {}, {}, {}, {}
    for name in ("r", "a", "b"):  # the relay gets its own home, so it owns no network
        home = base / name
        homes[name] = home
        envs[name] = smoke_env(HOME=str(home), USERPROFILE=str(home))
        state_dir = kollab_state_dir(home, envs[name]["KOLLAB_RUNTIME_CHANNEL"])
        state_dir.mkdir(parents=True)
        if name != "r":
            projects[name] = home / f"project-{name}"  # distinct folders: the device name is hostname + folder
            projects[name].mkdir()
            logs[name] = home / "detached.log"

    # A machine-wide halt sweeps every process of its installation. Keep the second
    # home and the relay in different installations so only relay delivery can halt b.
    kollabs = {
        "a": args.kollab,
        "b": isolated_kollab(homes["b"] / "venv"),
        "r": isolated_kollab(homes["r"] / "venv"),
    }
    assert_distinct_installs(kollabs)

    certs = base / "certs"
    make_certs(DOMAIN, certs)  # the relay speaks plain HTTP; discovery dials https only
    for name in (
        "a",
        "b",
    ):  # seed_home.sh's fields, pointed at this throwaway CA and private address
        state_dir = kollab_state_dir(homes[name], envs[name]["KOLLAB_RUNTIME_CHANNEL"])
        (state_dir / "connect-guide-seen").touch()
        (state_dir / "config.json").write_text(
            json.dumps(
                {
                    "application": {"setup_completed": True},
                    "kollabor": {"updates": {"auto_update_enabled": False}},
                    "plugins": {
                        "hub": {
                            "endpoint_tls_ca": str(certs / "ca.pem"),
                            "discovery_private_origins": {
                                f"https://{DOMAIN}": [f"{address}/32"]
                            },
                            "relay_device_name": f"win-{name}",
                        }
                    },
                }
            )
        )

    relay_log = (base / "relay.log").open("wb")
    relay = subprocess.Popen(  # step 2: `kollab relay serve` on a plain loopback port
        [kollabs["r"], "relay", "serve", "--domain", DOMAIN, "--port", str(RELAY_PORT)],
        cwd=base,
        env=envs["r"],
        stdin=subprocess.DEVNULL,
        stdout=relay_log,
        stderr=relay_log,
    )
    front = threading.Thread(target=lambda: asyncio.run(_tls_front(certs, address)), daemon=True)
    try:
        wait_until(relay_port_open, 60, "the relay's plain HTTP port")
        front.start()
        relay_halt_smoke(kollabs, homes, projects, envs, logs)  # steps 4-9
    except BaseException:
        error = sys.exc_info()[1]
        print(f"--- smoke step raised {type(error).__name__}: {error}")
        print(traceback.format_exc())
        for path in [
            *sorted(base.rglob("kollab.log")),
            base / "relay.log",
            *logs.values(),
        ]:
            if path.exists():
                print(f"--- last 200 lines of {path}")
                print("\n".join(path.read_text(errors="replace").splitlines()[-200:]))
        raise
    finally:
        for name in ("a", "b"):  # every home's kollabs, then the homes themselves
            try:
                stop = [kollabs[name], "--hub", "stop", "all"]
                subprocess.run(
                    stop,
                    cwd=projects[name],
                    env=envs[name],
                    capture_output=True,
                    timeout=60,
                )
            except OSError, subprocess.SubprocessError:
                pass
        relay.terminate()
        for name in ("a", "b", "r"):
            kill_home_processes(homes[name])
        shutil.rmtree(base, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
