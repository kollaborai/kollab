#!/usr/bin/env bash
# Live check for uninstall.sh (#2780), run by .github/workflows/uninstall-smoke.yml.
#
# Installs Kollab for real (release binary, desktop app, `kollab service`), adds
# data, a keyring entry and decoys, runs `uninstall.sh --yes --purge`, then checks
# every install is gone and the decoys survived. It deletes this user's Kollab
# data and needs passwordless sudo on Linux: run it only on a throwaway machine
# (a CI runner or a container).

set -uo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
# The newest stable release, so a release that changes what Kollab installs
# shows up here; KOLLAB_SMOKE_VERSION pins one.
latest="$(curl -fsSLI -o /dev/null -w '%{url_effective}' https://github.com/kollaborai/kollab/releases/latest)"
VERSION="${KOLLAB_SMOKE_VERSION:-${latest##*/v}}"
echo "Kollab $VERSION"
RELEASE="https://github.com/kollaborai/kollab/releases/download/v$VERSION"
OS="$(uname -s)"
KOLLAB="$HOME/.local/bin/kollab"
FAILED=()

step() { printf '\n== %s\n' "$*"; }
check() { if eval "$2"; then echo "ok   $1"; else echo "FAIL $1"; FAILED+=("$1"); fi; }

step "release binary $VERSION with install.sh"
KOLLAB_INSTALL_METHOD=binary KOLLAB_VERSION="$VERSION" bash "$REPO/install.sh" 2>&1 | tail -2
"$KOLLAB" --version || exit 1

step "desktop app"
if [[ "$OS" == Darwin ]]; then
    arch="$(uname -m)"
    [[ "$arch" == arm64 ]] && arch=aarch64
    curl -fsSL -o /tmp/kollab.app.zip "$RELEASE/kollab-desktop-macos-$arch-$VERSION.app.zip"
    rm -rf /tmp/kollab-app && ditto -x -k /tmp/kollab.app.zip /tmp/kollab-app
    app="$(find /tmp/kollab-app -maxdepth 2 -name '*.app' -type d | head -1)"
    rm -rf /Applications/Kollab.app && mv "$app" /Applications/Kollab.app
    /usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' /Applications/Kollab.app/Contents/Info.plist
else
    curl -fsSL -o /tmp/kollab.deb "$RELEASE/kollab-desktop-linux-x86_64-$VERSION.deb"
    sudo apt-get install -y -qq /tmp/kollab.deb >/dev/null 2>&1
    dpkg -S /usr/share/kollab/runtime/kollab
    # An AppImage is removed by its path alone; an empty file stands in for the 170 MB image.
    mkdir -p "$HOME/Applications" && : >"$HOME/Applications/Kollab_$VERSION.AppImage"
fi

step "kollab service install"
mkdir -p "$HOME/proj" && cd "$HOME/proj" || exit 1
if [[ "$OS" == Darwin ]]; then
    "$KOLLAB" service install 2>&1 | tail -3
    ls "$HOME"/Library/LaunchAgents/ai.kollabor.kollab-*.plist || FAILED+=("kollab service install wrote no plist")
else
    sudo HOME="$HOME" "$KOLLAB" service install 2>&1 | tail -3
    ls /etc/systemd/system/kollab-*.service || FAILED+=("kollab service install wrote no unit")
fi
cd "$HOME" || exit 1

step "data, keyring entry and decoys"
mkdir -p "$HOME/.kollab" && echo '{}' >"$HOME/.kollab/config.json"
if [[ "$OS" == Darwin ]]; then
    mkdir -p "$HOME/Library/Caches/ai.kollabor.kollab"
    security add-generic-password -s kollab -a openai -w not-a-key
    security add-generic-password -s keep-me -a x -w not-a-key
else
    mkdir -p "$HOME/.local/share/ai.kollabor.kollab"
fi
# A process that only mentions kollab must survive.
sh -c 'sleep 900; : -m kollabor_cli_main /x/kollab' &
decoy=$!

step "uninstall.sh --dry-run"
bash "$REPO/uninstall.sh" --dry-run
check "dry run kept the binary" '[[ -e "$KOLLAB" ]]'

step "uninstall.sh --yes --purge"
bash "$REPO/uninstall.sh" --yes --purge </dev/null
# shellcheck disable=SC2034  # read by check's eval
rc=$?
check "uninstall.sh exited 0" '[[ $rc -eq 0 ]]'

step "what is left"
check "release binary gone" '[[ ! -e "$KOLLAB" ]]'
check ".kollab data gone" '[[ ! -e "$HOME/.kollab" ]]'
check "decoy process still running" 'kill -0 "$decoy" 2>/dev/null'
check "no Kollab process left" '! pgrep -f "^([^ ]*/)?kollab(-desktop)?( |$)" >/dev/null'
if [[ "$OS" == Darwin ]]; then
    check "Kollab.app gone" '[[ ! -e /Applications/Kollab.app ]]'
    check "launchd plist gone" '! ls "$HOME"/Library/LaunchAgents/ai.kollabor.kollab-*.plist >/dev/null 2>&1'
    check "launchd job gone" '! launchctl list | grep ai.kollabor.kollab- >/dev/null'
    check "app data gone" '[[ ! -e "$HOME/Library/Caches/ai.kollabor.kollab" ]]'
    check "keychain item gone" '! security find-generic-password -s kollab >/dev/null 2>&1'
    check "decoy keychain item kept" 'security find-generic-password -s keep-me >/dev/null 2>&1'
    security delete-generic-password -s keep-me >/dev/null 2>&1
else
    check "systemd unit file gone" '! ls /etc/systemd/system/kollab-*.service >/dev/null 2>&1'
    check "systemd unit not loaded" '! systemctl list-units --all "kollab-*" --no-legend | grep -v not-found | grep . >/dev/null'
    check "desktop .deb removed" '! dpkg -s kollab >/dev/null 2>&1'
    check "AppImage gone" '[[ ! -e "$HOME/Applications/Kollab_$VERSION.AppImage" ]]'
    check "app data gone" '[[ ! -e "$HOME/.local/share/ai.kollabor.kollab" ]]'
fi
kill "$decoy" 2>/dev/null

if [[ "${#FAILED[@]}" -gt 0 ]]; then
    printf '\nFailed: %s\n' "${FAILED[@]}"
    exit 1
fi
printf '\nuninstall.sh removed every install and left the decoys alone\n'
