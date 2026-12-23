#!/usr/bin/env bash
# proof.sh: live proof that a folder's agents take over the hub coordinator role
# when the coordinator exits (#2240). Linux only: two real detached agents run in a
# private user, PID and mount namespace with their own HOME and /tmp, so no real
# daemon, hub or config is touched. No network access is needed.
#
#   KOLLAB_PYTHON    interpreter with kollab's dependencies (default python3)
#   KOLLAB_LIVE_DIR  where run folders go (default ~/.cache/kollab-live)
#
# Prints RESULT PASS when onyx holds the role within 30 s of lapis exiting.
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
W=$(cd "$HERE/../../.." && pwd)
PY=${KOLLAB_PYTHON:-python3}
RUN=${KOLLAB_LIVE_DIR:-$HOME/.cache/kollab-live}/coordinator-takeover-$(date -u +%Y%m%dT%H%M%SZ)
umask 077; mkdir -p "$RUN"/{home/.kollab,home/folder,tmp}
touch "$RUN/home/.kollab/connect-guide-seen"
cat > "$RUN/home/.kollab/config.json" <<'JSON'
{"application": {"setup_completed": true}, "kollabor": {"llm": {"active_profile": "fake", "profiles": {"fake": {"provider": "custom", "model": "fake-echo", "base_url": "http://127.0.0.1:9/v1", "api_key": "not-a-real-key"}}}}}
JSON
echo "run folder: $RUN"
export RUN W PY
unshare --user --map-root-user --mount --pid --fork --mount-proc /bin/bash -c '
  set -uo pipefail
  mount --bind "$RUN/tmp" /tmp
  export HOME="$RUN/home" TMPDIR=/tmp KOLLAB_NO_KEYRING=1 PYTHONDONTWRITEBYTECODE=1
  PP="$W"; for d in "$W"/packages/*/src; do PP="$PP:$d"; done; export PYTHONPATH="$PP"
  cd "$HOME/folder"
  K() { "$PY" "$W/main.py" "$@"; }
  state() { cat "$HOME"/.kollab/projects/*/hub/state.json 2>/dev/null | "$PY" -c "import json,sys; d=json.load(sys.stdin); print(d[\"coordinator_identity\"], d[\"coordinator_pid\"], d[\"epoch\"])" 2>/dev/null; }
  K --detached --as lapis > "$RUN/lapis.out" 2>&1 & LAPIS=$!
  for i in $(seq 1 60); do state | grep -q "^lapis" && break; sleep 1; done
  K --detached --as onyx > "$RUN/onyx.out" 2>&1 & ONYX=$!
  for i in $(seq 1 60); do K --hub status 2>/dev/null | grep -q onyx && break; sleep 1; done
  echo "before: $(state) | lapis pid $LAPIS onyx pid $ONYX"
  K --hub stop lapis > /dev/null 2>&1
  for i in $(seq 1 90); do kill -0 $LAPIS 2>/dev/null || break; sleep 1; done
  echo "lapis exited: $(kill -0 $LAPIS 2>/dev/null && echo no || echo yes)"
  for i in $(seq 1 30); do state | grep -q "^onyx" && break; sleep 1; done
  echo "after: $(state) (took ${i}s after lapis exited)"
  grep -h "took the coordinator role" "$HOME"/.kollab/projects/*/logs/kollab.log | tail -1 | cut -c1-120
  if state | grep -q "^onyx "; then echo "RESULT PASS"; ok=0; else echo "RESULT FAIL"; ok=1; fi
  K --hub stop all > /dev/null 2>&1; sleep 5; kill $ONYX 2>/dev/null || true
  exit $ok
'
