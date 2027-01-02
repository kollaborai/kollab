#!/usr/bin/env bash
# Keep a relay on the newest kollab release on PyPI. kollab-relay-update.timer runs it.
#
# Each run: when PyPI's newest kollab is newer than the one this relay runs, install it
# into a new release directory beside the running one, point the kollab-relay drop-in
# at it, restart, and keep it once health is ok. If health is not ok within 20 s, the
# old drop-in goes back and that version is never tried again. Devices that have not
# updated keep working: within a protocol version both sides ignore what they do not
# know, and a breaking change is a new version served beside the old one
# (docs/specs/agent-public-beacon.md#versioning).
#
# A release takes about 250 MB, so each run removes the old ones (see prune).
#
# usage: autoupdate.sh [--check | --prune]
#   --check   print the decision and change nothing
#   --prune   only remove old releases; needs no network
#
# Environment, defaults matching scripts/relay/deploy_relay.sh:
#   RELAY_HOME    ~/.local/share/kollab-relay: releases/, version, failed, update.lock
#   RELAY_CONFIG  ~/.config/kollab-relay/runtime.json
#   DROPIN        /etc/systemd/system/kollab-relay.service.d/source-v2.conf
#   SERVICE       kollab-relay.service
#   PYTHON        python3 (the interpreter each release's venv is built from)
#   PROC          /proc
#
# Install (as the user the relay runs as; it needs passwordless `sudo -n` for cp, tee
# and systemctl, like deploy_relay.sh, and for python3, which looks for releases in use):
#   cp scripts/relay/autoupdate.sh ~/.local/share/kollab-relay/autoupdate.sh
#   echo 0.13.0 > ~/.local/share/kollab-relay/version     # the version running now
#   sudo cp kollab-relay-update.service.example /etc/systemd/system/kollab-relay-update.service   # set User=
#   sudo cp kollab-relay-update.timer.example /etc/systemd/system/kollab-relay-update.timer
#   sudo systemctl enable --now kollab-relay-update.timer
# Log: journalctl -u kollab-relay-update
set -euo pipefail

RELAY_HOME=${RELAY_HOME:-$HOME/.local/share/kollab-relay}
RELAY_CONFIG=${RELAY_CONFIG:-$HOME/.config/kollab-relay/runtime.json}
DROPIN=${DROPIN:-/etc/systemd/system/kollab-relay.service.d/source-v2.conf}
SERVICE=${SERVICE:-kollab-relay.service}
PYTHON=${PYTHON:-python3}
PROC=${PROC:-/proc}

exec 9>"$RELAY_HOME/update.lock"
flock -n 9 || exit 0  # a run is already in progress

# Print the releases that a systemd unit or drop-in, a rollback or a running process names, has open or reaches through
# a link. Fails and says why when one of them cannot be read. Runs as root: a process shows other users only its arguments.
# usage: look <pattern of a release's name> <folders of the system's units, one per line> <folders of the user's units>
look() {
  sudo -n "$PYTHON" -I - "$RELAY_HOME" "$PROC" "$HOME" "$@" <<'PY'
import os, re, sys
from bisect import bisect
from errno import EINVAL, ELOOP, ENAMETOOLONG, ENOENT, ENOTDIR, ESRCH
from functools import cache
from pathlib import Path
from stat import S_IFDIR, S_IFMT, S_IFREG

relay, proc = Path(sys.argv[1]), Path(sys.argv[2])
home, name_of_a_release, system_units, user_units = sys.argv[3:]
used, looked = set(), set()

def ask(question, path, nothing=""):
    """The answer, or nothing when nothing is there: a path can lead nowhere or name no link, a process can end meanwhile,
    and one of the kernel has no program. EINVAL also comes from one that ended while its parent did not ask yet. Every
    other error ends the look."""
    try:
        return question(path)
    except OSError as error:
        if error.errno not in (EINVAL, ELOOP, ENAMETOOLONG, ENOENT, ENOTDIR, ESRCH):
            raise
        return nothing

@cache
def kind(path):
    return ask(lambda path: S_IFMT(os.stat(path).st_mode), path)

@cache
def real(path):
    return ask(lambda path: os.path.realpath(path, strict=True), path) or os.path.realpath(path)

def note(text):
    """Every release whose name is in the text."""
    used.update(re.findall(name_of_a_release, text))

@cache
def follow(line):
    """Those as well that a path in the line leads to. A path can hold blanks or quotes, so each end is tried for as long
    as the folder before it exists."""
    note(line)
    ends = [found.start() for found in re.finditer(r"[\s\"'=:;,]|$", line)]
    for begin in (found.start() for found in re.finditer("/", line)):
        for path in (line[begin:end] for end in ends[bisect(ends, begin):]):
            if kind(os.path.dirname(path)) != S_IFDIR:
                break
            note(real(path) + "/")

def sign(escaped):
    kind, digits = escaped[1:2], escaped[2:]
    if digits and kind in b"01234567":
        return bytes([int(escaped[1:], 8) % 256])
    if digits and kind == b"x":
        return bytes([int(digits, 16)])
    if digits:
        return chr(min(int(digits, 16), 0x10FFFF)).encode(errors="replace")
    return bytes([dict(zip(b"abfnrtvs", b"\a\b\f\n\r\t\v ")).get(kind[0], kind[0])]) if kind else b""

def as_command(line):
    """Quotes and escaped signs as "Quoting" in systemd.service(5) says. Quotes can also begin and end inside a word."""
    read, quote = b"", b""
    escape = rb"(?s)(\\(?:x[0-9a-fA-F]{2}|[0-7]{3}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|.|$))|(.)"
    for escaped, char in re.findall(escape, line):
        if escaped:
            read += sign(escaped)
        elif char == quote:
            quote = b""
        elif not quote and char in b"\"'":
            quote = char
        else:
            read += char
    return read

def follow_unit(file, home):
    """The lines as systemd.syntax(7) says: without notes, and each with the lines that go on after a backslash. Then
    each path as it is written and as in a command. Of the specifiers only %h and %% are known here."""
    text = re.sub(rb"(?m)^[ \t]*[#;].*\n?", b"", file.read_bytes())
    text = re.sub(rb"(?s)\\.", lambda found: found[0].replace(b"\\\n", b" "), text)
    for line in text.split(b"\n"):
        for read in (line, as_command(line), as_command(line).replace(b"$$", b"$")):
            read = os.fsdecode(read).replace("\0", " ")
            follow(re.sub("%[%h]", lambda found: home if found[0] == "%h" else "%", read))

def units(path, home):
    target = ask(os.readlink, path)
    if target:
        note(target)
        note(real(path))
    if real(path) in looked:
        return
    looked.add(real(path))
    if kind(path) == S_IFDIR:
        for name in os.listdir(path):
            units(path / name, home)
    elif kind(path) == S_IFREG:
        follow_unit(path, home)

try:
    for folders, its_home in ((system_units, "/root"), (user_units, home)):
        for folder in folders.splitlines():
            units(Path(folder), its_home)
    # Each update leaves a backup and their names carry the time, so only the last one is a rollback. The folders are
    # those of deploy_relay_tarball.sh.
    kept = [folder / "dropin.conf" for folder in relay.glob("rollback-*")]
    for rollback in kept + sorted(relay.glob("dropin-backup-*"))[-1:]:
        follow_unit(rollback, "/root")
    processes = [path for path in proc.iterdir() if path.name.isdigit()]
    if not processes:
        sys.exit(f"no processes in {proc}")
    for process in processes:
        for name in ("cmdline", "environ"):
            for word in os.fsdecode(ask(Path.read_bytes, process / name, b"")).split("\0"):
                follow(word)
        for name in ("maps", "mountinfo"):  # the kernel writes real paths
            note(os.fsdecode(ask(Path.read_bytes, process / name, b"")))
        opened = [process / "fd" / name for name in ask(os.listdir, process / "fd", [])]
        for link in (process / "cwd", process / "exe", *opened):
            note(ask(os.readlink, link))
except OSError as error:
    sys.exit(f"cannot read {error.filename}: {error.strerror}")
print(*used, sep="\n")
PY
}

# Remove the releases that this script made, except the newest three and each one that look finds.
prune() (
  pattern='[0-9]{8}-[0-9]{6}-pypi-[0-9]+\.[0-9]+\.[0-9]+'
  cd "$RELAY_HOME/releases" || exit 1
  made=
  while IFS= read -r name; do
    # Python writes the command that made a venv into it, so a folder that somebody made or copied does not count.
    if [[ "$(grep -s '^command = ' "$name/.venv/pyvenv.cfg")" != *" -m venv $PWD/$name/.venv" ]] \
      || [ -n "$(ls -A "$name" | grep -vxE '\.venv|pip\.err')" ]; then
      echo "kept release $name: not everything in it is from this script"
    else
      made+=$name$'\n'
    fi
  done < <(find . -mindepth 1 -maxdepth 1 -type d | sed 's|^\./||' | grep -xE "$pattern" | LC_ALL=C sort -r)
  old=$(printf '%s' "$made" | tail -n +4)
  [ -n "$old" ] || exit 0

  units=$(systemd-analyze unit-paths) && own_units=$(systemd-analyze --user unit-paths) \
    || { echo "cannot tell the unit folders; nothing removed"; exit 1; }
  used=$(look "$pattern" "$units" "$own_units" 2>&1) || { echo "${used:-cannot look as root}; nothing removed"; exit 1; }

  failed=0
  while IFS= read -r name; do
    if [[ "$used" = *"$name"* ]]; then
      echo "kept release $name: in use"
    elif rm -r -- "./$name"; then
      echo "removed release $name"
    else
      failed=1
    fi
  done <<<"$old"
  exit "$failed"
)
if [ "${1:-}" = --prune ]; then
  prune
  exit
fi
# Any other run ends with it, also one that has no network or fails.
[ "${1:-}" = --check ] || trap 'prune || echo "old releases stay until the next run"' EXIT

current=$(cat "$RELAY_HOME/version" 2>/dev/null || true)
latest=$(curl -fsS -m 20 https://pypi.org/pypi/kollab/json \
  | "$PYTHON" -c 'import json, sys; print(json.load(sys.stdin)["info"]["version"])')
decision=$("$PYTHON" - "$current" "$latest" <<'PY'
import re, sys

def release(text, *, final):
    """(0, 13, 0). PyPI's newest must be a final release; the running one only needs
    its X.Y.Z (a hand-deployed 0.14.0rc1 or 0.13.0+abc is not older than 0.13.0)."""
    found = (re.fullmatch if final else re.match)(r"(\d+)\.(\d+)\.(\d+)", text)
    return tuple(map(int, found.groups())) if found else None

current, latest = release(sys.argv[1], final=False), release(sys.argv[2], final=True)
print("update" if latest and (current is None or latest > current) else "current")
PY
)
if grep -qx "$latest" "$RELAY_HOME/failed" 2>/dev/null; then
  decision=failed
fi
echo "relay runs ${current:-unknown}; PyPI has $latest: $decision"
[ "${1:-}" = --check ] && exit 0
[ "$decision" = update ] || exit 0

REL="$RELAY_HOME/releases/$(date +%Y%m%d-%H%M%S)-pypi-$latest"
mkdir -p "$REL"
"$PYTHON" -m venv "$REL/.venv"
# The JSON API above can lead the index pip installs from by ~10 minutes after a release.
for i in $(seq 1 40); do
  "$REL/.venv/bin/pip" install -q --disable-pip-version-check --no-cache-dir "kollab==$latest" 2>"$REL/pip.err" && break
  if [ "$i" = 40 ]; then
    cat "$REL/pip.err"
    echo "kollab==$latest is not installable after 10 min; nothing changed, the next run tries again"
    rm -r "$REL"
    exit 1
  fi
  sleep 15
done
(cd "$REL" && KOLLAB_NO_KEYRING=1 .venv/bin/python -c "import plugins.hub.relay_service, plugins.hub.relay_runtime")

HEALTH_URL=$("$PYTHON" -c "import json, sys; c = json.load(open(sys.argv[1])); print('http://%s:%s/relay/v1/health' % (c['bind_host'], c['health_port']))" "$RELAY_CONFIG")
healthy() {
  case "$(curl -s -m 3 "$HEALTH_URL" || true)" in *'"status": "ok"'*'"degraded": false'*) return 0 ;; esac
  return 1
}

BACKUP="$RELAY_HOME/dropin-backup-$(date +%Y%m%d-%H%M%S)"
sudo -n cp "$DROPIN" "$BACKUP"
printf '[Service]\nWorkingDirectory=%s\nExecStart=\nExecStart=%s/.venv/bin/kollab relay run --config %s\n' \
  "$REL" "$REL" "$RELAY_CONFIG" | sudo -n tee "$DROPIN" >/dev/null
sudo -n systemctl daemon-reload
sudo -n systemctl restart "$SERVICE"
for i in $(seq 1 20); do
  sleep 1
  if healthy; then
    echo "$latest" > "$RELAY_HOME/version"
    echo "relay updated to $latest, healthy after ${i}s (rollback: sudo cp $BACKUP $DROPIN)"
    exit 0
  fi
done

echo "relay $latest was not healthy after 20s; putting $current back"
sudo -n cp "$BACKUP" "$DROPIN"
sudo -n systemctl daemon-reload
sudo -n systemctl restart "$SERVICE"
echo "$latest" >> "$RELAY_HOME/failed"
exit 1
