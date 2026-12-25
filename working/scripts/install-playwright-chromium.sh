#!/usr/bin/env bash
set -euo pipefail

for attempt in 1 2 3; do
  if timeout --kill-after=10s 3m npx playwright-core install --with-deps chromium; then
    exit 0
  fi
  echo "Chromium download/install attempt $attempt failed or timed out"
  if [ "$attempt" -lt 3 ]; then
    # A timed-out Playwright process may leave its sudo-launched apt child alive.
    # Wait for all apt/dpkg locks before repairing an interrupted installation.
    if ! sudo timeout --kill-after=10s 15m bash -c '
      while fuser /var/lib/dpkg/lock-frontend /var/lib/dpkg/lock /var/lib/apt/lists/lock /var/cache/apt/archives/lock >/dev/null 2>&1; do
        sleep 1
      done
      dpkg --configure -a
    '; then
      echo '::error::Unable to recover package manager after Chromium installation failure'
      exit 1
    fi
  fi
done
echo '::error::Chromium download/install failed after three attempts'
exit 1
