"""The throwaway UI review stack comes up from this checkout and passes the review checks in Chromium (#3160).

The ci/ui-stack job runs this file with KOLLAB_UI_STACK_E2E=1 and KOLLAB_UI_STACK_DIR set. Without the flag the
file is skipped, so a plain pytest run never boots a stack. It needs bubblewrap, the frontend's node_modules, and
Playwright with Chromium (scripts/readme_shots/requirements.txt).
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import urllib.request
import uuid
from pathlib import Path

import psutil
import pytest

try:
    from playwright.sync_api import expect
except (
    ImportError
):  # only the skipped plain run gets here; the ci/ui-stack job installs Playwright
    expect = None

REPO = Path(__file__).resolve().parents[2]
STACK = REPO / "scripts" / "readme_shots" / "ui_stack.py"
SPEC = importlib.util.spec_from_file_location("ui_stack", STACK)
ui_stack = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ui_stack)

pytestmark = pytest.mark.skipif(
    os.environ.get("KOLLAB_UI_STACK_E2E") != "1",
    reason="needs KOLLAB_UI_STACK_E2E=1; the ci/ui-stack job sets it",
)


def _stack_cli(*args):
    return subprocess.run(
        [sys.executable, str(STACK), *args],
        capture_output=True,
        text=True,
        timeout=900,
        check=False,
    )


def _log_tails(root):
    tails = []
    for name in ("build.log", "engine.log", "web.log"):
        path = root / name
        if path.exists():
            lines = path.read_text(errors="replace").splitlines()[-25:]
            tails.append(f"--- {name}, last lines:\n" + "\n".join(lines))
    return "\n".join(tails)


def _visible_dialogs(page):
    return page.locator('[role="dialog"]:visible').evaluate_all(
        "els => els.map((e) => e.innerText.slice(0, 80))"
    )


def _alive(pid):
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


def _agent_pids(hub):
    """The demo agents' processes, from their own hub files: they detach, so stack.json has no pid for them."""
    return [json.loads(path.read_text())["pid"] for path in hub.glob("*/*/*.json")]


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    base = Path(os.environ.get("KOLLAB_UI_STACK_DIR") or tmp_path_factory.getbasetemp())
    root = base / f"stack-{uuid.uuid4().hex[:8]}"
    up = _stack_cli(
        "up", "--wt", str(REPO), "--dir", str(root), "--python", sys.executable
    )
    try:
        if up.returncode:
            pytest.fail(
                f"up exited {up.returncode}\n{up.stdout[-800:]}{up.stderr[-800:]}\n{_log_tails(root)}"
            )
        state = json.loads((root / "stack.json").read_text())
        note = (root / "demo.log").read_text().strip()
        match = re.match(r"session (\S+) open in ", note)
        if not match:
            pytest.fail(f"the demo session did not open: {note}\n{_log_tails(root)}")
        yield {
            "root": root,
            "url": state["url"],
            "pids": state["pids"],
            "session": match.group(1),
            # tests/conftest.py gives each test its own HOME; the stack was started with this one.
            "home": os.environ["HOME"],
            "hub": ui_stack.hub_dir(root),
        }
    finally:
        _stack_cli("down", "--dir", str(root))


@pytest.fixture(scope="module")
def page(stack):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            page.goto(stack["url"], wait_until="domcontentloaded", timeout=90_000)
            expect(page.get_by_role("textbox", name="Message input")).to_be_visible(
                timeout=90_000
            )
            yield page
        finally:
            browser.close()


def test_login_config_answers_200(stack):
    with urllib.request.urlopen(stack["url"] + "/api/config", timeout=10) as reply:
        assert reply.status == 200


def test_first_load_has_the_welcome_screens_marked_as_seen(page):
    # The open demo session also keeps the setup guide closed, so the dialog checks alone miss a lost seed.
    seen = page.evaluate(
        "['kollab.setup-guide.v1', 'kollab.whats-new.v1']"
        ".map((key) => JSON.parse(localStorage.getItem(key)))"
    )
    assert seen == [{"step": "done", "dismissed": True}, {"seenVersion": "9999.0.0"}]


def test_first_load_has_no_covering_dialog_and_the_demo_session_is_open(page, stack):
    assert _visible_dialogs(page) == []
    expect(page.get_by_role("group", name="Session view")).to_be_visible(timeout=30_000)
    expect(page.get_by_text(stack["session"], exact=True).first).to_be_visible(
        timeout=30_000
    )


def test_git_changes_show_the_uncommitted_file(page):
    page.locator('[data-testid="git-tab"]:visible').first.click(timeout=30_000)
    page.locator('[title="Changes"]:visible').first.click(timeout=30_000)
    expect(page.get_by_text("README.md").first).to_be_visible(timeout=30_000)


def test_stash_list_shows_two_stashes(page):
    page.locator('[title="Stashes"]:visible').first.click(timeout=30_000)
    expect(
        page.get_by_role("list", name="Git stashes").get_by_role("listitem")
    ).to_have_count(2, timeout=30_000)


def test_commit_opens_as_a_diff(page):
    page.locator('[title="Log"]:visible').first.click(timeout=30_000)
    page.locator('[title="Open commit diff"]').filter(
        has_text="Support a discount"
    ).first.click(timeout=30_000)
    expect(page.get_by_text("def total(prices, discount=0):")).to_be_visible(
        timeout=30_000
    )


def test_only_the_stacks_own_agent_is_listed(page):
    expect(page.locator("[data-sidebar-agent-row]")).to_have_count(1, timeout=30_000)


@pytest.mark.parametrize("width", [390, 820])
def test_narrow_widths_load_without_a_covering_dialog(page, width):
    page.set_viewport_size({"width": width, "height": 844})
    page.reload(wait_until="domcontentloaded")
    expect(page.get_by_role("textbox", name="Message input")).to_be_visible(
        timeout=90_000
    )
    assert page.evaluate("window.innerWidth") == width
    assert _visible_dialogs(page) == []
    page.set_viewport_size({"width": 1280, "height": 900})


def test_the_stack_folder_holds_only_files_a_reviewer_can_be_given(stack):
    # The review chain copies this folder for its reviewer and stops on a socket, such as an agent's hub socket.
    special = [
        str(path.relative_to(stack["root"]))
        for path in stack["root"].rglob("*")
        if not (path.is_symlink() or path.is_dir() or path.is_file())
    ]
    assert special == []


def test_down_stops_every_process_the_stack_started(stack, monkeypatch):
    monkeypatch.setenv("HOME", stack["home"])
    agents = _agent_pids(stack["hub"])
    if (
        sys.platform == "linux"
    ):  # macOS hides the hub folder instead of giving the stack its own
        assert agents and all(_alive(pid) for pid in agents)
    result = _stack_cli("down", "--dir", str(stack["root"]))
    assert result.returncode == 0, result.stderr
    assert [pid for pid in [*stack["pids"], *agents] if _alive(pid)] == []
    assert not stack["hub"].exists()
