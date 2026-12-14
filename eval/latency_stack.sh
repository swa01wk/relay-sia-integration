#!/usr/bin/env bash
# Starts SIA's backend and a Relay gateway with the SIA bridge on 127.0.0.1, runs eval/latency.py
# against both, and stops them. Used by SIA's CI job `relay-latency` and by hand.
#
#   SIA_DIR=vendor/send-inquiry-agent RELAY_GATEWAY_BIN=.venv/bin/relay-gateway \
#     eval/latency_stack.sh [scripted|live] [latency.py args...]
#
# scripted: SIA's scripted agent (X-Test-Scenario flow-v2-s1), no model. live: SIA's real model;
# the model settings (LLM_*, OPENAI_*, AZURE_OPENAI_*) come from the environment.
# The bridge token and link secret are made fresh for each run and never printed.
# DEVELOPMENT ONLY - NOT SECURE FOR PRODUCTION: the gateway runs with RELAY_DEV_SESSIONS=1.
set -euo pipefail

mode="${1:-scripted}"
shift || true
here="$(cd "$(dirname "$0")" && pwd)"
sia_dir="$(cd "${SIA_DIR:?set SIA_DIR to a send-inquiry-agent checkout}" && pwd)"
gateway_bin="${RELAY_GATEWAY_BIN:-relay-gateway}"
python_bin="${LATENCY_PYTHON:-python3}"
logs="${LATENCY_LOGS:-/tmp/relay-latency}"
mkdir -p "$logs"

case "$mode" in
  scripted) agent_mode=scripted; scenario_args=(--scenario flow-v2-s1) ;;
  live) agent_mode=openai; scenario_args=() ;;
  *) echo "mode must be scripted or live" >&2; exit 2 ;;
esac

bridge_token="$("$python_bin" -c 'import secrets; print(secrets.token_hex(32))')"
link_secret="$("$python_bin" -c 'import secrets; print(secrets.token_hex(32))')"

pids=()
cleanup() {
  for p in "${pids[@]}"; do kill "$p" 2>/dev/null || true; done
  wait 2>/dev/null || true
}
trap cleanup EXIT

(
  cd "$sia_dir/backend"
  AGENT_MODE="$agent_mode" DEV_TOOLS=true RATE_LIMIT_IP=1000/minute \
    RELAY_ENABLED=true RELAY_GATEWAY_URL=http://127.0.0.1:8080 \
    RELAY_BRIDGE_TOKEN="$bridge_token" RELAY_LINK_TOKEN_SECRET="$link_secret" \
    exec uv run --no-sync uvicorn app.main:app --host 127.0.0.1 --port 8000
) >"$logs/sia.log" 2>&1 &
pids+=($!)

RELAY_GATEWAY_HOST=127.0.0.1 RELAY_GATEWAY_PORT=8080 RELAY_DEV_SESSIONS=1 \
  RELAY_AGENT_PLUGINS=sia RELAY_SIA_BRIDGE_URL=http://127.0.0.1:8000 \
  SIA_BRIDGE_TOKEN="$bridge_token" SIA_BRIDGE_AGENTS=sia-intake,sia-assisted,sia-case,sia-reviewer \
  RELAY_DISABLE_WEBRTC=1 RELAY_AGENTS_DIR=/nonexistent \
  "$gateway_bin" >"$logs/gateway.log" 2>&1 &
pids+=($!)

for _ in $(seq 1 90); do
  if curl -fsS http://127.0.0.1:8000/api/health >/dev/null 2>&1 && curl -fsS http://127.0.0.1:8080/health >/dev/null 2>&1; then
    break
  fi
  sleep 2
done
curl -fsS http://127.0.0.1:8000/api/health >/dev/null || { echo "SIA did not start; see $logs/sia.log" >&2; exit 1; }
curl -fsS http://127.0.0.1:8080/health >/dev/null || { echo "gateway did not start; see $logs/gateway.log" >&2; exit 1; }

"$python_bin" "$here/latency.py" --sia http://127.0.0.1:8000 --gateway http://127.0.0.1:8080 \
  "${scenario_args[@]}" "$@"
