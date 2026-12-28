"""Plugin loading never picks the base class or the example for plugin authors (#3354)."""

import logging
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from kollabor_plugins.registry import PluginRegistry, _RegistryDiscovery

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _own_plugins_package():
    """A scratch plugins folder is imported as "plugins": put the real package back afterwards."""

    def loaded():
        return {
            n: m for n, m in sys.modules.items() if n.partition(".")[0] == "plugins"
        }

    before, path = loaded(), list(sys.path)
    for name in before:
        del sys.modules[name]
    yield
    for name in loaded():
        del sys.modules[name]
    sys.modules.update(before)
    sys.path[:] = path


def _discovery(tmp_path, **files):
    root = tmp_path / "plugins"
    root.mkdir()
    (root / "__init__.py").write_text("")
    for name, source in files.items():
        (root / f"{name}.py").write_text(source)
    return _RegistryDiscovery(root)


def test_a_module_that_only_imports_the_base_class_loads_nothing(tmp_path):
    discovery = _discovery(
        tmp_path, empty_plugin="from kollabor_plugins import BasePlugin\n"
    )

    assert discovery.load_module("empty_plugin") is False
    assert discovery.loaded_classes == {}


def test_the_base_class_under_another_name_is_still_the_base_class(tmp_path):
    discovery = _discovery(
        tmp_path,
        one_plugin=(
            "from kollabor_plugins import BasePlugin as ParentPlugin\n"
            "class OnePlugin(ParentPlugin):\n    pass\n"
        ),
    )

    assert discovery.load_module("one_plugin") is True
    assert list(discovery.loaded_classes) == ["OnePlugin"]


def test_a_class_from_an_installed_package_is_loaded(tmp_path, monkeypatch):
    (tmp_path / "installed_3354.py").write_text(
        "from kollabor_plugins import BasePlugin\nclass WrappedPlugin(BasePlugin):\n    pass\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    discovery = _discovery(
        tmp_path, wrapped_plugin="from installed_3354 import WrappedPlugin\n"
    )

    assert discovery.load_module("wrapped_plugin") is True
    assert list(discovery.loaded_classes) == ["WrappedPlugin"]


def test_an_imported_class_is_not_mistaken_for_the_base_class_by_its_own_name(
    tmp_path, monkeypatch
):
    (tmp_path / "other_3354.py").write_text(
        "class BasePlugin:\n    @staticmethod\n    def get_default_config():\n        return {}\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    discovery = _discovery(
        tmp_path, other_plugin="from other_3354 import BasePlugin as OtherPlugin\n"
    )

    assert discovery.load_module("other_plugin") is True
    assert list(discovery.loaded_classes) == ["OtherPlugin"]


@pytest.mark.parametrize("name", ["BasePlugin", "ExampleContextPlugin"])
def test_a_persons_own_class_with_a_reserved_name_still_loads(tmp_path, name):
    discovery = _discovery(
        tmp_path,
        own_plugin=(
            f"class {name}:\n"
            "    @staticmethod\n    def get_config_widgets():\n        return {}\n"
        ),
    )

    assert discovery.load_module("own_plugin") is True
    assert list(discovery.loaded_classes) == [name]


def test_a_persons_copy_of_the_example_loads(tmp_path):
    example = (REPO_ROOT / "plugins" / "_example_context_plugin.py").read_text("utf-8")
    discovery = _discovery(tmp_path, example_context_plugin=example)

    assert discovery.load_module("example_context_plugin") is True
    assert list(discovery.loaded_classes) == ["ExampleContextPlugin"]


def test_a_start_logs_no_error_for_the_base_class(tmp_path, caplog):
    _discovery(
        tmp_path,
        empty_plugin="from kollabor_plugins import BasePlugin\n",
        one_plugin=(
            "from kollabor_plugins import BasePlugin\n"
            "class OnePlugin(BasePlugin):\n"
            "    def __init__(self, **_services):\n        pass\n"
        ),
    )
    registry = PluginRegistry(tmp_path / "plugins")

    with caplog.at_level(logging.ERROR):
        registry.load_all_plugins()
        started = registry.instantiate_plugins(MagicMock(), MagicMock(), MagicMock())

    assert [record.getMessage() for record in caplog.records if record.levelno >= logging.ERROR] == []
    assert "OnePlugin" in {type(plugin).__name__ for plugin in started.values()}


def test_the_bundled_plugins_load_without_the_base_class_or_the_example():
    registry = PluginRegistry(REPO_ROOT / "plugins")

    registry.load_all_plugins()

    loaded = {cls.__name__ for cls in registry.discovery.loaded_classes.values()}
    assert "HubPlugin" in loaded
    assert not {"BasePlugin", "ExampleContextPlugin"} & loaded
