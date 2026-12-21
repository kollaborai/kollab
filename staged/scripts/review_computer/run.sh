#!/usr/bin/env bash
set -euo pipefail

mode=${1:-run}
home=/var/lib/kollab/home
project=/var/lib/kollab/project
mkdir -p "$home" "$project"

if [[ "$mode" == reset ]]; then
  rm -rf "$home" "$project"
  mkdir -p "$home" "$project"
  exit 0
fi

if [[ "$mode" == healthcheck ]]; then
  python - <<'PY'
import json
import os
import urllib.request
from pathlib import Path

token_path = Path(os.environ["HOME"]) / ".kollab" / "engine.token"
try:
    token = token_path.read_text(encoding="utf-8").strip()
    headers = {"Authorization": f"Bearer {token}"}
    for path in ("/health", "/phonelink"):
        request = urllib.request.Request("http://127.0.0.1:7433" + path, headers=headers)
        with urllib.request.urlopen(request, timeout=3) as response:
            body = json.loads(response.read())
        if path == "/phonelink" and body.get("state") != "ready":
            raise SystemExit(1)
except Exception:
    raise SystemExit(1)
PY
  exit
fi

if [[ "$mode" == invite ]]; then
  python - <<'PY'
import json
import os
import urllib.request
from pathlib import Path

token = (Path(os.environ["HOME"]) / ".kollab" / "engine.token").read_text().strip()
request = urllib.request.Request(
    "http://127.0.0.1:7433/phonelink/review-invite",
    data=json.dumps({"token": os.environ.get("KOLLAB_REVIEW_PAIRING_TOKEN", "")}).encode(),
    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    method="POST",
)
with urllib.request.urlopen(request, timeout=15) as response:
    print(response.read().decode())
PY
  exit
fi

if [[ "$mode" != run ]]; then
  echo "usage: run.sh [run|reset|healthcheck|invite]" >&2
  exit 2
fi

mkdir -p "$home/.kollab"
cat > "$home/.kollab/config.json" <<'JSON'
{"application":{"setup_completed":true},"kollabor":{"updates":{"check_enabled":false},"llm":{"active_profile":"review-demo","default_profile":"review-demo","profiles":{"review-demo":{"provider":"custom","model":"demo-model","base_url":"http://127.0.0.1:8765/v1","api_key":"local-demo-only","supports_tools":true}}}}}
JSON

cat > "$project/README.md" <<'EOF'
# App Review workspace

Try chat, terminal and files here. This project is reset hourly.
EOF
cat > "$project/checkout.py" <<'EOF'
def total(subtotal, discount_percent=0):
    return round(subtotal - subtotal * discount_percent / 100, 2)
EOF

cd "$project"
export KOLLAB_DEMO_REVIEW_WORKSPACE=1
python /opt/kollab/scripts/readme_shots/demo_model.py 8765 &
model_pid=$!
python -m kollabor_engine serve --port 7433 &
engine_pid=$!
cleanup() {
  kill "$engine_pid" "$model_pid" 2>/dev/null || true
  wait "$engine_pid" "$model_pid" 2>/dev/null || true
}
trap cleanup EXIT TERM INT

for _ in $(seq 1 60); do
  if python -c 'import urllib.request; urllib.request.urlopen("http://127.0.0.1:7433/health", timeout=1)' 2>/dev/null; then break; fi
  sleep 1
done
kollab --as reviewer --llm review-demo --detached
wait -n "$engine_pid" "$model_pid"
