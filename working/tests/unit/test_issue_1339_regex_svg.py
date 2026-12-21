"""Regression coverage for self-closing SVG tags in the regex HTML fallback."""

import builtins
from unittest.mock import patch

from kollabor_agent.tool_executor import ToolExecutor


def test_regex_html_fallback_preserves_text_after_self_closing_svg():
    html = (
        "<p>Before words here.</p>"
        '<svg viewBox="0 0 10 10"/>'
        "<p>IMPORTANT_TEXT after the icon.</p>"
        "<svg><path/></svg>"
    )
    real_import = builtins.__import__

    def import_without_bs4(name, *args, **kwargs):
        if name == "bs4" or name.startswith("bs4."):
            raise ImportError("BeautifulSoup intentionally unavailable in this test")
        return real_import(name, *args, **kwargs)

    with patch("builtins.__import__", side_effect=import_without_bs4):
        text = ToolExecutor._extract_main_content(html)

    assert "Before words here." in text
    assert "IMPORTANT_TEXT after the icon." in text
    assert "<path/>" not in text
