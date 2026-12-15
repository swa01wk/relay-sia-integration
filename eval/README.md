# Evaluation

Tooling and results for the two questions in the evaluation plan (claude.ai project "Cenomi - Send Inquiry Agent", `relay-evaluation-plan.md`).

| Path | What |
| --- | --- |
| `scorecard.md` | Q1, Relay flexibility: filled in as each phase lands |
| `latency.py` | E0 / H8: times each typed message on SIA's chat directly and through Relay (first text, whole turn; p50/p95). Prints a Markdown table, writes JSON to `results/` |
| `latency_stack.sh` | Starts SIA's backend and the gateway with the bridge on 127.0.0.1, runs `latency.py`, stops them. `scripted` (no model) or `live` (model settings from the environment) |
| `probes/` | E2: pytest probes of Relay's screen features (surfaces, shared state, approvals, screen actions) driven by an outside agent, on a real Relay `SessionManager`; run in CI with the bridge tests |
| `e4_stack.sh`, `e4_bootstrap.py`, `e4_track.py`, `fake_openai.py` | E4 (pattern I3): the tracking page's assistant on Relay's own model. The stack script starts a gateway on the customer path, sets up a project like `relay login` + `relay agents push` would, starts SIA with the track assistant, and asks four questions over the WebSocket. `scripted` uses `fake_openai.py` (an OpenAI-compatible stand-in, no key); `live` the real model (`OPENAI_API_KEY`) |
| `results/` | Run outputs (git-ignored; summaries are copied into the scorecard) |

Voice (E3/E5): `scripts/keyterms.py` generates `stack/keyterms/sia-{en,ar}.txt` from SIA's master data; the stack's `.env.example` lists the voice settings. Live voice needs Cenomi's approval to send audio to the speech provider.

Phases: E0 baseline · E1 typed via Relay · E1b parity · E2 Relay screens · E3 English voice · E4 Relay-native slice · E5 Arabic and call centre · report.

## Turn latency (E0)

```bash
# servers started for you; SIA checkout + a gateway with the bridge installed
SIA_DIR=vendor/send-inquiry-agent RELAY_GATEWAY_BIN=.venv/bin/relay-gateway LATENCY_PYTHON=.venv/bin/python \
  eval/latency_stack.sh scripted --runs 10        # or: live (needs SIA's model settings in the environment)
```

In CI: SIA's `e2e` workflow, suite `relay_latency` (choose `latency_model`), and nightly with the live model when `NIGHTLY_LIVE=true`. The table goes to the run's summary.

What it measures: the same four S1 messages per run, on a new SIA session each run, alternating which path goes first. Direct = `POST /api/sessions/{id}/chat` (first `token`, `done`). Relay = Relay session from `POST /api/sessions/{id}/relay`, then `USER_TEXT` on the gateway WebSocket (first `RESPONSE_DELTA`, `TURN_COMPLETED`). The bridge holds reply text until SIA's guard accepts it (rule 3), so through Relay the first text arrives at the end of the turn: with a real model, "first text" grows by about the time the model takes to write the reply.

## Track assistant (E4)

```bash
SIA_DIR=vendor/send-inquiry-agent RELAY_GATEWAY_BIN=.venv/bin/relay-gateway E4_PYTHON=.venv/bin/python \
  eval/e4_stack.sh scripted        # or: live (needs OPENAI_API_KEY; the model key goes into the Relay project)
```

In CI: SIA's `e2e` workflow, job `relay-track` (scripted on every pull request; suite `relay_track` with `relay_model=live`, and nightly with the live model).
