#!/usr/bin/env bash
# proof.sh: live proof that the only counting machine of a network cannot opt
# out and lock it against new devices (#2238, #2271). Linux only: it runs in a
# private user, PID and mount namespace with its own HOME and /tmp, so no real
# daemon, hub or config is touched, and every process it starts dies with the
# namespace. Needs network access to kollabor.ai: folder A starts a throwaway
# network there.
#
#   KOLLAB_PYTHON            interpreter with kollab's dependencies (default python3)
#   KOLLAB_LIVE_DIR          where run folders go (default ~/.cache/kollab-live)
#   KOLLAB_LIVE_ENGINE_PORT  the engine's port on loopback (default 7496)
#
# Exit 0 only if Do Not Count Here is refused on the lone counting machine, it
# still counts, and a second folder then joins with one click. Evidence stays in
# the printed run folder.
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
W=$(cd "$HERE/../../.." && pwd)
PY=${KOLLAB_PYTHON:-python3}
RUN=${KOLLAB_LIVE_DIR:-$HOME/.cache/kollab-live}/lone-optout-$(date -u +%Y%m%dT%H%M%SZ)
export KOLLAB_LIVE_ENGINE_PORT=${KOLLAB_LIVE_ENGINE_PORT:-7496}
# Loopback is shared with the host: a port in use would answer for our engine.
if (exec 3<>"/dev/tcp/127.0.0.1/$KOLLAB_LIVE_ENGINE_PORT") 2>/dev/null; then
  echo "port $KOLLAB_LIVE_ENGINE_PORT is in use; set KOLLAB_LIVE_ENGINE_PORT to a free port"; exit 2
fi
umask 077
mkdir -p "$RUN"/{home/.kollab,home/folder-home,home/folder-proj,tmp}
touch "$RUN/home/.kollab/connect-guide-seen"
cat > "$RUN/home/.kollab/config.json" <<'JSON'
{"application": {"setup_completed": true}, "kollabor": {"llm": {"active_profile": "fake", "profiles": {"fake": {"provider": "custom", "model": "fake-echo", "base_url": "http://127.0.0.1:9/v1", "api_key": "not-a-real-key"}}}}}
JSON
echo "run folder: $RUN"
export RUN W PY HERE
status=0
unshare --user --map-root-user --mount --pid --fork --mount-proc /bin/bash -c '
  set -euo pipefail
  mount --bind "$RUN/tmp" /tmp
  export HOME="$RUN/home" TMPDIR=/tmp KOLLAB_NO_KEYRING=1 PYTHONSAFEPATH=1 PYTHONDONTWRITEBYTECODE=1
  PP="$W"; for d in "$W"/packages/*/src; do PP="$PP:$d"; done; export PYTHONPATH="$PP"
  cd "$HOME"
  "$PY" -m kollabor_engine serve --port "$KOLLAB_LIVE_ENGINE_PORT" > "$RUN/engine.log" 2>&1 &
  "$PY" "$HERE/driver.py" > "$RUN/driver.log" 2>&1
' || status=$?
cat "$RUN/driver.log"
exit "$status"
