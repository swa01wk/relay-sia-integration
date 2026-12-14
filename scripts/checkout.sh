#!/usr/bin/env bash
# Fetch swa01wk/relay and swa01wk/send-inquiry-agent at the commits in stack/versions.env
# into vendor/ (git-ignored). Safe to re-run: it only moves vendor/ checkouts to the pinned commit.
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck disable=SC1091
source stack/versions.env

fetch() {
  local repo="$1" ref="$2" dir="$3"
  if [ ! -d "$dir/.git" ]; then
    git init -q "$dir"
    git -C "$dir" remote add origin "$repo"
  fi
  git -C "$dir" fetch -q --depth 1 origin "$ref"
  git -C "$dir" checkout -q --detach FETCH_HEAD
  echo "$dir -> $(git -C "$dir" rev-parse --short HEAD)"
}

mkdir -p vendor
fetch "$RELAY_REPO" "$RELAY_REF" vendor/relay
fetch "$SIA_REPO" "$SIA_REF" vendor/send-inquiry-agent
