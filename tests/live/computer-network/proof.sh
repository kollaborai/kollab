#!/usr/bin/env bash
# proof.sh: live proof of Use This Computer's Network (#1844,
# docs/specs/computer-network-membership.md). Linux only: it runs everything in
# a private user, PID and mount namespace with its own HOME and /tmp, so no
# real daemon, hub or config is touched, and every process it starts dies with
# the namespace. Needs network access to kollabor.ai: folder A starts a
# throwaway network there, folder B joins it with one click through the engine,
# and a second computer (its own HOME, /tmp and engine on the next port) joins
# by code and must list B's agents under A's computer.
#
#   KOLLAB_PYTHON            interpreter with kollab's dependencies (default python3)
#   KOLLAB_LIVE_DIR          where run folders go (default ~/.cache/kollab-live)
#   KOLLAB_LIVE_ENGINE_PORT  first engine's port on loopback; the second takes the next (default 7494)
#
# Exit 0 only if B joined, each folder sees the other's agent, the second
# computer groups B under A's computer with no key in its tree, and no log holds
# a join-code-shaped string. Evidence stays in the printed run folder.
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
W=$(cd "$HERE/../../.." && pwd)
PY=${KOLLAB_PYTHON:-python3}
RUN=${KOLLAB_LIVE_DIR:-$HOME/.cache/kollab-live}/computer-network-$(date -u +%Y%m%dT%H%M%SZ)
export KOLLAB_LIVE_ENGINE_PORT=${KOLLAB_LIVE_ENGINE_PORT:-7494}
for port in "$KOLLAB_LIVE_ENGINE_PORT" $((KOLLAB_LIVE_ENGINE_PORT + 1)); do
  # Loopback is shared with the host: a port in use would answer for our engine.
  if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then
    echo "port $port is in use; set KOLLAB_LIVE_ENGINE_PORT to a free pair"; exit 2
  fi
done
umask 077
mkdir -p "$RUN"/{home/.kollab,home/folder-home,home/folder-proj,tmp,home2/.kollab,home2/folder-desk,tmp2}
for h in home home2; do
  touch "$RUN/$h/.kollab/connect-guide-seen"
  cat > "$RUN/$h/.kollab/config.json" <<'JSON'
{"application": {"setup_completed": true}, "kollabor": {"llm": {"active_profile": "fake", "profiles": {"fake": {"provider": "custom", "model": "fake-echo", "base_url": "http://127.0.0.1:9/v1", "api_key": "not-a-real-key"}}}}}
JSON
done
echo "run folder: $RUN"
export RUN W PY HERE KOLLAB_LIVE_HOME2="$RUN/home2"
status=0
unshare --user --map-root-user --mount --pid --fork --mount-proc /bin/bash -c '
  set -euo pipefail
  mount --bind "$RUN/tmp" /tmp
  export HOME="$RUN/home" KOLLAB_CONFIG_DIR="$RUN/home/.kollab"
  export TMPDIR=/tmp KOLLAB_NO_KEYRING=1 PYTHONSAFEPATH=1 PYTHONDONTWRITEBYTECODE=1
  PP="$W"; for d in "$W"/packages/*/src; do PP="$PP:$d"; done; export PYTHONPATH="$PP"
  cd "$HOME"
  "$PY" -m kollabor_engine serve --port "$KOLLAB_LIVE_ENGINE_PORT" > "$RUN/engine.log" 2>&1 &
  # The second computer: its own HOME and /tmp (hub sockets live there).
  unshare --mount --fork /bin/bash -c "mount --bind \"$RUN/tmp2\" /tmp && cd \"$RUN/home2\" && \
    HOME=\"$RUN/home2\" KOLLAB_CONFIG_DIR=\"$RUN/home2/.kollab\" exec \"$PY\" -m kollabor_engine serve --port $((KOLLAB_LIVE_ENGINE_PORT + 1))" \
    > "$RUN/engine2.log" 2>&1 &
  "$PY" "$HERE/driver.py" > "$RUN/driver.log" 2>&1
' || status=$?
cat "$RUN/driver.log"
# A join code is two groups of four Crockford base32 characters. Logs must hold
# none. Conversations quote the format (XXXX-XXXX) and carry numbers like
# 4793-4006, so there only a lettered match other than the placeholder counts.
CODE_RE='\b[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{4}\b'
if grep -rEq "$CODE_RE" "$RUN"/engine*.log "$RUN"/home*/.kollab/projects/*/logs; then
  echo "FAIL: a join-code-shaped string is in a log"; status=1
fi
if grep -rEoh "$CODE_RE" "$RUN"/home*/.kollab/projects/*/conversations 2>/dev/null \
  | grep -v '^XXXX-XXXX$' | grep -q '[A-Z]'; then
  echo "FAIL: a join-code-shaped string is in a conversation"; status=1
fi
exit "$status"
