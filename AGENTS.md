# relay-sia-integration — instructions for coding agents

This repo evaluates **Relay** (`swa01wk/relay`) as the conversation and voice layer for the **Send Inquiry Agent** (SIA, `swa01wk/send-inquiry-agent`, Cenomi). Approach: Relay is the channel; SIA keeps its own agent. Plans live in the claude.ai project "Cenomi - Send Inquiry Agent" (integration plan, evaluation plan, P0 spike spec).

## Layout

| Path | What |
| --- | --- |
| `bridge/` | `relay-sia-bridge`: a Relay agent plugin (`relay.agents` entry point `sia`) that forwards each Relay turn to SIA and maps SIA's events back. Never calls a model |
| `agents/` | E4: `sia-track` manifest and prompt, a Relay-native agent (Relay's own model) on SIA's read-only tracking tools. Pushed to a Relay project like a customer's (`eval/e4_bootstrap.py`), never loaded by the bridge |
| `docs/contract.md` | The SIA ↔ bridge contract. Change it together with the bridge and the SIA side |
| `stack/` | Combined Docker Compose stack; `versions.env` pins the Relay and SIA commits |
| `scripts/checkout.sh` | Fetches both repos at the pinned commits into `vendor/` (git-ignored) |
| `eval/` | Evaluation tooling, results and scorecards |

## Rules

1. **SIA stays the brain.** The bridge never decides, never writes inquiry state, never calls a model.
2. **Codes and consent never travel through Relay:** OTP codes, Track codes, verification links, the consent tick, Submit and uploads go straight from the SIA app to SIA.
3. **Nothing is shown or spoken that SIA's guard withdrew:** reply text is held until `done` (`message_remove` drops it).
4. **Every turn ends with text**, even on failure, so Relay completes the turn. Never show SIA's internal error messages; show the fixed texts in `agent.py`.
5. **Never log** message text, link tokens or the bridge token. Log ids as `session_id=… turn_id=…`.
6. **Secrets** come from the environment (a secret manager when hosted); `stack/.env` is git-ignored and `.env.example` files hold names only.
7. **Nothing SIA-specific goes into `swa01wk/relay`.** If the bridge needs something from Relay, it is a product-neutral Relay change with its own PR, and it goes on the evaluation's Relay change list.
8. Relay's development session mode (`RELAY_DEV_SESSIONS=1`) is **development only**: keep the gateway's `/dev/*` on the private network.

## Test

```bash
# Python 3.11+, with swa01wk/relay checked out (scripts/checkout.sh puts it in vendor/relay)
python -m venv .venv && . .venv/bin/activate
pip install -e vendor/relay/packages/protocol -e vendor/relay/packages/python-sdk -e vendor/relay/runtime -e "bridge[dev]"
pytest bridge/tests -q
```

The bridge tests use a fake SIA (`httpx.MockTransport`) and a real Relay `SessionManager`; never the real model or a real SIA.
