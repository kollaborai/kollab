"""Creating an app under a fake registry must not bind that fake into a route."""

import importlib
import os
import subprocess
import sys
from pathlib import Path

from kollabor_engine import server


def test_chat_stream_test_does_not_leave_sidebar_registry_replaced(monkeypatch):
    routes = importlib.import_module("kollabor_engine.routes")
    sidebar_name = "kollabor_engine.routes.sidebar"
    original_sidebar = sys.modules.pop(sidebar_name, None)
    original_attr = getattr(routes, "sidebar", None)
    if hasattr(routes, "sidebar"):
        del routes.sidebar

    try:
        stream_test = importlib.import_module("test_chat_stream_input_conflict")
        stream_test.test_input_route_returns_conflict_when_client_id_has_different_content(
            monkeypatch
        )
        monkeypatch.undo()

        sidebar = importlib.import_module(sidebar_name)
        assert sidebar.get_session_registry is server.get_session_registry
    finally:
        if original_sidebar is not None:
            sys.modules[sidebar_name] = original_sidebar
            routes.sidebar = original_attr


def test_route_modules_are_preloaded_by_test_config():
    config_path = Path(__file__).with_name("conftest.py")
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import importlib.util
import pkgutil
import sys

spec = importlib.util.spec_from_file_location("engine_test_conftest", sys.argv[1])
config = importlib.util.module_from_spec(spec)
spec.loader.exec_module(config)

from kollabor_engine import routes, server

route_names = {
    f"{routes.__name__}.{module.name}"
    for module in pkgutil.iter_modules(routes.__path__)
}
missing = sorted(route_names - sys.modules.keys())
assert not missing, f"route modules were not preloaded: {missing}"
for name in sorted(route_names):
    module = sys.modules[name]
    if hasattr(module, "get_session_registry"):
        assert module.get_session_registry is server.get_session_registry, name
""",
            str(config_path),
        ],
        check=False,
        capture_output=True,
        env=os.environ.copy(),
        text=True,
    )
    assert result.returncode == 0, result.stderr
