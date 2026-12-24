"""Every provider the README lists has a Quick Start row (#3238).

Ollama and LM Studio run locally with no API key, so the Quick Start env-var table is
the reader's path to them. Each row names the variables docs/providers.md documents.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from kollabor_ai.profile_manager import ProfileManager
from kollabor_ai.providers.registry import create_config_from_profile

REPO_ROOT = Path(__file__).resolve().parents[2]
README = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
PROVIDERS_DOC = (REPO_ROOT / "docs" / "providers.md").read_text(encoding="utf-8")
OLLAMA_VARS = (
    "KOLLAB_OLLAMA_PROVIDER",
    "KOLLAB_OLLAMA_BASE_URL",
    "KOLLAB_OLLAMA_MODEL",
)
LMSTUDIO_VARS = (
    "KOLLAB_LMSTUDIO_PROVIDER",
    "KOLLAB_LMSTUDIO_BASE_URL",
    "KOLLAB_LMSTUDIO_MODEL",
)


def quick_start_rows() -> list[list[str]]:
    start = README.index("\n## Quick Start\n") + 1
    end = README.index("\n## ", start + 1)
    rows = []
    for line in README[start:end].splitlines():
        if line.startswith("|"):
            rows.append([cell.strip() for cell in line.strip().strip("|").split("|")])
    return rows


def readme_provider_names() -> list[str]:
    """Names in the README bullet that begins 'Pick Providers and Profiles'."""
    bullet = next(
        line for line in README.splitlines() if "Pick Providers and Profiles" in line
    )
    listed = bullet.split(": ", 1)[1].split(". ", 1)[0].replace(", or ", ", ")
    names = [name.strip() for name in listed.split(",")]
    return [name for name in names if not name.startswith("any ")]


def test_quick_start_table_has_ollama_row_with_documented_variables() -> None:
    rows = [row for row in quick_start_rows() if len(row) > 1 and row[1] == "Ollama"]
    assert len(rows) == 1, "the Quick Start env-var table needs exactly one Ollama row"
    assert "KOLLAB_OLLAMA_PROVIDER=custom" in rows[0][0]
    for name in OLLAMA_VARS:
        assert name in rows[0][0], f"the Ollama row omits {name}"
        assert name in PROVIDERS_DOC, f"{name} is not documented in docs/providers.md"


def test_every_readme_provider_has_a_quick_start_row() -> None:
    rows = [row[1] for row in quick_start_rows() if len(row) > 1 and row[1]]
    missing = [
        name
        for name in readme_provider_names()
        if not any(name.startswith(row) for row in rows)
    ]
    listed = ", ".join(missing)
    assert not missing, f"README providers with no Quick Start row: {listed}"


def test_quick_start_table_has_lmstudio_row_with_documented_variables() -> None:
    rows = [row for row in quick_start_rows() if len(row) > 1 and row[1] == "LM Studio"]
    assert len(rows) == 1, "the Quick Start table needs exactly one LM Studio row"
    assert "KOLLAB_LMSTUDIO_PROVIDER=custom" in rows[0][0]
    for name in LMSTUDIO_VARS:
        assert name in rows[0][0], f"the LM Studio row omits {name}"
        assert name in PROVIDERS_DOC, f"{name} is not documented in docs/providers.md"


def provider_config(name: str, environment: dict[str, str]):
    """The provider configuration that kollab makes from these variables."""
    mgr = ProfileManager.__new__(ProfileManager)  # skip config I/O
    mgr._profiles = {}
    with patch.dict(os.environ, environment, clear=False):
        assert mgr._try_create_profile_from_env(name) is True
    return create_config_from_profile(mgr._profiles[name].to_dict())


def kollab_variables(listing: str) -> dict[str, str]:
    lines = [line for line in listing.splitlines() if line.startswith("KOLLAB_")]
    return dict(line.split("=", 1) for line in lines)


def connection(name: str, seen: dict[str, str]) -> tuple[str, ...]:
    """Provider, address, model and key of a profile, once kollab has accepted them."""
    provider_config(name, seen)  # raises when the provider needs more than that
    address = "AZURE_ENDPOINT" if name == "azure" else "BASE_URL"
    fields = ("PROVIDER", address, "MODEL", "API_KEY")
    return tuple(seen.get(f"KOLLAB_{name.upper()}_{field}", "") for field in fields)


OLLAMA = ("custom", "http://localhost:11434/v1", "llama3.3", "")
LMSTUDIO = ("custom", "http://localhost:1234/v1", "<your-model-id>", "")


def test_providers_page_sets_up_local_models_without_a_key() -> None:
    blocks = re.findall(r"```bash\n(.*?)```", PROVIDERS_DOC, re.S)
    block = next(b for b in blocks if "KOLLAB_LMSTUDIO_MODEL" in b)
    shell = subprocess.run(
        [shutil.which("bash"), "-c", f"{block}\nenv"],
        env={"PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=True,
    )
    seen = kollab_variables(shell.stdout)
    assert connection("ollama", seen) == OLLAMA
    assert connection("lmstudio", seen) == LMSTUDIO


# Provider, address, model and key placeholder that each documented example has to reach Kollab with.
LAUNCHES = {
    ("README.md", "work"): (
        "anthropic",
        "https://api.anthropic.com",
        "claude-sonnet-5",
        "<your-anthropic-api-key>",
    ),
    ("docs/configuration.md", "work"): (
        "anthropic",
        "",
        "claude-sonnet-5",
        "<your-anthropic-api-key>",
    ),
    ("docs/reference/env-vars.md", "fast"): (
        "anthropic",
        "",
        "claude-haiku-4-5",
        "<your-anthropic-api-key>",
    ),
    ("docs/faq.md", "ollama"): OLLAMA,
    ("docs/getting-started.md", "ollama"): OLLAMA,
    ("docs/getting-started.md", "azure"): (
        "azure_openai",
        "https://your-resource.openai.azure.com",
        "gpt-5.4",
        "<your-azure-api-key>",
    ),
    ("docs/getting-started.md", "custom"): (
        "custom",
        "https://api.example.com/v1",
        "custom-model-name",
        "<your-api-key>",
    ),
}


def documented_launches() -> list[tuple[str, str, str]]:
    """Page, profile and text of every shell example that sets KOLLAB_<NAME>_* and starts that profile."""
    found = []
    for path in [REPO_ROOT / "README.md", *sorted((REPO_ROOT / "docs").rglob("*.md"))]:
        text = path.read_text(encoding="utf-8")
        for block in re.findall(r"```(?:bash|sh|shell)\n(.*?)```", text, re.S):
            for name in sorted(set(re.findall(r"^kollab --llm ([\w-]+)", block, re.M))):
                if f"KOLLAB_{name.upper()}_" in block:
                    found.append((path.relative_to(REPO_ROOT).as_posix(), name, block))
    return found


def test_every_documented_launch_is_listed_here_once() -> None:
    launches = sorted((page, name) for page, name, _block in documented_launches())
    assert launches == sorted(LAUNCHES)


@pytest.mark.skipif(sys.platform == "win32", reason="the stub is a shell script")
@pytest.mark.parametrize(("page", "name"), sorted(LAUNCHES))
def test_a_pasted_example_reaches_the_kollab_it_starts(tmp_path, page, name) -> None:
    (block,) = [b for p, n, b in documented_launches() if (p, n) == (page, name)]
    stub = tmp_path / "kollab"
    # One file per start, so a later start does not hide what an earlier one got.
    stub.write_text('#!/bin/sh\n/usr/bin/env > "$0.$2.$$"\n', encoding="utf-8")
    stub.chmod(0o755)
    subprocess.run(
        [shutil.which("bash"), "-c", block],
        env={"PATH": str(tmp_path)},
        stdin=subprocess.DEVNULL,
        check=True,
    )
    starts = [path.read_text("utf-8") for path in tmp_path.glob(f"kollab.{name}.*")]
    assert len(starts) == len(re.findall(rf"^kollab --llm {name}\b", block, re.M))
    for listing in starts:
        assert connection(name, kollab_variables(listing)) == LAUNCHES[page, name]
