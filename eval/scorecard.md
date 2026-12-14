# Q1 — Relay flexibility scorecard

Pass mark (decided 14 Dec 2026): parity with everything SIA does today, then a measurable gain. Patterns: **I1** bring your own agent (E1, E1b) · **I2** outside agent using Relay's screen features (E2) · **I3** Relay as the brain for one slice (E4).

| # | Criterion | Good looks like | I1 | I2 | I3 |
| --- | --- | --- | --- | --- | --- |
| F1 | Relay core changes | None beyond registering the agent | **1 so far:** agent plugin hook (relay#6), product-neutral | | |
| F2 | Effort | Bridge in ≤ 4 days | Plugin hook + bridge + tests: day 1 | | |
| F3 | Contract fit | No SIA event dropped; workarounds listed | All 6 SIA events mapped (`docs/contract.md`); workaround: held replies for `message_remove` | | |
| F4 | Safety preserved | All SIA rules and invariants hold | Not yet measured | | |
| F5 | Deployability | A production path exists, or the change is named | Plugin agents serve dev sessions only (Relay change 8.1) | | |
| F6 | Models and languages | Azure OpenAI; English and Arabic | Not needed for I1 (SIA keeps its model) | | |
| F7 | Traceability | One id from Relay into SIA's audit | Bridge sends `X-Relay-Session` / `X-Relay-Turn`; SIA side pending | | |
| F8 | Testability | Automated runs through Relay in CI | Bridge tests run a real Relay `SessionManager` in CI | | |
| F9 | Parity (pass mark) | Same pass rate as SIA today | E1b | | |

## Findings log

| Date | Finding | Effect |
| --- | --- | --- |
| 14 Dec 2026 | Relay could load custom Python agents only from code inside its own repo | Built the plugin hook (relay#6); F1 = 1 |
| 14 Dec 2026 | Unknown app events become metrics and never reach a custom agent | Card-tap replies can't be spoken yet (Relay change 8.4) |
| 14 Dec 2026 | The gateway allows any CORS origin | Fine for the evaluation (sessions need a token); note for production |
