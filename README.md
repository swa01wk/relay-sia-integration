# relay-sia-integration

Relay × Send Inquiry Agent: the bridge that carries Send Inquiry Agent (SIA) conversations through Relay, the combined stack that runs both, and the evaluation of the result.

**What we're answering**

1. **How flexible is Relay to integrate into an existing agentic application?** SIA already has its own agent, rules, screens and tests.
2. **How much does Relay improve the Send Inquiry flow?** We measure against today's chat, aiming for parity first, then a measurable gain such as voice.

**How it fits together**

```
SIA web app ──text (later voice)──▶ Relay gateway ──▶ SIA bridge plugin ──▶ SIA backend (agent, rules, checks)
     ▲            replies, cards and draft as page actions ◀──────────────────────────┘
     └──── OTP codes, consent, Submit and uploads go straight to SIA, never through Relay
```

| Repo | Part |
| --- | --- |
| this repo | `bridge/` plugin, `docs/contract.md`, `stack/`, `eval/` |
| [swa01wk/relay](https://github.com/swa01wk/relay) | The gateway; loads the bridge through `RELAY_AGENT_PLUGINS` ([PR #6](https://github.com/swa01wk/relay/pull/6)) |
| [swa01wk/send-inquiry-agent](https://github.com/swa01wk/send-inquiry-agent) | The agent; its Relay side (session endpoint, bridge endpoint, web transport) lands on branch `relay-eval`, off by default |

## Run the combined stack (local, development only)

```bash
scripts/checkout.sh                                   # Relay and SIA at the commits in stack/versions.env
cp vendor/send-inquiry-agent/backend/.env.example vendor/send-inquiry-agent/backend/.env   # set the model settings
cp stack/.env.example stack/.env                      # fill in the values
docker compose -f stack/docker-compose.yml --env-file stack/.env up --build
```

SIA web app: http://localhost:5173 · SIA API: http://localhost:8000 · Relay gateway: http://localhost:8080. Every port is bound to localhost only.

Until the SIA side is merged to its `relay-eval` branch (and `SIA_REF` points at it), the stack runs SIA as it is today and the bridge has no SIA endpoint to call.

## Status (phase E1: typed messages through Relay)

| Part | State |
| --- | --- |
| Relay plugin hook | Draft PR swa01wk/relay#6 |
| Bridge plugin and tests | In this repo |
| SIA side (session endpoint, bridge endpoint, web transport) | Next, on `send-inquiry-agent` branch `relay-eval` |
| `@relay` Playwright story (S1 happy path) | After the SIA side |

> **Development only — not secure for production.** The gateway runs with `RELAY_DEV_SESSIONS=1` because Relay can't yet reach a plugin agent with a project key. Never expose the gateway's `/dev/*` publicly.
