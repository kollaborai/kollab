#!/usr/bin/env bash
# Wrap the caller's Tauri build, add the staged kollab runtime and sign it;
# archive/upload remain the caller's responsibility.
set +x
set -euo pipefail
umask 077

fail() { printf 'error: %s\n' "$*" >&2; exit 1; }

preflight() {
  case "$1" in
    unsigned) return ;;
    developer-id) ;;
    *) fail 'mode must be unsigned or developer-id' ;;
  esac
  local name
  for name in APPLE_CERTIFICATE APPLE_CERTIFICATE_PASSWORD APPLE_SIGNING_IDENTITY APPLE_TEAM_ID; do
    [ -n "${!name:-}" ] || fail "developer-id requires $name"
  done
  case "$APPLE_SIGNING_IDENTITY" in
    'Developer ID Application: '*) ;;
    *) fail 'APPLE_SIGNING_IDENTITY must name a Developer ID Application certificate' ;;
  esac
  if [ -n "${APPLE_API_KEY:-}${APPLE_API_ISSUER:-}${APPLE_API_PRIVATE_KEY:-}" ]; then
    for name in APPLE_API_KEY APPLE_API_ISSUER APPLE_API_PRIVATE_KEY; do
      [ -n "${!name:-}" ] || fail "API notarization requires $name"
    done
    [ -z "${APPLE_ID:-}${APPLE_PASSWORD:-}" ] || fail 'choose API key authentication OR Apple ID authentication'
  else
    for name in APPLE_ID APPLE_PASSWORD; do
      [ -n "${!name:-}" ] || fail "Apple ID notarization requires $name"
    done
  fi
  verify_notary_credentials
}

# Reject symlinks, existing unrelated directories and paths outside this job's temp dir.
check_state_path() {
  python3 - "$RUNNER_TEMP" "$APPLE_SIGNING_STATE_DIR" <<'PY'
from pathlib import Path
import sys
root, state = map(Path, sys.argv[1:])
if state.is_symlink() or state.parent.resolve() != root.resolve() or not state.name.startswith("kollab-apple-signing-"):
    raise SystemExit("unsafe Apple signing state directory")
PY
}

cleanup() {
  [ -n "${APPLE_SIGNING_STATE_DIR:-}" ] || return 0
  [ -e "$APPLE_SIGNING_STATE_DIR" ] || return 0
  check_state_path || return 1
  [ -f "$APPLE_SIGNING_STATE_DIR/.owned-by-kollab" ] || { printf 'Refusing cleanup of unowned signing state\n' >&2; return 1; }
  local result=0 original=() item
  if [ -f "$APPLE_SIGNING_STATE_DIR/search-list-changed" ]; then
    while IFS= read -r item; do original+=("$item"); done < "$APPLE_SIGNING_STATE_DIR/original-keychains.txt"
    if [ "${#original[@]}" -gt 0 ]; then
      security list-keychains -d user -s "${original[@]}" || result=1
    else
      result=1
    fi
  fi
  if [ -e "$APPLE_SIGNING_STATE_DIR/signing.keychain-db" ]; then
    security delete-keychain "$APPLE_SIGNING_STATE_DIR/signing.keychain-db" || result=1
  fi
  # Even if keychain cleanup failed, remove the unencrypted import/key files.
  python3 - "$APPLE_SIGNING_STATE_DIR" "$result" <<'PY' || result=1
from pathlib import Path
import shutil, sys
state = Path(sys.argv[1])
for name in ("certificate.p12", "notary-key.p8"):
    (state / name).unlink(missing_ok=True)
if sys.argv[2] == "0":
    shutil.rmtree(state)
PY
  return "$result"
}

cleanup_on_exit() {
  local result=$?
  trap - EXIT
  if ! cleanup; then
    printf 'error: signing cleanup incomplete; the workflow always() step will retry\n' >&2
    [ "$result" -ne 0 ] || result=1
  fi
  exit "$result"
}

prepare_keychain() {
  : "${RUNNER_TEMP:?RUNNER_TEMP is required}" "${APPLE_SIGNING_STATE_DIR:?APPLE_SIGNING_STATE_DIR is required}"
  check_state_path
  mkdir "$APPLE_SIGNING_STATE_DIR" # Never reuse or overwrite an existing directory.
  : > "$APPLE_SIGNING_STATE_DIR/.owned-by-kollab"
  trap cleanup_on_exit EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  security list-keychains -d user > "$APPLE_SIGNING_STATE_DIR/original-keychains.raw"
  python3 - "$APPLE_SIGNING_STATE_DIR" <<'PY'
from pathlib import Path
import base64, os, shlex, sys
state = Path(sys.argv[1])
paths = shlex.split((state / "original-keychains.raw").read_text())
if not paths or any("\n" in path for path in paths):
    raise SystemExit("cannot safely preserve the original keychain search list")
(state / "original-keychains.txt").write_text("\n".join(paths) + "\n")
try:
    certificate = base64.b64decode("".join(os.environ["APPLE_CERTIFICATE"].split()), validate=True)
except ValueError:
    raise SystemExit("APPLE_CERTIFICATE must be base64-encoded PKCS#12 data")
if not certificate:
    raise SystemExit("APPLE_CERTIFICATE decodes to an empty file")
(state / "certificate.p12").write_bytes(certificate)
PY
  local keychain="$APPLE_SIGNING_STATE_DIR/signing.keychain-db" password original=() item identities
  password=$(openssl rand -base64 32)
  # Restore even if create/import changes the search list before setup finishes.
  : > "$APPLE_SIGNING_STATE_DIR/search-list-changed"
  security create-keychain -p "$password" "$keychain"
  security set-keychain-settings -lut 21600 "$keychain"
  security unlock-keychain -p "$password" "$keychain"
  security import "$APPLE_SIGNING_STATE_DIR/certificate.p12" -k "$keychain" -P "$APPLE_CERTIFICATE_PASSWORD" -T /usr/bin/codesign
  security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$password" "$keychain" > /dev/null
  identities=$(security find-identity -v -p codesigning "$keychain")
  printf '%s\n' "$identities" | grep -Fq -- "\"$APPLE_SIGNING_IDENTITY\"" || fail 'the imported keychain has no valid matching signing identity'
  while IFS= read -r item; do original+=("$item"); done < "$APPLE_SIGNING_STATE_DIR/original-keychains.txt"
  security list-keychains -d user -s "$keychain" "${original[@]}"
}

# KOLLAB_APP_RUNTIME: the tree `scripts/desktop_release.py stage` unpacks for
# macOS, a kollab launcher beside runtime/ (the CLI's CPython with kollab in it).
check_runtime() {
  local runtime=${KOLLAB_APP_RUNTIME:-} interpreter
  [ -n "$runtime" ] || fail 'KOLLAB_APP_RUNTIME must name the staged app runtime (scripts/desktop_release.py stage)'
  # stage leaves exactly one file in runtime/bin: the CPython (python3.N).
  interpreter=("$runtime"/runtime/bin/python3.*)
  if [ ! -f "$runtime/kollab" ] || [ ! -f "${interpreter[0]}" ] || [ ! -f "$runtime/runtime/KOLLAB-APP" ]; then
    fail "KOLLAB_APP_RUNTIME is not a staged app runtime: $runtime"
  fi
}

# NUL-separated Mach-O files under $1 (thin or universal), found by magic number.
macho_files() {
  python3 - "$1" <<'PY'
from pathlib import Path
import os, sys
MAGIC = {bytes.fromhex(m) for m in ("feedface", "cefaedfe", "feedfacf", "cffaedfe", "cafebabe", "bebafeca")}
for root, _, names in os.walk(sys.argv[1]):
    for name in sorted(names):
        path = Path(root, name)
        if not path.is_symlink() and path.open("rb").read(4) in MAGIC:
            sys.stdout.write(f"{path}\0")
PY
}

# Copy the runtime into Resources, sign each of its Mach-O files, then the app.
# codesign seals Resources as data and never signs code there itself, while
# notarization requires every Mach-O to carry Developer ID, hardened runtime
# and a timestamp. Ad hoc stays without hardened runtime: library validation
# needs one Team ID across python3.x and its extensions, which ad hoc lacks.
seal_app() {
  local app=$1 identity=$2 resources="$1/Contents/Resources" flags=() file
  [ -d "$resources" ] || fail 'Kollab.app has no Contents/Resources'
  if [ -e "$resources/kollab" ] || [ -e "$resources/runtime" ]; then
    fail 'Kollab.app already holds a kollab runtime; seal a fresh Tauri build'
  fi
  cp -pR "$KOLLAB_APP_RUNTIME/kollab" "$KOLLAB_APP_RUNTIME/runtime" "$resources/"
  if [ "$identity" = - ]; then flags=(--timestamp=none); else flags=(--options runtime --timestamp); fi
  while IFS= read -r -d '' file; do
    codesign --force --sign "$identity" "${flags[@]}" "$file"
  done < <(macho_files "$resources/runtime")
  codesign --force --sign "$identity" "${flags[@]}" "$app"
  codesign --verify --deep --strict --verbose=2 "$app"
}

verify_signature() {
  local details file
  codesign --verify --deep --strict --verbose=2 "$1"
  # --deep never reaches code in Resources; notarization checks all of it.
  while IFS= read -r -d '' file; do
    codesign --verify --strict "$file"
    check_signature_details "$file"
  done < <(macho_files "$1/Contents/Resources/runtime")
  check_signature_details "$1"
}

check_signature_details() {
  local details
  details=$(codesign --display --verbose=4 "$1" 2>&1)
  grep -Fxq "TeamIdentifier=$APPLE_TEAM_ID" <<< "$details" || fail "signature team does not match APPLE_TEAM_ID: $1"
  grep -Eq 'flags=.*runtime' <<< "$details" || fail "signature has no hardened runtime: $1"
  grep -Eq '^Timestamp=' <<< "$details" || fail "signature has no secure timestamp: $1"
}

# One complete notarization authentication set, selected the same way for the
# app and the dmg: the API key trio, else Apple ID. Sets NOTARY_AUTH.
notary_auth_args() {
  local key_file=${1:-}
  if [ -n "${APPLE_API_KEY:-}" ]; then
    [ -n "$key_file" ] || fail 'a temporary key file is required for API notarization'
    printf '%s\n' "$APPLE_API_PRIVATE_KEY" > "$key_file"
    NOTARY_AUTH=(--key "$key_file" --key-id "$APPLE_API_KEY" --issuer "$APPLE_API_ISSUER")
  else
    NOTARY_AUTH=(--apple-id "$APPLE_ID" --password "$APPLE_PASSWORD" --team-id "$APPLE_TEAM_ID")
  fi
}

# Ask Apple to accept the notarization login before anything is built (#2602).
verify_notary_credentials() {
  local -a NOTARY_AUTH=()
  local state_dir='' status=0
  if [ -n "${APPLE_API_KEY:-}" ]; then
    state_dir=$(mktemp -d "${TMPDIR:-/tmp}/kollab-notary-preflight.XXXXXX") || fail 'cannot create temporary notary credentials directory'
    notary_auth_args "$state_dir/notary-key.p8"
  else
    notary_auth_args
  fi
  xcrun notarytool history "${NOTARY_AUTH[@]}" >/dev/null || status=$?
  [ -z "$state_dir" ] || rm -rf "$state_dir"
  [ "$status" -eq 0 ] || fail 'Apple rejected the notarization credentials'
}

check_notary_result() {
  local submission_status=$1
  python3 - "$APPLE_SIGNING_STATE_DIR/notary-result.json" "$submission_status" <<'PY'
import json, sys
with open(sys.argv[1]) as stream:
    result = json.load(stream)
print("Notarization submission:", result.get("id", "unknown"), "status:", result.get("status", "unknown"))
if sys.argv[2] != "0":
    raise SystemExit("notarytool failed or timed out; do not archive or publish this app")
if result.get("status") != "Accepted":
    raise SystemExit("Apple did not accept the submission; do not archive or publish this app")
PY
}

notarize() {
  local app="$1" auth=() submission_status=0
  notary_auth_args "$APPLE_SIGNING_STATE_DIR/notary-key.p8"
  auth=("${NOTARY_AUTH[@]}")
  ditto -c -k --sequesterRsrc --keepParent "$app" "$APPLE_SIGNING_STATE_DIR/notary-upload.zip"
  xcrun notarytool submit "$APPLE_SIGNING_STATE_DIR/notary-upload.zip" "${auth[@]}" --wait --timeout 30m --output-format json > "$APPLE_SIGNING_STATE_DIR/notary-result.json" || submission_status=$?
  check_notary_result "$submission_status"
  xcrun stapler staple "$app"
  xcrun stapler validate "$app"
  codesign --verify --deep --strict --verbose=2 "$app"
  spctl --assess --type execute --verbose=2 "$app"
}

# Item 5: sign, notarize and staple a built dmg, not only the app inside it,
# so Gatekeeper accepts the whole image on a clean Mac. An unsigned image takes
# a stapled ticket but fails the distribution check (#2812). Runs in its own
# owned state directory (the app build already cleaned its keychain state).
notarize_dmg() {
  local dmg=$1 submission_status=0
  [ "$mode" = developer-id ] || fail 'notarize-dmg applies to developer-id builds'
  case "$dmg" in /*.dmg) ;; *) fail 'the image must be an absolute .dmg path' ;; esac
  [ -f "$dmg" ] || fail "no dmg at $dmg"
  prepare_keychain
  codesign --force --sign "$APPLE_SIGNING_IDENTITY" --timestamp "$dmg"
  codesign --verify --strict "$dmg"
  notary_auth_args "$APPLE_SIGNING_STATE_DIR/notary-key.p8"
  xcrun notarytool submit "$dmg" "${NOTARY_AUTH[@]}" --wait --timeout 30m --output-format json > "$APPLE_SIGNING_STATE_DIR/notary-result.json" || submission_status=$?
  check_notary_result "$submission_status"
  xcrun stapler staple "$dmg"
  xcrun stapler validate "$dmg"
  cleanup || fail 'signing cleanup incomplete; do not archive or publish this image'
  trap - EXIT INT TERM
}

command=${1:-}
mode=${APPLE_SIGNING_MODE:-unsigned}
case "$command" in
  preflight)
    [ "$#" -le 2 ] || fail 'usage: sign-macos.sh preflight [MODE]'
    preflight "${2:-$mode}"
    exit 0
    ;;
  cleanup) cleanup; exit $? ;;
  notarize-dmg)
    [ "$#" -eq 2 ] || fail 'usage: sign-macos.sh notarize-dmg /path/image.dmg'
    preflight "$mode"
    notarize_dmg "$2"
    printf 'Notarized and stapled %s (%s)\n' "$2" "$mode"
    exit 0
    ;;
  seal)
    # The unsigned path: seal an existing Tauri build ad hoc. Developer ID
    # signing needs the keychain the build command prepares.
    [ "$#" -eq 2 ] || fail 'usage: sign-macos.sh seal /path/Kollab.app'
    case "$2" in /*/Kollab.app) ;; *) fail 'the app must be an absolute path ending in /Kollab.app' ;; esac
    [ -d "$2" ] || fail "no app at $2"
    check_runtime
    seal_app "$2" -
    printf 'Sealed %s (ad hoc); the caller may now archive it\n' "$2"
    exit 0
    ;;
  build)
    if [ "$#" -lt 4 ] || [ "${3:-}" != -- ]; then
      fail 'usage: sign-macos.sh build /path/Kollab.app -- COMMAND [ARGS...]'
    fi
    app=$2
    shift 3
    ;;
  *) fail 'usage: sign-macos.sh preflight [MODE] | build /path/Kollab.app -- COMMAND [ARGS...] | seal /path/Kollab.app | notarize-dmg /path/image.dmg | cleanup' ;;
esac
preflight "$mode"
check_runtime
case "$app" in
  /*/Kollab.app) ;;
  *) fail 'the expected app must be an absolute path ending in /Kollab.app' ;;
esac
if [ -e "$app" ] || [ -L "$app" ]; then
  fail 'expected app path already exists; use a fresh build output directory'
fi
identity=-
if [ "$mode" = developer-id ]; then prepare_keychain; identity=$APPLE_SIGNING_IDENTITY; fi

(
  # Tauri signs only. Explicit notarytool/stapler checks below own notarization.
  unset APPLE_CERTIFICATE APPLE_CERTIFICATE_PASSWORD APPLE_ID APPLE_PASSWORD APPLE_TEAM_ID
  unset APPLE_API_KEY APPLE_API_ISSUER APPLE_API_PRIVATE_KEY APPLE_API_KEY_PATH
  export APPLE_SIGNING_IDENTITY=$identity
  # Preserve the caller's working directory and argument boundaries. Never eval.
  "$@"
)
[ -d "$app" ] || fail 'Tauri did not produce Kollab.app at the expected target path'
seal_app "$app" "$identity"
if [ "$mode" = developer-id ]; then
  verify_signature "$app"
  notarize "$app"
  cleanup || fail 'signing cleanup incomplete; do not archive or publish this app'
  trap - EXIT INT TERM
fi
printf 'Prepared %s (%s); the caller may now archive it\n' "$app" "$mode"
