"""Regression coverage for blocked web searches."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from kollabor_agent.tool_executor import ToolExecutor


def search(status, html, query="python release schedule"):
    response = MagicMock(status=status)
    response.text = AsyncMock(return_value=html)
    response.__aenter__ = AsyncMock(return_value=response)
    response.__aexit__ = AsyncMock(return_value=None)
    session = MagicMock()
    session.post.return_value = response
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=None)
    executor = ToolExecutor(mcp_integration=MagicMock(), event_bus=MagicMock())
    with patch("aiohttp.ClientSession", return_value=session):
        return asyncio.run(executor._execute_web_search({"id": "search", "query": query}))


def test_bot_check_is_a_failed_search():
    result = search(202, "<html><body>Bot check</body></html>")
    assert not result.success
    assert "blocked" in result.error.lower()
    assert "web-fetch" in result.error
    assert "202" in result.error


@pytest.mark.parametrize("status", [201, 204, 301, 403, 500])
def test_other_non_200_responses_fail(status):
    result = search(status, "<html></html>")
    assert not result.success
    assert str(status) in result.error


def test_results_are_parsed():
    html = ('<a class="result__a" href="https://example.com/">Python releases</a>'
            '<a class="result__snippet">Release schedule</a>')
    result = search(200, html)
    assert result.success
    assert "Python releases" in result.output
    assert "https://example.com/" in result.output
    assert "Release schedule" in result.output
    assert result.metadata["count"] == 1


def test_empty_results_are_successful():
    result = search(200, "<html><body>No results.</body></html>", "不存在")
    assert result.success
    assert result.output == "No results found for: 不存在"
    assert result.metadata["count"] == 0
