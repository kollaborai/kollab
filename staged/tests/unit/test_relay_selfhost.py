"""`kollab relay serve --domain`: the relay, the publisher and the key file in one process."""

from __future__ import annotations

import asyncio
import http.client
import json
import os
import re
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import pytest
import pytest_asyncio
from aiohttp.test_utils import TestClient, TestServer

from plugins.hub import relay_selfhost as selfhost
from plugins.hub.dns.discovery import normalize_target, parse_txt, verify_manifest
from plugins.hub.dns.discovery_publish import publish
from plugins.hub.relay_runtime import RuntimeConfigError
from plugins.hub.relay_selfhost import Settings, build_app, build_parser, prepare, publish_once, settings_from

ROOT = Path(__file__).resolve().parents[2]
DOMAIN = "agents.example.com"


def make_settings(tmp_path: Path, domain: str = DOMAIN, **overrides) -> Settings:
    return Settings(
        target=normalize_target(domain, document=False),
        state_dir=tmp_path / "state",
        trusted_proxies=("127.0.0.1", "::1"),
        **overrides,
    )


def parse(*argv: str) -> Settings:
    return settings_from(build_parser().parse_args(list(argv)))


def manifest_of(settings: Settings) -> dict:
    return json.loads(settings.key_file.read_text())


# --- settings, and what the operator is told to do ---------------------------------------------


def test_domain_becomes_origin_txt_and_state_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    settings = parse("--domain", "Agents.Example.COM")
    assert settings.origin == "https://agents.example.com"
    assert settings.state_dir == tmp_path / ".kollab" / "relay" / "agents.example.com"
    assert (settings.bind, settings.port) == ("127.0.0.1", 9078)
    assert settings.trusted_proxies == ("127.0.0.1", "::1")
    assert parse("--domain", "localhost:9443").state_dir.name == "localhost-9443"


def test_the_printed_txt_record_is_one_the_client_accepts(tmp_path):
    settings = make_settings(tmp_path)
    hint = parse_txt([(selfhost.txt_value(settings).encode(),)])
    assert hint == {"v": "aid1", "u": normalize_target(DOMAIN).url}
    assert hint["u"] == "https://agents.example.com/.well-known/agent-keys.json"


@pytest.mark.parametrize(
    "argv",
    [
        ["--domain", "127.0.0.1"],
        ["--domain", "https://agents.example.com/relay"],
        ["--domain", "agents.example.com", "--bind", "localhost"],
        ["--domain", "agents.example.com", "--port", "0"],
        ["--domain", "agents.example.com", "--max-connections-per-room", "1000"],
        ["--domain", "agents.example.com", "--trusted-proxy", "proxy"],
    ],
)
def test_bad_settings_are_refused_before_anything_is_created(argv, capsys):
    with pytest.raises(SystemExit) as exit_info:
        selfhost.main(argv)
    assert exit_info.value.code == 2
    assert "kollab relay serve: error" in capsys.readouterr().err


def test_flags_recreate_the_same_settings(tmp_path):
    settings = parse(
        "--domain", "agents.example.com:8443", "--state-dir", str(tmp_path / "s"), "--bind", "10.0.0.5",
        "--port", "9100", "--trusted-proxy", "10.0.0.1", "--max-connections-per-source", "200",
    )  # fmt: skip
    assert parse(*selfhost.flags(settings)) == settings
    # Defaults stay out of the command the operator is shown; a non-default state dir does not.
    assert selfhost.flags(parse("--domain", DOMAIN)) == ["--domain", DOMAIN]
    assert selfhost.flags(make_settings(tmp_path)) == ["--domain", DOMAIN, "--state-dir", str(tmp_path / "state")]


SOCKET = "/run/kollab-relay/agents.sock"


def test_unix_socket_settings_replace_the_tcp_listener_and_round_trip(tmp_path):
    settings = parse(
        "--domain", DOMAIN, "--state-dir", str(tmp_path / "s"),
        "--unix-socket", SOCKET, "--unix-socket-group", "www-data",
    )  # fmt: skip
    assert settings.unix_socket == Path(SOCKET) and settings.unix_socket_group == "www-data"
    assert settings.trusted_proxies == () and settings.upstream == f"unix:{SOCKET}"
    flags = selfhost.flags(settings)
    assert flags[-4:] == ["--unix-socket", SOCKET, "--unix-socket-group", "www-data"]
    assert "--bind" not in flags and "--port" not in flags and "--trusted-proxy" not in flags
    assert parse(*flags) == settings
    assert parse("--domain", DOMAIN, "--unix-socket", SOCKET).unix_socket_group is None


@pytest.mark.parametrize(
    "argv",
    [
        ["--unix-socket", "relay.sock"],
        ["--unix-socket", "/run/" + "x" * 120],
        ["--unix-socket", SOCKET, "--port", "9100"],
        ["--unix-socket", SOCKET, "--bind", "10.0.0.5"],
        ["--unix-socket", SOCKET, "--trusted-proxy", "10.0.0.1"],
        ["--unix-socket-group", "www-data"],
    ],
)
def test_bad_unix_socket_settings_are_refused_before_anything_is_created(argv, capsys):
    with pytest.raises(SystemExit) as exit_info:
        selfhost.main(["--domain", DOMAIN, *argv])
    assert exit_info.value.code == 2
    assert "kollab relay serve: error" in capsys.readouterr().err


def test_every_printed_config_reaches_the_relay_over_the_socket(tmp_path):
    settings = make_settings(tmp_path, unix_socket=Path(SOCKET), unix_socket_group="www-data")
    assert selfhost.nginx_config(settings).count(f"proxy_pass http://unix:{SOCKET};") == 6
    assert f"reverse_proxy unix/{SOCKET} {{" in selfhost.caddy_config(settings)
    unit = selfhost.systemd_unit(settings)
    # The unit makes the directory (0755: the proxy must traverse it; the socket file's 0660 is the lock)
    # and puts the service in the proxy's group so it may hand the socket to it.
    assert "RuntimeDirectory=kollab-relay\nRuntimeDirectoryMode=0755\nSupplementaryGroups=www-data" in unit
    exec_line = next(line for line in unit.splitlines() if line.startswith("ExecStart="))
    assert f"--unix-socket {SOCKET} --unix-socket-group www-data" in exec_line and "--port" not in exec_line
    text = selfhost.setup_text(settings, created=False)
    assert f"listen   {SOCKET}" in text and "this user and group www-data can connect" in text
    assert f"forward only these routes to unix:{SOCKET}" in text
    assert "LimitNOFILE=65536" in unit


def test_a_socket_outside_run_is_made_writable_for_the_unit_and_a_tcp_unit_has_no_socket_lines(tmp_path):
    unit = selfhost.systemd_unit(make_settings(tmp_path, unix_socket=Path("/srv/kollab/agents.sock")))
    assert "ReadWritePaths=/srv/kollab\n" in unit and "RuntimeDirectory" not in unit
    assert "SupplementaryGroups" not in unit  # no group named: the socket is 0600, this user only
    tcp = selfhost.systemd_unit(make_settings(tmp_path))
    assert "RuntimeDirectory" not in tcp and "SupplementaryGroups" not in tcp and "unix" not in tcp.lower()


def test_the_tcp_listener_warns_that_any_local_process_can_send_x_real_ip(tmp_path):
    text = selfhost.setup_text(make_settings(tmp_path), created=False)
    assert "X-Real-IP trusted from 127.0.0.1 ::1" in text and "--unix-socket" in text
    remote = selfhost.setup_text(parse("--domain", DOMAIN, "--bind", "10.0.0.5"), created=False)
    assert "--unix-socket" not in remote  # a proxy on another host cannot use one, and trusts no address by default


def test_a_non_loopback_bind_trusts_no_proxy_until_told():
    assert parse("--domain", DOMAIN, "--bind", "10.0.0.5").trusted_proxies == ()
    told = parse("--domain", DOMAIN, "--bind", "10.0.0.5", "--trusted-proxy", "10.0.0.1")
    assert told.trusted_proxies == ("10.0.0.1",)


def test_setup_text_says_exactly_what_is_left(tmp_path):
    settings = make_settings(tmp_path, port=9100)
    text = selfhost.setup_text(settings, created=True)
    assert f'_agent.{DOMAIN}  TXT  "v=aid1;u=https://{DOMAIN}/.well-known/agent-keys.json"' in text
    for method, path, _ in selfhost.ROUTES:
        assert f"{method} " in text and path in text
    assert "forward only these routes to 127.0.0.1:9100" in text
    assert f"--domain {DOMAIN}" in text and "--print nginx" in text and "--print systemd" in text
    assert "new signing key created" in text and str(settings.state_dir) in text
    assert "signing key loaded" in selfhost.setup_text(settings, created=False)
    assert f"/connect {DOMAIN}" in text


def test_proxy_upstream_is_a_connectable_address(tmp_path):
    assert make_settings(tmp_path).upstream == "127.0.0.1:9078"
    assert make_settings(tmp_path, bind="0.0.0.0").upstream == "127.0.0.1:9078"
    assert make_settings(tmp_path, bind="::1").upstream == "[::1]:9078"
    assert make_settings(tmp_path, bind="::").upstream == "[::1]:9078"


def zone_line(config: str) -> str:
    """The commented-out http-level directive, as the operator pastes it."""
    commented = (line for line in config.splitlines() if line.startswith("#") and "limit_conn_zone" in line)
    return next(commented).lstrip("# ").strip()


def locations(config: str) -> list[str]:
    return [line.split()[-2] for line in config.splitlines() if line.startswith("location ")]


def test_nginx_forwards_only_agent_and_phone_route_families(tmp_path):
    config = selfhost.nginx_config(make_settings(tmp_path))
    assert locations(config) == [
        "/.well-known/agent-keys.json",
        "/relay/v1/health",
        "/relay/v1/ws",
        "/relay/v1/enrollment/",
        "/relay/v1/phone/ws",
        "/relay/v1/phone/",
    ]
    assert config.count("proxy_pass http://127.0.0.1:9078;") == 6
    assert config.count("limit_except POST") == 1
    assert config.count("proxy_set_header X-Real-IP $remote_addr;") == 4
    assert 'proxy_set_header Connection "upgrade";' in config
    assert "\nlocation / " not in config


def test_nginx_caps_connections_per_address_on_the_websocket_only(tmp_path):
    config = selfhost.nginx_config(make_settings(tmp_path))
    assert config.count("limit_conn ") == 2
    websocket = config.split("location = /relay/v1/ws {")[1].split("\n}")[0]
    assert "limit_conn kollab_agents_example_com 64;" in websocket  # the relay's own per-address cap
    phone_socket = config.split("location = /relay/v1/phone/ws {")[1].split("\n}")[0]
    assert "limit_conn kollab_agents_example_com 64;" in phone_socket
    phone_assets = config.split("location /relay/v1/phone/ {")[1].split("\n}")[0]
    assert "limit_conn " not in phone_assets
    # The zone is http-level, so in a paste meant for a server block it is a comment that says where it goes.
    assert zone_line(config) == "limit_conn_zone $binary_remote_addr zone=kollab_agents_example_com:10m;"
    assert not [line for line in config.splitlines() if line.startswith("limit_conn_zone")]
    wider = selfhost.nginx_config(make_settings(tmp_path, max_per_source=200))
    assert "limit_conn kollab_agents_example_com 200;" in wider
    other = selfhost.nginx_config(make_settings(tmp_path, domain="other.example.org"))
    assert "zone=kollab_other_example_org:10m" in other  # two relays on one nginx do not redeclare a zone


def nginx_t(tmp_path: Path, config: str, *, zone: bool) -> subprocess.CompletedProcess:
    """`nginx -t` on the printed snippet inside a server block, with the zone line in http when asked."""
    snippet = tmp_path / "snippet.conf"
    snippet.write_text(config)
    temp = "access_log off;\n" + "".join(
        f"{name}_temp_path {tmp_path}/{name};\n" for name in ("client_body", "proxy", "fastcgi", "uwsgi", "scgi")
    )
    conf = tmp_path / "nginx.conf"
    conf.write_text(
        f"error_log stderr;\npid {tmp_path}/nginx.pid;\nevents {{}}\n"
        f"http {{\n{temp}{zone_line(config) if zone else ''}\n"
        f"server {{ listen 127.0.0.1:18443; server_name {DOMAIN}; include {snippet}; }}\n}}\n"
    )
    return subprocess.run(
        ["nginx", "-t", "-c", str(conf), "-p", f"{tmp_path}/"], capture_output=True, text=True, check=False
    )


@pytest.mark.skipif(shutil.which("nginx") is None, reason="nginx is not installed")
@pytest.mark.parametrize("unix", [False, True])
def test_the_nginx_snippet_passes_nginx_t(unix, tmp_path):
    overrides = {"unix_socket": Path("/run/kollab-relay/relay.sock")} if unix else {}
    config = selfhost.nginx_config(make_settings(tmp_path, **overrides))
    result = nginx_t(tmp_path, config, zone=True)
    assert result.returncode == 0, result.stderr
    missing = nginx_t(tmp_path, config, zone=False)  # skipping step 1 fails loudly, naming the zone
    assert missing.returncode != 0 and "kollab_agents_example_com" in missing.stderr


def test_caddy_forwards_the_same_four_routes(tmp_path):
    config = selfhost.caddy_config(make_settings(tmp_path, bind="::1"))
    matcher = next(line for line in config.splitlines() if line.strip().startswith("@kollab path"))
    assert matcher.split()[2:] == [path for _, path, _ in selfhost.ROUTES]
    assert "reverse_proxy [::1]:9078" in config and "header_up X-Real-IP {remote_host}" in config
    assert f"{DOMAIN} {{" in config.splitlines() and "respond 404" in config
    # Caddy has no limit_conn, and the output says so rather than implying a cap it does not enforce.
    assert "no per-address connection limit" in config and "cap of 64 open connections" in config


def test_systemd_unit_runs_this_state_dir_so_the_identity_survives(tmp_path, monkeypatch):
    monkeypatch.setattr(selfhost.getpass, "getuser", lambda: "ops")
    settings = make_settings(tmp_path, port=9100, max_per_source=200)
    unit = selfhost.systemd_unit(settings)
    exec_line = next(line for line in unit.splitlines() if line.startswith("ExecStart="))
    assert exec_line == (
        f"ExecStart={sys.executable} -m kollabor_cli_main relay serve --domain {DOMAIN} "
        f"--state-dir {tmp_path / 'state'} --port 9100 --max-connections-per-source 200"
    )
    assert "User=ops" in unit and f"ReadWritePaths={tmp_path / 'state'}" in unit
    assert "--print" not in exec_line and "Restart=on-failure" in unit
    assert f"kollab-relay-{DOMAIN}.service" in unit
    # A default state dir is spelled out, never left to the service user's own home.
    target = normalize_target(DOMAIN, document=False)
    default = Settings(target=target, state_dir=selfhost.default_state_dir(target))
    assert f"--state-dir {default.state_dir}" in selfhost.systemd_unit(default)


@pytest.mark.parametrize("kind", ["nginx", "caddy", "systemd"])
def test_print_writes_the_config_and_creates_no_state(kind, tmp_path, capsys):
    state = tmp_path / "state"
    assert selfhost.main(["--domain", DOMAIN, "--state-dir", str(state), "--print", kind]) == 0
    assert DOMAIN in capsys.readouterr().out
    assert not state.exists()


def test_install_needs_systemd_and_touches_nothing_without_it(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("kollabor.service.has_systemd", lambda: False)
    state = tmp_path / "state"
    assert selfhost.main(["--domain", DOMAIN, "--state-dir", str(state), "--install"]) == 1
    assert "--install needs systemd" in capsys.readouterr().err
    assert not state.exists()


def test_install_makes_the_state_dir_then_installs_the_printed_unit(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("kollabor.service.has_systemd", lambda: True)
    installed = []
    monkeypatch.setattr("kollabor.service.install_systemd", lambda name, unit: installed.append((name, unit)))
    state = tmp_path / "state"
    assert selfhost.main(["--domain", DOMAIN, "--state-dir", str(state), "--install"]) == 0
    # The unit may write only the state directory, so its key exists before systemd starts it.
    assert (state / "service.key").exists()
    settings = settings_from(build_parser().parse_args(["--domain", DOMAIN, "--state-dir", str(state)]))
    assert installed == [(f"kollab-relay-{DOMAIN}", selfhost.systemd_unit(settings))]
    assert f"installed kollab-relay-{DOMAIN}" in capsys.readouterr().out


def test_uninstall_removes_the_unit(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("kollabor.service.has_systemd", lambda: True)
    monkeypatch.setattr("kollabor.service.uninstall_systemd", lambda name: name == f"kollab-relay-{DOMAIN}")
    assert selfhost.main(["--domain", DOMAIN, "--state-dir", str(tmp_path / "state"), "--uninstall"]) == 0
    assert f"removed kollab-relay-{DOMAIN}" in capsys.readouterr().out


def test_install_and_print_are_one_or_the_other(tmp_path):
    with pytest.raises(SystemExit):
        selfhost.main(["--domain", DOMAIN, "--print", "systemd", "--install"])


# --- keys and state ------------------------------------------------------------------------------


def test_first_run_creates_private_keys_and_a_restart_reuses_them(tmp_path):
    settings = make_settings(tmp_path)
    lock, created = prepare(settings)
    os.close(lock)
    first = manifest_of(settings)
    assert created is True
    assert (settings.state_dir.stat().st_mode & 0o777) == 0o700
    assert ((settings.state_dir / "service.key").stat().st_mode & 0o777) == 0o600
    assert first["discovery"]["roles"] == []  # identity only until the relay listens

    lock, created = prepare(settings)  # the restart
    os.close(lock)
    second = manifest_of(settings)
    assert created is False
    assert second["coordinator"]["public_key"] == first["coordinator"]["public_key"]
    assert second["revision"] > first["revision"]
    verify_manifest(second, settings.target)


def test_a_second_process_on_one_state_directory_is_refused(tmp_path):
    settings = make_settings(tmp_path)
    lock, _ = prepare(settings)
    try:
        with pytest.raises(RuntimeConfigError, match="already served"):
            prepare(settings)
    finally:
        os.close(lock)
    lock, _ = prepare(settings)  # released with the first process
    os.close(lock)


def test_a_state_directory_others_can_read_is_refused_with_its_path(tmp_path):
    settings = make_settings(tmp_path)
    settings.state_dir.mkdir()
    settings.state_dir.chmod(0o755)
    with pytest.raises(RuntimeConfigError, match=re.escape(str(settings.state_dir))):
        prepare(settings)
    assert not (settings.state_dir / "service.key").exists()


def test_the_standalone_publishers_state_directory_is_adopted_as_is(tmp_path):
    """A directory that runs the standalone publisher today keeps its key and revision history."""
    settings = make_settings(tmp_path)
    old = publish(settings.origin, settings.state_dir, tmp_path / "old-public" / "agent-keys.json")
    lock, created = prepare(settings)
    os.close(lock)
    adopted = manifest_of(settings)
    assert created is False
    assert adopted["coordinator"]["public_key"] == old["coordinator"]["public_key"]
    assert adopted["revision"] == old["revision"] + 1


def test_a_state_directory_of_another_domain_is_refused_and_leaves_no_lock_behind(tmp_path):
    settings = make_settings(tmp_path)
    lock, _ = prepare(settings)
    os.close(lock)
    other = make_settings(tmp_path, domain="other.example.com")
    with pytest.raises(ValueError, match="another origin"):
        prepare(other)
    lock, created = prepare(settings)  # the failed start released its lock
    os.close(lock)
    assert created is False


def test_a_lost_key_is_never_replaced(tmp_path):
    settings = make_settings(tmp_path)
    lock, _ = prepare(settings)
    os.close(lock)
    (settings.state_dir / "service.key").unlink()
    with pytest.raises(ValueError, match="key is missing"):
        prepare(settings)


# --- one process: relay + publisher + key file ----------------------------------------------------


@pytest_asyncio.fixture
async def running(tmp_path):
    settings = make_settings(tmp_path)
    lock, _ = prepare(settings)
    app = build_app(settings)
    client = TestClient(TestServer(app))
    await client.start_server()
    try:
        yield settings, app, client
    finally:
        await client.close()
        os.close(lock)


@pytest.mark.asyncio
async def test_the_key_file_and_the_relay_answer_on_one_port(running):
    settings, app, client = running
    payload = await publish_once(app)

    response = await client.get("/.well-known/agent-keys.json")
    body = await response.read()
    assert response.status == 200
    assert response.content_type == "application/json"
    assert response.headers["Cache-Control"] == "no-store"
    assert body == settings.key_file.read_bytes()
    assert json.loads(body) == payload
    result = verify_manifest(json.loads(body), settings.target)
    assert result.manifest["endpoints"]["control"] == f"https://{DOMAIN}/relay/v1"
    assert result.manifest["discovery"]["roles"] == ["rendezvous", "relay"]
    assert (await client.get("/.well-known/agent-keys")).status == 200  # the documented alias

    health = await client.get("/relay/v1/health")
    assert health.status == 200
    assert (await health.json())["origin"] == f"https://{DOMAIN}"
    assert (await client.post("/relay/v1/enrollment/lookup", json={})).status == 400  # served, and strict
    assert (await client.post("/relay/v1/contact/lookup", json={})).status == 404  # knocks ride the websocket


@pytest.mark.asyncio
async def test_the_key_file_is_unavailable_until_it_is_published(tmp_path):
    settings = make_settings(tmp_path)
    settings.state_dir.mkdir(mode=0o700)
    client = TestClient(TestServer(build_app(settings)))
    await client.start_server()
    try:
        assert (await client.get("/.well-known/agent-keys.json")).status == 503
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_the_document_names_the_relay_only_while_it_is_ready(running):
    settings, app, _ = running
    state = app["relay_state"]
    assert (await publish_once(app))["discovery"]["roles"] == ["rendezvous", "relay"]
    state.ready = False
    down = await publish_once(app)
    assert down["discovery"]["roles"] == [] and "control" not in down["endpoints"]
    state.ready, state.shutting_down = True, True
    assert (await publish_once(app))["discovery"]["roles"] == []
    state.shutting_down = False
    assert (await publish_once(app))["discovery"]["roles"] == ["rendezvous", "relay"]
    verify_manifest(manifest_of(settings), settings.target)


@pytest.mark.asyncio
async def test_a_restarted_process_serves_the_same_identity(tmp_path):
    settings = make_settings(tmp_path)
    keys, revisions = [], []
    for _ in range(2):
        lock, _ = prepare(settings)
        app = build_app(settings)
        client = TestClient(TestServer(app))
        await client.start_server()
        try:
            await publish_once(app)
            served = await (await client.get("/.well-known/agent-keys.json")).json()
            verify_manifest(served, settings.target)
            keys.append(served["coordinator"]["public_key"])
            revisions.append(served["revision"])
        finally:
            await client.close()
            os.close(lock)
    assert keys[0] == keys[1] and revisions[1] > revisions[0]


@pytest.mark.asyncio
async def test_renewals_follow_the_relay_and_survive_a_failed_write(running, monkeypatch, capsys):
    _, app, _ = running
    monkeypatch.setattr(selfhost, "PUBLISH_SECONDS", 0.01)
    state, real_publish, calls = app["relay_state"], selfhost.publish, []

    def flaky(*args, **kwargs):
        calls.append(kwargs.get("relay_control"))
        if len(calls) == 2:
            raise OSError("disk full")
        return real_publish(*args, **kwargs)

    monkeypatch.setattr(selfhost, "publish", flaky)
    printed = []

    async def wait_for(text):
        # Each phase waits for its own line: a loaded runner can take longer
        # than a fixed window to reach the next renewal (#385).
        for _ in range(200):
            printed.append(capsys.readouterr().out)
            if text in "".join(printed):
                return
            await asyncio.sleep(0.05)
        raise AssertionError(f"never printed {text!r}: {''.join(printed)!r}")

    task = asyncio.create_task(selfhost.keep_published(app, True))
    try:
        await wait_for("disk full")
        state.ready = False
        await wait_for("relay not ready: key file is identity only")
        state.ready = True
        await wait_for("relay ready again")
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    out = "".join(printed) + capsys.readouterr().out
    assert "publishing failed" in out and "disk full" in out
    assert "relay not ready: key file is identity only" in out
    assert "relay ready again" in out
    assert None in calls and f"https://{DOMAIN}/relay/v1" in calls


# --- the real entry point ---------------------------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _read_until(process: subprocess.Popen, marker: str, timeout: float = 30) -> str:
    """Read the child's output without buffering ahead of select, until the marker shows."""
    deadline, seen = time.monotonic() + timeout, b""
    while time.monotonic() < deadline and marker.encode() not in seen:
        if select.select([process.stdout], [], [], 0.5)[0]:
            chunk = os.read(process.stdout.fileno(), 4096)
            if not chunk:
                break
            seen += chunk
    assert marker.encode() in seen, f"never saw {marker!r}; output so far:\n{seen.decode(errors='replace')}"
    return seen.decode(errors="replace")


@pytest.mark.usefixtures("no_unclosed_resources")
def test_the_real_command_serves_and_a_restart_keeps_the_identity(tmp_path):
    """`python kollabor_cli_main.py relay serve` on a throwaway HOME, a loopback domain and free ports."""
    domain, port = f"localhost:{_free_port()}", _free_port()
    env = {**os.environ, "HOME": str(tmp_path), "KOLLAB_NO_KEYRING": "1", "PYTHONUNBUFFERED": "1"}
    command = [sys.executable, "kollabor_cli_main.py", "relay", "serve", "--domain", domain, "--port", str(port)]
    keys = []
    for run in range(2):
        process = subprocess.Popen(
            command, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0
        )
        try:
            banner = _read_until(process, "ready: relay up")
            assert f'_agent.localhost  TXT  "v=aid1;u=https://{domain}/.well-known/agent-keys.json"' in banner
            assert ("new signing key created" if run == 0 else "signing key loaded") in banner
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/.well-known/agent-keys.json", timeout=5) as reply:
                served = json.loads(reply.read())
            verify_manifest(served, normalize_target(domain))
            keys.append(served["coordinator"]["public_key"])
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/relay/v1/health", timeout=5) as reply:
                assert json.loads(reply.read())["status"] == "ok"
        finally:
            try:
                process.send_signal(signal.SIGTERM)
                assert process.wait(timeout=30) == 0
            finally:
                if process.stdout is not None:
                    process.stdout.close()
        assert process.stdout is not None and process.stdout.closed
    assert keys[0] == keys[1]
    assert (
        tmp_path
        / ".kollab-dev"
        / ".kollab"
        / "relay"
        / domain.replace(":", "-")
        / "service.key"
    ).exists()


@pytest.mark.usefixtures("no_unclosed_resources")
def test_stopping_the_command_takes_the_relay_out_of_the_key_file(tmp_path, monkeypatch):
    domain, port = f"localhost:{_free_port()}", _free_port()
    dev_home = tmp_path / ".kollab-dev"
    monkeypatch.setenv("HOME", str(dev_home))
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "dev")
    monkeypatch.setenv("KOLLAB_RUNTIME_ORIGINAL_HOME", str(tmp_path))
    key_file = parse("--domain", domain, "--port", str(port)).key_file
    env = {
        **os.environ,
        "HOME": str(dev_home),
        "KOLLAB_NO_KEYRING": "1",
        "PYTHONUNBUFFERED": "1",
    }
    command = [sys.executable, "kollabor_cli_main.py", "relay", "serve", "--domain", domain, "--port", str(port)]
    process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
    try:
        _read_until(process, "ready: relay up")
        assert json.loads(key_file.read_text())["discovery"]["roles"] == ["rendezvous", "relay"]
    finally:
        try:
            process.send_signal(signal.SIGTERM)
            assert process.wait(timeout=30) == 0
        finally:
            if process.stdout is not None:
                process.stdout.close()
    assert process.stdout is not None and process.stdout.closed
    stopped = json.loads(key_file.read_text())
    assert stopped["discovery"]["roles"] == [] and "control" not in stopped["endpoints"]
    verify_manifest(stopped, normalize_target(domain))


def test_the_command_refuses_to_start_on_a_port_in_use(tmp_path):
    env = {**os.environ, "HOME": str(tmp_path), "KOLLAB_NO_KEYRING": "1"}
    command = [sys.executable, "kollabor_cli_main.py", "relay", "serve", "--domain", "localhost:9443"]
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        result = subprocess.run(
            [*command, "--port", str(taken.getsockname()[1])],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=60, check=False,
        )  # fmt: skip
    assert result.returncode == 1
    assert "cannot listen" in result.stderr and "Traceback" not in result.stderr
    assert "still to do" not in result.stdout  # no instructions for a server that is not up


def test_serve_dispatches_to_the_directory_and_origin_keeps_the_bare_worker():
    script = """
import sys
import plugins.hub.relay_selfhost as directory
import plugins.hub.relay_service as worker
directory.main = lambda argv: print("directory", argv) or 0
worker.main = lambda argv: print("worker", argv) or 0
import kollabor_cli_main
for argv in (["--domain", "a.example"], ["--origin", "https://a.example"], ["--origin=https://a.example"]):
    sys.argv = ["kollab", "relay", "serve", *argv]
    kollabor_cli_main.cli_main()
"""
    result = subprocess.run([sys.executable, "-c", script], cwd=ROOT, capture_output=True, text=True, check=True)
    assert result.stdout.splitlines() == [
        "directory ['--domain', 'a.example']",
        "worker ['--origin', 'https://a.example']",
        "worker ['--origin=https://a.example']",
    ]


class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, path: str):
        super().__init__("localhost", timeout=5)
        self._path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(5)
        self.sock.connect(self._path)


@pytest.mark.usefixtures("no_unclosed_resources")
def test_the_real_command_listens_on_its_socket_only_and_removes_it_on_stop(tmp_path):
    """Owner-only socket, served over it, no TCP port, and nothing left behind."""
    domain, directory = f"localhost:{_free_port()}", Path(tempfile.mkdtemp(prefix="kr-", dir="/tmp"))
    directory.chmod(0o755)
    path = directory / "relay.sock"
    env = {**os.environ, "HOME": str(tmp_path), "KOLLAB_NO_KEYRING": "1", "PYTHONUNBUFFERED": "1"}
    command = [sys.executable, "kollabor_cli_main.py", "relay", "serve", "--domain", domain, "--unix-socket", str(path)]
    process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
    try:
        banner = _read_until(process, "ready: relay up")
        assert f"listen   {path}" in banner and "this user only can connect" in banner
        assert (path.stat().st_mode & 0o777) == 0o600
        connection = UnixHTTPConnection(str(path))
        try:
            connection.request("GET", "/relay/v1/health")
            reply = connection.getresponse()
            assert reply.status == 200 and json.loads(reply.read())["status"] == "ok"
            connection.request("GET", "/.well-known/agent-keys.json")
            keys = connection.getresponse()
            assert keys.status == 200
            keys.read()
        finally:
            connection.close()
        assert connection.sock is None
    finally:
        try:
            process.send_signal(signal.SIGTERM)
            assert process.wait(timeout=30) == 0
        finally:
            if process.stdout is not None:
                process.stdout.close()
    try:
        assert not path.exists()
    finally:
        shutil.rmtree(directory, ignore_errors=True)
