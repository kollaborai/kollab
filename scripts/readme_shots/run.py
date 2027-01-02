"""Build an isolated Kollab story and capture the five README screenshots."""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

FORBIDDEN_PORTS = {7433, 7434, 8080, 5173, 3113, 3333, 5291, 7461, 8091}
DEMO_WORKSPACE = "shop"
STORY = f"The checkout test in {DEMO_WORKSPACE} is failing. Fix it and have a second agent review the diff."
LEAD_IN = 1.0  # seconds of quiet chat the video keeps before the prompt is typed
TYPE_DELAY_MS = 28  # per key, so the prompt takes about three seconds to type
AGENT_START_SECONDS = 180  # usually 8 to 17 seconds; a busy CI Mac needed more than 45 (#4001)
DEMO_FILES = {
    "shop/cart.py": '''"""A tiny shopping cart."""

from dataclasses import dataclass, field


@dataclass
class Item:
    sku: str
    price: float
    qty: int = 1


@dataclass
class Cart:
    items: list = field(default_factory=list)

    def add(self, sku, price, qty=1):
        self.items.append(Item(sku, price, qty))

    def subtotal(self):
        return round(sum(i.price * i.qty for i in self.items), 2)
''',
    "shop/checkout.py": '''"""Checkout: coupons and tax."""

COUPONS = {"SAVE10": 10, "SAVE25": 25}
TAX_RATE = 0.08


def discount_for(subtotal, code):
    percent = COUPONS.get(code, 0)
    return subtotal * percent // 100


def checkout_total(cart, code=None):
    subtotal = cart.subtotal()
    discounted = subtotal - discount_for(subtotal, code)
    return round(discounted * (1 + TAX_RATE), 2)
''',
    "tests/test_cart.py": '''import unittest

from shop.cart import Cart
from shop.checkout import checkout_total


def cart_of(*prices):
    cart = Cart()
    for n, price in enumerate(prices):
        cart.add(f"sku-{n}", price)
    return cart


class CartTests(unittest.TestCase):
    def test_subtotal_adds_items(self):
        self.assertEqual(cart_of(10.0, 5.5).subtotal(), 15.5)

    def test_quantity_multiplies_price(self):
        cart = Cart()
        cart.add("mug", 8.0, qty=3)
        self.assertEqual(cart.subtotal(), 24.0)

    def test_empty_cart_is_free(self):
        self.assertEqual(checkout_total(Cart()), 0.0)

    def test_tax_is_added(self):
        self.assertEqual(checkout_total(cart_of(100.0)), 108.0)

    def test_ten_percent_coupon(self):
        self.assertEqual(checkout_total(cart_of(19.99, 19.99, 19.99), "SAVE10"), 58.29)


if __name__ == "__main__":
    unittest.main()
''',
}


def free_port(used: set[int]) -> int:
    while True:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        if port not in used and port not in FORBIDDEN_PORTS:
            used.add(port)
            return port


def scratch_parent(home: Path) -> Path:
    """Keep Hub Unix sockets short even when a CI runner has a deep HOME."""
    candidate = home / ".rv"
    example_socket = candidate / "readme-shots-12345678" / "hs" / "0123456789ab" / "koordinator.sock"
    if os.name != "nt" and len(os.fsencode(example_socket)) >= 104:
        return Path("/tmp")
    return candidate


def environment(home: Path, project: Path, pythonpath: str) -> dict[str, str]:
    env = {key: os.environ[key] for key in (
        "PATH", "TMPDIR", "TEMP", "TMP", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "SHELL",
    ) if key in os.environ}
    env.update({"HOME": str(home), "KOLLAB_PROJECT_ROOT": str(project),
                "KOLLAB_HUB_SOCKET_ROOT": str(home.parent / "hs"), "KOLLAB_NO_KEYRING": "1",
                "KOLLAB_PICKER_WARM": "0", "KOLLAB_WEBUI_NO_BROWSER": "1",
                # A source checkout runs agents in the dev channel; the engine and UI
                # must read the same state folder to see their presence.
                "KOLLAB_RUNTIME_CHANNEL": "dev",
                "USER": "Alex", "LOGNAME": "Alex",
                "PYTHONPATH": pythonpath, "PYTHONDONTWRITEBYTECODE": "1"})
    env.pop("KOLLAB_WEBUI_HOSTS", None)
    env.pop("KOLLAB_CONFIG_DIR", None)
    for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "CODEX_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        env.pop(key, None)
    return env


def wait_http(url: str, process: subprocess.Popen, timeout: float = 60) -> None:
    import urllib.error
    import urllib.request

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"service exited early ({process.returncode}): {url}")
        try:
            with urllib.request.urlopen(url, timeout=1):
                return
        except (OSError, urllib.error.URLError):
            time.sleep(0.2)
    raise TimeoutError(f"service did not become ready: {url}")


def script_story(
    port: int, llm_port: int, engine_port: int, engine_token: str,
    repo_root: Path, repo: Path, cli_env: dict[str, str], video_dir: Path, out: Path,
) -> None:
    from capture import WORKSPACE_VIEWS, check_text, deny_pattern, show_workspace_view, warm_workspace_views
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 800}, color_scheme="dark",
                                      reduced_motion="reduce", record_video_dir=str(video_dir),
                                      record_video_size={"width": 1280, "height": 800})
        context.add_init_script(
            # Dock the session panel from the start, as the stills do, so the closing
            # workspace tour never depends on the rail's hover preview.
            "if (location.origin !== 'null') window.localStorage.setItem('kollab.session-panel', 'open');"
            "if (location.origin !== 'null') window.localStorage.setItem("
            "'kollab.setup-guide.v1', JSON.stringify({step: 'done', dismissed: true}));"
            "if (location.origin !== 'null') window.localStorage.setItem("
            "'kollab.whats-new.v1', JSON.stringify({seenVersion: '999.0.0'}))"
        )
        page = context.new_page()
        video_started = time.monotonic()
        page.goto(f"http://127.0.0.1:{port}", wait_until="domcontentloaded", timeout=60000)
        page.add_style_tag(content='[data-slot="kollab_online-notice"] { display: none !important; }')
        page.wait_for_timeout(2000)
        guide_state = page.evaluate("window.localStorage.getItem('kollab.setup-guide.v1')")
        print(f"story setup guide state {guide_state}", flush=True)
        dialogs = page.get_by_role("dialog")
        if dialogs.count():
            print(f"story blocking dialog {dialogs.first.inner_text()[:1200]}", flush=True)
        dismiss_notices(page)
        coordinator = page.locator("[data-sidebar-agent-row]").get_by_role("button", name="Koordinator", exact=True)
        try:
            coordinator.first.click(timeout=20000)
        except Exception:
            # Counts only: the scratch page may include text that must not be
            # published to the job log.
            print(
                "story coordinator lookup "
                f"buttons={coordinator.count()} "
                f"text_matches={page.get_by_text('Koordinator', exact=False).count()} "
                f"sidebar_rows={page.locator('[data-sidebar-agent-row]').count()}",
                flush=True,
            )
            raise
        print("story waiting for all agents and a quiet chat", flush=True)
        deadline = time.monotonic() + 90
        quiet_since: float | None = None
        quiet_signature: tuple[str, ...] | None = None
        expected = {"koordinator", "lapis", "claude", "codex"}
        while time.monotonic() < deadline:
            response = page.request.get(
                f"http://127.0.0.1:{engine_port}/hub/agents?refresh=true",
                headers={"Authorization": f"Bearer {engine_token}"},
                timeout=5000,
            )
            if not response.ok:
                raise RuntimeError(f"hub presence probe failed with HTTP {response.status}")
            presence = response.json()
            online = {
                str(agent.get("identity") or agent.get("name") or "").lower()
                for agent in presence.get("agents", [])
                if isinstance(agent, dict)
            }
            notices = page.locator('[data-slot="kollab_online-notice"]')
            signature = tuple(notices.all_inner_texts())
            now = time.monotonic()
            if expected <= online and signature == quiet_signature:
                quiet_since = quiet_since or now
                if now - quiet_since >= 15:
                    print("story all four agents online; startup notices quiet for 15s", flush=True)
                    break
            else:
                quiet_since = now if expected <= online else None
                quiet_signature = signature
            page.wait_for_timeout(250)
        else:
            raise TimeoutError(
                "agents did not all come online and settle before the story prompt"
            )
        # Off camera: the encoder keeps only the lead-in onward.
        warm_workspace_views(page)
        check_text(page, deny_pattern())
        story_started = type_story(page, page.get_by_role("textbox", name="Message input"), video_started)
        status_url = f"http://127.0.0.1:{llm_port}/status"
        import urllib.request
        deadline = time.monotonic() + 240
        last = -1
        raw_frames: list[tuple[float, float]] = []
        while time.monotonic() < deadline:
            page.wait_for_timeout(150)
            check_text(page, deny_pattern())
            # Tool markup can flash while the real UI is processing a streamed
            # response. Cut those transient intervals from the demo recording.
            if re.search(r"<\s*(?:terminal|hub_msg)(?:\s|>)", page.locator("body").inner_text(), re.I):
                at = time.monotonic() - video_started
                raw_frames.append((max(0, at - 0.35), at + 0.35))
            try:
                with urllib.request.urlopen(status_url, timeout=2) as response:
                    stage = int(json.loads(response.read()).get("stage", 0))
            except OSError:
                stage = last
            if stage != last:
                print(f"story stage {stage}", flush=True)
                last = stage
            if stage >= 6:
                page.wait_for_timeout(2500)
                report = page.get_by_text("Fixed discount_for in shop/checkout.py:9", exact=False)
                if report.count():
                    report.first.scroll_into_view_if_needed()
                    page.mouse.move(950, 400)
                    page.mouse.wheel(0, 145)
                    page.wait_for_timeout(300)
                request_cards = page.get_by_role("button", name=re.compile(r"^Hub Message"))
                if request_cards.count() < 2:
                    raise RuntimeError("Koordinator chat is missing the scripted Lapis request card")
                check_text(page, deny_pattern())
                page.wait_for_timeout(1500)
                # Show the fixed file, its diff and the passing tests, as the stills do.
                page.get_by_role("group", name="Session view").wait_for(state="visible", timeout=10000)
                for tab, _ in WORKSPACE_VIEWS:
                    show_workspace_view(page, tab)
                    check_text(page, deny_pattern())
                    page.wait_for_timeout(1800)
                video = page.video
                context.close()
                browser.close()
                if video is None:
                    raise RuntimeError("story recording was not created")
                encode_story_video(Path(video.path()), out, story_started, raw_frames)
                return
        context.close()
        browser.close()
    raise TimeoutError("scripted ACP story did not reach its completed stage")


def type_story(page, composer, video_started: float) -> float:
    """Hold a quiet chat for the lead-in, then type and send the prompt.

    Returns when the story starts, in seconds since recording began."""
    # Startup notices are hidden from page load (script_story); hold the quiet
    # chat for longer than the lead-in the encoder keeps.
    page.wait_for_timeout(int((LEAD_IN + 0.5) * 1000))
    story_started = time.monotonic() - video_started
    # Type in the real composer so the video shows the user action.
    composer.click()
    composer.press_sequentially(STORY, delay=TYPE_DELAY_MS)
    page.wait_for_timeout(500)
    composer.press("Enter")
    return story_started


def encode_story_video(raw: Path, out: Path, start: float, raw_frames: list[tuple[float, float]] | None = None) -> None:
    """Encode the recorded demo as browser-compatible video and a matching poster."""
    import io

    from PIL import Image, ImageOps

    if not raw.is_file() or raw.stat().st_size == 0:
        raise RuntimeError("story recording is missing or empty")
    # Avoid recording boot/login screens. Keep the actual story at real speed.
    offset = max(0, start - LEAD_IN)
    common = ["ffmpeg", "-v", "error", "-y", "-ss", f"{offset:.3f}", "-i", str(raw), "-an"]
    intervals = [(max(0, lo - offset), max(0, hi - offset)) for lo, hi in (raw_frames or []) if hi > offset]
    # Inspect the recording itself as well as the DOM: some tool text is painted
    # between DOM polls. The scratch frames never become release artifacts.
    with tempfile.TemporaryDirectory(dir=raw.parent) as scratch:
        frames = Path(scratch)
        subprocess.run(common + ["-vf", "fps=2", str(frames / "%05d.png")], check=True)
        for index, frame in enumerate(sorted(frames.glob("*.png"))):
            with Image.open(frame) as image:
                buffer = io.BytesIO()
                ImageOps.invert(image.convert("RGB")).save(buffer, format="PNG")
            text = subprocess.run(["tesseract", "stdin", "stdout"], input=buffer.getvalue(),
                                  capture_output=True, check=True).stdout.decode("utf-8", errors="replace")
            if re.search(r"<\s*(?:terminal|hub_msg)\b", text, re.I):
                at = (index + 0.5) / 2
                intervals.append((max(0, at - 0.75), at + 0.75))
    if intervals:
        merged_intervals = []
        for lo, hi in sorted(intervals):
            if merged_intervals and lo <= merged_intervals[-1][1]:
                merged_intervals[-1] = (merged_intervals[-1][0], max(merged_intervals[-1][1], hi))
            else:
                merged_intervals.append((lo, hi))
        cuts = "+".join(f"between(t,{lo:.3f},{hi:.3f})" for lo, hi in merged_intervals)
        common += ["-vf", f"select='not({cuts})',setpts=N/FRAME_RATE/TB"]
    subprocess.run(
        common
        + [
            "-c:v", "libvpx-vp9", "-crf", "36", "-b:v", "0", "-deadline",
            "good", "-cpu-used", "4", str(out / "app-demo.webm"),
        ],
        check=True,
    )
    subprocess.run(
        common
        + [
            "-c:v", "libx264", "-crf", "26", "-preset", "fast", "-pix_fmt",
            "yuv420p", "-movflags", "+faststart", str(out / "app-demo.mp4"),
        ],
        check=True,
    )
    poster = out / "app-demo-poster.png"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(out / "app-demo.mp4"), "-frames:v", "1", str(poster)],
        check=True,
    )
    with Image.open(poster) as image:
        image.save(out / "app-demo-poster.webp", "WEBP", quality=88)


def add_video_manifest(out: Path) -> None:
    manifest_path = out / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["video"] = []
    for name in ("app-demo.webm", "app-demo.mp4", "app-demo-poster.webp"):
        path = out / name
        data = path.read_bytes()
        if not data:
            raise RuntimeError(f"empty demo asset: {name}")
        manifest["video"].append({"file": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")


def dismiss_notices(page) -> None:
    dismiss = page.get_by_role("button", name="Dismiss", exact=True)
    for _ in range(8):
        visible = [dismiss.nth(index) for index in range(dismiss.count())
                   if dismiss.nth(index).is_visible()]
        if not visible:
            return
        visible[0].click(timeout=10000)


def dismiss_welcome(page) -> None:
    dialog = page.get_by_role("dialog")
    if dialog.count():
        guide = page.get_by_role("dialog")
        guide.get_by_role("button", name="Skip setup").click(timeout=10000)
        guide.wait_for(state="hidden", timeout=10000)
    else:
        opener = page.get_by_test_id("guided-setup-open")
        if opener.count():
            opener.click()
            dialog = page.get_by_role("dialog")
            dialog.wait_for(state="visible")
            dismiss_welcome(page)
    # The story explicitly creates Koordinator; do not start the guide's next-free gem.


def prepare_repo(root: Path, home: Path, pythonpath: str) -> Path:
    repo = root / DEMO_WORKSPACE
    (repo / "shop").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "shop/__init__.py").write_text("", encoding="utf-8")
    (repo / "tests/__init__.py").write_text("", encoding="utf-8")
    for name, contents in DEMO_FILES.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
    (repo / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Demo Developer"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "demo@example.invalid"], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "Add cart and checkout"], cwd=repo, check=True)
    env = environment(home, repo, pythonpath)
    result = subprocess.run([sys.executable, "-m", "unittest"], cwd=repo, env=env,
                            capture_output=True, text=True)
    if result.returncode == 0:
        raise RuntimeError("seed checkout tests unexpectedly passed before the scripted fix")
    return repo


def terminate_owned(home: Path, processes: list[subprocess.Popen]) -> None:
    for process in processes:
        if process.poll() is None:
            process.terminate()
    try:
        import psutil
    except ImportError:
        psutil = None
    if psutil:
        owned = []
        for process in psutil.process_iter(["pid", "environ"]):
            try:
                process_env = process.info.get("environ") or process.environ()
                # Agents of a source checkout run with HOME set to a folder inside this one.
                if process.pid != os.getpid() and Path(process_env.get("HOME", "/")).is_relative_to(home):
                    owned.append(process)
            except (psutil.AccessDenied, psutil.NoSuchProcess):
                continue
        for process in owned:
            try:
                process.terminate()
            except psutil.NoSuchProcess:
                pass
        _, alive = psutil.wait_procs(owned, timeout=4)
        for process in alive:
            try:
                process.kill()
            except psutil.NoSuchProcess:
                pass
    for process in processes:
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def start_agents(repo_root: Path, repo: Path, env: dict[str, str]) -> None:
    for identity, profile in (("koordinator", "koordinator"), ("lapis", "lapis"),
                              ("codex", "codex-cli"), ("claude", "claude-code")):
        argv = [sys.executable, str(repo_root / "main.py"), "--as", identity,
                "--llm", profile, "--detached"]
        run = subprocess.run(argv, cwd=repo, env=env, capture_output=True, text=True, timeout=AGENT_START_SECONDS)
        if run.returncode:
            raise RuntimeError(f"could not start demo agent {identity}: {run.stderr[-600:]}")
        print(f"agent ready {identity}", flush=True)


def stop_hub(repo_root: Path, cwd: Path, env: dict[str, str]) -> None:
    """Ask the agents to stop. terminate_owned ends whoever is left, so a slow answer is no error of its own."""
    try:
        subprocess.run([sys.executable, str(repo_root / "main.py"), "--hub", "stop", "all"], cwd=cwd, env=env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15, check=False)
    except subprocess.TimeoutExpired:
        print("stage hub stop timed out", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()
    repo_root = Path(__file__).resolve().parents[2]
    out = args.out.expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    if args.work:
        work = args.work.expanduser().resolve()
        work.mkdir(parents=True, exist_ok=True)
        reusable = {"python-deps", "browsers"}
        unexpected = [entry.name for entry in work.iterdir() if entry.name not in reusable]
        if unexpected:
            raise SystemExit(f"work directory must be empty except reusable caches: {unexpected}")
        cleanup_work = False
    else:
        rv = scratch_parent(Path.home())
        rv.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="readme-shots-", dir=rv))
        cleanup_work = not args.keep
    home = work / "home"
    app_config = home / ".kollab-dev" / ".kollab"
    project = work / "project"
    logs = work / "logs"
    checkout = work / "checkout"
    frontend = checkout / "packages/kollabor-webui/frontend"
    for directory in (app_config / "acp", project, logs, frontend):
        directory.mkdir(parents=True, exist_ok=True)
    print(f"stage workspace {work}", flush=True)
    try:
        runtime_host = socket.gethostname()
        runtime_login = getpass.getuser()
        extra_deny = os.environ.get("README_SHOTS_DENY", "")
        chromium_args = os.environ.get("README_SHOTS_CHROMIUM_ARGS", "")
        python_deps = work / "python-deps"
        install_env = environment(home, project, str(repo_root))
        install_env.update({"README_SHOTS_RUNTIME_HOST": runtime_host,
                            "README_SHOTS_RUNTIME_LOGIN": runtime_login})
        if not (python_deps / "playwright").is_dir():
            subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                            "--target", str(python_deps), "-r",
                            str(repo_root / "scripts/readme_shots/requirements.txt")],
                           check=True, env=install_env)
        os.environ.clear()
        os.environ.update({"PATH": install_env.get("PATH", ""), "HOME": str(home),
                           "USER": "developer", "LOGNAME": "developer",
                           "TMPDIR": install_env.get("TMPDIR", str(work)),
                           "PLAYWRIGHT_BROWSERS_PATH": str(work / "browsers"),
                           "README_SHOTS_DENY": extra_deny,
                           "README_SHOTS_CHROMIUM_ARGS": chromium_args,
                           "README_SHOTS_RUNTIME_HOST": runtime_host,
                           "README_SHOTS_RUNTIME_LOGIN": runtime_login})
        sys.path.insert(0, str(python_deps))
        from capture import capture, convert_and_gate

        browser_env = {**install_env, "PYTHONPATH": str(python_deps),
                       "PLAYWRIGHT_BROWSERS_PATH": str(work / "browsers")}
        browser_cache = work / "browsers"
        if not any(browser_cache.glob("chromium-*/")):
            subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"],
                           check=True, env=browser_env, stdout=subprocess.DEVNULL)
        print("stage pinned Playwright and Chromium ready", flush=True)
        source_frontend = repo_root / "packages/kollabor-webui/frontend"
        worktrees = subprocess.check_output(["git", "worktree", "list", "--porcelain"],
                                            cwd=repo_root, text=True, env=install_env)
        worktree_roots = [Path(line[9:]) for line in worktrees.splitlines()
                          if line.startswith("worktree ")]
        shutil.copy2(repo_root / "CHANGELOG.md", checkout / "CHANGELOG.md")
        updates_changelog = checkout / "kollabor/updates/CHANGELOG.md"
        updates_changelog.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(repo_root / "kollabor/updates/CHANGELOG.md", updates_changelog)
        shutil.copytree(source_frontend, frontend, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("dist", "node_modules", ".vite"))
        dependencies = source_frontend / "node_modules"
        if not dependencies.is_dir():
            candidates = [root / "packages/kollabor-webui/frontend/node_modules"
                          for root in worktree_roots]
            dependencies = next((candidate for candidate in candidates if candidate.is_dir()), dependencies)
        if dependencies.is_dir():
            subprocess.run(["cp", "-cR", str(dependencies), str(frontend / "node_modules")],
                           check=True, env=install_env)
        else:
            raise RuntimeError("frontend node_modules are unavailable for the isolated build")
        dist = work / "frontend-dist"
        command = ["npx", "vite", "build", "--outDir", str(dist), "--emptyOutDir"]
        subprocess.run(command, cwd=frontend, check=True, env={**install_env, "CI": "1"})
        print("stage frontend built in scratch", flush=True)

        site_dir = work / "site"
        site_dir.mkdir()
        (site_dir / "sitecustomize.py").write_text(
            'import getpass, os, platform, socket\nfrom pathlib import Path\n'
            'getpass.getuser = lambda: "Alex"\n'
            'try:\n import pwd\n _getpwuid = pwd.getpwuid\n'
            ' def _sandbox_pwuid(uid):\n  entry = list(_getpwuid(uid))\n'
            '  entry[0] = "Alex"; entry[5] = os.environ["HOME"]\n'
            '  return pwd.struct_passwd(entry)\n pwd.getpwuid = _sandbox_pwuid\n'
            'except (ImportError, AttributeError):\n pass\n'
            'socket.gethostname = lambda: "laptop"\n'
            'socket.getfqdn = lambda name="": "laptop"\n'
            'platform.node = lambda: "laptop"\n', encoding="utf-8")
        python_dir = f"python{sys.version_info.major}.{sys.version_info.minor}"
        py_roots = [site_dir, repo_root, *sorted((repo_root / "packages").glob("*/src"))]
        dependency_sites = [root / ".venv/lib" / python_dir / "site-packages"
                            for root in worktree_roots]
        venv_site = next((site for site in dependency_sites if (site / "acp").is_dir()), None)
        if venv_site:
            py_roots.append(venv_site)
        pythonpath = os.pathsep.join(str(path) for path in py_roots)
        base_env = environment(home, project, pythonpath)
        # The terminal runs in this disposable HOME; keep its prompt generic so
        # the host account and scratch path never enter a captured frame.
        (home / ".bashrc").write_text("PS1='$ '\nPROMPT_COMMAND=''\n", encoding="utf-8")
        config = {"application": {"setup_completed": True},
                  "plugins": {"hub": {"enabled": True, "user_name": "Alex",
                                      # Arrival notices would wake Koordinator mid-story for a
                                      # model call the scripted model answers with silence.
                                      "arrival_wake": "none"}},
                  "kollabor": {"permissions": {"approval_mode": "trust_all"},
                               "code": {"terminal": {"shell": "/bin/bash", "login": False,
                                                       "env_set": {"USER": "developer", "LOGNAME": "developer",
                                                                   "HOSTNAME": "laptop",
                                                                   "BASH_SILENCE_DEPRECATION_WARNING": "1"},
                                                       "start_command": "python -m unittest"}},
                               "updates": {"check_enabled": False},
                               "llm": {"active_profile": "koordinator", "default_profile": "koordinator",
                                       "profiles": {
                                           "koordinator": {"provider": "custom", "model": "demo-model",
                                               "base_url": "http://127.0.0.1:__LLM__/koordinator/v1",
                                               "api_key": "local-demo-only", "supports_tools": True},
                                           "lapis": {"provider": "custom", "model": "demo-model",
                                               "base_url": "http://127.0.0.1:__LLM__/lapis/v1",
                                               "api_key": "local-demo-only", "supports_tools": True},
                                           "claude-code": {"provider": "acp", "command": [sys.executable,
                                               str(repo_root / "scripts/readme_shots/acp_standin.py"), "claude"]},
                                           "codex-cli": {"provider": "acp", "command": [sys.executable,
                                               str(repo_root / "scripts/readme_shots/acp_standin.py"), "codex"]}},
                                       "loadouts": {
                                           "koordinator": {"provider_profile": "koordinator",
                                                            "model": "demo-model"},
                                           "lapis": {"provider_profile": "lapis", "model": "demo-model"}}}}}
        used: set[int] = set()
        llm_port, engine_port, ui_port = (free_port(used) for _ in range(3))
        (app_config / "config.json").write_text(
            json.dumps(config).replace("__LLM__", str(llm_port)), encoding="utf-8")
        (app_config / "connect-guide-seen").touch()
        roster = json.loads((repo_root / "bundles/rosters/gems.json").read_text(encoding="utf-8"))
        identities = [persona["name"] for persona in roster["personas"]]
        identities.extend(("koordinator", "lapis", "claude", "codex"))
        workspace_key = str(project / DEMO_WORKSPACE)
        appearance = {
            "season": "none",
            "born": {key: {"hat": "none"} for name in identities
                     for key in (name, f"{name}@{workspace_key}")},
            "gems": {key: {"hat": "none"} for name in identities
                     for key in (name, f"{name}@{workspace_key}")},
        }
        for name, color in (("claude", [235, 205, 20]), ("codex", [220, 45, 45])):
            look = {"hat": "none", "avatar": {"kind": "gem"}, "color": color}
            appearance["gems"][name] = look
            appearance["gems"][f"{name}@{workspace_key}"] = look
        (app_config / "hub").mkdir(parents=True, exist_ok=True)
        (app_config / "hub/appearance.json").write_text(
            json.dumps(appearance, indent=2) + "\n", encoding="utf-8")
        resolved = {}
        for profile, role in (("claude-code", "claude"), ("codex-cli", "codex")):
            cmd = config["kollabor"]["llm"]["profiles"][profile]["command"]
            executable = Path(cmd[0]).resolve()
            resolved[profile] = {"command": cmd[0], "path": str(executable),
                                 "directory": str(executable.parent), "node": ""}
        (app_config / "acp/resolved.json").write_text(json.dumps(resolved, indent=2) + "\n")
        repo = prepare_repo(project, home, pythonpath)
        print("stage scratch repo seeded with failing checkout test", flush=True)

        processes: list[subprocess.Popen] = []
        def launch(label: str, argv: list[str], env: dict[str, str], cwd: Path) -> subprocess.Popen:
            log = (logs / f"{label}.log").open("wb")
            process = subprocess.Popen(argv, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT,
                                       start_new_session=True)
            processes.append(process)
            return process

        model = launch("model", [sys.executable, str(repo_root / "scripts/readme_shots/demo_model.py"),
                                  str(llm_port)], base_env, repo)
        engine_env = {**base_env, "KOLLAB_ENGINE_PORT": str(engine_port)}
        engine = launch("engine", [sys.executable, "-m", "kollabor_engine", "serve", "--port", str(engine_port)],
                        engine_env, repo)
        wait_http(f"http://127.0.0.1:{engine_port}/health", engine)
        ui_env = {**base_env, "KOLLAB_WEBUI_PORT": str(ui_port),
                  "KOLLAB_ENGINE_URL": f"http://127.0.0.1:{engine_port}",
                  "KOLLAB_FRONTEND_DIST": str(dist)}
        ui = launch("ui", [sys.executable, "-c", "from kollabor_webui import main; main()"], ui_env, repo)
        wait_http(f"http://127.0.0.1:{ui_port}", ui)
        print("stage model, engine, and UI ready on runtime-selected ports", flush=True)

        cli_env = {**base_env, "KOLLAB_ENGINE_URL": f"http://127.0.0.1:{engine_port}"}
        start_agents(repo_root, repo, cli_env)

        engine_token = (app_config / "engine.token").read_text(encoding="utf-8").strip()
        video_dir = work / "video-raw"
        video_dir.mkdir()
        script_story(ui_port, llm_port, engine_port, engine_token, repo_root, repo, cli_env, video_dir, out)
        print("stage scripted story completed", flush=True)
        capture(out, ui_port)
        print("stage five PNG captures saved", flush=True)
        import tomllib
        version = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo_root,
                                         text=True, env=base_env).strip()
        convert_and_gate(out, version, commit)
        add_video_manifest(out)
        print("stage conversion and output privacy gate passed", flush=True)
        return 0
    except Exception as exc:
        print(f"stage failed: {type(exc).__name__}: {exc}", flush=True)
        raise
    finally:
        if "processes" in locals():
            # The hub shutdown is scoped to the scratch HOME and project root.
            try:
                stop_env = environment(home, project, pythonpath if "pythonpath" in locals() else str(repo_root))
                stop_hub(repo_root, repo if "repo" in locals() else repo_root, stop_env)
            finally:
                terminate_owned(home, processes)
                print("stage scratch processes stopped", flush=True)
        if cleanup_work:
            shutil.rmtree(work)
        elif args.keep:
            print(f"kept work directory {work}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
