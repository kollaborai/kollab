"""README.md and each package README are PyPI project descriptions (#3237).

PyPI does not resolve relative links, so every link and image target in those READMEs
must be an absolute http(s) URL, a mailto address, or an in-page #anchor. A relative
target such as docs/features/providers.md renders on GitHub and returns 404 on the
PyPI project page.
"""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
READMES = [
    REPO_ROOT / "README.md",
    *sorted((REPO_ROOT / "packages").glob("*/README.md")),
]

# Markdown link or image target: ](target) or ](target "title").
MARKDOWN_TARGET = re.compile(r"\]\(\s*([^)\s]+)")
# Reference definition: [name]: target.
REFERENCE_TARGET = re.compile(r"^\s*\[[^\]]+\]:\s*(\S+)", re.M)
# HTML src or href attribute.
HTML_TARGET = re.compile(r"""\b(?:src|href)=["']([^"']+)["']""")
ABSOLUTE = ("https://", "http://", "mailto:", "#")


def test_readme_link_and_image_targets_are_absolute() -> None:
    for readme in READMES:
        text = readme.read_text(encoding="utf-8")
        targets = [
            target
            for pattern in (MARKDOWN_TARGET, REFERENCE_TARGET, HTML_TARGET)
            for target in pattern.findall(text)
        ]
        relative = [target for target in targets if not target.startswith(ABSOLUTE)]
        where = readme.relative_to(REPO_ROOT)
        message = f"{where} has relative targets that do not open on PyPI"
        assert not relative, f"{message}: {', '.join(relative)}"
