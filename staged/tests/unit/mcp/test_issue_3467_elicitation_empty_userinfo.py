"""URL prompts never display embedded authority credentials."""

import pytest

from kollabor_agent.mcp_elicitation import _safe_url


def test_empty_userinfo_is_rejected():
    with pytest.raises(ValueError):
        _safe_url("https://@example.com/continue")
