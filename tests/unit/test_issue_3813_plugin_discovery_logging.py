"""The plugin discovery regression test distinguishes errors from INFO logs (#3813)."""

import logging

import pytest

from kollabor_plugins.registry import PluginRegistry
from unit.test_issue_3354_plugin_discovery import (
    _own_plugins_package as _own_plugins_package,
)
from unit.test_issue_3354_plugin_discovery import (
    test_a_start_logs_no_error_for_the_base_class as check_discovery,
)


@pytest.mark.usefixtures("_own_plugins_package")
def test_discovery_check_ignores_info_logs(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    check_discovery(tmp_path, caplog)
    assert any(record.levelno == logging.INFO for record in caplog.records)


@pytest.mark.usefixtures("_own_plugins_package")
def test_discovery_check_still_rejects_errors(tmp_path, caplog, monkeypatch):
    original = PluginRegistry.load_all_plugins

    def load_with_error(self):
        result = original(self)
        logging.getLogger(__name__).error("discovery error")
        return result

    monkeypatch.setattr(PluginRegistry, "load_all_plugins", load_with_error)
    caplog.set_level(logging.INFO)
    with pytest.raises(AssertionError, match="discovery error"):
        check_discovery(tmp_path, caplog)
