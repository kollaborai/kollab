"""A plugin may set only harmless variables on a run, never proxies, certificates or shell hooks (#1028)."""

import pytest
from kollabor_plugins.agent_runs import Refused, check_request

REFUSED = [
    "SSL_CERT_FILE", "SSL_CERT_DIR", "HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY",
    "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "NODE_EXTRA_CA_CERTS", "ANTHROPIC_BASE_URL", "OPENAI_BASE_URL",
    "BASH_ENV", "ENV", "NODE_OPTIONS", "GIT_SSH_COMMAND", "GIT_CONFIG_GLOBAL", "XDG_CONFIG_HOME", "PATH", "HOME",
    "KOLLAB_X", "PYTHONPATH", "LD_PRELOAD", "PLUGIN_API_KEY",
]


def _ask(name):
    return check_request("demo", ["agents"], {"brief": "b", "folder": "/f", "env": {name: "v"}})


@pytest.mark.parametrize("name", REFUSED)
def test_refused(name):
    with pytest.raises(Refused):
        _ask(name)


@pytest.mark.parametrize("name", ["LANG", "LC_ALL", "TZ", "CI", "NO_COLOR", "PLUGIN_PR_NUMBER"])
def test_allowed(name):
    assert _ask(name)["env"] == {name: "v"}
