#!/usr/bin/env bash
# Kollab Uninstaller (macOS and Linux)
#
# Stops running Kollab processes, removes `kollab service` units and every
# Kollab install it finds: the release binary from install.sh, uv tool, pipx,
# pip, Homebrew, Kollab.app, the desktop .deb and AppImage. Settings,
# conversations and API keys stay unless you pass --purge. It lists everything
# first and asks before changing anything. A source checkout (an editable
# install) is reported and left alone.
#
#   curl -sS https://raw.githubusercontent.com/kollaborai/kollab/main/uninstall.sh | bash
#   curl -sS https://raw.githubusercontent.com/kollaborai/kollab/main/uninstall.sh | bash -s -- --purge
#
# Environment:
#   KOLLAB_INSTALL_DIR     where install.sh put the binary (default: ~/.local/bin)
#   KOLLAB_UNINSTALL_ROOT  prefix for system paths (/Applications, /etc); for tests

set -uo pipefail
shopt -s nullglob
# bash 3.2 (macOS) reads an empty array as unbound under set -u: expand arrays as ${a[@]+"${a[@]}"}

usage() {
    cat <<'EOF'
usage: uninstall.sh [--purge] [--dry-run] [--yes]

  --purge     also delete ~/.kollab and ~/.kollab-dev (settings, conversations,
              agents), the desktop app's data and the API keys in the OS keyring
  --dry-run   list what would be removed and change nothing
  --yes       do not ask before removing
EOF
}

PURGE=0
DRY_RUN=0
YES=0
for arg in "$@"; do
    case "$arg" in
        --purge) PURGE=1 ;;
        --dry-run) DRY_RUN=1 ;;
        --yes|-y) YES=1 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "uninstall.sh: unknown option: $arg" >&2; usage >&2; exit 2 ;;
    esac
done

ROOT="${KOLLAB_UNINSTALL_ROOT:-}"
BIN_DIR="${KOLLAB_INSTALL_DIR:-$HOME/.local/bin}"
OS="$(uname -s)"
# Processes of every Kollab copy, matched on what runs, never on an argument that
# merely mentions kollab (an agent's prompt, a shell running this script): the
# release binary or desktop app as the program, or Python running kollab's
# console script or one of its modules.
PROCESS_PATTERN='^([^ ]*/)?kollab(-desktop)?( |$)|^[^ ]*[Pp]ython[0-9.]*( -[^ ]+)* ([^ ]*/kollab( |$)|-m kollabor_|-c from kollabor_)'

STEPS=()    # what the user is told
ACTIONS=()  # the command for each step, quoted for eval
NOTES=()    # things found and left alone
PIDS=()

has() { command -v "$1" >/dev/null 2>&1; }
add() {
    local text="$1"
    shift
    STEPS+=("$text")
    ACTIONS+=("$(printf '%q ' "$@")")
}
note() { NOTES+=("$1"); }
as_root() { if [[ "$(id -u)" -eq 0 ]]; then "$@"; else sudo "$@"; fi; }

# --- actions --------------------------------------------------------------

remove_launchd() {
    launchctl bootout "gui/$(id -u)/$1" >/dev/null 2>&1
    rm -f "$2"
}

remove_systemd() {
    local failed=0
    as_root systemctl disable --now "$1" >/dev/null 2>&1 || failed=1
    as_root rm -f "$2" || failed=1
    as_root systemctl daemon-reload || failed=1
    return "$failed"
}

# SIGTERM first: a daemon can take 30 to 60 s to close its sessions.
stop_processes() {
    local pid alive _
    kill -TERM "$@" 2>/dev/null
    for _ in $(seq 60); do
        alive=0
        for pid in "$@"; do kill -0 "$pid" 2>/dev/null && alive=1; done
        [[ "$alive" -eq 0 ]] && return 0
        sleep 1
    done
    kill -KILL "$@" 2>/dev/null
    return 0
}

purge_keychain() {
    local service n
    for service in kollab kollab-dev; do
        n=0
        while [[ "$n" -lt 200 ]] && security delete-generic-password -s "$service" >/dev/null 2>&1; do
            n=$((n + 1))
        done
    done
}

purge_secret_service() {
    local service failed=0
    for service in "$@"; do
        secret-tool clear service "$service" 2>/dev/null || failed=1
    done
    return "$failed"
}

# --- find what is installed -----------------------------------------------

find_services() {
    local plist unit
    if [[ "$OS" == Darwin ]]; then
        for plist in "$HOME/Library/LaunchAgents"/ai.kollabor.kollab-*.plist; do
            add "kollab service $(basename "$plist" .plist)" remove_launchd "$(basename "$plist" .plist)" "$plist"
        done
    elif has systemctl; then
        # `kollab service` units and `kollab relay serve --install` units.
        for unit in "$ROOT/etc/systemd/system"/kollab-*.service; do
            add "kollab service $(basename "$unit") (asks for sudo)" remove_systemd "$(basename "$unit")" "$unit"
        done
    fi
}

find_processes() {
    local pid line
    has pgrep || return 0
    while IFS= read -r pid; do
        [[ -z "$pid" || "$pid" == "$$" || "$pid" == "$PPID" ]] && continue
        line="$(ps -o command= -p "$pid" 2>/dev/null | cut -c1-100)"
        [[ -z "$line" ]] && continue
        PIDS+=("$pid")
        STEPS+=("stop process $pid: $line")
        ACTIONS+=("")
    done < <(pgrep -f "$PROCESS_PATTERN" 2>/dev/null)
    if [[ "${#PIDS[@]}" -gt 0 ]]; then
        STEPS+=("")
        ACTIONS+=("$(printf '%q ' stop_processes ${PIDS[@]+"${PIDS[@]}"})")
    fi
}

find_binary() {
    local exe="$BIN_DIR/kollab" head
    # A symlink there belongs to uv or pipx; a script is a pip console script.
    [[ -f "$exe" && ! -L "$exe" ]] || return 0
    head="$(LC_ALL=C head -c 2 "$exe" 2>/dev/null)"
    [[ "$head" == "#!" ]] && return 0
    add "release binary $exe" rm -f "$exe" "$BIN_DIR/.kollab.new"
}

find_package_managers() {
    local dists editable
    # grep without -q reads the whole listing: -q quits at the first match, the
    # lister dies of SIGPIPE, and pipefail turns that into "not installed".
    if has uv && uv tool list 2>/dev/null | grep '^kollab ' >/dev/null; then
        add "uv tool install of kollab" uv tool uninstall kollab
    fi
    if has pipx && pipx list --short 2>/dev/null | grep '^kollab ' >/dev/null; then
        add "pipx install of kollab" pipx uninstall kollab
    fi
    if has brew && brew list --formula kollab >/dev/null 2>&1; then
        add "Homebrew formula kollab" brew uninstall kollab
    fi
    if has python3 && python3 -m pip show kollab >/dev/null 2>&1; then
        editable="$(python3 -m pip show kollab 2>/dev/null | sed -n 's/^Editable project location: //p')"
        if [[ -n "$editable" ]]; then
            note "source checkout at $editable (editable install in $(command -v python3)): left alone"
        else
            # kollab and the kollabor-* packages it pulls in.
            dists="$(python3 -m pip list --format=freeze 2>/dev/null | sed -En 's/^(kollab|kollabor-[a-z0-9-]*)==.*/\1/p')"
            [[ -z "$dists" ]] && dists=kollab
            # shellcheck disable=SC2086
            add "pip install of kollab in $(command -v python3)" python3 -m pip uninstall -y $dists
        fi
    fi
    if [[ -d "$HOME/.local/share/kollab/venv" ]]; then
        add "virtualenv $HOME/.local/share/kollab/venv" rm -rf "$HOME/.local/share/kollab/venv"
    fi
}

find_desktop_app() {
    local app pkg image id
    if [[ "$OS" == Darwin ]]; then
        for app in "$ROOT/Applications/Kollab.app" "$HOME/Applications/Kollab.app"; do
            [[ -d "$app" ]] || continue
            # The bundle id itself, not the string anywhere in the file.
            id="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$app/Contents/Info.plist" 2>/dev/null)"
            if [[ "$id" == ai.kollabor.kollab ]]; then
                add "desktop app $app" rm -rf "$app"
            else
                note "$app is not Kollab's (no ai.kollabor.kollab bundle id): left alone"
            fi
        done
        return 0
    fi
    if has dpkg; then
        pkg="$(dpkg -S /usr/share/kollab/runtime/kollab 2>/dev/null | cut -d: -f1)"
        [[ -n "$pkg" ]] && add "desktop app package $pkg (asks for sudo)" as_root dpkg -r "$pkg"
    fi
    for image in "$HOME/Applications" "$HOME/.local/bin" "$HOME/Downloads" "$HOME/Desktop"; do
        for app in "$image"/[Kk]ollab_*.AppImage "$image"/kollab-desktop-linux-x86_64-*.AppImage; do
            add "desktop AppImage $app" rm -f "$app"
        done
    done
}

find_data() {
    local dir service found=() keyring_services=()
    for dir in "$HOME/.kollab" "$HOME/.kollab-dev"; do
        [[ -e "$dir" ]] && found+=("$dir")
    done
    if [[ "$OS" == Darwin ]]; then
        # ai.kollabor.kollab-<folder> is a `kollab service` label, handled above.
        found+=("$HOME/Library"/*/ai.kollabor.kollab "$HOME/Library"/*/ai.kollabor.kollab.*)
    else
        for dir in "${XDG_DATA_HOME:-$HOME/.local/share}" "${XDG_CACHE_HOME:-$HOME/.cache}" "${XDG_CONFIG_HOME:-$HOME/.config}"; do
            [[ -e "$dir/ai.kollabor.kollab" ]] && found+=("$dir/ai.kollabor.kollab")
        done
    fi
    if [[ "$PURGE" -eq 0 ]]; then
        for dir in ${found[@]+"${found[@]}"}; do note "kept $dir (--purge deletes it)"; done
        return 0
    fi
    for dir in ${found[@]+"${found[@]}"}; do
        add "data $dir" rm -rf "$dir"
    done
    if [[ "$OS" == Darwin ]] && has security; then
        if security find-generic-password -s kollab >/dev/null 2>&1 \
            || security find-generic-password -s kollab-dev >/dev/null 2>&1; then
            add "API keys in the login keychain (services kollab, kollab-dev)" purge_keychain
        fi
    elif has secret-tool; then
        if [[ -n "$(secret-tool search --all service kollab 2>/dev/null)" ]]; then
            keyring_services+=(kollab)
        fi
        if [[ -n "$(secret-tool search --all service kollab-dev 2>/dev/null)" ]]; then
            keyring_services+=(kollab-dev)
        fi
        if [[ "${#keyring_services[@]}" -gt 0 ]]; then
            add "API keys in the keyring (services kollab, kollab-dev)" purge_secret_service ${keyring_services[@]+"${keyring_services[@]}"}
        fi
    fi
}

# Order matters: a service manager restarts what it owns, so services go first,
# then processes, then the programs, then data.
find_services
find_processes
find_binary
find_package_managers
find_desktop_app
find_data

if [[ "${#NOTES[@]}" -gt 0 ]]; then
    echo "Left alone:"
    for line in ${NOTES[@]+"${NOTES[@]}"}; do echo "  $line"; done
    echo
fi

count=0
for line in ${STEPS[@]+"${STEPS[@]}"}; do [[ -n "$line" ]] && count=$((count + 1)); done
if [[ "$count" -eq 0 ]]; then
    echo "Nothing to remove: no Kollab install found."
    exit 0
fi

echo "Will remove:"
for line in ${STEPS[@]+"${STEPS[@]}"}; do [[ -n "$line" ]] && echo "  $line"; done
echo

if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "Dry run: nothing changed."
    exit 0
fi

if [[ "$YES" -eq 0 ]]; then
    # `curl ... | bash` reads the script from stdin, so ask on the terminal.
    if ! { exec 3</dev/tty; } 2>/dev/null; then
        echo "No terminal to ask on. Run it again with --yes to remove the items above." >&2
        exit 1
    fi
    printf 'Continue? [y/N] '
    read -r answer <&3
    exec 3<&-
    case "$answer" in
        y|Y|yes|YES) ;;
        *) echo "Nothing changed."; exit 1 ;;
    esac
fi

FAILED=()
for i in "${!ACTIONS[@]}"; do
    [[ -z "${ACTIONS[$i]}" ]] && continue
    label="${STEPS[$i]:-stop the processes above}"
    echo "removing: $label"
    eval "${ACTIONS[$i]}" || FAILED+=("$label")
done

echo
hash -r
if has kollab; then
    echo "Still on PATH: $(command -v kollab) (not an install this script knows; a source checkout?)"
fi
echo "Project folders can hold their own .kollab/ (local agents, hooks); those stay."
if [[ "${#FAILED[@]}" -gt 0 ]]; then
    echo "Failed:"
    for line in ${FAILED[@]+"${FAILED[@]}"}; do echo "  $line"; done
    exit 1
fi
echo "Kollab is uninstalled."
