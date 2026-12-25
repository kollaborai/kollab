"""Add every committed version to the seed hash lists in bundles/data/.

Each list maps a bundled skill or agent name to every file this repo has
committed under bundles/<kind>/<name>/: {relative path: [sha256 of each
version]}. config_utils uses it to tell an unmodified seed copy from a user's
edited one. The old seeding copied only missing files, so one seed copy can
mix versions; the check is per file, not per folder.

Run it after any change under bundles/agents/, from anywhere inside a full
(not shallow) clone; uncommitted edits are included:

    python scripts/build_seed_hashes.py agents
"""

import argparse
import hashlib
import json
import re
import subprocess
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
COMMIT = re.compile(r"[0-9a-f]{40}")
OUTPUTS = {"agents": "agent-seed-hashes.json", "skills": "skill-seed-hashes.json"}


def _git(*args: str, stdin: bytes | None = None) -> bytes:
    result = subprocess.run(
        ["git", "-c", "core.quotePath=false", *args], cwd=REPO_ROOT, input=stdin, capture_output=True
    )
    if result.returncode != 0:
        raise SystemExit(result.stderr.decode())
    return result.stdout


def _blobs(specs: list[str]) -> Iterator[bytes | None]:
    """Yield each <commit>:<path> blob, None where the commit deleted the path."""
    output = _git("cat-file", "--batch", stdin="".join(f"{spec}\n" for spec in specs).encode())
    offset = 0
    for _ in specs:
        end = output.index(b"\n", offset)
        header, offset = output[offset:end], end + 1
        if header.endswith(b" missing"):
            yield None
            continue
        size = int(header.rsplit(b" ", 1)[1])
        yield output[offset : offset + size]
        offset += size + 1


def _sha256s(kind: str, content: bytes) -> set[str]:
    versions = {content}
    if kind == "agents":
        # A Windows checkout can seed the same text with CRLF line endings.
        text = content.replace(b"\r\n", b"\n")
        versions |= {text, text.replace(b"\n", b"\r\n")}
    return {hashlib.sha256(version).hexdigest() for version in versions}


def main() -> None:
    parser = argparse.ArgumentParser(description="Rebuild a bundled seed hash list.")
    parser.add_argument("kind", choices=sorted(OUTPUTS))
    kind = parser.parse_args().kind
    root = f"bundles/{kind}"
    bundled_file = re.compile(rf"{root}/([^/]+)/(.+)")

    if _git("rev-parse", "--is-shallow-repository").strip() != b"false":
        raise SystemExit("needs the full git history: run git fetch --unshallow first")

    # first-parent diffs so a merge that resolves a conflict still
    # contributes the version it produced
    log = _git("log", "--format=%H", "--name-only", "--diff-merges=first-parent", "--", root)

    pairs: set[tuple[str, str, str, str]] = set()
    commit = ""
    for line in log.decode().splitlines():
        if COMMIT.fullmatch(line):
            commit = line
        elif match := bundled_file.fullmatch(line):
            pairs.add((commit, line, match.group(1), match.group(2)))

    # Keep every recorded version: some are not in this branch's history, and
    # dropping one would turn its seed copies into "user edits" for good.
    output = REPO_ROOT / "bundles" / "data" / OUTPUTS[kind]
    versions: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    if output.exists():
        for name, files in json.loads(output.read_text(encoding="utf-8")).items():
            for rel, hashes in files.items():
                versions[name][rel] |= set(hashes)

    ordered = sorted(pairs)
    for (_, _, name, rel), blob in zip(ordered, _blobs([f"{sha}:{path}" for sha, path, _, _ in ordered]), strict=True):
        if blob is not None:
            versions[name][rel] |= _sha256s(kind, blob)

    current = _git("ls-files", "--cached", "--others", "--exclude-standard", "--", root)
    for line in current.decode().splitlines():
        match = bundled_file.fullmatch(line)
        if match and (REPO_ROOT / line).is_file():
            versions[match.group(1)][match.group(2)] |= _sha256s(kind, (REPO_ROOT / line).read_bytes())

    data = {
        name: {rel: sorted(hashes) for rel, hashes in sorted(files.items())}
        for name, files in sorted(versions.items())
        if kind != "skills" or "SKILL.md" in files
    }
    output.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
    total = sum(len(hashes) for files in data.values() for hashes in files.values())
    print(f"wrote {output}: {len(data)} {kind}, {total} file hashes")


if __name__ == "__main__":
    main()
