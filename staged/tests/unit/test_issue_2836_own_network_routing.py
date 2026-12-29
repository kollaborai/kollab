"""Self-hosted network requests without Kollab branding select its guide."""

import pytest

from plugins.hub.plugin import HubPlugin


@pytest.mark.parametrize(
    "prompt_text",
    [
        "How do I use my own network?",
        "How do I use our own network?",
        "How do I use my own private network?",
    ],
)
def test_own_network_without_product_name_routes_to_harness(prompt_text):
    assert HubPlugin._is_kollabor_harness_help_request(prompt_text) is True
