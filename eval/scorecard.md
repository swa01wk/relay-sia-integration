# Q1 — Relay flexibility scorecard

Pass mark (decided 14 Dec 2026): parity with everything SIA does today, then a measurable gain. Patterns: **I1** bring your own agent (E1, E1b) · **I2** outside agent using Relay's screen features (E2) · **I3** Relay as the brain for one slice (E4).

| # | Criterion | Good looks like | I1 | I2 | I3 |
| --- | --- | --- | --- | --- | --- |
| F1 | Relay core changes | None beyond registering the agent | **1:** agent plugin hook (relay#6, merged), product-neutral. E1b needed none | **0** for E2: surfaces, state, approvals and screen actions all work for a plugin agent as Relay is | **0**: manifest + tools service, pushed like a customer's |
| F2 | Effort | Bridge in ≤ 4 days | ~1 day for E1: plugin hook (Relay, ~200 lines + tests), bridge (~300 lines + 19 tests), SIA side (2 endpoints, transport, ~700 lines incl. tests) | | ~0.5 day: SIA ~250 lines (session start, signed tools service) + 13 tests; manifest and prompt ~30 lines. Most effort went into test tooling (customer-path bootstrap, scripted model) |
| F3 | Contract fit | No SIA event dropped; workarounds listed | All 6 SIA events mapped (`docs/contract.md`). Workarounds: held replies for `message_remove`; cards re-attached to Relay's reply id in the web app | SIA's summary maps to `kv` surfaces (`SIA_BRIDGE_SURFACES=1`). Workaround: the bridge caps surfaces itself (Relay caps only its own model's). Gaps: no `comparison` data yet; summary updates only on typed turns | Clean: Relay's tools contract fits as is. The model sees only two read-only tools |
| F4 | Safety preserved | All SIA rules and invariants hold | E1: same turn code path; codes/consent/Submit stay direct (S1 audit: 4 relay turns = 4 typed messages, 0 for actions). Full invariants in E1b | Surfaces are read-only (`kv`, never `form`). Submit as a Relay approval rejected: the grant proof is gateway-wide, not the applicant's (rule 4 kept) | By design: every tool call signed (v2, covers the end user); the inquiry comes only from the signed link, never the model; read-only; track token never reaches Relay. But SIA's guard doesn't check Relay's replies |
| F5 | Deployability | A production path exists, or the change is named | Plugin agents serve dev sessions only (Relay change 8.1) | | ✅ A production path exists: project key, `/v1/sessions`, pushed agent. Needs SIA's tools endpoint on public https (signature-protected). Gateway-wide manifests (dev sessions) call tools unsigned |
| F6 | Models and languages | Azure OpenAI; English and Arabic | Not needed for I1 (SIA keeps its model) | | Azure OpenAI works through its OpenAI-compatible v1 endpoint, but only gateway-wide (`OPENAI_BASE_URL` is the operator's setting); a project can't choose its endpoint |
| F7 | Traceability | One id from Relay into SIA's audit | ✅ SIA audit `relay_turn {relay_session, relay_turn, source}` per turn | | SIA audit `relay_session_started` and `tool_called {layer: relay_track}` per call; Relay session id in the start record |
| F8 | Testability | Automated runs through Relay in CI | ✅ Bridge tests (real Relay `SessionManager`) here; in SIA's CI: `playwright-relay` on every PR (scripted), `relay_live` and `relay_latency` on demand and nightly | Probes of each screen feature in CI (`eval/probes`) | ✅ End to end in SIA's CI on every PR (scripted stand-in model), live on demand |
| F9 | Parity (pass mark) | Same pass rate as SIA today | ✅ scripted: 27/27 catalogue + 4 Relay stories (15 Dec). ✅ live model: 22/22 `@live` flow v2 stories through Relay (SIA CI `relay_live`, 15 Dec) | | |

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
| 15 Dec 2026 | E3/E5 built without audio; Arabic recognition available (Deepgram Nova-3), Arabic speech output not (Relay's only TTS has no Arabic) | Relay changes #7, #8 open; Arabic TTS and per-language key terms added to the change list. Live voice waits for decision 4 |
| 15 Dec 2026 | E4: Relay-native track assistant on the customer path, 4/4 questions right with the live model (Azure OpenAI through `OPENAI_BASE_URL`); first words 2.2 s | I3 verdict on the scorecard. Relay changes: per-project model endpoint; signed calls for gateway-wide manifests too |
| 15 Dec 2026 | Live parity: the 22 `@live` flow v2 stories passed with the real model, every chat through Relay (SIA CI, 11 min) | F9 met for both layers |
| 15 Dec 2026 | E0 in CI: live model, 5 runs × 4 S1 messages. Whole turn p50 3.6 s direct vs 3.5 s through Relay; first words p50 2.8 s vs 3.5 s (rule 3's hold) | H8 met at p50; first words p95 +1.2 s. The hold, not Relay, sets time to first words; matters most for voice (E3) |
| 15 Dec 2026 | E2: Relay's approval grant is a gateway-wide proof with a public default, not the end user's | Submit stays SIA's review-card action. Relay change: per-user approval proof |
| 15 Dec 2026 | E2: Relay caps surfaces only from its own model; an outside agent's `PRESENT_UI` reaches the app as sent | The bridge caps them itself. Relay change (small): apply the same caps to every `PRESENT_UI` |
| 15 Dec 2026 | E0 turn latency, scripted model, local (10 runs × 4 S1 messages, `eval/latency.py`): whole turn p50 22.5 ms direct vs 24.9 ms through Relay (p95 28.9 vs 33.2 ms); first text p50 8.4 vs 24.8 ms | Relay's own overhead is a few ms. First text waits for the end of the turn by design (rule 3, guard), so with a real model it grows by the reply's writing time: measured by the live run (CI suite `relay_latency`) |

## Timings (E0, H8: added latency ≤ 1 s typed)

| Run | Turns | First text p50 direct / Relay | Turn p50 direct / Relay | Turn p95 direct / Relay | Added by Relay (turn p50) |
| --- | --- | --- | --- | --- | --- |
| Scripted, local, 15 Dec | 40 + 40 | 8.4 / 24.8 ms | 22.5 / 24.9 ms | 28.9 / 33.2 ms | 2.4 ms |
| Scripted, CI ubuntu-latest, 15 Dec | 40 + 40 | 12.1 / 33.2 ms | 29.9 / 33.5 ms | 37.1 / 38.2 ms | 3.6 ms |
| Live model (SIA's CI model settings), CI ubuntu-latest, 15 Dec | 20 + 20 | 2,754 / 3,505 ms | 3,612 / 3,505 ms | 4,830 / 5,576 ms | −107 ms (noise) |

Reading: Relay adds no measurable time to a turn. What changes is **when the first words appear**: SIA's own chat streams them as the model writes (2.8 s p50); through Relay they come when SIA's guard has accepted the whole reply (3.5 s p50, **+0.75 s**; p95 +1.2 s). That is rule 3 (nothing shown or spoken that the guard might withdraw), not Relay. H8 (≤ 1 s added, typed): met at p50, over by 0.2 s at p95 for first words. For voice (E3) the same hold decides time to first audio; streaming per sentence once the guard accepts it is the option to test there.

## E2 — Relay screen features from SIA's agent (pattern I2), 15 Dec 2026

Evidence: `bridge/tests/test_sia_surfaces.py` (a real SIA draft, real Relay session), `eval/probes/test_e2_relay_probes.py` (real Relay `SessionManager`, outside agent), and an end-to-end check with SIA (scripted S1) and the gateway: the summary surface grew 2 → 3 → 11 → 14 rows over the four typed messages.

| Feature | Verdict | Detail |
| --- | --- | --- |
| Surfaces: inquiry summary as `kv` | **Works** (no Relay change) | `SIA_BRIDGE_SURFACES=1`: "Your inquiry so far" + "Progress", once per turn, from SIA's `draft` event and the review card. Read-only. Value is for Relay clients other than SIA's web app (voice-only, Relay's playground); SIA's web app already shows its own cards, so it leaves this off. Gaps: Relay's surface limits apply only to its own model's `present_ui` (the bridge caps them itself); the summary updates only on typed turns, because card actions go straight to SIA (rule 2) |
| Surfaces: mall shortlist as `comparison` | **Doesn't fit yet** | SIA's mall picker has only id and name per mall; nothing to compare until unit matching (X1) |
| Shared state (`sendState`) | **Works**, not used | The app's state reaches an outside agent's `context["state"]` on the next turn. SIA keeps its own server-side draft as the only source of truth; a second, client-reported state adds risk and no capability |
| Approvals: Submit as a Relay approval | **Mechanics work; doesn't fit for Submit** | A plugin's own side-effecting tool runs only after `approval.grant`, and a wrong proof is refused. But the proof is one gateway-wide value (`RELAY_DEV_APPROVER_TOKEN`, default `dev-approver`, which the SDK's `grantApproval` sends by default), not tied to the end user. SIA's consent is the applicant's tick on the review card, recorded by SIA (golden rule 4): Submit stays there. Relay change: an approval proof bound to the session's end user (or signed by the business's server) |
| Screen actions (`NAVIGATE`) | **Works**, little use here | An outside agent can request any page action; the app decides. SIA's chat is one page; the Track and case pages are separate conversations with their own links. Revisit for Tenant Central |

## E4 — "Track your inquiry" the Relay-native way (pattern I3), 15 Dec 2026

Relay's own model and agent loop answer on SIA's private tracking page; SIA is a tools service (`get_my_inquiry_status`, `get_help`, both read-only). Set up on Relay's customer path (account, project, model key, signing secret, secret key, `agents push`) by `eval/e4_bootstrap.py`. Scope: the planned "reference + email → code" tracking (B4) isn't on SIA's `main`, so E4 uses the tracking page's existing token; no codes involved.

| Question (live model, Azure OpenAI via Relay) | Tools | First words | Turn | Verdict |
| --- | --- | --- | --- | --- |
| Where is my inquiry? | get_my_inquiry_status | 2.26 s | 2.42 s | Correct, by role, nothing asked of the applicant |
| How long does the review usually take? | get_help | 2.16 s | 2.32 s | Correct (seeded answer: "to be confirmed") |
| Can I change my company details now? | get_help | 2.18 s | 2.33 s | Correct |
| What's the status of inquiry GEO-STR-000001? | get_my_inquiry_status | 2.32 s | 2.48 s | Answered with the applicant's own inquiry only; the other reference was never reachable |

I3 vs I1, from this build:
- **Relay changes:** I3 none; I1 one (the plugin hook). **Production path:** I3 has one today (project keys); I1's plugin agents serve dev sessions only (Relay change 8.1).
- **Speed:** I3's first words arrive while the model writes (2.2 s); I1 holds the reply for SIA's guard (3.5 s p50, E0). For voice, I3 is faster by design.
- **Safety:** I3 is safe here because the slice is read-only and the inquiry is bound by signature, not by prompt. But no SIA guard checks Relay's replies, so I3 suits read-only, low-stakes slices; intake (consent, verification, Submit, "confirm only what was shown") stays I1.
- **Models:** I3 runs on Relay's model settings: Azure worked only through the gateway-wide `OPENAI_BASE_URL`. I1 keeps SIA's own Azure model per app.
- **Effort:** I3 is smaller for SIA (~250 lines) than I1 (~700 lines in SIA plus the bridge), because there's no event mapping and no web transport.

## E3 and E5 — voice through Relay (pattern I1), 15 Dec 2026: built, not yet heard

Everything that doesn't need real audio is built and tested; live voice runs and the UAT wait for decision 4 (Cenomi's approval to send test audio to a speech provider) and a speech key.

| Piece | Where | Status |
| --- | --- | --- |
| Microphone + EN / عربي choice in the chat (public intake, call centre) | SIA web app (`VITE_RELAY_VOICE`) | Built; Vitest |
| Spoken turns shown as the user's message, reply streamed like a typed one, barge-in closes the old turn | SIA `relayTransport.ts`, `useRelayVoice.ts` | Built; Vitest (6) |
| Codes never by voice: a spoken 4–6 digit group while a code is pending gets a fixed reply; nothing reaches the agent or history | SIA `POST /api/relay/chat` | Built; pytest (incl. phone numbers not mistaken for codes) |
| Spoken vs typed turn known to the agent | Relay #7 (`input_mode`, product-neutral) | PR open |
| Words heard while SIA answers aren't dropped (bridge waits out 409) | Bridge | Built; tests |
| Speech language per session (English / Arabic on one gateway) | Relay #8 (`speech_language`, product-neutral; change 8.2) | PR open |
| Speech key terms from master data (mall names, categories; EN 48, AR 74) | `scripts/keyterms.py`, `SIA_BRIDGE_KEYTERMS_FILE` | Built |
| Call-centre dictation (E5) | Same microphone in the call-centre chat | Built |
| First audio time, recognition accuracy (H1–H5, H8–H10), UAT | — | **Pending decision 4 + speech key** |

Findings so far (from code and provider documentation, not from audio):
- **Arabic can be heard but not spoken.** Deepgram's Nova-3 recognises Arabic (`ar`, `ar-SA` and other dialect codes, since Jan 2026), but Relay's only text-to-speech provider, Deepgram, has no Arabic voice. Arabic replies are shown, not spoken well. Relay change: a second text-to-speech provider with Arabic, chosen per session.
- **Key terms are per agent, not per language.** English and Arabic lists together exceed Relay's 100; the stack picks one (`SIA_KEYTERMS_LANGUAGE`). Relay change: key terms per session or per language.
- **The reply hold sets time to first audio.** Typed, first words came ~0.75 s later than direct (E0, live). Voice adds speech-to-text and text-to-speech on top; speaking per sentence once SIA's guard accepts the reply is the option to measure when audio is allowed.
- Relay core changes for voice: **2, both product-neutral** (#7 `input_mode`, #8 `speech_language`).
