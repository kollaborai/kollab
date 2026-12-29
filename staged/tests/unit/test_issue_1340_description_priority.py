"""Regression coverage for choosing between meta and JSON-LD descriptions (#1340)."""

import json

from kollabor_agent.tool_executor import ToolExecutor


def _jsonld_description_page(description, meta_description, body=""):
    script = (
        '<script type="application/ld+json">'
        + json.dumps({"@type": "WebPage", "description": description})
        + "</script>"
    )
    meta = f'<meta property="og:description" content="{meta_description}">'
    return script + meta + body


def test_shorter_meta_does_not_hide_longer_jsonld_description():
    jsonld = "Structured description. " * 12
    meta = "Social description. " * 7
    html = _jsonld_description_page(jsonld, meta, body="<body></body>")

    assert ToolExecutor._extract_main_content(html) == jsonld.strip()


def test_longer_meta_description_still_wins_over_shorter_jsonld_description():
    jsonld = "Structured description. " * 5
    meta = "Social description. " * 9
    html = _jsonld_description_page(jsonld, meta, body="<body></body>")

    assert ToolExecutor._extract_main_content(html) == meta.strip()


def test_jsonld_description_wins_when_meta_description_is_as_long():
    jsonld = "Structured description. " * 6
    meta = "Social summary. " * 9
    assert len(meta.strip()) == len(jsonld.strip())
    html = _jsonld_description_page(jsonld, meta, body="<body></body>")

    assert ToolExecutor._extract_main_content(html) == jsonld.strip()


def test_meta_description_does_not_outrank_longer_jsonld_in_semantic_tier():
    article = "Semantic article sentence with details. " * 6
    meta = "Meta summary sentence for the page. " * 8
    jsonld = "Structured summary sentence for the page. " * 10
    html = _jsonld_description_page(
        jsonld, meta, body=f"<article><p>{article}</p></article>"
    )

    text = ToolExecutor._extract_main_content(html)

    assert "Semantic article sentence" in text
    assert "Meta summary sentence" not in text
