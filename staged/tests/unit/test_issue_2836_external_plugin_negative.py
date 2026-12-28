"""External product plugins do not select Kollab skills (#2836)."""

from plugins.hub.plugin import HubPlugin


def test_custom_plugin_for_named_external_product_is_not_kollab_help():
    request = "Build a custom plugin for Obsidian"

    assert HubPlugin._is_kollabor_harness_help_request(request) is False
