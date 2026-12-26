"""#3386: Apps names a missing program in plain words, installs it first when it can, else says where to get it."""

import asyncio
import shutil

import pytest

import kollabor.apps.service as service_module
import kollabor.commands.mcp_apps as apps_command
import kollabor.panels.apps as apps_panel
from kollabor.apps.catalog import load_catalog
from kollabor.apps.registry import NOT_REVIEWED, clear_cache, fingerprint
from kollabor_agent import MCPManager
from kollabor_tui.key_parser import KeyPress
from plugins.altview.mcp_wizard_altview import McpWizardAltView
from tests.unit import test_apps_registry as registry_case
from tests.unit.test_apps_service import (  # noqa: F401
    PY,
    FakeRun,
    _catalog,
    _cli,
    _mcp,
    _rows,
    _service,
    env,
)

GET_DOCKER = {"label": "Get Docker", "url": "https://docs.docker.com/get-docker/"}
GET_NODE = {"label": "Get Node.js", "url": "https://nodejs.org/en/download"}


@pytest.fixture(scope="module")
def shipped():
    return load_catalog()


@pytest.mark.parametrize(
    ("row_id", "on_computer", "note", "get"),
    [
        ("mcp:github", (), "Docker is not installed on this computer.", GET_DOCKER),
        ("mcp:playwright", (), "Node.js is not installed on this computer.", GET_NODE),
        ("mcp:playwright", ("node",), "npx is not installed on this computer.", None),
        ("mcp:time", (), "uv is not installed on this computer.", None),
        ("mcp:docker", (), "uv and Docker are not installed on this computer.", GET_DOCKER),
        ("mcp:docker", ("uvx",), "Docker is not installed on this computer.", GET_DOCKER),
        ("skill:officecli-docx", (), "OfficeCLI is not installed on this computer.", None),
        ("cli:gh", (), "Kollab installs it with Homebrew, which is not installed on this computer.", None),
        ("cli:node", (), "Kollab installs it with Homebrew, which is not installed on this computer.", GET_NODE),
        (
            "cli:vercel",
            (),
            "Kollab installs it with Homebrew or Node.js, and neither is installed on this computer.",
            GET_NODE,
        ),
    ],
)
def test_a_missing_program_is_named_in_plain_words(env, shipped, row_id, on_computer, note, get):  # noqa: F811
    svc = _service(env, available=on_computer, catalog=shipped)

    row = _rows(svc)[row_id]

    assert (row["state"], row["actions"]) == ("unavailable", [])
    assert row["note"] == note
    assert row["get"] == get
    assert asyncio.run(svc.add(row_id))["message"] == note


@pytest.mark.parametrize("on_computer", [(), ("brew",), ("node",), ("node", "npm", "npx"), ("uv", "uvx"), ("docker",)])
def test_no_row_of_the_shipped_catalog_says_path(env, shipped, on_computer):  # noqa: F811
    rows = _rows(_service(env, available=on_computer, catalog=shipped)).values()

    assert rows
    for row in rows:
        assert "PATH" not in row["note"]
        if row["state"] == "unavailable" and row["kind"] != "mascot":
            assert row["note"].endswith("installed on this computer.")
        if row["state"] != "unavailable":
            assert row.get("get") is None


def _with_node(*apps):
    node = {**_cli("node", "brew", "node"), "name": "Node.js"}
    return {**_catalog(), "recommended": [], "featured": [], "apps": [node, *apps]}


def test_add_installs_the_program_of_an_mcp_server_first(env):  # noqa: F811
    available = {"brew"}
    run = FakeRun(after=lambda: available.update({"node", "npx"}))
    svc = _service(env, available=available, run=run, catalog=_with_node(_mcp("web", requires=["npx"])))

    row = _rows(svc)["mcp:web"]
    assert (row["state"], row["actions"], row["get"]) == ("available", ["add"], None)
    assert row["note"] == "Installs Node.js first"
    assert row["preview"] == f"brew install node; {PY} -m server"

    result = asyncio.run(svc.add("mcp:web"))

    assert run.calls == [["brew", "install", "node"]]
    assert (result["ok"], result["message"], result["mcp_changed"]) == (True, "Installed Node.js. Added Web.", True)
    assert svc.mcp_manager.load_config()["servers"]["web"]["enabled"] is True


def test_a_failed_install_adds_no_mcp_server(env):  # noqa: F811
    svc = _service(
        env, available=("brew",), run=FakeRun(code=1, output="boom"), catalog=_with_node(_mcp("web", requires=["npx"]))
    )

    result = asyncio.run(svc.add("mcp:web"))

    assert result["ok"] is False and "Node.js install failed (exit 1)" in result["message"]
    assert svc.mcp_manager.load_config() is None


class WatchedLock(asyncio.Lock):
    """A lock that says when somebody waits for it."""

    def __init__(self):
        super().__init__()
        self.wanted = asyncio.Event()

    async def acquire(self):
        if self.locked():
            self.wanted.set()
        return await super().acquire()


@pytest.fixture
def node_lock(monkeypatch):
    lock = WatchedLock()
    monkeypatch.setattr(service_module, "_installs", {"node": lock})
    return lock


def test_two_servers_that_need_the_same_program_install_it_once(env, node_lock):  # noqa: F811
    """Homebrew refuses a second install of the program while the first one runs."""
    available = {"brew"}
    calls = []

    async def install(argv):
        calls.append(argv)
        if len(calls) > 1:  # the other Add did not wait for this one
            node_lock.wanted.set()
        await node_lock.wanted.wait()
        available.update({"node", "npx"})
        return 0, ""

    apps = [_mcp("web", requires=["npx"]), _mcp("mail", requires=["npx"])]
    catalog = _with_node(*apps)

    async def both():
        adds = [_service(env, available, install, catalog=catalog).add(f"mcp:{app['id']}") for app in apps]
        return await asyncio.gather(*adds)

    first, second = asyncio.run(both())

    assert calls == [["brew", "install", "node"]]
    assert (first["ok"], second["ok"]) == (True, True)
    assert set(_service(env, available, catalog=catalog).mcp_manager.load_config()["servers"]) == {"web", "mail"}


def test_the_same_program_added_twice_says_twice_what_is_next(env, node_lock):  # noqa: F811
    """The second Add waits for the first. Its person has to sign in, too."""
    available = {"brew"}
    tool = _cli("node", "brew", "node", post_install="node login")
    catalog = {**_with_node(), "apps": [tool]}

    async def install(_argv):
        await node_lock.wanted.wait()
        available.add("node")
        return 0, ""

    async def both():
        return await asyncio.gather(*(_service(env, available, install, catalog=catalog).add("cli:node") for _ in "12"))

    first, second = asyncio.run(both())

    assert first["message"] == "Installed Node. Next, run `node login` in your terminal."
    assert second == first


def test_a_server_that_was_set_up_during_the_install_stays_as_it_is(env):  # noqa: F811
    """An install takes minutes, and another window can save a server with the same name in that time."""
    available = {"brew"}
    catalog = _with_node(_mcp("web", requires=["npx"]))
    other = {"type": "stdio", "command": "npx", "args": ["other"], "env": {"TOKEN": "secret"}, "enabled": True}

    def meanwhile():
        available.update({"node", "npx"})
        _service(env, available, catalog=catalog).mcp_manager.upsert_server("web", other)

    svc = _service(env, available=available, run=FakeRun(after=meanwhile), catalog=catalog)

    result = asyncio.run(svc.add("mcp:web"))

    assert svc.mcp_manager.load_config()["servers"]["web"] == other
    assert (result["ok"], result["message"]) == (False, "Installed Node.js. An MCP server named web is already set up.")


def test_a_missing_field_is_asked_for_before_anything_is_installed(env):  # noqa: F811
    folder = {"name": "FOLDER", "label": "Folder", "to": "arg", "required": True}
    run = FakeRun()
    svc = _service(env, available=("brew",), run=run, catalog=_with_node(_mcp("web", ["npx"], inputs=[folder])))

    result = asyncio.run(svc.add("mcp:web"))

    assert (result["ok"], result["message"], run.calls) == (False, "Needs Folder", [])


def test_an_installed_program_that_is_not_found_yet(env):  # noqa: F811
    svc = _service(env, available=("brew",), catalog=_with_node(_mcp("web", requires=["npx"])))

    result = asyncio.run(svc.add("mcp:web"))

    assert result["ok"] is False
    assert result["message"] == "Installed Node.js, but Kollab does not find it yet. Restart Kollab, then try again."


def test_a_program_that_lacks_the_needed_part_after_its_install(env):  # noqa: F811
    available = {"brew"}
    run = FakeRun(after=lambda: available.add("node"))  # npx did not come with it
    svc = _service(env, available=available, run=run, catalog=_with_node(_mcp("web", requires=["npx"])))

    result = asyncio.run(svc.add("mcp:web"))

    assert result["ok"] is False
    assert result["message"] == "Installed Node.js. Kollab does not find npx yet. Restart Kollab, then try again."
    assert svc.mcp_manager.load_config() is None
    assert _rows(svc)["mcp:web"]["note"] == "npx is not installed on this computer."


def test_a_server_whose_key_is_set_later_has_its_program(env):  # noqa: F811
    """/mcp add cannot ask for a key, so it saves the server turned off. Turning it on installs nothing."""
    available = {"brew"}
    run = FakeRun(after=lambda: available.update({"node", "npx"}))
    key = {"name": "KEY", "label": "API Key", "to": "env", "secret": True, "required": True}
    svc = _service(env, available=available, run=run, catalog=_with_node(_mcp("web", ["npx"], inputs=[key])))

    result = asyncio.run(svc.add("mcp:web"))

    assert result["ok"] is True
    assert result["message"] == "Installed Node.js. Added Web off. Set KEY with /mcp setup, then turn it on."
    assert svc.mcp_manager.load_config()["servers"]["web"]["enabled"] is False


def test_the_confirm_step_covers_the_install_before_it(tmp_path):
    clear_cache()
    available = {"brew"}
    svc = registry_case._service(tmp_path, registry_case.FakeRegistry([registry_case.NOTES]), on_path=available)
    svc.catalog = _with_node()
    svc.catalog["apps"][0]["cli"]["install"].append({"manager": "pipx", "package": "node"})
    svc.run = FakeRun()
    app, row = asyncio.run(svc.registry_app(registry_case.NOTES["name"]))
    assert row["preview"].startswith("brew install node; ")

    available.clear()
    available.add("pipx")  # Homebrew is gone meanwhile: Add would run another command than the one shown
    result = asyncio.run(svc.add(row["id"], {"NOTES_TOKEN": "t"}, fingerprint(app)))

    assert result["ok"] is False and svc.run.calls == []
    assert result["message"] == "What Add runs for this server has changed. Check the command again, then Add."


@pytest.mark.parametrize(
    ("on_computer", "command", "state"),
    [
        ({"brew"}, "npx", "available"),  # Kollab installs Node.js first; it cannot install Docker
        ({"brew", "docker"}, "docker", "available"),  # nothing to install
        (set(), "docker", "unavailable"),  # neither: the first one the server lists
    ],
)
def test_a_server_with_several_packages_runs_one_kollab_can_add(tmp_path, on_computer, command, state):
    clear_cache()
    several = {**registry_case.NOTES, "packages": [registry_case.OCI, *registry_case.NOTES["packages"]]}
    svc = registry_case._service(tmp_path, registry_case.FakeRegistry([several]), on_path=on_computer)
    svc.catalog = _with_node()

    app, row = asyncio.run(svc.registry_app(several["name"]))

    assert (app["mcp"]["command"], row["state"]) == (command, state)


def test_the_form_shows_what_is_installed_first(env):  # noqa: F811
    folder = {"name": "FOLDER", "label": "Folder", "to": "arg", "required": True}
    catalog = _with_node(_mcp("web", requires=["npx"], inputs=[folder]))

    def fields(*on_computer):
        svc = _service(env, available=on_computer, catalog=catalog)
        form = apps_panel._install_form(svc, _rows(svc)["mcp:web"], catalog["apps"][1])
        [section] = form["sections"]  # one: a form with more gets a search box
        return section["fields"]

    runs, folder_field = fields("brew")
    assert (runs["help"], runs["value"]) == ("Installs Node.js first", f"brew install node; {PY} -m server")
    assert folder_field["path"] == "FOLDER"
    assert [field["path"] for field in fields("node", "npx")] == ["FOLDER"]  # nothing to install: as before


def test_the_confirm_step_says_what_is_installed_first(tmp_path):
    clear_cache()
    svc = registry_case._service(tmp_path, registry_case.FakeRegistry([registry_case.NOTES]), on_path={"brew"})
    svc.catalog = _with_node()
    app, row = asyncio.run(svc.registry_app(registry_case.NOTES["name"]))

    runs = apps_panel._install_form(svc, row, app)["sections"][0]["fields"][0]

    assert runs["value"].startswith("brew install node; npx ")
    assert runs["help"] == f"Installs Node.js first. {NOT_REVIEWED} Add saves it and starts it in this session."


def test_a_wait_for_another_install_keeps_the_confirmed_command(tmp_path, node_lock):
    clear_cache()
    available = {"brew"}
    svc = registry_case._service(tmp_path, registry_case.FakeRegistry([registry_case.NOTES]), on_path=available)
    svc.catalog = _with_node()
    svc.catalog["apps"][0]["cli"]["install"].append({"manager": "pipx", "package": "node"})
    svc.run = FakeRun(after=lambda: available.update({"node", "npx"}))

    async def add_while_another_install_runs():
        app, row = await svc.registry_app(registry_case.NOTES["name"])
        await node_lock.acquire()
        add = asyncio.create_task(svc.add(row["id"], {"NOTES_TOKEN": "t"}, fingerprint(app)))
        await node_lock.wanted.wait()
        available.clear()
        available.add("pipx")  # Homebrew is gone meanwhile
        node_lock.release()
        return await add

    asyncio.run(add_while_another_install_runs())

    assert svc.run.calls == [["brew", "install", "node"]]


def test_a_registry_server_installs_its_program_first(tmp_path, monkeypatch):
    clear_cache()
    available = {"brew"}
    notes = registry_case.NOTES
    svc = registry_case._service(tmp_path, registry_case.FakeRegistry([notes]), on_path=available)
    svc.catalog = _with_node()
    svc.run = FakeRun(after=lambda: available.update({"node", "npx"}))
    monkeypatch.setattr(shutil, "which", lambda name: f"/bin/{name}")  # the MCP validator looks for npx too

    found = asyncio.run(svc.registry_rows("notes"))
    row = found["rows"][0]
    assert (row["state"], row["actions"], row["get"]) == ("available", ["add"], None)
    assert row["note"] == f"Installs Node.js first. {NOT_REVIEWED}"
    assert row["preview"] == "brew install node; npx -y @acme/notes-mcp@1.2.0 --readonly"
    assert apps_command._registry_listing(found).count("not reviewed") == 1
    assert "- Installs Node.js first." in apps_command._registry_listing(found)

    app, _ = asyncio.run(svc.registry_app(notes["name"]))
    result = asyncio.run(svc.add(row["id"], {"NOTES_TOKEN": "t"}, fingerprint(app)))

    assert result["ok"] is True, result["message"]
    assert result["message"].startswith("Installed Node.js. Added ")
    assert svc.run.calls == [["brew", "install", "node"]]


def test_a_registry_server_says_which_program_is_missing(tmp_path):
    clear_cache()
    svc = registry_case._service(tmp_path, registry_case.FakeRegistry([registry_case.NOTES]), on_path=())

    row = asyncio.run(svc.registry_rows("notes"))["rows"][0]

    assert (row["state"], row["note"], row["get"]) == (
        "unavailable", "Node.js is not installed on this computer.", GET_NODE,
    )


@pytest.mark.asyncio
async def test_the_terminal_screen_starts_no_install(env, monkeypatch):  # noqa: F811
    """It draws nothing while a key is handled, and an install takes minutes."""
    run = FakeRun()
    monkeypatch.setattr(service_module, "_run_argv", run)
    monkeypatch.setattr(shutil, "which", lambda name, **_: "/bin/brew" if name == "brew" else None)
    manager = MCPManager(mcp_dir=env["home"] / ".kollab" / "mcp")
    view = McpWizardAltView()
    view.set_context(mcp_manager=manager)
    await view.on_enter(renderer=None)
    view._selected_index = view._entry_index("context7")

    await view.handle_input(KeyPress(name="a", code="a", char="a"))

    assert view._status_message == "Installs Node.js first, which can take minutes: run /mcp add context7"
    assert run.calls == [] and "context7" not in (manager.load_config() or {}).get("servers", {})
