#!/usr/bin/env bash
# E4 end to end on 127.0.0.1: Relay gateway (customer path), SIA with the track assistant, and
# either the scripted model (eval/fake_openai.py) or a real OpenAI-compatible model.
#
#   SIA_DIR=vendor/send-inquiry-agent RELAY_GATEWAY_BIN=.venv/bin/relay-gateway E4_PYTHON=.venv/bin/python \
#     eval/e4_stack.sh [scripted|live] [e4_track.py args...]
#
# live: any OpenAI-compatible endpoint. E4_MODEL_BASE_URL / E4_MODEL_KEY / E4_MODEL_NAME when set
# (e.g. Azure OpenAI's v1 endpoint https://<resource>.openai.azure.com/openai/v1 with its key and
# deployment name), otherwise OPENAI_BASE_URL / OPENAI_API_KEY / OPENAI_MODEL. The key is stored
# as the Relay project's model key. SIA itself stays on its scripted agent (the track assistant
# doesn't use SIA's model).
# Per-run secrets (gateway secrets key, SIA link secret) are random and never printed.
# DEVELOPMENT ONLY - NOT SECURE FOR PRODUCTION: email confirmation off, private tools URLs allowed,
# a throwaway account.
set -euo pipefail

mode="${1:-scripted}"
shift || true
here="$(cd "$(dirname "$0")" && pwd)"
sia_dir="$(cd "${SIA_DIR:?set SIA_DIR to a send-inquiry-agent checkout}" && pwd)"
gateway_bin="${RELAY_GATEWAY_BIN:-relay-gateway}"
py="${E4_PYTHON:-python3}"
work="${E4_WORK:-/tmp/relay-e4}"
mkdir -p "$work" && chmod 700 "$work"
rand() { "$py" -c 'import secrets; print(secrets.token_hex(32))'; }

pids=()
cleanup() {
  for p in "${pids[@]}"; do kill "$p" 2>/dev/null || true; done
  wait 2>/dev/null || true
  rm -f "$work/sia.env" "$work/state.json"
}
trap cleanup EXIT

wait_for() {
  for _ in $(seq 1 90); do curl -fsS "$1" >/dev/null 2>&1 && return 0; sleep 1; done
  echo "$1 did not come up; logs in $work" >&2; exit 1
}

strict=()
model_name=""
case "$mode" in
  scripted)
    "$py" "$here/fake_openai.py" --port 8765 >"$work/model.log" 2>&1 &
    pids+=($!)
    wait_for http://127.0.0.1:8765/health
    model_base=http://127.0.0.1:8765/v1
    export E4_MODEL_KEY="fake-$(rand)"
    strict=(--strict)
    ;;
  live)
    model_base="${E4_MODEL_BASE_URL:-${OPENAI_BASE_URL:-https://api.openai.com/v1}}"
    export E4_MODEL_KEY="${E4_MODEL_KEY:-${OPENAI_API_KEY:?live needs E4_MODEL_KEY or OPENAI_API_KEY}}"
    model_name="${E4_MODEL_NAME:-${OPENAI_MODEL:-}}"
    ;;
  *) echo "mode must be scripted or live" >&2; exit 2 ;;
esac

# The gateway never sees the operator's model key: project sessions use the project's own.
env -u OPENAI_API_KEY \
  RELAY_GATEWAY_HOST=127.0.0.1 RELAY_GATEWAY_PORT=8080 RELAY_SECRETS_KEY="$(rand)" \
  RELAY_EMAIL_VERIFICATION=off RELAY_ALLOW_PRIVATE_TOOLS_URLS=1 RELAY_DISABLE_WEBRTC=1 \
  RELAY_AGENTS_DIR=/nonexistent RELAY_EVENT_STORE_REDACT=text,data OPENAI_BASE_URL="$model_base" \
  ${model_name:+RELAY_OPENAI_MODEL="$model_name"} \
  "$gateway_bin" >"$work/gateway.log" 2>&1 &
pids+=($!)
wait_for http://127.0.0.1:8080/health

"$py" "$here/e4_bootstrap.py" prepare --gateway http://127.0.0.1:8080 --state "$work/state.json" --env-out "$work/sia.env"

(
  cd "$sia_dir/backend"
  set -a; . "$work/sia.env"; set +a
  env -u OPENAI_API_KEY -u AZURE_OPENAI_API_KEY -u AZURE_OPENAI_ENDPOINT -u LLM_PROVIDER -u LLM_MODEL \
    AGENT_MODE=scripted DEV_TOOLS=true RATE_LIMIT_IP=1000/minute \
    RELAY_ENABLED=true RELAY_GATEWAY_URL=http://127.0.0.1:8080 \
    RELAY_BRIDGE_TOKEN="$(rand)" RELAY_LINK_TOKEN_SECRET="$(rand)" \
    uv run --no-sync uvicorn app.main:app --host 127.0.0.1 --port 8000
) >"$work/sia.log" 2>&1 &
pids+=($!)
wait_for http://127.0.0.1:8000/api/health

"$py" "$here/e4_bootstrap.py" push --gateway http://127.0.0.1:8080 --state "$work/state.json" \
  --tools-url http://127.0.0.1:8000/api/relay-tools

"$py" "$here/e4_track.py" --sia http://127.0.0.1:8000 --gateway http://127.0.0.1:8080 "${strict[@]}" "$@"
