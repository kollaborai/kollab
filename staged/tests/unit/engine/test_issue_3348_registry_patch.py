"""#3348: the dispatcher tests' registry patch leaves nothing behind for the test files that run after them."""

import sys

import kollabor_plugins
from kollabor_plugins import packages
from tests.unit.engine.test_issue_2081_plugin_dispatcher import _registry


def test_services_has_the_real_reader_after_the_patch(monkeypatch):
    # As in a process where nothing has imported `services` before.
    monkeypatch.delitem(sys.modules, "kollabor_plugins.services", raising=False)
    monkeypatch.delattr(kollabor_plugins, "services", raising=False)
    real = packages._read_registry
    with monkeypatch.context() as patch:
        _registry(patch)
        from kollabor_plugins import services

        assert services._read_registry is not real
    assert services._read_registry is real
