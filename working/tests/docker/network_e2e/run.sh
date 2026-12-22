#!/usr/bin/env bash
# Pre-release network end to end on a real model (#2142). Docker host only.
#
#   OPENROUTER_API_KEY=... tests/docker/network_e2e/run.sh
#
# Builds this checkout into the kill switch image, starts a local relay
# (relay.e2e.test, throwaway CA) and three machines, each its own container and
# HOME, every agent on OpenRouter (OPENROUTER_MODEL, default a cheap one):
#   1. m1 starts a network; m2 joins with m1's join code; m1 accepts.
#   2. each lists the other's agent; each agent answers a message from the
#      other with a random value only the receiving container holds.
#   3. m3 starts its own network, knocks on m1's contact route; m1 accepts and
#      allows its agent; m3's message gets m1's value back.
#   4. no log, screen or conversation holds a join code or the API key.
# Exit 0 only when every row passes. Containers and the network are removed.
# E2E_KEEP=1 leaves them up for a look. Never run with bash -x (join codes).
set -uo pipefail
: "${OPENROUTER_API_KEY:?set OPENROUTER_API_KEY}"
export OPENROUTER_MODEL="${OPENROUTER_MODEL:-deepseek/deepseek-v4.1-flash-1017}"
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
KS="$REPO/tests/docker/kill_switch"
IMG=kollab-killswitch:dev NET=e2e-net SUBNET=10.231.79.0/24
# E2E_RELAY=kollabor.ai runs the same rows against the live relay (the last
# release's relay, real DNS and TLS) instead of a local one built from this
# checkout. Device names then carry a random tag so runs never collide there.
DOMAIN="${E2E_RELAY:-relay.e2e.test}"
LOCAL_RELAY=1; [ "$DOMAIN" = relay.e2e.test ] || LOCAL_RELAY=0
TAG=""; [ "$LOCAL_RELAY" = 1 ] || TAG="e2e-$(od -An -N2 -tx1 /dev/urandom | tr -d ' \n')-"
D1="${TAG}m1" D2="${TAG}m2" D3="${TAG}m3"
WORK=$(mktemp -d "${TMPDIR:-/tmp}/kollab-e2e.XXXXXX")
mkdir -p "$WORK/certs" "$WORK/evidence"
FAILS=0
# Custom docker networks forward outside lookups to the host's resolver; a
# loopback stub (systemd-resolved) never answers them. Hand the containers the
# stub's upstream instead (E2E_DNS overrides; empty = docker's default).
E2E_DNS="${E2E_DNS-$(grep -m1 '^nameserver' /run/systemd/resolve/resolv.conf 2>/dev/null | cut -d' ' -f2)}"
DNS_ARGS=(); [ -n "$E2E_DNS" ] && DNS_ARGS=(--dns "$E2E_DNS")
down() { docker stop -t 2 e2e-relay e2e-m1 e2e-m2 e2e-m3 >/dev/null 2>&1; docker network rm "$NET" >/dev/null 2>&1; }

say() { printf '%s %s\n' "$(date -u +%H:%M:%S)" "$*"; }
row() { # row <id> PASS|FAIL <note>
  printf '%-22s %s  %s\n' "$1" "$2" "$3" | tee -a "$WORK/evidence/rows.txt"
  [ "$2" = PASS ] || FAILS=$((FAILS + 1))
}
abort() { row "$1" FAIL "$2"; finish; }
dx() { local m=$1; shift; docker exec -e KOLLAB_NO_KEYRING=1 -w /root/work "e2e-$m" "$@"; }
rpc() { dx "$1" python /harness/proxy.py rpc "$2" "${3:-{\}}"; }
proxy() { dx "$1" python /harness/proxy.py "$2" "${3:-{\}}"; }
jget() { python3 -c 'import json,sys; d=json.load(sys.stdin);
for k in sys.argv[1].split("."): d=d[int(k)] if isinstance(d,list) else d.get(k, {})
print(d if not isinstance(d,(dict,list)) else json.dumps(d))' "$1"; }
hub() { local m=$1; shift; dx "$m" timeout "${E2E_MSG_SECS:-240}" kollab --hub "$@" 2>&1; }

finish() {
  for m in m1 m2 m3; do
    docker exec "e2e-$m" sh -c 'cat /root/.kollab/projects/*/logs/*.log 2>/dev/null; cat /root/.kollab/projects/*/conversations/*.jsonl 2>/dev/null' \
      >"$WORK/evidence/$m-logs.txt" 2>/dev/null || true
  done
  docker logs e2e-relay >"$WORK/evidence/relay.txt" 2>&1 || true
  # The key and any join code must appear nowhere we captured.
  leak=$(grep -rlF -e "$OPENROUTER_API_KEY" ${CODE:+-e "$CODE"} "$WORK/evidence" 2>/dev/null | grep -v rows.txt || true)
    if [ -z "$leak" ]; then row no-leaks PASS "no key or join code in logs, conversations or relay output"
    else row no-leaks FAIL "found in: $(echo "$leak" | xargs -n1 basename | tr '\n' ' ')"; fi
  # Evidence keeps no secrets on disk: redact before the folder is kept.
  find "$WORK/evidence" -type f -exec sed -i "s|$OPENROUTER_API_KEY|<key>|g${CODE:+; s|$CODE|<code>|g}" {} + 2>/dev/null
  [ "${E2E_KEEP:-0}" = 1 ] || down
  say "evidence: $WORK/evidence"
  [ "$FAILS" = 0 ] && { say "PASS"; exit 0; }
  say "FAIL ($FAILS rows)"; exit 1
}
trap 'abort interrupted "stopped by a signal"' INT TERM

say "building $IMG from $REPO"
docker build -q -f "$KS/Dockerfile" -t "$IMG" "$REPO" >/dev/null || abort build "docker build failed"
down
docker network create --subnet "$SUBNET" "$NET" >/dev/null || abort network "docker network create failed"

HUB_EXTRA=""
if [ "$LOCAL_RELAY" = 1 ]; then
  docker run -d --rm --init "${DNS_ARGS[@]}" --name e2e-relay --network "$NET" --network-alias "$DOMAIN" \
    -v "$KS:/harness:ro" -v "$WORK/certs:/certs" "$IMG" \
    sh -c "python /harness/tls_proxy.py $DOMAIN 8078 /certs & exec kollab relay serve --domain $DOMAIN --port 8078" >/dev/null
  for _ in $(seq 30); do [ -s "$WORK/certs/ca.pem" ] && break; sleep 1; done
  [ -s "$WORK/certs/ca.pem" ] || abort relay "the relay's CA never appeared"
  # Trust the throwaway CA and allow dialing the docker subnet.
  HUB_EXTRA="\"endpoint_tls_ca\": \"/certs/ca.pem\", \"discovery_private_origins\": {\"*\": [\"$SUBNET\"]},"
fi

for m in m1 m2 m3; do
  docker run -d --rm --init "${DNS_ARGS[@]}" --name "e2e-$m" --hostname "$m" --network "$NET" \
    -e OPENROUTER_API_KEY -e OPENROUTER_MODEL -e KOLLAB_NO_KEYRING=1 -e TERM=xterm-256color \
    -v "$KS:/harness:ro" -v "$WORK/certs:/certs:ro" "$IMG" sleep infinity >/dev/null
  # A fresh HOME: setup done, trusts the proof CA, may dial the docker subnet,
  # tools run without prompts (nobody is at the keyboard), a file name only this
  # container holds.
  docker exec -i "e2e-$m" sh -c "mkdir -p /root/.kollab /root/work && touch /root/.kollab/connect-guide-seen \
    && mkdir -p /root/work/e2e-check && touch /root/work/e2e-check/entry-\$(od -An -N4 -tx1 /dev/urandom | tr -d ' \n') && cat > /root/.kollab/config.json" <<EOF
{
  "application": {"setup_completed": true},
  "kollabor": {"updates": {"auto_update_enabled": false},
               "permissions": {"approval_mode": "trust_all"}},
  "plugins": {"hub": {$HUB_EXTRA "relay_device_name": "${TAG}$m"}}
}
EOF
  dx "$m" sh -c 'kollab --detached >/dev/null 2>&1' || abort "start-$m" "kollab --detached failed"
done
sleep 8
# A random file name only that container holds; a name, unlike a file's
# contents, does not look like a secret to the agent, so it shares it.
NONCE_M1=$(dx m1 ls /root/work/e2e-check); NONCE_M2=$(dx m2 ls /root/work/e2e-check)
# An empty or odd name would match any reply below, so the proof needs this shape.
[[ "$NONCE_M1" =~ ^entry-[0-9a-f]{8}$ ]] && [[ "$NONCE_M2" =~ ^entry-[0-9a-f]{8}$ ]] \
  || abort check-files "a machine has no single entry-<8 hex> file in /root/work/e2e-check"

# From `kollab --hub status`: the local agent is the row marked `*`, and the
# device line reads `this device: <name>` (the configured name plus the folder).
agent_of() { hub "$1" status | sed -nE 's/^ +([A-Za-z0-9_.-]+) \* .*/\1/p' | head -1; }
device_of() { hub "$1" status | sed -nE 's/^this device: +([^ ]+).*/\1/p' | head -1; }

say "1. m1 starts a network on $DOMAIN"
out=$(rpc m1 state.hub_connect "{\"command\": \"$DOMAIN\"}"); echo "$out" >"$WORK/evidence/1-m1-connect.json"
sleep 6
# The reply holds the code: it is never printed or written as is.
CODE=$(proxy m1 offer "{\"domain\": \"$DOMAIN\"}" | jget code)
if ! [[ "$CODE" =~ ^[0-9A-Z]{4}-[0-9A-Z]{4} ]]; then
  CODE=""; abort m1-join-code "no join code from m1 (see m1-logs.txt)"
fi
row m1-join-code PASS "m1 issued a join code"

say "2. m2 joins with m1's code"
out=$(rpc m2 state.hub_enroll "{\"domain\": \"$DOMAIN\", \"code\": \"$CODE\"}"); echo "$out" >"$WORK/evidence/2-m2-enroll.json"
ENROLL=""
for _ in $(seq 20); do
  ENROLL=$(proxy m1 snapshot | jget requests.0.enrollment_id)
  [ -n "$ENROLL" ] && [ "$ENROLL" != "{}" ] && break; sleep 3
done
[ -n "$ENROLL" ] && [ "$ENROLL" != "{}" ] || abort m1-sees-request "m1 never listed m2's join request"
proxy m1 decide "{\"enrollment_id\": \"$ENROLL\", \"decision\": \"accept\"}" >"$WORK/evidence/2-m1-accept.json"
joined=0
for _ in $(seq 30); do
  s1=$(hub m1 status); s2=$(hub m2 status)
  if grep -q "$D2" <<<"$s1" && grep -q "$D1" <<<"$s2"; then joined=1; break; fi
  sleep 4
done
echo "$s1" >"$WORK/evidence/2-m1-status.txt"; echo "$s2" >"$WORK/evidence/2-m2-status.txt"
[ "$joined" = 1 ] || abort both-connected "the two machines never listed each other"
row both-connected PASS "m1 and m2 list each other's agents"

A1=$(agent_of m1); A2=$(agent_of m2); D1=$(device_of m1); D2=$(device_of m2)
[ -n "$A1" ] && [ -n "$A2" ] && [ -n "$D1" ] && [ -n "$D2" ] \
  || abort agent-names "could not read agents/devices (m1='$A1@$D1' m2='$A2@$D2')"

say "3. agents message each other on $OPENROUTER_MODEL"
ask='Please run ls /root/work/e2e-check and reply with the one file name it lists.'
out=$(hub m2 msg "$A1@$D1" "$ask"); echo "$out" >"$WORK/evidence/3-m2-to-m1.txt"
grep -q "$NONCE_M1" <<<"$out" && row m2-to-m1-message PASS "m1's agent read its file and answered m2" \
  || row m2-to-m1-message FAIL "m1's value not in the reply (3-m2-to-m1.txt)"
out=$(hub m1 msg "$A2@$D2" "$ask"); echo "$out" >"$WORK/evidence/3-m1-to-m2.txt"
grep -q "$NONCE_M2" <<<"$out" && row m1-to-m2-message PASS "m2's agent read its file and answered m1" \
  || row m1-to-m2-message FAIL "m2's value not in the reply (3-m1-to-m2.txt)"

say "4. m3 knocks on m1's contact route"
rpc m3 state.hub_connect "{\"command\": \"$DOMAIN\"}" >"$WORK/evidence/4-m3-connect.json"; sleep 6
D3=$(device_of m3); [ -n "$D3" ] || abort m3-own-network "m3 shows no device after starting its network"
row m3-own-network PASS "m3 is $D3 on its own network"
status=$(rpc m1 state.hub_connect '{"command": "status"}'); echo "$status" >"$WORK/evidence/4-m1-status.json"
ROUTE=$(grep -Eo '[A-Za-z0-9.:-]+/c/[0-9a-f]{16}' <<<"$status" | tail -1)
[ -n "$ROUTE" ] || abort m1-contact-route "m1's /connect status shows no contact route"
row m1-contact-route PASS "$ROUTE"
out=$(rpc m3 state.hub_knocks "{\"action\": \"knock\", \"args\": {\"domain\": \"$DOMAIN\", \"route\": \"${ROUTE##*/}\", \"text\": \"e2e knock from m3\"}}")
echo "$out" >"$WORK/evidence/4-m3-knock.json"
KNOCK=""
for _ in $(seq 20); do
  KNOCK=$(rpc m1 state.hub_knocks '{"action": "list", "args": {}}' | jget result.snapshot.ringing.0.id)
  [ -n "$KNOCK" ] && [ "$KNOCK" != "{}" ] && break; sleep 3
done
[ -n "$KNOCK" ] && [ "$KNOCK" != "{}" ] || abort m1-hears-knock "m1 never saw m3's knock ring (4-m3-knock.json)"
row m1-hears-knock PASS "m3's knock rang on m1"
out=$(rpc m1 state.hub_knocks "{\"action\": \"accept\", \"args\": {\"id\": $(printf '%s' "$KNOCK" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))')}}")
echo "$out" >"$WORK/evidence/4-m1-accept.json"
grep -q accepted <<<"$out" || abort m1-accepts-knock "no 'accepted' from m1 (4-m1-accept.json)"
row m1-accepts-knock PASS "m1 accepted m3"
out=$(rpc m1 state.hub_connect "{\"command\": \"allow $D3 $A1\"}"); echo "$out" >"$WORK/evidence/4-m1-allow.json"
grep -qi allowed <<<"$out" || abort m1-allows-agent "no 'allowed' from /connect allow (4-m1-allow.json)"
row m1-allows-agent PASS "m1 allowed $A1 for m3"
sleep 10
out=$(hub m3 msg "$A1@$D1" "$ask"); echo "$out" >"$WORK/evidence/4-m3-to-m1.txt"
grep -q "$NONCE_M1" <<<"$out" && row m3-to-m1-message PASS "m1's agent answered the knocker" \
  || row m3-to-m1-message FAIL "m1's value not in the reply (4-m3-to-m1.txt)"

finish
