"""uninstall.sh never expands an array bare under set -u (#3316).

macOS ships bash 3.2. There an empty array counts as unset under set -u, so a
bare "${found[@]}" on an empty array stops the script with "unbound variable".
The guarded form ${found[@]+"${found[@]}"} expands to nothing instead.

The script is read here, never run: running it stops Kollab processes on the
machine that runs the test.
"""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
UNINSTALL_SH = REPO_ROOT / "uninstall.sh"

# The guarded form. Its inner "${name[@]}" is the one bare-looking expansion allowed.
GUARDED = re.compile(r'\$\{(\w+)\[@\]\+"\$\{\1\[@\]\}"\}')
# A value expansion of an array, quoted or not. The index form ${!name[@]} is not
# matched: bash 3.2 accepts it on an empty array.
BARE = re.compile(r"\$\{(\w+)\[[@*]\]\}")


def test_uninstall_sh_has_no_bare_array_expansion() -> None:
    bare_lines = []
    text = UNINSTALL_SH.read_text(encoding="utf-8")
    for number, line in enumerate(text.splitlines(), start=1):
        if line.lstrip().startswith("#"):
            continue
        if BARE.search(GUARDED.sub("", line)):
            bare_lines.append(f"line {number}: {line.strip()}")
    assert not bare_lines, (
        "bare array expansion; bash 3.2 reads an empty array as unbound under set -u. "
        'Write it as ${name[@]+"${name[@]}"}:\n' + "\n".join(bare_lines)
    )
