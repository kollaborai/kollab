"""ui_stack: boot one worktree's web UI on a throwaway stack, so a UI review can look at it (#3160).

  ui_stack.py up   --wt <worktree> --dir <outdir> [--python <py>]   build dist, start engine + web UI, print the URL
  ui_stack.py down --dir <outdir>                                   stop what `up` started

Isolation: its own HOME (never ~/.kollab), its own random ports (never 7433, 8080 or the dev server
ports), KOLLAB_HUB_SOLO=1, BROWSER=true, KOLLAB_WEBUI_HOSTS unset, PYTHONSAFEPATH=1 so the worktree code is what runs,
and the dist is built from the worktree (a stale bundle lies). The URL is written to <outdir>/stack.json.
The build, the engine, the web UI and the demo session run inside sandbox-exec (macOS) or bubblewrap (Linux; `up`
refuses to run without it). Of your home folder they see the worktree, <outdir>, Python, Node and the frontend packages,
and nothing else (#3200); `places` has the list. It limits files only. Code in the worktree still runs as you, with the
network and with the programs that listen on this computer, such as Docker, tmux or a desktop session, so a worktree
that means harm still needs a computer or container of its own.
The stack has a hub folder of its own, and the shared ones are hidden.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

# The engine lists every agent presence under /tmp/kollabor-hub, unless KOLLAB_HUB_SOCKET_ROOT names another folder.
# Stack processes may not LIST that folder either, or real agent names could show in the sidebar of a public
# screenshot. Only the listing is denied: a stat is not, and the hub's own startup runs mkdir(exist_ok=True) on it.
HUB_ROOT = "/private/tmp/kollabor-hub"  # /tmp is a symlink; sandbox rules match the real path
FORBIDDEN = {7433, 8080, 7434, 8081, 5173}
FRONTEND = "packages/kollabor-webui/frontend"
STAMPED = f"{FRONTEND}/package.json"
PROC = Path("/proc")
READY_SECONDS = 300  # a slow or busy computer needs more than a minute (#3586)


def real_homes():
    """The folders to hide. HOME may name a scratch folder (a review chain sets one), so the account's own one counts
    as well."""
    import pwd

    found = {Path.home().resolve(), Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()}
    return sorted(folder for folder in found if folder.is_dir())


def frontend_packages(wt):
    """The folder that `node_modules` links to, or None when the packages are in the worktree itself. Only the person
    who set up the worktree may choose a folder outside of it: a link that git tracks came with the code."""
    frontend = wt / FRONTEND
    link = frontend / "node_modules"
    if frontend.resolve() != frontend:
        raise SystemExit(f"{FRONTEND} is behind a link that came with the code; the stack does not follow it")
    if not link.is_symlink():
        return None
    asked = subprocess.run(["git", "ls-files", "--error-unmatch", "--", str(link)], cwd=wt, capture_output=True,
                           text=True, timeout=60)
    if asked.returncode != 1:  # 0: tracked. Anything else: git could not tell.
        raise SystemExit(f"{FRONTEND}/node_modules is a link that came with the code; the stack does not follow it")
    target = link.resolve()
    if target.name != "node_modules" or not target.is_dir():
        raise SystemExit(f"{FRONTEND}/node_modules does not lead to a folder named node_modules")
    return target


def places(wt, d, python, node):
    """[(folder, may be written)]: all that the stack sees under the real home. Decided before any code of the
    worktree runs, and never by something that came with it. The git folder is read-only: a hook or a setting that the
    stack left there would run later, outside of the limits."""
    # The last one is the program that a virtual environment links to. Its folder is often a link as well (3.14 to
    # 3.14.7), and bubblewrap hides that link too, so this one place keeps its name.
    ask = "import sys; print(sys.prefix, sys.base_prefix, sys._base_executable, sep='\\n')"
    asked = subprocess.run([python, "-I", "-c", ask], cwd="/", capture_output=True, text=True, timeout=60)
    if asked.returncode:
        raise SystemExit(f"{python} does not start: {asked.stderr.strip()[-300:] or 'no error text'}")
    git = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=wt,
                         capture_output=True, text=True, timeout=60)
    if git.returncode:
        raise SystemExit(f"{wt} has no git folder: {git.stderr.strip()[-300:]}")
    prefix, base_prefix, base_python = asked.stdout.splitlines()
    homes = real_homes()
    base_python_path = Path(base_python)
    base_folder = base_python_path.parent.parent
    if base_folder.resolve() in homes:
        base_folder = base_python_path.parent
    aliases = set()
    executable = Path(python).absolute()
    while True:
        aliases.update(parent for parent in executable.parents if parent.is_symlink())
        if not executable.is_symlink():
            break
        target = Path(os.readlink(executable))
        executable = target if target.is_absolute() else executable.parent / target
    readable = [prefix, base_prefix, node, git.stdout.strip(), wt / ".git", frontend_packages(wt), __file__,
                Path(python).absolute().parent, Path(python).resolve().parent,
                *(os.environ.get(name) for name in CERTIFICATES)]
    found = {Path(path).resolve(): False for path in readable if path and Path(path).exists()}
    found.update({path: False for path in aliases if path.exists()})
    found[base_folder.resolve()] = False
    temp = Path(os.environ.get("TMPDIR") or "/tmp").resolve()
    found |= {wt: True, d: True} | {temp: True for home in homes if temp.is_relative_to(home)}
    for home in homes:
        for folder in [folder for folder in found if home.is_relative_to(folder)]:
            if found[folder] or folder == home:
                raise SystemExit(f"the stack needs {folder}, which holds the home folder {home} that it must not see")
            del found[folder]  # such as / for /bin/python3: all but the home folder is visible anyway
    return sorted(found.items())  # a folder comes before the folders in it, whose own rule then wins


def sandbox_cmd(root=HUB_ROOT, homes=(), places=()):
    uid = getattr(os, "getuid", lambda: 1000)()
    roots = (root, f"{root}-dev", f"{root}-{uid}", f"{root}-dev-{uid}")
    rules = "".join(f"(deny file-read-data file-write* (subpath {json.dumps(str(home))}))" for home in homes)
    for path, writable in places:  # a later rule wins
        rules += f"(allow file-read-data (subpath {json.dumps(str(path))}))"
        rules += f"({'allow' if writable else 'deny'} file-write* (subpath {json.dumps(str(path))}))"
    rules += "".join(f'(deny file-read-data (literal "{path}"))' for path in roots)
    return ["/usr/bin/sandbox-exec", "-p", f"(version 1)(allow default){rules}"]


def hub_dir(d):
    """The stack's private hub folder, outside <d>: agents open sockets in it, and the review chain copies <d> for its
    reviewer, which fails on a socket. macOS agents get this path itself, and a socket's path has room for 104
    characters there, so it is no longer than the shared folder's."""
    name = f"ui-{hashlib.sha256(str(Path(d).resolve()).encode()).hexdigest()[:12]}"
    return Path("/tmp") / name if sys.platform == "darwin" else Path.home() / ".rv" / name


def private_hub_cmd(d, homes=(), places=(), pass_fds=None):
    """Linux: give the stack its own empty hub folders. The real ones hold live agents, which a stack that can log in
    would list and could message. Engine and web share hub_dir(d), and the daemons they start inherit the mounts."""
    if not shutil.which("bwrap"):
        raise SystemExit("bwrap is missing: the stack would show this computer's real agents; install bubblewrap")
    probe = subprocess.run(["bwrap", "--dev-bind", "/", "/", "true"], capture_output=True, text=True, timeout=30)
    if probe.returncode:
        raise SystemExit(
            f"bwrap is installed but cannot start: {probe.stderr.strip() or 'no error text'}. "
            "Unprivileged user namespaces may be blocked "
            "(on Ubuntu 24.04: kernel.apparmor_restrict_unprivileged_userns)."
        )
    cmd = ["bwrap", "--dev-bind", "/", "/"]
    for home in homes:
        cmd += ["--tmpfs", str(home)]
    mounted = set()
    for path, writable in places:
        home = next((home for home in homes if path.is_relative_to(home)), None)
        source = path
        if home is not None:
            is_dir = path.is_dir()
            fd = os.open(path, os.O_PATH if is_dir else os.O_RDONLY)
            if pass_fds is not None:
                pass_fds.append(fd)
            chain = []
            folder = path if is_dir else path.parent
            while folder != home:
                chain.append(folder)
                folder = folder.parent
            for folder in reversed(chain):
                if folder not in mounted:
                    cmd += ["--dir", str(folder)]
                    mounted.add(folder)
            if not is_dir:
                cmd += ["--ro-bind-data", str(fd), str(path)]
                continue
            source = Path(f"/proc/self/fd/{fd}")
        cmd += ["--bind" if writable else "--ro-bind", str(source), str(path)]
    for name in ("kollabor-hub", "kollabor-hub-dev",
                 f"kollabor-hub-{os.getuid()}", f"kollabor-hub-dev-{os.getuid()}"):
        real, own = Path("/tmp") / name, hub_dir(d) / name
        real.mkdir(mode=0o700, exist_ok=True)
        own.mkdir(mode=0o700, parents=True, exist_ok=True)
        cmd += ["--bind", str(own), str(real)]
    return cmd


def free_port():
    """A random one, as the system picks it. A server listens on it up to minutes later on a busy host, and until then
    it looks free to every other stack: with the first free port, two stacks that start together share it (#3651)."""
    while True:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        if port not in FORBIDDEN:
            return port


def node_folder():
    """The folder of the real `node`. With a version manager such as mise, the `node` on PATH is a small starter that
    reads the caller's configuration, and that may hold keys. So ask it once, here, and give the stack the program."""
    found = subprocess.run(["node", "-p", "process.execPath"], capture_output=True, text=True, timeout=60)
    if found.returncode:
        raise SystemExit(f"node does not start: {found.stderr.strip()[-300:] or 'no error text'}")
    return str(Path(found.stdout.strip()).parent)


CERTIFICATES = {"SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS"}
KEEP_ENV = {"PATH", "LANG", "TERM", "TZ", "TMPDIR", "USER", "LOGNAME", "SHELL", "LD_LIBRARY_PATH", *CERTIFICATES}


def caller_env():
    """Only what programs need to start. Everything else stays out: provider keys, tokens, Kollab settings, folders."""
    return {k: v for k, v in os.environ.items() if k in KEEP_ENV or k.startswith("LC_")}


def stack_env(home, wt):
    shim = Path(home).parent / "shim"
    shim.mkdir(exist_ok=True)
    # Screenshots go into public PR comments: the UI shows socket.gethostname(), so report a neutral name.
    (shim / "sitecustomize.py").write_text("import socket\nsocket.gethostname = lambda: 'devbox'\n")
    srcs = [str(shim)] + [str(p) for p in sorted(Path(wt).glob("packages/*/src"))] + [str(wt)]
    env = caller_env()
    proj = Path(home).parent / "project"
    proj.mkdir(exist_ok=True)
    # An engine run from source keeps its state, login token included, in .kollab-dev/.kollab (#2733). Name the
    # channel so the web UI reads the same folder; without it every page says "authentication is not ready".
    env.update(KOLLAB_RUNTIME_CHANNEL="dev", KOLLAB_PROJECT_ROOT=str(proj), HOME=str(home), KOLLAB_NO_KEYRING="1",
               KOLLAB_HUB_SOLO="1", BROWSER="true", PYTHONSAFEPATH="1", PYTHONPATH=os.pathsep.join(srcs))
    if sys.platform == "darwin":  # Linux mounts the same folder over the shared ones (private_hub_cmd)
        env["KOLLAB_HUB_SOCKET_ROOT"] = str(hub_dir(Path(home).parent))
    return env


def match_bundle_version(wt):
    """The engine reports `<base>+<sha8>` from a source checkout (kollabor_engine.runtime_version), but the bundle is
    built with the bare package.json version, so the web UI shows a version-mismatch banner on every scratch stack.
    Stamp the throwaway worktree's package.json with the engine's own identity before the build. Returns the stamped
    version, or None."""
    try:
        pyproject = (wt / "packages/kollabor-engine/pyproject.toml").read_text()
        base = re.search(r'^version\s*=\s*["\']([^"\']+)', pyproject, re.M).group(1)
        sha = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=wt, capture_output=True, text=True,
                             timeout=5, check=True).stdout.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha):
            return None
        pj = wt / STAMPED
        data = json.loads(pj.read_text())
        data["version"] = f"{base}+{sha[:8]}"
        pj.write_text(json.dumps(data, indent=2) + "\n")
        return data["version"]
    except Exception:
        return None


def skip_welcome(dist):
    """Mark the setup guide and What's New as seen in a new browser, so neither covers the page. Guided Setup still
    opens the guide. The keys are the storage keys of src/setup/guide-model.ts and src/whats-new/whats-new-model.ts."""
    seed = dist / "assets" / "ui-stack-seed.js"  # a file, not inline: the page's policy only runs its own scripts
    seed.parent.mkdir(exist_ok=True)
    seed.write_text(
        "const seen = {'kollab.setup-guide.v1': {step: 'done', dismissed: true},"
        " 'kollab.whats-new.v1': {seenVersion: '9999.0.0'}};\n"
        "for (const [key, value] of Object.entries(seen)) {\n"
        "  if (!localStorage.getItem(key)) localStorage.setItem(key, JSON.stringify(value));\n"
        "}\n"
    )
    index = dist / "index.html"
    index.write_text(index.read_text().replace("<head>", '<head><script src="/assets/ui-stack-seed.js"></script>', 1))


# Kollab gives a new agent 45 seconds to start. A busy host needed longer, and the page then had no session to show.
START_ENGINE = ("import runpy, kollabor_engine.daemon_pool as pool; pool.SPAWN_TIMEOUT_SECONDS = 180.0; "
                "runpy.run_module('kollabor_engine', run_name='__main__')")


def demo_session(home, ep, env):
    """Open one session in a small git repository, so Chat, Code and Git have something to show.

    Returns what happened.
    """
    repo = home / ".kollab-dev" / "demo"  # the engine only opens folders inside its own home
    repo.mkdir()
    env = {**env, "GIT_CONFIG_GLOBAL": os.devnull}

    def git(*args):
        subprocess.run(
            ["git", "-c", "user.name=Demo", "-c", "user.email=demo@example.invalid", *args],
            cwd=repo,
                       env=env, check=True, capture_output=True, timeout=30)

    code, notes = repo / "cart.py", repo / "README.md"
    git("init", "-q", "-b", "main")
    code.write_text("def total(prices):\n    return sum(prices)\n")
    notes.write_text("# Demo Shop\n\nA small project for screenshots.\n")
    git("add", ".")
    git("commit", "-qm", "Add the cart")
    code.write_text("def total(prices, discount=0):\n    return sum(prices) - discount\n")
    git("commit", "-qam", "Support a discount in the cart total, and keep this subject long enough to test how a "
                          "narrow row truncates it")
    code.write_text(code.read_text() + "\n\ndef tax(amount):\n    return amount * 0.08\n")
    git("stash", "push", "-qm", "Try a tax helper")
    notes.write_text(notes.read_text() + "\nRun the tests before each release.\n")
    git("stash", "push", "-q")
    notes.write_text(notes.read_text() + "\nOpen on weekdays.\n")  # one uncommitted change
    token = (home / ".kollab-dev" / ".kollab" / "engine.token").read_text().strip()
    body = json.dumps({"workspace": str(repo)}).encode()
    request = urllib.request.Request(f"http://127.0.0.1:{ep}/sessions", body,
                                     {"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    for tries_left in (2, 1, 0):  # a busy host: the engine gives up on an agent that needs over 10 s to answer (503)
        try:
            with urllib.request.urlopen(request, timeout=240) as reply:
                return f"session {json.load(reply)['name']} open in {repo}"
        except urllib.error.HTTPError as error:
            if error.code != 503 or not tries_left:
                raise
            error.close()
            time.sleep(5)


def wait_ready(procs, ep, url):
    """Wait until the web UI answers. Returns "" then, else why it will not: a program ended, or the limit passed."""
    end = time.monotonic() + READY_SECONDS
    while True:
        try:
            socket.create_connection(("127.0.0.1", ep), timeout=2).close()  # the engine listens a few seconds later
            # /api/config answers 200 only once the web UI can read the engine's login token
            if urllib.request.urlopen(url + "/api/config", timeout=2).status == 200:
                if time.monotonic() >= end:
                    return f"still not ready after {READY_SECONDS} seconds"
                return ""
        except Exception:
            pass
        for name, process in procs.items():
            if process.poll() is not None:
                return f"the {name} ended with exit code {process.returncode}"
        if time.monotonic() >= end:
            return f"still not ready after {READY_SECONDS} seconds"
        time.sleep(1)


def up(a):
    """Choose the limits, then do the rest inside of them. The worktree's code can put a link wherever it may write, so
    nothing out here opens a file of the worktree or of <outdir> after that."""
    wt, d = Path(a.wt).resolve(), Path(a.dir).resolve()
    d.mkdir(parents=True, exist_ok=True)
    node = node_folder()
    limits = {"homes": real_homes(), "places": places(wt, d, a.python, node)}
    fds = []
    try:
        wrap = (sandbox_cmd(**limits) if os.path.exists("/usr/bin/sandbox-exec")
                else private_hub_cmd(d, **limits, pass_fds=fds))
        env = {**caller_env(), "HOME": str(d / "home"), "PATH": node + os.pathsep + os.environ["PATH"]}
        command = [*wrap, a.python, str(Path(__file__).resolve()), "start", "--wt", str(wt), "--dir", str(d),
                   "--python", a.python]
        code = subprocess.run(command, cwd=wt, env=env, stdin=subprocess.DEVNULL, pass_fds=tuple(fds)).returncode
    finally:
        for fd in fds:
            os.close(fd)
    if code:
        down(a)
    return code


def start(a):
    """The part of `up` that runs inside the limits."""
    wt, d = Path(a.wt), Path(a.dir)
    home = d / "home"
    # Both state folders: heads from before the dev channel read .kollab, current ones .kollab-dev/.kollab (private).
    (home / ".kollab-dev").mkdir(mode=0o700, parents=True, exist_ok=True)
    for state in (home / ".kollab", home / ".kollab-dev" / ".kollab"):
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
        (state / "config.json").write_text(json.dumps({"application": {"setup_completed": True}}))
    env = stack_env(home, wt)
    fe = wt / FRONTEND
    dist = d / "dist"
    manifest = wt / STAMPED
    before_build = manifest.read_bytes()  # put back exactly this after the build: it can hold edits nobody saved in git
    stamped = match_bundle_version(wt)
    (d / "bundle-version.txt").write_text(str(stamped))
    try:
        b = subprocess.run(["node", "scripts/build.mjs", "--outDir", str(dist)], cwd=fe, env=env,
                           capture_output=True, text=True, timeout=900)
    finally:
        if stamped:
            manifest.write_bytes(before_build)
    (d / "build.log").write_text((b.stdout + b.stderr)[-6000:])
    if b.returncode or not (dist / "index.html").exists():
        print("BUILD FAILED; tail of build.log:\n" + (b.stdout + b.stderr)[-800:])
        return 2
    skip_welcome(dist)
    ep, wp = free_port(), free_port()
    procs = {}
    web_env = {"KOLLAB_WEBUI_PORT": str(wp), "KOLLAB_ENGINE_URL": f"http://127.0.0.1:{ep}",
               "KOLLAB_FRONTEND_DIST": str(dist)}
    for name, cmd, extra in (
        ("engine", [a.python, "-c", START_ENGINE, "serve", "--port", str(ep)], {}),
        ("web", [a.python, "-c", "from kollabor_webui import main; main()"], web_env),
    ):
        log = open(d / f"{name}.log", "w")
        p = subprocess.Popen(cmd, cwd=wt, env={**env, **extra}, stdout=log, stderr=log,
                             stdin=subprocess.DEVNULL, start_new_session=True)
        procs[name] = p
        pids = [process.pid for process in procs.values()]
        (d / "stack.json").write_text(json.dumps({"pids": pids, "engine_port": ep, "web_port": wp}))
        if name == "engine":
            time.sleep(3)
    url = f"http://127.0.0.1:{wp}"
    problem = wait_ready(procs, ep, url)
    if not problem:
        (d / "stack.json").write_text(json.dumps({"pids": pids, "engine_port": ep, "web_port": wp, "url": url}))
        try:
            note = demo_session(home, ep, env)
        except Exception as error:  # without a session most screens stay closed, and a review would blame the PR for it
            reason = error.read().decode(errors="replace")[:300] if hasattr(error, "read") else ""
            (d / "demo.log").write_text(f"no demo session: {error!r} {reason}\n")
            print(f"STACK DID NOT COME UP: no demo session; see {d}/demo.log")
            return 3
        (d / "demo.log").write_text(note + "\n")
        print(url)
        return 0
    print(f"STACK DID NOT COME UP: {problem}; see {d}/engine.log and {d}/web.log")
    return 3


def stack_pids(d):
    """Every process that runs with the stack's own home. Its kollab daemons (one per web session) and the engine's MCP
    servers run in sessions of their own, so the stack's process groups miss them. Only HOME counts, not a path in a
    command: the person who runs this may have a file of the stack open in another program."""
    # Dev-channel agents run with HOME=<stack>/home/.kollab-dev.
    home = re.compile(r"(?:^|\s)HOME=" + re.escape(str(Path(d).resolve() / "home")) + r"(?:/\S*)?(?:\s|$)")
    found = {}
    if (PROC / "self" / "environ").exists():
        for env in PROC.glob("[0-9]*/environ"):
            try:
                found[int(env.parent.name)] = env.read_bytes().replace(b"\0", b" ").decode(errors="replace")
            except OSError:
                continue
    else:  # macOS: `ps -E` prints the environment after the command
        listing = subprocess.run(["ps", "-axww", "-E", "-o", "pid=,command="], capture_output=True, text=True).stdout
        for line in listing.splitlines():
            pid, _, rest = line.strip().partition(" ")
            if pid.isdigit():
                found[int(pid)] = rest
    return [pid for pid, text in found.items() if pid not in (os.getpid(), os.getppid()) and home.search(text)]


def signal_all(send, pids, wait):
    """Ask every process to stop, then stop the ones that did not."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for pid in pids:
            try:
                send(pid, sig)
            except OSError:
                pass
        if sig == signal.SIGTERM and pids:
            time.sleep(wait)


def down(a):
    f = Path(a.dir) / "stack.json"
    if f.exists():
        ours = stack_pids(a.dir)  # after a crash or a reboot, a saved number can belong to another program
        saved = [pid for pid in json.loads(f.read_text()).get("pids", []) if pid in ours]
        signal_all(lambda pid, sig: os.killpg(os.getpgid(pid), sig), saved, 2)
        f.unlink()
    signal_all(os.kill, stack_pids(a.dir), 1)
    shutil.rmtree(hub_dir(a.dir), ignore_errors=True)
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("up", "start"):  # `up` calls `start`
        u = sub.add_parser(name)
        u.add_argument("--wt", required=True)
        u.add_argument("--dir", required=True)
        u.add_argument("--python", default=sys.executable)
    d = sub.add_parser("down")
    d.add_argument("--dir", required=True)
    a = ap.parse_args()
    sys.exit({"up": up, "start": start, "down": down}[a.cmd](a))


if __name__ == "__main__":
    main()
