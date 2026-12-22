"""Regression coverage for web-fetch meta description extraction."""

import asyncio
import builtins
from unittest.mock import AsyncMock, MagicMock, patch

from kollabor_agent.tool_executor import ToolExecutor


class _Response:
    status = 200
    reason = "OK"
    url = "https://example.com"
    headers = {}
    charset = "utf-8"

    def __init__(self, body):
        self.content = _Content(body.encode())

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None


class _Content:
    def __init__(self, body):
        self.body = body

    async def read(self, size):
        chunk, self.body = self.body[:size], self.body[size:]
        return chunk


def test_web_fetch_returns_meta_description_before_semantic_article():
    meta_description = "Meta description selected by web-fetch."
    article = "Semantic article should be lower priority. " * 12
    response = _Response(
        f'<meta name="description" content="{meta_description}">'
        f"<article><p>{article}</p></article>"
    )
    session = MagicMock()
    session.get.return_value = response
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=None)
    executor = ToolExecutor(
        mcp_integration=MagicMock(), event_bus=MagicMock(), terminal_timeout=10,
        mcp_timeout=20,
    )

    with (
        patch("aiohttp.ClientSession", return_value=session),
        patch.object(executor, "_playwright_fetch", new=AsyncMock(return_value="")),
    ):
        result = asyncio.run(
            executor._execute_web_fetch(
                {"type": "web_fetch", "url": "https://example.com"}
            )
        )

    assert result.success, result.error
    assert meta_description in result.output
    assert "Semantic article should be lower priority." not in result.output


def test_web_fetch_keeps_meta_description_over_playwright_article():
    meta_description = "Meta description selected by web-fetch."
    response = _Response(
        f'<meta name="description" content="{meta_description}">'
        "<article>Semantic article should be lower priority.</article>"
    )
    session = MagicMock()
    session.get.return_value = response
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=None)
    executor = ToolExecutor(
        mcp_integration=MagicMock(), event_bus=MagicMock(), terminal_timeout=10,
        mcp_timeout=20,
    )

    with (
        patch("aiohttp.ClientSession", return_value=session),
        patch.object(
            executor,
            "_playwright_fetch",
            new=AsyncMock(return_value="Rendered semantic article text. " * 30),
        ),
    ):
        result = asyncio.run(
            executor._execute_web_fetch(
                {"type": "web_fetch", "url": "https://example.com"}
            )
        )

    assert result.success, result.error
    assert meta_description in result.output
    assert "Rendered semantic article text." not in result.output


def test_web_fetch_renders_when_unselected_meta_description_is_present():
    article_body = "Structured body is short. " * 9
    semantic = "Semantic article remains under the rendering threshold. " * 5
    response = _Response(
        '<meta name="description" content="Brief metadata.">'
        '<script type="application/ld+json">'
        f'{{"@type": "Article", "articleBody": "{article_body.strip()}"}}'
        "</script>"
        f"<article><p>{semantic}</p></article>"
    )
    session = MagicMock()
    session.get.return_value = response
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=None)
    executor = ToolExecutor(
        mcp_integration=MagicMock(), event_bus=MagicMock(), terminal_timeout=10,
        mcp_timeout=20,
    )
    rendered = "Rendered page content that should fill the incomplete result. " * 12

    with (
        patch("aiohttp.ClientSession", return_value=session),
        patch.object(
            executor, "_playwright_fetch", new=AsyncMock(return_value=rendered)
        ) as playwright_fetch,
    ):
        result = asyncio.run(
            executor._execute_web_fetch(
                {"type": "web_fetch", "url": "https://example.com"}
            )
        )

    assert result.success, result.error
    assert playwright_fetch.await_count == 1
    assert rendered in result.output


def test_web_fetch_uses_playwright_when_fallback_meta_description_is_empty():
    response = _Response('<meta name="description" content=""><div>Loading</div>')
    session = MagicMock()
    session.get.return_value = response
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=None)
    executor = ToolExecutor(
        mcp_integration=MagicMock(), event_bus=MagicMock(), terminal_timeout=10,
        mcp_timeout=20,
    )
    real_import = builtins.__import__

    def import_without_bs4(name, *args, **kwargs):
        if name == "bs4" or name.startswith("bs4."):
            raise ImportError("BeautifulSoup unavailable")
        return real_import(name, *args, **kwargs)

    with (
        patch("builtins.__import__", side_effect=import_without_bs4),
        patch("aiohttp.ClientSession", return_value=session),
        patch.object(
            executor,
            "_playwright_fetch",
            new=AsyncMock(return_value="Rendered article content."),
        ) as playwright_fetch,
    ):
        result = asyncio.run(
            executor._execute_web_fetch(
                {"type": "web_fetch", "url": "https://example.com"}
            )
        )

    assert result.success, result.error
    assert "Rendered article content." in result.output
    playwright_fetch.assert_awaited_once()


def test_web_fetch_ignores_data_attributes_when_reading_meta_description():
    response = _Response(
        '<meta data-name="description" data-content="not metadata">'
        "<article>Actual article text.</article>"
    )
    session = MagicMock()
    session.get.return_value = response
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=None)
    executor = ToolExecutor(
        mcp_integration=MagicMock(), event_bus=MagicMock(), terminal_timeout=10,
        mcp_timeout=20,
    )
    real_import = builtins.__import__

    def import_without_bs4(name, *args, **kwargs):
        if name == "bs4" or name.startswith("bs4."):
            raise ImportError("BeautifulSoup unavailable")
        return real_import(name, *args, **kwargs)

    with (
        patch("builtins.__import__", side_effect=import_without_bs4),
        patch("aiohttp.ClientSession", return_value=session),
        patch.object(
            executor, "_playwright_fetch", new=AsyncMock(return_value="")
        ) as playwright_fetch,
    ):
        result = asyncio.run(
            executor._execute_web_fetch(
                {"type": "web_fetch", "url": "https://example.com"}
            )
        )

    assert result.success, result.error
    assert "Actual article text." in result.output
    assert "not metadata" not in result.output
    playwright_fetch.assert_awaited_once()


def test_regex_fallback_reads_content_attribute_not_data_content():
    html = (
        '<meta name="description" data-content="not metadata" content="Real description">'
        "<article>Actual article text.</article>"
    )

    assert ToolExecutor._html_to_text_regex(html) == "Real description"


def test_regex_fallback_ignores_name_text_inside_meta_values():
    html = (
        '<meta content="Read about name=description tags" property="og:title">'
        "<article>Actual article text.</article>"
    )

    text = ToolExecutor._html_to_text_regex(html)

    assert "Actual article text." in text
    assert "Read about name=description tags" not in text


def test_has_meta_description_ignores_data_attributes_without_bs4():
    real_import = builtins.__import__

    def import_without_bs4(name, *args, **kwargs):
        if name == "bs4" or name.startswith("bs4."):
            raise ImportError("BeautifulSoup unavailable")
        return real_import(name, *args, **kwargs)

    with patch("builtins.__import__", side_effect=import_without_bs4):
        assert not ToolExecutor._has_meta_description(
            '<meta data-name="description" data-content="not metadata">'
        )


def test_regex_fallback_keeps_unquoted_meta_content_containing_equals():
    html = "<meta name=description content=a=b><article>Actual article text.</article>"

    assert ToolExecutor._html_to_text_regex(html) == "a=b"


def test_web_fetch_preserves_greater_than_in_regex_fallback_meta_description():
    meta_description = "A > B is the title."
    response = _Response(
        f'<meta name="description" content="{meta_description}">'
        "<article>Semantic article should be lower priority. " * 20
        + "</article>"
    )
    session = MagicMock()
    session.get.return_value = response
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=None)
    executor = ToolExecutor(
        mcp_integration=MagicMock(), event_bus=MagicMock(), terminal_timeout=10,
        mcp_timeout=20,
    )
    real_import = builtins.__import__

    def import_without_bs4(name, *args, **kwargs):
        if name == "bs4" or name.startswith("bs4."):
            raise ImportError("BeautifulSoup unavailable")
        return real_import(name, *args, **kwargs)

    with (
        patch("builtins.__import__", side_effect=import_without_bs4),
        patch("aiohttp.ClientSession", return_value=session),
        patch.object(executor, "_playwright_fetch", new=AsyncMock(return_value="")),
    ):
        result = asyncio.run(
            executor._execute_web_fetch(
                {"type": "web_fetch", "url": "https://example.com"}
            )
        )

    assert result.success, result.error
    assert meta_description in result.output
    assert "Semantic article should be lower priority." not in result.output
