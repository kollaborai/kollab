#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 || -z "$1" ]]; then
  echo "usage: build.sh <release-tag>" >&2
  exit 2
fi

tag=$1
docker build --pull --build-arg "RELEASE_TAG=$tag" -t "kollab-review:$tag" -f "$(dirname "$0")/Dockerfile" "$(git rev-parse --show-toplevel)"
