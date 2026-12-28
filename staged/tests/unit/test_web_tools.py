"""Tests for web tools (web-fetch and web-search).

Tests cover:
1. Tool definition registration and metadata
2. web-fetch execution: basic fetch, truncation, invalid URLs, timeouts
3. web-search execution: basic search, result count limit

Mocks aiohttp to avoid real network calls.
"""

import asyncio
import builtins
import gzip
import json
import os
import re
import sys
import unittest
import zlib
from contextlib import contextmanager
from types import ModuleType
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp

# Ensure we can import kollabor_agent
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from kollabor_agent.tool_generators.xml_regex import build_regex_for_tool
from kollabor_agent.tool_registry import ToolRegistry
from kollabor_ai.response_parser import ResponseParser


def _run(coro):
    """Run a coroutine with a fresh event loop.

    Using asyncio.run() instead of get_event_loop().run_until_complete()
    avoids conflicts with pytest-asyncio's event loop policy.
    """
    try:
        loop = asyncio.new_event_loop()
        return loop.run_until_complete(coro)
    finally:
        loop.close()


class TestWebToolDefinitions(unittest.TestCase):
    """Verify web tool definitions are registered correctly."""

    def setUp(self):
        """Reset registry and load definitions."""
        ToolRegistry.reset()
        self.registry = ToolRegistry.get_global()

    def test_web_fetch_registered(self):
        """web-fetch tool should be in the registry."""
        tool = self.registry.get("web-fetch")
        self.assertIsNotNone(tool, "web-fetch not registered")
        self.assertEqual(tool.category, "web")
        self.assertEqual(tool.risk_level, "medium")

    def test_web_search_registered(self):
        """web-search tool should be in the registry."""
        tool = self.registry.get("web-search")
        self.assertIsNotNone(tool, "web-search not registered")
        self.assertEqual(tool.category, "web")
        self.assertEqual(tool.risk_level, "medium")

    def test_web_fetch_parameters(self):
        """web-fetch should have url (required) and max_chars (optional)."""
        tool = self.registry.get("web-fetch")
        self.assertIsNotNone(tool)

        param_names = {p.name for p in tool.parameters}
        self.assertIn("url", param_names)
        self.assertIn("max_chars", param_names)

        url_param = next(p for p in tool.parameters if p.name == "url")
        self.assertTrue(url_param.required)
        self.assertEqual(url_param.type, "string")

        max_chars_param = next(p for p in tool.parameters if p.name == "max_chars")
        self.assertFalse(max_chars_param.required)
        self.assertEqual(max_chars_param.type, "integer")
        self.assertEqual(max_chars_param.default, 5000)

    def test_web_search_parameters(self):
        """web-search should have query (required) and max_results (optional)."""
        tool = self.registry.get("web-search")
        self.assertIsNotNone(tool)

        param_names = {p.name for p in tool.parameters}
        self.assertIn("query", param_names)
        self.assertIn("max_results", param_names)

        query_param = next(p for p in tool.parameters if p.name == "query")
        self.assertTrue(query_param.required)
        self.assertEqual(query_param.type, "string")

        max_results_param = next(
            p for p in tool.parameters if p.name == "max_results"
        )
        self.assertFalse(max_results_param.required)
        self.assertEqual(max_results_param.type, "integer")
        self.assertEqual(max_results_param.default, 5)

    def test_web_fetch_xml_tag(self):
        """web-fetch should use nested XML form with web-fetch tag."""
        tool = self.registry.get("web-fetch")
        self.assertIsNotNone(tool)
        self.assertEqual(tool.xml_tag, "web-fetch")
        self.assertEqual(tool.xml_form, "nested")

    def test_web_search_xml_tag(self):
        """web-search should use nested XML form with web-search tag."""
        tool = self.registry.get("web-search")
        self.assertIsNotNone(tool)
        self.assertEqual(tool.xml_tag, "web-search")
        self.assertEqual(tool.xml_form, "nested")

    def test_web_fetch_native_name(self):
        """web-fetch native name should be web_fetch (underscore)."""
        tool = self.registry.get("web-fetch")
        self.assertIsNotNone(tool)
        self.assertEqual(tool.native_name, "web_fetch")

    def test_web_search_native_name(self):
        """web-search native name should be web_search (underscore)."""
        tool = self.registry.get("web-search")
        self.assertIsNotNone(tool)
        self.assertEqual(tool.native_name, "web_search")

    def test_web_fetch_has_examples(self):
        """web-fetch should have at least one usage example."""
        tool = self.registry.get("web-fetch")
        self.assertIsNotNone(tool)
        self.assertGreater(len(tool.examples), 0)

    def test_web_search_has_examples(self):
        """web-search should have at least one usage example."""
        tool = self.registry.get("web-search")
        self.assertIsNotNone(tool)
        self.assertGreater(len(tool.examples), 0)


def _make_mock_aiohttp_response(status=200, text="", url="https://example.com"):
    """Create a mock for an aiohttp response context manager.

    Can be used as the return value of session.get() or session.post()
    in an `async with` block.
    """
    resp = AsyncMock()
    resp.status = status
    resp.reason = "OK" if status < 400 else "Error"
    resp.text = AsyncMock(return_value=text)
    encoded = text.encode() if isinstance(text, str) else text

    class MockContent:
        def __init__(self):
            self.offset = 0

        async def read(self, size):
            chunk = encoded[self.offset : self.offset + size]
            self.offset += len(chunk)
            return chunk

    resp.content = MockContent()
    resp.headers = {}
    resp.url = url
    resp.__aenter__ = AsyncMock(return_value=resp)
    resp.__aexit__ = AsyncMock(return_value=None)
    return resp


@contextmanager
def _patch_aiohttp_session(mock_get=None, mock_post=None):
    """Patch aiohttp.ClientSession to return a mock session.

    The mock session's __aenter__ returns itself, and .get()/.post()
    return the provided mock response context managers.
    """
    mock_session = AsyncMock()
    if mock_get is not None:
        mock_session.get = MagicMock(return_value=mock_get)
    if mock_post is not None:
        mock_session.post = MagicMock(return_value=mock_post)
    mock_session.__aenter__ = AsyncMock(return_value=mock_session)
    mock_session.__aexit__ = AsyncMock(return_value=None)
    with patch("aiohttp.ClientSession", return_value=mock_session):
        yield


class TestWebFetchExecution(unittest.TestCase):
    """Tests for web-fetch tool execution via ToolExecutor."""

    def setUp(self):
        """Set up mock executor."""
        from kollabor_agent.tool_executor import ToolExecutor

        self.mcp_integration = MagicMock()
        self.event_bus = MagicMock()
        self.executor = ToolExecutor(
            mcp_integration=self.mcp_integration,
            event_bus=self.event_bus,
            terminal_timeout=10,
            mcp_timeout=20,
        )

    def test_web_fetch_basic(self):
        """Test basic URL fetch with HTML-to-text conversion."""
        tool_data = {
            "type": "web_fetch",
            "id": "web_fetch_0",
            "url": "https://example.com",
            "raw": '<web-fetch><url>https://example.com</url></web-fetch>',
        }

        mock_resp = _make_mock_aiohttp_response(
            text="<html><body><p>Hello World</p></body></html>"
        )

        with _patch_aiohttp_session(mock_get=mock_resp):
            result = _run(self.executor._execute_web_fetch(tool_data))

            self.assertTrue(result.success, f"Expected success, got error: {result.error}")
            self.assertIn("Hello World", result.output)
            # HTML tags should be stripped
            self.assertNotIn("<html>", result.output)
            self.assertNotIn("<p>", result.output)

    def test_web_fetch_extracts_json_ld_before_removing_scripts(self):
        """JSON-LD is extracted before scripts are stripped on the real fetch path."""
        from kollabor_agent.tool_executor import ToolExecutor

        article_body = "Structured article content. " * 12
        cases = [
            (
                "JSON-LD article body",
                (
                    '<script type="application/ld+json">'
                    + json.dumps({"articleBody": article_body})
                    + "</script><p>ordinary fallback</p>"
                ),
                article_body,
                "ordinary fallback",
            ),
            (
                "multiple scripts and array",
                (
                    '<script type="application/ld+json">{bad json</script>'
                    '<script type="application/ld+json">'
                    + json.dumps([
                        {"articleBody": ["not", "text"]},
                        {"articleBody": article_body},
                    ])
                    + "</script><p>ordinary fallback</p>"
                ),
                article_body,
                "ordinary fallback",
            ),
            (
                "missing fields and non-string values",
                (
                    '<script type="application/ld+json">'
                    + json.dumps(
                        [
                            {"name": "no article fields"},
                            {
                                "articleBody": ["x" * 201],
                                "description": {"text": "not a string"},
                            },
                        ]
                    )
                    + "</script><p>ordinary fallback</p>"
                ),
                "ordinary fallback",
                "not a string",
            ),
            (
                "malformed and absent JSON-LD fallback",
                (
                    '<script type="application/ld+json">{bad json</script>'
                    "<script>private script marker</script>"
                    "<pre>code marker</pre><code>inline code marker</code>"
                    "<p>ordinary fallback</p>"
                ),
                "ordinary fallback",
                "private script marker",
            ),
        ]

        for label, html, expected, excluded in cases:
            with self.subTest(label=label):
                response = _make_mock_aiohttp_response(text=html)
                with (
                    _patch_aiohttp_session(mock_get=response),
                    patch.object(
                        ToolExecutor,
                        "_playwright_fetch",
                        new=AsyncMock(return_value=""),
                    ),
                ):
                    result = _run(
                        self.executor._execute_web_fetch(
                            {"type": "web_fetch", "url": "https://example.com"}
                        )
                    )
                self.assertTrue(result.success, result.error)
                self.assertIn(expected.rstrip(), result.output)
                self.assertNotIn(excluded, result.output)
                self.assertNotIn("code marker", result.output)
                self.assertNotIn("inline code marker", result.output)

    def test_web_fetch_extracts_short_json_ld_article_body(self):
        """A concise JSON-LD-only article is still useful fetched content."""
        from kollabor_agent.tool_executor import ToolExecutor

        article_body = "A concise but complete article with useful facts and a clear conclusion."
        html = (
            '<script type="application/ld+json">'
            + json.dumps({"articleBody": article_body})
            + "</script>"
        )
        response = _make_mock_aiohttp_response(text=html)

        with (
            _patch_aiohttp_session(mock_get=response),
            patch.object(
                ToolExecutor,
                "_playwright_fetch",
                new=AsyncMock(return_value=""),
            ),
        ):
            result = _run(
                self.executor._execute_web_fetch(
                    {"type": "web_fetch", "url": "https://example.com"}
                )
            )

        self.assertTrue(result.success, result.error)
        self.assertIn(article_body, result.output)

    def test_web_fetch_keeps_short_json_ld_body_over_playwright_text(self):
        """A concise JSON-LD body is not replaced by unrelated rendered text."""
        from kollabor_agent.tool_executor import ToolExecutor

        article_body = "A concise article with useful facts and a clear conclusion."
        html = (
            '<script type="application/ld+json">'
            + json.dumps({"articleBody": article_body})
            + "</script>"
        )
        response = _make_mock_aiohttp_response(text=html)
        playwright = AsyncMock(return_value="Unrelated rendered page text. " * 30)

        with (
            _patch_aiohttp_session(mock_get=response),
            patch.object(ToolExecutor, "_playwright_fetch", new=playwright),
        ):
            result = _run(
                self.executor._execute_web_fetch(
                    {"type": "web_fetch", "url": "https://example.com"}
                )
            )

        self.assertTrue(result.success, result.error)
        self.assertIn(article_body, result.output)
        playwright.assert_not_awaited()

    def test_web_fetch_extracts_json_ld_article_inside_graph(self):
        """JSON-LD graph nodes can carry article bodies."""
        from kollabor_agent.tool_executor import ToolExecutor

        article_body = "Graph-wrapped article body. " * 5
        html = (
            '<script type="application/ld+json">'
            + json.dumps(
                {"@graph": [{"@type": "NewsArticle", "articleBody": article_body}]}
            )
            + "</script>"
        )
        response = _make_mock_aiohttp_response(text=html)

        with (
            _patch_aiohttp_session(mock_get=response),
            patch.object(
                ToolExecutor,
                "_playwright_fetch",
                new=AsyncMock(return_value=""),
            ),
        ):
            result = _run(
                self.executor._execute_web_fetch(
                    {"type": "web_fetch", "url": "https://example.com"}
                )
            )

        self.assertTrue(result.success, result.error)
        self.assertIn(article_body.rstrip(), result.output)

    def test_web_fetch_extracts_json_ld_with_type_parameters(self):
        """JSON-LD script types may include MIME parameters."""
        from kollabor_agent.tool_executor import ToolExecutor

        article_body = "Parameterized JSON-LD article body. " * 5
        html = (
            '<script type="application/ld+json; charset=utf-8">'
            + json.dumps(
                {"@graph": [{"@type": "NewsArticle", "articleBody": article_body}]}
            )
            + "</script>"
        )
        response = _make_mock_aiohttp_response(text=html)

        with (
            _patch_aiohttp_session(mock_get=response),
            patch.object(
                ToolExecutor,
                "_playwright_fetch",
                new=AsyncMock(return_value=""),
            ),
        ):
            result = _run(
                self.executor._execute_web_fetch(
                    {"type": "web_fetch", "url": "https://example.com"}
                )
            )

        self.assertTrue(result.success, result.error)
        self.assertIn(article_body.rstrip(), result.output)

    def test_web_fetch_json_ld_does_not_require_lxml(self):
        """A BeautifulSoup install without lxml can still parse web-fetch HTML."""
        from kollabor_agent.tool_executor import ToolExecutor

        article_body = "Structured article content. " * 12
        html = (
            '<script type="application/ld+json">'
            + json.dumps({"articleBody": article_body})
            + "</script>"
        )
        response = _make_mock_aiohttp_response(text=html)
        real_import = builtins.__import__

        def import_without_lxml(name, *args, **kwargs):
            if name == "lxml" or name.startswith("lxml."):
                raise ImportError("lxml intentionally unavailable in this test")
            return real_import(name, *args, **kwargs)

        with (
            _patch_aiohttp_session(mock_get=response),
            patch.object(
                ToolExecutor,
                "_playwright_fetch",
                new=AsyncMock(return_value=""),
            ),
            patch("builtins.__import__", side_effect=import_without_lxml),
        ):
            result = _run(
                self.executor._execute_web_fetch(
                    {"type": "web_fetch", "url": "https://example.com"}
                )
            )
        self.assertTrue(result.success, result.error)
        self.assertIn(article_body.rstrip(), result.output)

    def test_web_fetch_json_ld_prefers_article_body_over_descriptions(self):
        """Article content wins across scripts; a valid short description survives."""
        from kollabor_agent.tool_executor import ToolExecutor

        short_description = "short JSON-LD description marker " * 5
        article_after_short_description = "articleBody after short description " * 8
        website_description = "website metadata description marker " * 8
        news_article_body = "news article body marker " * 12
        cases = [
            (
                "short description",
                "<script type=\"application/ld+json\">"
                + json.dumps({"description": short_description})
                + "</script><p>ordinary fallback</p>",
                short_description,
            ),
            (
                "later article body",
                "<script type=\"application/ld+json\">"
                + json.dumps({"description": short_description})
                + "</script><script type=\"application/ld+json\">"
                + json.dumps({"articleBody": article_after_short_description})
                + "</script>",
                article_after_short_description,
            ),
            (
                "article body after website metadata",
                "<script type=\"application/ld+json\">"
                + json.dumps({"@type": "WebSite", "description": website_description})
                + "</script><script type=\"application/ld+json\">"
                + json.dumps({"@type": "NewsArticle", "articleBody": news_article_body})
                + "</script>",
                news_article_body,
            ),
        ]

        for label, html, expected in cases:
            with self.subTest(label=label):
                response = _make_mock_aiohttp_response(text=html)
                with (
                    _patch_aiohttp_session(mock_get=response),
                    patch.object(
                        ToolExecutor,
                        "_playwright_fetch",
                        new=AsyncMock(return_value=""),
                    ),
                ):
                    result = _run(
                        self.executor._execute_web_fetch(
                            {"type": "web_fetch", "url": "https://example.com"}
                        )
                    )
                self.assertTrue(result.success, result.error)
                self.assertIn(expected.rstrip(), result.output)

    def test_web_fetch_json_ld_skips_padded_article_teaser(self):
        """Whitespace padding cannot make a teaser shadow later article text."""
        from kollabor_agent.tool_executor import ToolExecutor

        teaser = "Short teaser" + " " * 300
        article_body = "Later article body marker. " * 12
        html = (
            '<script type="application/ld+json">'
            + json.dumps({"articleBody": teaser})
            + '</script><script type="application/ld+json">'
            + json.dumps({"articleBody": article_body})
            + "</script>"
        )
        response = _make_mock_aiohttp_response(text=html)

        with (
            _patch_aiohttp_session(mock_get=response),
            patch.object(
                ToolExecutor,
                "_playwright_fetch",
                new=AsyncMock(return_value=""),
            ),
        ):
            result = _run(
                self.executor._execute_web_fetch(
                    {"type": "web_fetch", "url": "https://example.com"}
                )
            )

        self.assertTrue(result.success, result.error)
        self.assertIn(article_body.rstrip(), result.output)

    def test_web_fetch_json_ld_collapses_internal_whitespace_for_selection(self):
        """Repeated internal whitespace cannot make a teaser beat article text."""
        article_body = "Actual later article body. " * 12
        teaser = "Short teaser" + (" " * 600) + " text"
        html = (
            '<script type="application/ld+json">'
            + json.dumps(
                [
                    {"articleBody": teaser},
                    {"articleBody": article_body},
                ]
            )
            + "</script>"
        )
        response = _make_mock_aiohttp_response(text=html)

        with (
            _patch_aiohttp_session(mock_get=response),
            patch.object(
                self.executor,
                "_playwright_fetch",
                new=AsyncMock(return_value=""),
            ),
        ):
            result = _run(
                self.executor._execute_web_fetch(
                    {"type": "web_fetch", "url": "https://example.com"}
                )
            )

        self.assertTrue(result.success, result.error)
        self.assertIn(article_body.rstrip(), result.output)

    def test_web_fetch_keeps_short_json_ld_article_over_playwright_text(self):
        """Longer rendered text must not replace a valid JSON-LD article body."""
        article_body = "JSON-LD article sentence. " * 10
        html = (
            '<script type="application/ld+json">'
            + json.dumps({"articleBody": article_body})
            + "</script>"
        )
        response = _make_mock_aiohttp_response(text=html)
        playwright = AsyncMock(return_value="unrelated rendered text. " * 30)

        with (
            _patch_aiohttp_session(mock_get=response),
            patch.object(self.executor, "_playwright_fetch", new=playwright),
        ):
            result = _run(
                self.executor._execute_web_fetch(
                    {"type": "web_fetch", "url": "https://example.com"}
                )
            )

        self.assertTrue(result.success, result.error)
        self.assertIn(article_body.rstrip(), result.output)
        playwright.assert_not_awaited()

    def test_web_fetch_json_ld_description_does_not_shadow_semantic_article(self):
        """A metadata description cannot replace longer semantic article text."""
        from kollabor_agent.tool_executor import ToolExecutor

        description = "Web page description marker. " * 12
        article_body = "Visible semantic article body marker. " * 15
        html = (
            '<script type="application/ld+json">'
            + json.dumps({"@type": "WebPage", "description": description})
            + "</script>"
            + f"<article><p>{article_body}</p></article>"
        )
        response = _make_mock_aiohttp_response(text=html)

        with (
            _patch_aiohttp_session(mock_get=response),
            patch.object(
                ToolExecutor,
                "_playwright_fetch",
                new=AsyncMock(return_value=""),
            ),
        ):
            result = _run(
                self.executor._execute_web_fetch(
                    {"type": "web_fetch", "url": "https://example.com"}
                )
            )

        self.assertTrue(result.success, result.error)
        self.assertIn(article_body.rstrip(), result.output)
        self.assertNotIn(description.rstrip(), result.output)

    def test_web_fetch_full_semantic_article_beats_json_ld_teaser(self):
        """A JSON-LD teaser cannot replace a fuller semantic article."""
        from kollabor_agent.tool_executor import ToolExecutor

        teaser = "Structured teaser sentence. " * 9
        article_body = "Full semantic article with useful details. " * 24
        html = (
            '<script type="application/ld+json">'
            + json.dumps({"@type": "NewsArticle", "articleBody": teaser})
            + "</script>"
            + f"<article><p>{article_body}</p></article>"
        )
        response = _make_mock_aiohttp_response(text=html)

        with (
            _patch_aiohttp_session(mock_get=response),
            patch.object(
                ToolExecutor,
                "_playwright_fetch",
                new=AsyncMock(return_value=""),
            ),
        ):
            result = _run(
                self.executor._execute_web_fetch(
                    {"type": "web_fetch", "url": "https://example.com"}
                )
            )

        self.assertTrue(result.success, result.error)
        self.assertIn(article_body.rstrip(), result.output)
        self.assertNotIn(teaser.rstrip(), result.output)

    def test_web_fetch_regex_fallback_strips_script_content(self):
        """The optional no-bs4 path strips script bodies before returning text."""
        from kollabor_agent.tool_executor import ToolExecutor

        html = (
            "<script>private script marker</script>"
            "<pre>code marker</pre><code>inline code marker</code>"
            "<p>ordinary fallback</p>"
        )
        real_import = builtins.__import__

        def import_without_bs4(name, *args, **kwargs):
            if name == "bs4" or name.startswith("bs4."):
                raise ImportError("BeautifulSoup intentionally unavailable in this test")
            return real_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=import_without_bs4):
            text = ToolExecutor._extract_main_content(html)
        self.assertIn("ordinary fallback", text)
        self.assertNotIn("private script marker", text)
        self.assertNotIn("code marker", text)
        self.assertNotIn("inline code marker", text)

    def test_web_fetch_extracts_meta_description_when_page_has_no_prose(self):
        """Useful meta descriptions survive extraction from sparse pages."""
        from kollabor_agent.tool_executor import ToolExecutor

        description = "A useful page summary with relevant details. " * 4
        html = (
            '<html><head><meta property="og:description" '
            f'content="{description}"></head><body></body></html>'
        )

        text = ToolExecutor._extract_main_content(html)

        self.assertIn(description.strip(), text)

    def test_web_fetch_regex_fallback_extracts_meta_description(self):
        """Meta descriptions remain available when BeautifulSoup is absent."""
        from kollabor_agent.tool_executor import ToolExecutor

        description = "A useful page summary with relevant details. " * 4
        html = (
            '<html><head><meta name="description" '
            f'content="{description}"></head><body></body></html>'
        )
        real_import = builtins.__import__

        def import_without_bs4(name, *args, **kwargs):
            if name == "bs4" or name.startswith("bs4."):
                raise ImportError("BeautifulSoup intentionally unavailable in this test")
            return real_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=import_without_bs4):
            text = ToolExecutor._extract_main_content(html)

        self.assertIn(description.strip(), text)

    def test_web_fetch_keeps_code_inside_semantic_article(self):
        """Recognized article content retains code examples before fallback."""
        from kollabor_agent.tool_executor import ToolExecutor

        prose = "Article prose for a useful guide. " * 12
        code = "def preserve_this_example(): return 42"
        html = f"<article><p>{prose}</p><pre><code>{code}</code></pre></article>"
        response = _make_mock_aiohttp_response(text=html)

        with (
            _patch_aiohttp_session(mock_get=response),
            patch.object(
                ToolExecutor,
                "_playwright_fetch",
                new=AsyncMock(return_value=""),
            ),
        ):
            result = _run(
                self.executor._execute_web_fetch(
                    {"type": "web_fetch", "url": "https://example.com"}
                )
            )

        self.assertTrue(result.success, result.error)
        self.assertIn(code, result.output)

    def test_web_fetch_filters_code_from_readability_fallback(self):
        """Non-semantic code blocks are omitted from main-content fallback."""
        from kollabor_agent.tool_executor import ToolExecutor

        code = "private code marker " * 40
        html = f"<div><pre><code>{code}</code></pre></div>"
        response = _make_mock_aiohttp_response(text=html)

        with (
            _patch_aiohttp_session(mock_get=response),
            patch.object(
                ToolExecutor,
                "_playwright_fetch",
                new=AsyncMock(return_value=""),
            ),
        ):
            result = _run(
                self.executor._execute_web_fetch(
                    {"type": "web_fetch", "url": "https://example.com"}
                )
            )

        self.assertTrue(result.success, result.error)
        self.assertNotIn("private code marker", result.output)

    def test_web_fetch_filters_closed_blocks_with_block_children(self):
        """Closed pre/code blocks are omitted even when they contain block tags."""
        from kollabor_agent.tool_executor import ToolExecutor

        html = (
            "<p>intro words</p>"
            "<pre><div>PRE_BLOCK_MARK</div></pre>"
            "<code><div>CODE_BLOCK_MARK</div></code>"
        )
        text = ToolExecutor._extract_main_content(html)

        self.assertIn("intro words", text)
        self.assertNotIn("PRE_BLOCK_MARK", text)
        self.assertNotIn("CODE_BLOCK_MARK", text)

    def test_web_fetch_regex_fallback_filters_closed_blocks_with_block_children(self):
        """The regex fallback removes closed pre/code blocks with block tags."""
        from kollabor_agent.tool_executor import ToolExecutor

        real_import = builtins.__import__

        def import_without_bs4(name, *args, **kwargs):
            if name == "bs4" or name.startswith("bs4."):
                raise ImportError("BeautifulSoup intentionally unavailable in this test")
            return real_import(name, *args, **kwargs)

        html = (
            "<p>intro words</p>"
            "<pre><div>PRE_BLOCK_MARK</div></pre>"
            "<code><div>CODE_BLOCK_MARK</div></code>"
        )
        with patch("builtins.__import__", side_effect=import_without_bs4):
            text = ToolExecutor._extract_main_content(html)

        self.assertIn("intro words", text)
        self.assertNotIn("PRE_BLOCK_MARK", text)
        self.assertNotIn("CODE_BLOCK_MARK", text)

    def test_web_fetch_preserves_block_text_inside_malformed_code(self):
        """An unclosed code wrapper cannot hide following block content."""
        from kollabor_agent.tool_executor import ToolExecutor

        visible = "visible article marker. " * 15
        html = f"<p>intro</p><code>stray<p>{visible}</p>"
        response = _make_mock_aiohttp_response(text=html)

        with (
            _patch_aiohttp_session(mock_get=response),
            patch.object(
                ToolExecutor,
                "_playwright_fetch",
                new=AsyncMock(return_value=""),
            ),
        ):
            result = _run(
                self.executor._execute_web_fetch(
                    {"type": "web_fetch", "url": "https://example.com"}
                )
            )

        self.assertTrue(result.success, result.error)
        self.assertIn(visible.strip(), result.output)

    def test_web_fetch_extract_main_false_preserves_code_text(self):
        """Full-text mode retains visible pre/code text."""
        from kollabor_agent.tool_executor import ToolExecutor

        html = "<pre><code>show me the full text</code></pre>"
        response = _make_mock_aiohttp_response(text=html)

        with (
            _patch_aiohttp_session(mock_get=response),
            patch.object(
                ToolExecutor,
                "_playwright_fetch",
                new=AsyncMock(return_value=""),
            ),
        ):
            result = _run(
                self.executor._execute_web_fetch(
                    {
                        "type": "web_fetch",
                        "url": "https://example.com",
                        "extract_main": False,
                    }
                )
            )

        self.assertTrue(result.success, result.error)
        self.assertIn("show me the full text", result.output)

    def test_web_fetch_extract_main_false_preserves_code_text_without_bs4(self):
        """The regex fallback also retains code in full-text mode."""
        from kollabor_agent.tool_executor import ToolExecutor

        real_import = builtins.__import__

        def import_without_bs4(name, *args, **kwargs):
            if name == "bs4" or name.startswith("bs4."):
                raise ImportError("BeautifulSoup intentionally unavailable in this test")
            return real_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=import_without_bs4):
            text = ToolExecutor._extract_main_content(
                "<pre><code>show me the full text</code></pre>",
                extract_main=False,
            )

        self.assertIn("show me the full text", text)

    def test_web_fetch_regex_fallback_strips_malformed_script(self):
        """The optional regex path drops unclosed and whitespace-closed scripts."""
        from kollabor_agent.tool_executor import ToolExecutor

        cases = [
            "<script>private script marker<p>visible text",
            "<script>private script marker</script ><p>visible text</p>",
        ]
        real_import = builtins.__import__

        def import_without_bs4(name, *args, **kwargs):
            if name == "bs4" or name.startswith("bs4."):
                raise ImportError("BeautifulSoup intentionally unavailable in this test")
            return real_import(name, *args, **kwargs)

        for html in cases:
            with self.subTest(html=html):
                with patch("builtins.__import__", side_effect=import_without_bs4):
                    text = ToolExecutor._extract_main_content(html)
                self.assertNotIn("private script marker", text)

    def test_web_fetch_regex_fallback_keeps_text_after_unclosed_nav(self):
        """An unclosed navigation tag cannot erase the rest of the page."""
        from kollabor_agent.tool_executor import ToolExecutor

        real_import = builtins.__import__

        def import_without_bs4(name, *args, **kwargs):
            if name == "bs4" or name.startswith("bs4."):
                raise ImportError("BeautifulSoup intentionally unavailable in this test")
            return real_import(name, *args, **kwargs)

        html = "<nav>menu</nav><nav>broken<p>visible article text</p>"
        with patch("builtins.__import__", side_effect=import_without_bs4):
            text = ToolExecutor._extract_main_content(html)

        self.assertIn("visible article text", text)

    def test_web_fetch_regex_fallback_keeps_text_after_unclosed_code(self):
        """An unclosed code wrapper cannot erase following block content."""
        from kollabor_agent.tool_executor import ToolExecutor

        real_import = builtins.__import__

        def import_without_bs4(name, *args, **kwargs):
            if name == "bs4" or name.startswith("bs4."):
                raise ImportError("BeautifulSoup intentionally unavailable in this test")
            return real_import(name, *args, **kwargs)

        html = "<p>intro</p><code>stray<p>visible article text</p>"
        with patch("builtins.__import__", side_effect=import_without_bs4):
            text = ToolExecutor._extract_main_content(html)

        self.assertIn("visible article text", text)

    def test_web_fetch_truncation(self):
        """Test that max_chars limit truncates output."""
        long_text = "A" * 50000
        html = f"<html><body><p>{long_text}</p></body></html>"

        tool_data = {
            "type": "web_fetch",
            "id": "web_fetch_0",
            "url": "https://example.com",
            "max_chars": 100,
            "raw": '<web-fetch><url>https://example.com</url><max_chars>100</max_chars></web-fetch>',
        }

        mock_resp = _make_mock_aiohttp_response(text=html)

        with _patch_aiohttp_session(mock_get=mock_resp):
            result = _run(self.executor._execute_web_fetch(tool_data))

            self.assertTrue(result.success)
            # Output includes a URL header line + truncated text + truncation marker
            self.assertLessEqual(
                len(result.output), 200,
                f"Output should be roughly truncated, got {len(result.output)} chars"
            )

    def test_web_fetch_bounds_output_and_streams_response(self):
        """The public fetch path must cap output and consume a bounded stream."""
        body = b"<html><body>" + (b"A" * 1_000_000) + b"</body></html>"

        class BoundedContent:
            def __init__(self):
                self.bytes_read = 0
                self.offset = 0

            async def read(self, size):
                chunk = body[self.offset : self.offset + size]
                self.offset += len(chunk)
                self.bytes_read += len(chunk)
                return chunk

        mock_resp = _make_mock_aiohttp_response(text=body.decode())
        mock_resp.content = BoundedContent()
        mock_resp.headers = {"Content-Length": str(len(body))}
        tool_data = {
            "id": "web_fetch_bound",
            "url": "https://example.com/article?token=secret",
            "max_chars": 100,
            "extract_main": False,
        }

        with _patch_aiohttp_session(mock_get=mock_resp):
            result = _run(self.executor._execute_web_fetch(tool_data))

        self.assertLessEqual(len(result.output), 100)
        self.assertLessEqual(mock_resp.content.bytes_read, 500_000)
        self.assertFalse(result.success)
        self.assertIn("download limit", result.error)
        mock_resp.text.assert_not_awaited()

    def test_web_fetch_rejects_invalid_output_limit(self):
        """Invalid output limits fail clearly instead of being coerced."""
        for value in (0, -1, 1.5, True, 10**100):
            with self.subTest(max_chars=value):
                result = _run(
                    self.executor._execute_web_fetch(
                        {
                            "id": "web_fetch_invalid_limit",
                            "url": "https://example.com",
                            "max_chars": value,
                        }
                    )
                )
                self.assertFalse(result.success)
                self.assertIn("max_chars", result.error)

    def test_web_fetch_accepts_numeric_limit_from_text_tag(self):
        """Nested XML extraction passes numeric fields as strings."""
        ToolRegistry.reset()
        tool = ToolRegistry.get_global().get("web-fetch")
        parser = ResponseParser()
        parser.register_plugin_tag(
            "web-fetch",
            re.compile(build_regex_for_tool(tool), re.IGNORECASE | re.DOTALL),
            "web-fetch",
            lambda match: {
                parameter.name: value.group(1).strip()
                for parameter in tool.parameters
                if (value := re.search(
                    rf"<{re.escape(parameter.name)}>(.*?)</{re.escape(parameter.name)}>",
                    match.group(1),
                    re.IGNORECASE | re.DOTALL,
                ))
            },
        )
        (tool_data,) = parser._extract_plugin_tools(
            "<web-fetch><url>https://example.com</url>"
            "<max_chars>5000</max_chars></web-fetch>"
        )
        response = _make_mock_aiohttp_response(
            text="<html><body><p>Text form works</p></body></html>"
        )

        with _patch_aiohttp_session(mock_get=response):
            result = _run(self.executor._execute_web_fetch(tool_data))

        self.assertTrue(result.success, result.error)
        self.assertIn("Text form works", result.output)

    def test_web_fetch_falls_back_for_unknown_charset(self):
        """An unrecognized server charset must not turn extraction into an error."""
        response = _make_mock_aiohttp_response(
            text="<html><body><p>Charset fallback works</p></body></html>"
        )
        response.charset = "utf8mb4"

        with _patch_aiohttp_session(mock_get=response):
            result = _run(
                self.executor._execute_web_fetch(
                    {"id": "web_fetch_charset", "url": "https://example.com"}
                )
            )

        self.assertTrue(result.success, result.error)
        self.assertIn("Charset fallback works", result.output)

    def test_web_fetch_decodes_both_deflate_wire_formats(self):
        """The deflate content encoding appears with and without a zlib wrapper."""
        body = b"<html><body><p>Deflate decoding works</p></body></html>"
        for window_bits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
            with self.subTest(window_bits=window_bits):
                compressor = zlib.compressobj(wbits=window_bits)
                compressed = compressor.compress(body) + compressor.flush()
                response = _make_mock_aiohttp_response(
                    text=compressed, url="https://example.com"
                )
                response.headers = {"Content-Encoding": "deflate"}

                with _patch_aiohttp_session(mock_get=response):
                    result = _run(
                        self.executor._execute_web_fetch(
                            {
                                "id": "web_fetch_deflate",
                                "url": "https://example.com",
                            }
                        )
                    )

                self.assertTrue(result.success, result.error)
                self.assertIn("Deflate decoding works", result.output)

    def test_web_fetch_rejects_incomplete_deflate_response(self):
        """Invalid or truncated deflate streams must not return partial text."""
        complete = zlib.compress(b"partial deflate text")
        for body in (b"x", complete[:-1]):
            with self.subTest(body_length=len(body)):
                response = _make_mock_aiohttp_response(
                    text=body, url="https://example.com"
                )
                response.headers = {"Content-Encoding": "deflate"}

                with _patch_aiohttp_session(mock_get=response):
                    result = _run(
                        self.executor._execute_web_fetch(
                            {
                                "id": "web_fetch_incomplete_deflate",
                                "url": "https://example.com",
                                "extract_main": False,
                            }
                        )
                    )

                self.assertFalse(result.success, result.output)
                self.assertIn("incomplete deflate", result.error)

    def test_web_fetch_decodes_concatenated_gzip_members(self):
        """Valid gzip members concatenated in one response must all be decoded."""
        body = gzip.compress(b"A" * 600) + gzip.compress(b"SECOND_MEMBER_SENTINEL")
        response = _make_mock_aiohttp_response(text=body, url="https://example.com")
        response.headers = {"Content-Encoding": "gzip"}

        with _patch_aiohttp_session(mock_get=response):
            result = _run(
                self.executor._execute_web_fetch(
                    {
                        "id": "web_fetch_multi_member_gzip",
                        "url": "https://example.com",
                        "extract_main": False,
                    }
                )
            )

        self.assertTrue(result.success, result.error)
        self.assertIn("SECOND_MEMBER_SENTINEL", result.output)

    def test_web_fetch_rejects_truncated_gzip_response(self):
        """A missing gzip trailer must not produce successful partial text."""
        body = gzip.compress(b"partial text " * 100)[:-8]
        response = _make_mock_aiohttp_response(text=body, url="https://example.com")
        response.headers = {"Content-Encoding": "gzip"}

        with _patch_aiohttp_session(mock_get=response):
            result = _run(
                self.executor._execute_web_fetch(
                    {
                        "id": "web_fetch_truncated_gzip",
                        "url": "https://example.com",
                        "extract_main": False,
                    }
                )
            )

        self.assertFalse(result.success, result.output)
        self.assertIn("incomplete gzip", result.error)

    def test_web_fetch_local_http_redirect_chunked_and_compressed_limits(self):
        """Exercise redirects, unknown lengths and gzip expansion over real HTTP."""

        async def run_case():
            large_body = b"Z" * 2_100_000
            compressed_body = gzip.compress(large_body)

            async def handle(reader, writer):
                request = await reader.readuntil(b"\r\n\r\n")
                path = request.split(b" ", 2)[1].split(b"?", 1)[0]
                if path == b"/redirect":
                    writer.write(
                        b"HTTP/1.1 302 Found\r\n"
                        b"Location: /chunked\r\nContent-Length: 0\r\n"
                        b"Connection: close\r\n\r\n"
                    )
                elif path == b"/chunked":
                    writer.write(
                        b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n"
                        b"Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
                    )
                    for offset in range(0, len(large_body), 32_768):
                        chunk = large_body[offset : offset + 32_768]
                        writer.write(f"{len(chunk):X}\r\n".encode() + chunk + b"\r\n")
                        await writer.drain()
                    writer.write(b"0\r\n\r\n")
                elif path == b"/malformed":
                    writer.write(
                        b"HTTP/1.1 200 OK\r\nContent-Length: invalid\r\n"
                        b"Connection: close\r\n\r\nhello"
                    )
                elif path == b"/normal":
                    normal_body = b'{"headline":"' + (b"news " * 120) + b'"}'
                    writer.write(
                        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                        + f"Content-Length: {len(normal_body)}\r\n".encode()
                        + b"Connection: close\r\n\r\n"
                        + normal_body
                    )
                else:
                    writer.write(
                        b"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n"
                        + f"Content-Length: {len(compressed_body)}\r\n".encode()
                        + b"Content-Encoding: gzip\r\nConnection: close\r\n\r\n"
                        + compressed_body
                    )
                try:
                    await writer.drain()
                except ConnectionError:
                    pass
                writer.close()
                await writer.wait_closed()

            server = await asyncio.start_server(handle, "127.0.0.1", 0)
            port = server.sockets[0].getsockname()[1]
            try:
                redirected = await self.executor._execute_web_fetch(
                    {
                        "id": "web_fetch_chunked",
                        "url": f"http://127.0.0.1:{port}/redirect",
                        "extract_main": False,
                    }
                )
                compressed = await self.executor._execute_web_fetch(
                    {
                        "id": "web_fetch_compressed",
                        "url": f"http://127.0.0.1:{port}/compressed",
                        "extract_main": False,
                    }
                )
                malformed = await self.executor._execute_web_fetch(
                    {
                        "id": "web_fetch_malformed",
                        "url": f"http://127.0.0.1:{port}/malformed?token=secret",
                    }
                )
                normal = await self.executor._execute_web_fetch(
                    {
                        "id": "web_fetch_normal",
                        "url": f"http://127.0.0.1:{port}/normal?token=secret",
                        "extract_main": False,
                    }
                )
                return redirected, compressed, malformed, normal
            finally:
                server.close()
                await server.wait_closed()

        redirected, compressed, malformed, normal = _run(run_case())
        self.assertFalse(redirected.success)
        self.assertIn("download limit", redirected.error)
        self.assertFalse(compressed.success)
        self.assertIn("decoded limit", compressed.error)
        self.assertFalse(malformed.success)
        self.assertNotIn("token=secret", malformed.error)
        self.assertTrue(normal.success)
        self.assertIn('"headline"', normal.output)
        self.assertLessEqual(len(normal.output), 5000)
        self.assertNotIn("token=secret", normal.metadata["url"])

    def test_web_fetch_bounds_playwright_fallback_output(self):
        """Fallback text is subject to the same total output budget."""
        response = _make_mock_aiohttp_response(
            text="<html><body>x</body></html>", url="https://example.com/page"
        )
        tool_data = {
            "id": "web_fetch_fallback",
            "url": "https://example.com/page",
            "max_chars": 100,
        }
        fallback = AsyncMock(return_value="fallback " * 1000)
        with (
            _patch_aiohttp_session(mock_get=response),
            patch.object(
                self.executor,
                "_playwright_fetch",
                new=fallback,
            ),
        ):
            result = _run(self.executor._execute_web_fetch(tool_data))

        self.assertTrue(result.success)
        self.assertLessEqual(len(result.output), 100)
        self.assertIn("...[truncated]", result.output)
        fallback.assert_awaited_once()
        fallback_call = fallback.await_args
        self.assertEqual(fallback_call.args, ("<html><body>x</body></html>",))
        self.assertEqual(fallback_call.kwargs["page_url"], tool_data["url"])
        self.assertEqual(fallback_call.kwargs["max_chars"], 2_000_000)
        self.assertLess(fallback_call.kwargs["max_download_bytes"], 500_000)
        self.assertLess(fallback_call.kwargs["max_decoded_bytes"], 2_000_000)
        self.assertIn("deadline", fallback_call.kwargs)

    def test_web_fetch_playwright_fallback_loads_external_script_with_budget(self):
        """Fallback scripts render when their bodies fit the shared byte cap."""

        async def run_case():
            requests = []
            page_body = (
                b'<html><body><div id="app"></div>'
                b'<script src="/redirect.js"></script></body></html>'
            )
            large_page_prefix = (
                b'<html><body><div id="app"></div>'
                b'<script src="/oversized.js"></script>'
            )
            large_page_suffix = b"</body></html>"
            large_page_body = (
                large_page_prefix
                + b" " * (499_900 - len(large_page_prefix) - len(large_page_suffix))
                + large_page_suffix
            )
            decoded_page_prefix = (
                b'<html><body><div id="app"></div>'
                b'<script src="/compressed.js"></script>'
            )
            decoded_page_body = (
                decoded_page_prefix
                + b" " * (400_000 - len(decoded_page_prefix) - len(large_page_suffix))
                + large_page_suffix
            )
            script_body = (
                b'document.getElementById("app").textContent = '
                b'"BUNDLE RENDERED TEXT";'
            )
            oversized_script_body = script_body + b" " * 2_000
            compressed_script_body = gzip.compress(script_body + b" " * 1_700_000)

            async def handle(reader, writer):
                request = await reader.readuntil(b"\r\n\r\n")
                path = request.split(b" ", 2)[1].split(b"?", 1)[0].decode()
                requests.append(path)
                if path == "/page":
                    body = page_body
                    content_type = "text/html; charset=utf-8"
                elif path == "/large":
                    body = large_page_body
                    content_type = "text/html; charset=utf-8"
                elif path == "/decoded":
                    body = decoded_page_body
                    content_type = "text/html; charset=utf-8"
                elif path == "/bundle.js":
                    body = script_body
                    content_type = "application/javascript"
                elif path == "/redirect.js":
                    body = b"redirect body"
                    content_type = "application/javascript"
                elif path == "/compressed.js":
                    body = compressed_script_body
                    content_type = "application/javascript"
                else:
                    body = oversized_script_body
                    content_type = "application/javascript"
                if path == "/redirect.js":
                    response = (
                        b"HTTP/1.1 302 Found\r\n"
                        b"Location: /bundle.js\r\n"
                        + f"Content-Length: {len(body)}\r\n".encode()
                        + f"Content-Type: {content_type}\r\n".encode()
                        + b"Connection: close\r\n\r\n"
                        + body
                    )
                elif path == "/oversized.js":
                    response = (
                        b"HTTP/1.1 200 OK\r\n"
                        b"Transfer-Encoding: chunked\r\n"
                        b"Content-Type: application/javascript\r\n"
                        b"Connection: close\r\n\r\n"
                        + f"{len(body):X}\r\n".encode()
                        + body
                        + b"\r\n0\r\n\r\n"
                    )
                elif path == "/compressed.js":
                    response = (
                        b"HTTP/1.1 200 OK\r\n"
                        + f"Content-Length: {len(body)}\r\n".encode()
                        + f"Content-Type: {content_type}\r\n".encode()
                        + b"Content-Encoding: gzip\r\n"
                        + b"Connection: close\r\n\r\n"
                        + body
                    )
                else:
                    response = (
                        b"HTTP/1.1 200 OK\r\n"
                        + f"Content-Length: {len(body)}\r\n".encode()
                        + f"Content-Type: {content_type}\r\n".encode()
                        + b"Connection: close\r\n\r\n"
                        + body
                    )
                writer.write(response)
                await writer.drain()
                writer.close()
                await writer.wait_closed()

            server = await asyncio.start_server(handle, "127.0.0.1", 0)
            port = server.sockets[0].getsockname()[1]
            page_url = f"http://127.0.0.1:{port}/page"

            class FakeRequest:
                def __init__(self, url, resource_type, navigation=False):
                    self.url = url
                    self.resource_type = resource_type
                    self._navigation = navigation

                def is_navigation_request(self):
                    return self._navigation

            class FakeRoute:
                def __init__(self, request):
                    self.request = request
                    self.fulfilled = None
                    self.aborted = False

                async def fulfill(self, **kwargs):
                    self.fulfilled = kwargs

                async def abort(self):
                    self.aborted = True

            class FakePage:
                def __init__(self):
                    self.route_handler = None
                    self.rendered_text = ""

                async def route(self, _pattern, handler):
                    self.route_handler = handler

                async def _load_external_script(self, html):
                    sources = re.findall(
                        r'<script[^>]+src=["\']([^"\']+)', html
                    )
                    for source in sources:
                        route = FakeRoute(
                            FakeRequest(
                                f"http://127.0.0.1:{port}{source}", "script"
                            )
                        )
                        await self.route_handler(route)
                        if route.fulfilled is not None:
                            body = route.fulfilled.get("body", b"")
                            if isinstance(body, str):
                                body = body.encode()
                            if b"BUNDLE RENDERED TEXT" in body:
                                self.rendered_text = "BUNDLE RENDERED TEXT"
                    image_route = FakeRoute(
                        FakeRequest(
                            f"http://127.0.0.1:{port}/pixel.png", "image"
                        )
                    )
                    await self.route_handler(image_route)
                    self.image_request_aborted = image_route.aborted

                async def set_content(self, html, **_kwargs):
                    await self._load_external_script(html)

                async def goto(self, url, **_kwargs):
                    document = FakeRoute(
                        FakeRequest(url, "document", navigation=True)
                    )
                    await self.route_handler(document)
                    if document.fulfilled is None:
                        return
                    body = document.fulfilled.get("body", b"")
                    if isinstance(body, bytes):
                        body = body.decode("utf-8")
                    await self._load_external_script(body)

                def locator(self, _selector):
                    return self

                async def evaluate(self, _expression, _limit):
                    return self.rendered_text

            class FakeBrowser:
                def __init__(self, page):
                    self.page = page

                async def new_page(self):
                    return self.page

                async def close(self):
                    pass

            class FakeChromium:
                def __init__(self, page):
                    self.page = page

                async def launch(self, **_kwargs):
                    return FakeBrowser(self.page)

            class FakePlaywrightContext:
                def __init__(self, page):
                    self.chromium = FakeChromium(page)

                async def __aenter__(self):
                    return self

                async def __aexit__(self, *_args):
                    pass

            pages = []

            def fake_async_playwright():
                page = FakePage()
                pages.append(page)
                return FakePlaywrightContext(page)

            async_api = ModuleType("playwright.async_api")
            async_api.async_playwright = fake_async_playwright
            playwright = ModuleType("playwright")
            playwright.__path__ = []
            try:
                with patch.dict(
                    sys.modules,
                    {
                        "playwright": playwright,
                        "playwright.async_api": async_api,
                    },
                ):
                    normal = await self.executor._execute_web_fetch(
                        {"id": "web_fetch_script", "url": page_url}
                    )
                    large = await self.executor._execute_web_fetch(
                        {
                            "id": "web_fetch_script_over_budget",
                            "url": f"http://127.0.0.1:{port}/large",
                        }
                    )
                    decoded = await self.executor._execute_web_fetch(
                        {
                            "id": "web_fetch_script_decoded_over_budget",
                            "url": f"http://127.0.0.1:{port}/decoded",
                        }
                    )
            finally:
                server.close()
                await server.wait_closed()

            return normal, large, decoded, requests, pages

        normal, large, decoded, requests, pages = _run(run_case())
        self.assertTrue(normal.success)
        self.assertIn("BUNDLE RENDERED TEXT", normal.output)
        self.assertTrue(large.success)
        self.assertNotIn("BUNDLE RENDERED TEXT", large.output)
        self.assertTrue(decoded.success)
        self.assertNotIn("BUNDLE RENDERED TEXT", decoded.output)
        self.assertEqual(requests.count("/redirect.js"), 1)
        self.assertEqual(requests.count("/bundle.js"), 1)
        self.assertEqual(requests.count("/oversized.js"), 1)
        self.assertEqual(requests.count("/compressed.js"), 1)
        self.assertTrue(pages[0].image_request_aborted)
        self.assertEqual(pages[1].rendered_text, "")
        self.assertEqual(pages[2].rendered_text, "")

    def test_web_fetch_accepts_exact_download_limit_without_content_length(self):
        """A body exactly at the download cap is allowed without a length header."""

        async def run_case():
            body = b"x" * 500_000

            async def handle(reader, writer):
                request = await reader.readuntil(b"\r\n\r\n")
                path = request.split(b" ", 2)[1]
                if path == b"/redirect":
                    response = b"HTTP/1.1 302 Found\r\nLocation: /empty\r\n"
                    response_body = body
                elif path == b"/empty":
                    response = b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n"
                    response_body = b""
                else:
                    response = b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n"
                    response_body = body
                writer.write(
                    response + b"Connection: close\r\n\r\n" + response_body
                )
                await writer.drain()
                writer.close()
                await writer.wait_closed()

            server = await asyncio.start_server(handle, "127.0.0.1", 0)
            port = server.sockets[0].getsockname()[1]
            try:
                direct = await self.executor._execute_web_fetch(
                    {
                        "id": "web_fetch_exact_cap",
                        "url": f"http://127.0.0.1:{port}/body",
                        "extract_main": False,
                    }
                )
                redirected = await self.executor._execute_web_fetch(
                    {
                        "id": "web_fetch_exact_redirect_cap",
                        "url": f"http://127.0.0.1:{port}/redirect",
                        "extract_main": False,
                    }
                )
                return direct, redirected
            finally:
                server.close()
                await server.wait_closed()

        direct, redirected = _run(run_case())
        self.assertTrue(direct.success, direct.error)
        self.assertTrue(redirected.success, redirected.error)

    def test_web_fetch_overflow_check_reads_at_most_one_extra_byte(self):
        """Unknown-length oversized bodies stop after one overflow byte."""
        body = b"x" * 1_000_000

        class BoundedContent:
            def __init__(self):
                self.offset = 0

            async def read(self, size):
                chunk = body[self.offset : self.offset + size]
                self.offset += len(chunk)
                return chunk

        response = _make_mock_aiohttp_response()
        response.content = BoundedContent()
        response.headers = {}
        with _patch_aiohttp_session(mock_get=response):
            result = _run(
                self.executor._execute_web_fetch(
                    {"id": "web_fetch_overflow", "url": "https://example.com"}
                )
            )

        self.assertFalse(result.success)
        self.assertIn("download limit", result.error)
        self.assertEqual(response.content.offset, 500_001)

    def test_web_fetch_cancellation_closes_response(self):
        """Cancellation during streaming propagates and closes the response."""

        async def run_case():
            started = asyncio.Event()
            response = _make_mock_aiohttp_response()

            class BlockingContent:
                async def read(self, _size):
                    started.set()
                    await asyncio.Event().wait()

            response.content = BlockingContent()
            with _patch_aiohttp_session(mock_get=response):
                task = asyncio.create_task(
                    self.executor._execute_web_fetch(
                        {"id": "web_fetch_cancel", "url": "https://example.com"}
                    )
                )
                await started.wait()
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
            return response.__aexit__.await_count

        self.assertEqual(_run(run_case()), 1)

    def test_web_fetch_redirects_share_total_timeout(self):
        """The timeout covers the complete redirect chain, not each hop."""
        import aiohttp

        async def run_case():
            body = b"<html><body>done " + b"x" * 600 + b"</body></html>"

            async def handle(reader, writer):
                request = await reader.readuntil(b"\r\n\r\n")
                path = request.split(b" ", 2)[1]
                await asyncio.sleep(0.06)
                if path == b"/one":
                    response = (
                        b"HTTP/1.1 302 Found\r\nLocation: /two\r\n"
                        b"Content-Length: 0\r\nConnection: close\r\n\r\n"
                    )
                elif path == b"/two":
                    response = (
                        b"HTTP/1.1 302 Found\r\nLocation: /three\r\n"
                        b"Content-Length: 0\r\nConnection: close\r\n\r\n"
                    )
                else:
                    response = (
                        b"HTTP/1.1 200 OK\r\nContent-Length: "
                        + str(len(body)).encode()
                        + b"\r\nConnection: close\r\n\r\n"
                        + body
                    )
                writer.write(response)
                await writer.drain()
                writer.close()
                await writer.wait_closed()

            server = await asyncio.start_server(handle, "127.0.0.1", 0)
            port = server.sockets[0].getsockname()[1]
            timeout = aiohttp.ClientTimeout(total=0.15)
            try:
                with patch("aiohttp.ClientTimeout", return_value=timeout):
                    return await self.executor._execute_web_fetch(
                        {
                            "id": "web_fetch_redirect_timeout",
                            "url": f"http://127.0.0.1:{port}/one",
                            "extract_main": False,
                        }
                    )
            finally:
                server.close()
                await server.wait_closed()

        result = _run(run_case())
        self.assertFalse(result.success, result.output)
        self.assertIn("timeout", result.error.lower())

    def test_web_fetch_invalid_url(self):
        """Test error handling for invalid URLs."""
        tool_data = {
            "type": "web_fetch",
            "id": "web_fetch_0",
            "url": "not-a-valid-url",
            "raw": '<web-fetch><url>not-a-valid-url</url></web-fetch>',
        }

        # URL validation rejects before any network call
        result = _run(self.executor._execute_web_fetch(tool_data))

        self.assertFalse(result.success)
        self.assertIsNotNone(result.error)

    def test_web_fetch_timeout(self):
        """Test timeout handling."""
        tool_data = {
            "type": "web_fetch",
            "id": "web_fetch_0",
            "url": "https://slow-server.example.com",
            "raw": '<web-fetch><url>https://slow-server.example.com</url></web-fetch>',
        }

        mock_session = AsyncMock()
        mock_session.get = MagicMock(side_effect=asyncio.TimeoutError())
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        with patch("aiohttp.ClientSession", return_value=mock_session):
            result = _run(self.executor._execute_web_fetch(tool_data))

            self.assertFalse(result.success)
            self.assertIsNotNone(result.error)
            self.assertIn("timeout", result.error.lower())

    def test_web_fetch_missing_url(self):
        """Test error when url parameter is missing."""
        tool_data = {
            "type": "web_fetch",
            "id": "web_fetch_0",
            "raw": '<web-fetch></web-fetch>',
        }

        result = _run(self.executor._execute_web_fetch(tool_data))

        self.assertFalse(result.success)
        self.assertIsNotNone(result.error)

    def test_web_fetch_http_error(self):
        """Test handling of HTTP error status codes (404, 500)."""
        tool_data = {
            "type": "web_fetch",
            "id": "web_fetch_0",
            "url": "https://example.com/nonexistent",
            "raw": '<web-fetch><url>https://example.com/nonexistent</url></web-fetch>',
        }

        mock_resp = _make_mock_aiohttp_response(status=404, text="Not Found")

        with _patch_aiohttp_session(mock_get=mock_resp):
            result = _run(self.executor._execute_web_fetch(tool_data))

            self.assertFalse(result.success)
            self.assertIsNotNone(result.error)

    def test_web_fetch_html_to_text(self):
        """Test that HTML stripping removes script/style/nav tags."""
        html = (
            "<html><head><script>evil()</script>"
            "<style>body{color:red}</style></head>"
            "<nav>Home About</nav>"
            "<body><p>Main content here</p>"
            "<footer>Copyright</footer></body></html>"
        )

        text = self.executor._html_to_text(html)

        self.assertIn("Main content here", text)
        self.assertNotIn("evil()", text)
        self.assertNotIn("color:red", text)
        self.assertNotIn("Copyright", text)

    def test_html_extraction_falls_back_when_lxml_is_unavailable(self):
        """HTML extraction should work without the optional lxml parser."""
        class FeatureNotFound(Exception):
            pass

        class ParsedHtml:
            def find_all(self, *_args):
                return []

            def get_text(self):
                return "Parser fallback works"

        parser_calls = []

        def without_lxml(markup, features):
            parser_calls.append(features)
            if features == "lxml":
                raise FeatureNotFound("lxml parser is unavailable")
            return ParsedHtml()

        fake_bs4 = ModuleType("bs4")
        fake_bs4.BeautifulSoup = without_lxml
        fake_exceptions = ModuleType("bs4.exceptions")
        fake_exceptions.FeatureNotFound = FeatureNotFound
        fake_bs4.exceptions = fake_exceptions

        html = "<html><body><main>Parser fallback works</main></body></html>"
        with patch.dict(
            sys.modules,
            {"bs4": fake_bs4, "bs4.exceptions": fake_exceptions},
        ):
            text = self.executor._extract_main_content(html, extract_main=False)

        self.assertEqual(text, "Parser fallback works")
        self.assertEqual(parser_calls, ["lxml", "html.parser"])


class TestWebSearchExecution(unittest.TestCase):
    """Tests for web-search tool execution via ToolExecutor."""

    def setUp(self):
        """Set up mock executor."""
        from kollabor_agent.tool_executor import ToolExecutor

        self.mcp_integration = MagicMock()
        self.event_bus = MagicMock()
        self.executor = ToolExecutor(
            mcp_integration=self.mcp_integration,
            event_bus=self.event_bus,
            terminal_timeout=10,
            mcp_timeout=20,
        )

    def _make_search_html(self, results):
        """Build mock DuckDuckGo HTML with given results.

        Args:
            results: list of (title, url, snippet) tuples
        """
        items = []
        for title, url, snippet in results:
            items.append(
                f'<div class="result">'
                f'<a class="result__a" href="//duckduckgo.com/l/?uddg={url}">{title}</a>'
                f'<a class="result__snippet">{snippet}</a>'
                f'</div>'
            )
        return f'<html><body>{"".join(items)}</body></html>'

    def test_web_search_basic(self):
        """Test basic search returns parsed results."""
        search_html = self._make_search_html([
            ("Python docs", "https%3A%2F%2Fdocs.python.org", "The official Python documentation"),
            ("Python tutorial", "https%3A%2F%2Ftutorial.python.org", "Learn Python step by step"),
        ])

        tool_data = {
            "type": "web_search",
            "id": "web_search_0",
            "query": "python documentation",
            "raw": '<web-search><query>python documentation</query></web-search>',
        }

        mock_resp = _make_mock_aiohttp_response(text=search_html)

        with _patch_aiohttp_session(mock_post=mock_resp):
            result = _run(self.executor._execute_web_search(tool_data))

            self.assertTrue(result.success, f"Expected success, got error: {result.error}")
            self.assertTrue(
                "Python docs" in result.output or
                "docs.python.org" in result.output or
                "python" in result.output.lower()
            )

    def test_web_search_max_results(self):
        """Test that max_results limits the number of returned results."""
        results_data = [
            (f"Result {i}", f"https%3A%2F%2Fexample.com%2F{i}", f"Snippet {i}")
            for i in range(10)
        ]
        search_html = self._make_search_html(results_data)

        tool_data = {
            "type": "web_search",
            "id": "web_search_0",
            "query": "test query",
            "max_results": 3,
            "raw": '<web-search><query>test query</query><max_results>3</max_results></web-search>',
        }

        mock_resp = _make_mock_aiohttp_response(text=search_html)

        with _patch_aiohttp_session(mock_post=mock_resp):
            result = _run(self.executor._execute_web_search(tool_data))

            self.assertTrue(result.success, f"Expected success, got error: {result.error}")
            result_count = result.output.count("https://example.com/")
            self.assertLessEqual(
                result_count, 3,
                f"Should return at most 3 results, got {result_count}"
            )

    def test_web_search_missing_query(self):
        """Test error when query parameter is missing."""
        tool_data = {
            "type": "web_search",
            "id": "web_search_0",
            "raw": '<web-search></web-search>',
        }

        result = _run(self.executor._execute_web_search(tool_data))

        self.assertFalse(result.success)
        self.assertIsNotNone(result.error)

    def test_web_search_network_error(self):
        """Test error handling when search endpoint is unreachable."""
        tool_data = {
            "type": "web_search",
            "id": "web_search_0",
            "query": "test query",
            "raw": '<web-search><query>test query</query></web-search>',
        }

        mock_session = AsyncMock()
        mock_session.post = MagicMock(side_effect=aiohttp.ClientError("Connection refused"))
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        with patch("aiohttp.ClientSession", return_value=mock_session):
            result = _run(self.executor._execute_web_search(tool_data))

            self.assertFalse(result.success)
            self.assertIsNotNone(result.error)


if __name__ == "__main__":
    unittest.main()
