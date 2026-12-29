"""Test configuration and fixtures."""

import importlib
import inspect
import pkgutil
import tempfile

import pytest
from kollabor_engine import routes

# Route modules bind the getter on import; patched tests must not import them first.
for route_module in pkgutil.iter_modules(routes.__path__):
    importlib.import_module(f"{routes.__name__}.{route_module.name}")


def pytest_pycollect_makeitem(collector, name, obj):
    """Async tests need no mark here, also in a run that takes its settings from the root folder (#1165)."""
    marks = [*collector.iter_markers("asyncio"), *getattr(obj, "pytestmark", [])]
    if name.startswith("test") and inspect.iscoroutinefunction(obj) and "asyncio" not in {mark.name for mark in marks}:
        pytest.mark.asyncio(obj)


@pytest.fixture(autouse=True)
def isolated_session_registry(monkeypatch):
    """Keep sessions created by one test out of every other test."""
    from kollabor_engine import server

    monkeypatch.setattr(server, "_sessions", {})


@pytest.fixture(autouse=True)
def _stable_runtime_channel(monkeypatch):
    """Keep engine tests on stable defaults unless a test selects dev."""
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "stable")


@pytest.fixture(autouse=True)
def restore_voice_revoke_listeners():
    """Keep app-created voice listeners from leaking into later tests."""
    from kollabor_agent.voice_admission import VOICE_ADMISSION_CAPABILITIES

    registry = VOICE_ADMISSION_CAPABILITIES
    with registry._lock:
        listeners = registry._revoke_listeners[:]
    yield
    with registry._lock:
        registry._revoke_listeners[:] = listeners


@pytest.fixture(autouse=True)
def no_real_voice_service(monkeypatch):
    """Voice talks to a scratch root's service: a voice start asks the service for
    its status and replaces an idle one running other code, the developer's too."""
    with tempfile.TemporaryDirectory(prefix="kv-", dir="/tmp") as root:  # short: it holds a socket
        monkeypatch.setenv("KOLLAB_VOICE_ROOT", root)
        yield root


@pytest.fixture(autouse=True)
def appearance_store(tmp_path, monkeypatch):
    """Gem looks go to a temp file: listing live gems records their births."""
    import kollabor_engine.gem_appearance as gem_appearance  # type: ignore[import-not-found]

    path = tmp_path / "hub" / "appearance.json"
    monkeypatch.setattr(gem_appearance, "appearance_path", lambda: path)
    return path


@pytest.fixture(autouse=True)
def tmp_path_is_home(tmp_path, monkeypatch):
    """A test's tmp_path is the user's home folder.

    The engine's folder rule (workspace_folder.py, #980) trusts home, so the folders a test makes under
    tmp_path are valid workspaces, and ~/.kollab is never the developer's real one. A test that needs
    folders outside home sets its own HOME (test_workspace_folder*.py).
    """
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))


@pytest.fixture(autouse=True)
def no_picker_warm(monkeypatch):
    """The model picker's background warm launches real harnesses (#953): a test that wants it sets 1."""
    monkeypatch.setenv("KOLLAB_PICKER_WARM", "0")


@pytest.fixture(autouse=True)
def bypass_auth(monkeypatch):
    """Bypass auth middleware for all tests."""
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")


@pytest.fixture(autouse=True)
def no_real_presence(monkeypatch):
    """Hub presence starts empty: the engine lists every live agent on this
    computer, so without this a test would see the developer's own agents."""
    import kollabor_engine.hub_bridge as hub_bridge  # type: ignore[import-not-found]

    monkeypatch.setattr(hub_bridge, "_find_presence_dirs", lambda: [])
    monkeypatch.setattr("plugins.hub.presence.live_agents_on_machine", lambda: [])


@pytest.fixture(autouse=True)
def no_real_network_roster(tmp_path, monkeypatch):
    """The network roster GET /sessions keeps goes to a temp file."""
    import kollabor_engine.routes.sessions as sessions  # type: ignore[import-not-found]

    path = tmp_path / "engine-network.json"
    monkeypatch.setattr(sessions, "_network_cache_path", lambda: path)
    return path


@pytest.fixture(autouse=True)
def no_real_vaults(tmp_path, monkeypatch):
    """Vaults (which agents ran here) are read from a temp hub, not the developer's."""
    monkeypatch.setattr("plugins.hub.presence.get_hub_dir", lambda: tmp_path / "hub")


@pytest.fixture(autouse=True)
def no_real_memberships(tmp_path, monkeypatch):
    """Network memberships (#158 aggregate) read from a temp root, not the
    developer's real device record."""
    import kollabor_engine.network_aggregate as network_aggregate  # type: ignore[import-not-found]

    monkeypatch.setattr(
        network_aggregate,
        "_root",
        lambda home=None: home if home is not None else tmp_path,
    )
    return tmp_path


@pytest.fixture(autouse=True)
def no_real_recent_workspaces(tmp_path, monkeypatch):
    """Recent workspaces go to a temp file."""
    import kollabor_engine.routes.workspaces as workspaces  # type: ignore[import-not-found]

    path = tmp_path / "engine-workspaces.json"
    monkeypatch.setattr(workspaces, "_recent_path", lambda: path)
    return path


@pytest.fixture(autouse=True)
def no_real_hidden_agents(tmp_path, monkeypatch):
    """The sidebar rows the user hid go to a temp file."""
    import kollabor_engine.hidden_agents as hidden_agents  # type: ignore[import-not-found]

    path = tmp_path / "hub" / "hidden-agents.json"
    monkeypatch.setattr(hidden_agents, "hidden_path", lambda: path)
    monkeypatch.setattr(hidden_agents, "_learned", {})
    return path


@pytest.fixture(autouse=True)
def no_real_sidebar_order(tmp_path, monkeypatch):
    """The saved sidebar order goes to a temp file."""
    import kollabor_engine.sidebar_order as sidebar_order  # type: ignore[import-not-found]

    path = tmp_path / ".kollab" / "hub" / "sidebar-order.json"
    monkeypatch.setattr(sidebar_order, "order_path", lambda: path)
    return path
