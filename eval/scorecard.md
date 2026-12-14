# Q1 — Relay flexibility scorecard

Pass mark (decided 14 Dec 2026): parity with everything SIA does today, then a measurable gain. Patterns: **I1** bring your own agent (E1, E1b) · **I2** outside agent using Relay's screen features (E2) · **I3** Relay as the brain for one slice (E4).

| # | Criterion | Good looks like | I1 | I2 | I3 |
| --- | --- | --- | --- | --- | --- |
| F1 | Relay core changes | None beyond registering the agent | **1:** agent plugin hook (relay#6, merged), product-neutral. E1b needed none | | |
| F2 | Effort | Bridge in ≤ 4 days | ~1 day for E1: plugin hook (Relay, ~200 lines + tests), bridge (~300 lines + 19 tests), SIA side (2 endpoints, transport, ~700 lines incl. tests) | | |
| F3 | Contract fit | No SIA event dropped; workarounds listed | All 6 SIA events mapped (`docs/contract.md`). Workarounds: held replies for `message_remove`; cards re-attached to Relay's reply id in the web app | | |
| F4 | Safety preserved | All SIA rules and invariants hold | E1: same turn code path; codes/consent/Submit stay direct (S1 audit: 4 relay turns = 4 typed messages, 0 for actions). Full invariants in E1b | | |
| F5 | Deployability | A production path exists, or the change is named | Plugin agents serve dev sessions only (Relay change 8.1) | | |
| F6 | Models and languages | Azure OpenAI; English and Arabic | Not needed for I1 (SIA keeps its model) | | |
| F7 | Traceability | One id from Relay into SIA's audit | ✅ SIA audit `relay_turn {relay_session, relay_turn, source}` per turn | | |
| F8 | Testability | Automated runs through Relay in CI | Bridge tests (real Relay `SessionManager`) in CI; SIA `make e2e-relay` (Playwright, scripted) runs locally | | |
| F9 | Parity (pass mark) | Same pass rate as SIA today | ✅ scripted: 27/27 catalogue + 4 Relay stories (15 Dec). Live: pending | | |

## Findings log

| Date | Finding | Effect |
| --- | --- | --- |
| 14 Dec 2026 | Relay could load custom Python agents only from code inside its own repo | Built the plugin hook (relay#6); F1 = 1 |
| 14 Dec 2026 | Unknown app events become metrics and never reach a custom agent | Card-tap replies can't be spoken yet (Relay change 8.4) |
| 14 Dec 2026 | The gateway allows any CORS origin | Fine for the evaluation (sessions need a token); note for production |
| 15 Dec 2026 | SIA's cards name the SIA message they belong to; replies through Relay get Relay's response id, so cards had no message to attach to | The web transport re-attaches each card to the reply it came with. A Relay feature to carry an app's own message ids would remove the workaround |
| 15 Dec 2026 | S1 happy path passed end to end through Relay (scripted model, Chrome) | E1 gate: passed for S1; parity across the catalogue is E1b |
| 15 Dec 2026 | Relay caps an end user's id at 200 characters; SIA's general signed tokens were 179–230 | SIA uses a compact Relay link (~80 chars). Note for Relay: say the cap in the SDK docs, or allow an opaque reference |
| 15 Dec 2026 | The `relay-gateway` package depends on the mortgage example's packages even when the example is off | Integrators must install example code to run the gateway (CI job and stack Dockerfile do). Relay change: make the example an optional extra |
| 15 Dec 2026 | E1b parity: the whole flow v2 catalogue (27 stories) passed with every chat through Relay, plus 4 stories proving each chat's agent from the audit | F9 met for the scripted layer; the live layer (`E2E_LIVE=1`) is next |
| 15 Dec 2026 | E0 turn latency, scripted model, local (10 runs × 4 S1 messages, `eval/latency.py`): whole turn p50 22.5 ms direct vs 24.9 ms through Relay (p95 28.9 vs 33.2 ms); first text p50 8.4 vs 24.8 ms | Relay's own overhead is a few ms. First text waits for the end of the turn by design (rule 3, guard), so with a real model it grows by the reply's writing time: measured by the live run (CI suite `relay_latency`) |

## Timings (E0, H8: added latency ≤ 1 s typed)

| Run | Turns | First text p50 direct / Relay | Turn p50 direct / Relay | Turn p95 direct / Relay | Added by Relay (turn p50) |
| --- | --- | --- | --- | --- | --- |
| Scripted, local, 15 Dec | 40 + 40 | 8.4 / 24.8 ms | 22.5 / 24.9 ms | 28.9 / 33.2 ms | 2.4 ms |
| Live model, CI | | | | | pending |
