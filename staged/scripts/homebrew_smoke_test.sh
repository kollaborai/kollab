#!/usr/bin/env bash
#
# Smoke test for an already-installed Kollab Homebrew formula.
#
# The default mode never installs, reinstalls, upgrades, or uninstalls a
# formula. Pass --install to install only when the formula is absent. That
# writes into the selected Homebrew prefix, so use --install only with a
# disposable Homebrew installation. The temporary HOME isolates first-run
# user files; it does not isolate Homebrew's prefix.
#
# Requires macOS, Homebrew, and the Kollab tap. The tap's release workflow has
# its own macOS install/test gate; this optional local check is not that gate.
# Usage:
#   ./scripts/homebrew_smoke_test.sh [EXPECTED_VERSION]
#   ./scripts/homebrew_smoke_test.sh --install [EXPECTED_VERSION]
#
# Exits 0 on success, 1 on failure.

set -euo pipefail

INSTALL_IF_MISSING=0
EXPECTED_VERSION=""
for arg in "$@"; do
    case "$arg" in
        --install)
            INSTALL_IF_MISSING=1
            ;;
        --*)
            echo "Error: unknown option: $arg" >&2
            exit 1
            ;;
        *)
            if [[ -n "$EXPECTED_VERSION" ]]; then
                echo "Error: provide at most one expected version." >&2
                exit 1
            fi
            EXPECTED_VERSION="$arg"
            ;;
    esac
done

VERSION_CORE='(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)'
VERSION_PRERELEASE_ID='(0|[1-9][0-9]*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*)'
VERSION_BUILD_ID='[0-9A-Za-z-]+'
VERSION_RE="^${VERSION_CORE}(-${VERSION_PRERELEASE_ID}(\.${VERSION_PRERELEASE_ID})*)?(\+${VERSION_BUILD_ID}(\.${VERSION_BUILD_ID})*)?$"
if [[ -n "$EXPECTED_VERSION" && ! "$EXPECTED_VERSION" =~ $VERSION_RE ]]; then
    echo "Error: expected version is malformed: $EXPECTED_VERSION" >&2
    exit 1
fi

TAP_FORMULA="${TAP_FORMULA:-kollaborai/tap/kollab}"
BREW_BIN="${BREW_BIN:-/opt/homebrew/bin/brew}"

if [[ ! -x "$BREW_BIN" ]]; then
    BREW_BIN="$(command -v brew || true)"
fi

if [[ -z "$BREW_BIN" || ! -x "$BREW_BIN" ]]; then
    echo "Error: brew not found. Set BREW_BIN or install Homebrew." >&2
    exit 1
fi

TMP_HOME=""
TMP_CACHE=""
TMP_CONFIG=""
TMP_VERSION_OUTPUT=""

cleanup() {
    [[ -z "$TMP_HOME" ]] || rm -rf "$TMP_HOME"
    [[ -z "$TMP_CACHE" ]] || rm -rf "$TMP_CACHE"
    [[ -z "$TMP_CONFIG" ]] || rm -rf "$TMP_CONFIG"
    [[ -z "$TMP_VERSION_OUTPUT" ]] || rm -f "$TMP_VERSION_OUTPUT"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

TMP_HOME="$(mktemp -d /tmp/kollab-brew-home.XXXXXX)"
TMP_CACHE="$(mktemp -d /tmp/kollab-brew-cache.XXXXXX)"
TMP_CONFIG="$(mktemp -d /tmp/kollab-brew-config.XXXXXX)"
TMP_VERSION_OUTPUT="$(mktemp /tmp/kollab-brew-version.XXXXXX)"

export HOME="$TMP_HOME"
export HOMEBREW_CACHE="$TMP_CACHE"
export XDG_CONFIG_HOME="$TMP_CONFIG"
export HOMEBREW_NO_AUTO_UPDATE=1
export HOMEBREW_NO_INSTALL_CLEANUP=1
export HOMEBREW_NO_ENV_HINTS=1

echo "=== kollab Homebrew smoke test ==="
echo "Formula: $TAP_FORMULA"
echo "Home:    $TMP_HOME"
echo ""

echo "--- installed formula ---"
if "$BREW_BIN" list --versions "$TAP_FORMULA" >/dev/null 2>&1; then
    if [[ "$INSTALL_IF_MISSING" == 1 ]]; then
        echo "Error: $TAP_FORMULA is already installed; refusing to replace it." >&2
        exit 1
    fi
else
    if [[ "$INSTALL_IF_MISSING" != 1 ]]; then
        echo "Error: $TAP_FORMULA is not installed. Use --install only with a disposable Homebrew installation." >&2
        exit 1
    fi
    echo "Installing into the selected Homebrew prefix (--install was specified)."
    "$BREW_BIN" install "$TAP_FORMULA"
fi

echo ""
echo "--- brew test ---"
"$BREW_BIN" test "$TAP_FORMULA"

PREFIX="$("$BREW_BIN" --prefix kollab)"
KOLLAB_BIN="$PREFIX/bin/kollab"
PYTHON_BIN="$PREFIX/libexec/bin/python"

if [[ ! -x "$KOLLAB_BIN" ]]; then
    echo "Error: missing brewed kollab executable: $KOLLAB_BIN" >&2
    exit 1
fi

if [[ ! -x "$PYTHON_BIN" ]]; then
    echo "Error: missing brewed venv python: $PYTHON_BIN" >&2
    exit 1
fi

echo ""
echo "--- version ---"
"$KOLLAB_BIN" --version > "$TMP_VERSION_OUTPUT"
if od -An -v -t x1 "$TMP_VERSION_OUTPUT" | grep -Eq '(^|[[:space:]])00([[:space:]]|$)'; then
    echo "Error: invalid version output; NUL bytes are not allowed." >&2
    exit 1
fi
VERSION_OUTPUT="$(cat "$TMP_VERSION_OUTPUT"; printf '\001')"
VERSION_OUTPUT="${VERSION_OUTPUT%$'\001'}"
if [[ "$VERSION_OUTPUT" == *$'\n' ]]; then
    VERSION_OUTPUT="${VERSION_OUTPUT%$'\n'}"
fi
echo "  $VERSION_OUTPUT"

if [[ "$VERSION_OUTPUT" == *$'\n'* || "$VERSION_OUTPUT" != kollab\ * ]]; then
    echo "Error: invalid version output; expected exactly one 'kollab <version>' line." >&2
    exit 1
fi
ACTUAL_VERSION="${VERSION_OUTPUT#kollab }"
if [[ ! "$ACTUAL_VERSION" =~ $VERSION_RE ]]; then
    echo "Error: invalid version output: $VERSION_OUTPUT" >&2
    exit 1
fi
if [[ -n "$EXPECTED_VERSION" && "$ACTUAL_VERSION" != "$EXPECTED_VERSION" ]]; then
    echo "Error: expected version $EXPECTED_VERSION, got: $ACTUAL_VERSION" >&2
    exit 1
fi

echo ""
echo "--- first-run seed files ---"
"$PYTHON_BIN" - <<'PY'
from pathlib import Path

from kollabor_config.config_utils import initialize_config, initialize_system_prompt

initialize_config()
initialize_system_prompt()

prompt = Path.home() / ".kollab" / "agents" / "default" / "system_prompt.md"
section = Path.home() / ".kollab" / "agents" / "default" / "sections" / "00-header.md"

assert prompt.exists(), f"missing default agent prompt: {prompt}"
assert section.exists(), f"missing default agent section: {section}"
assert "SYSTEM PROMPT LOAD FAILURE" not in prompt.read_text(encoding="utf-8")

print(f"  default agent prompt: {prompt}")
print(f"  default agent section: {section}")
PY

echo ""
echo "=== Homebrew smoke test passed ==="
