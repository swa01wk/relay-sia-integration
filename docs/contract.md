# Contract: Send Inquiry Agent (SIA) ↔ Relay bridge

Version 1 · 14 Dec 2026 · Phase E1 (public intake, text). Changes to this contract update this file, the bridge and the SIA side in the same round of pull requests.

## 1. Parties

| Party | Repo | Role |
| --- | --- | --- |
| SIA web app | `swa01wk/send-inquiry-agent` (`frontend/`) | Starts a Relay session for its SIA session; sends typed text through Relay; renders the cards and draft that arrive as page actions; sends card actions, uploads, codes and consent **directly** to SIA |
| SIA backend | `swa01wk/send-inquiry-agent` (`backend/`) | Creates the Relay session; mints the link token; serves the bridge endpoint; runs the agent exactly as today |
| Relay gateway | `swa01wk/relay` | Session, transport, (later) voice; loads the bridge plugin |
| Bridge | this repo (`bridge/`) | Forwards each Relay turn to SIA; maps SIA's events back |

## 2. Starting a Relay conversation

`POST /api/sessions/{session_id}/relay` on the SIA backend, called by the SIA web app (same origin as today's API).

1. SIA checks the session exists and Relay is enabled (`RELAY_ENABLED=true`); otherwise `404 relay_disabled` / `404 session_not_found`.
2. SIA mints a **link token**: signed, purpose `relay`, subject the SIA session id, expiry = the session's expiry. Opaque to everyone else.
3. SIA calls the gateway on the private network: `POST {RELAY_GATEWAY_URL}/dev/sessions` with `{"project_id": RELAY_PROJECT_ID, "agent_id": "sia-intake", "user": {"id": <link token>}}`.
4. SIA answers the browser `200 {"relay_session_id", "relay_token", "agent_id", "expires_at"}`, built from the gateway's `{session_id, dev_token, token_expires_at}`. The browser connects to the gateway with these (`createRelaySession({gatewayUrl, agentId, sessionId, devToken})`).

The raw SIA session id never goes to Relay. The link token alone is useless: the bridge endpoint also requires the bridge token.

## 3. The bridge endpoint

`POST /api/relay/chat` on the SIA backend, reachable only from the private network.

**Headers**

| Header | Meaning | SIA checks |
| --- | --- | --- |
| `X-Relay-Bridge` | Service credential shared by the bridge and SIA (`SIA_BRIDGE_TOKEN` / `RELAY_BRIDGE_TOKEN`, from a secret store) | Constant-time compare; else `401 bridge_unauthorized` |
| `X-Relay-Link` | Link token from §2 | Signature, purpose `relay`, expiry; resolves the SIA session; else `404 session_not_found` |
| `X-Relay-Session`, `X-Relay-Turn` | Relay ids, for correlation only | Written to `turn_log` and the audit trail; never trusted for access |

**Body:** today's `ChatRequest` message shape plus `source`: `{"type": "message", "text": "...", "source": "typed" | "voice"}`. Actions are **not** accepted here in E1 (`400 actions_not_supported`): card actions keep going straight from the app to `POST /api/sessions/{id}/chat`.

**Response:** exactly today's chat SSE stream (`token`, `ui_card`, `draft`, `message_remove`, `done`, `error`), from the same handler as `POST /api/sessions/{id}/chat`. Errors before the stream: today's `{"error": {"code", "message"}}` with `401`, `404`, `409 turn_in_progress`, `429 rate_limited`.

**Rate limit:** calls with a valid bridge token are limited per SIA session (today's `RATE_LIMIT_SESSION`), not per IP, because every bridge call comes from the gateway's address. Calls without one get the IP limit as today.

## 4. What the bridge does with the stream

| SIA event | Bridge | Relay → SIA web app |
| --- | --- | --- |
| `token {message_id, text}` | Holds text per `message_id` | — |
| `message_remove {message_id}` | Drops that held text | — |
| `ui_card` | `request_action("SIA_UI_CARD", <UiCard>)` | `ACTION_REQUESTED` → insert or replace the card by `card_id` |
| `draft` | `request_action("SIA_DRAFT", <DraftSummary>)` | `ACTION_REQUESTED` → replace the draft |
| `error {code, message}` | `message` becomes (part of) the reply | reply text |
| `done {phase}` | Releases held text as the reply; `request_action("SIA_TURN_DONE", {phase})` | `RESPONSE_DELTA` / `RESPONSE_COMPLETED`, `ACTION_REQUESTED`, `TURN_COMPLETED` |
| HTTP error, timeout, stream ends early | A fixed friendly reply (never SIA's internal message) | reply text; turn completes |

The web app registers `SIA_UI_CARD`, `SIA_DRAFT` and `SIA_TURN_DONE` **without a spec** (so the model-facing catalogue never lists them) and **before** `connect()`.

## 5. Never through Relay

OTP entry, Track codes, verification links, the consent tick, Submit, document upload and removal: these stay on SIA's existing endpoints, called directly by the web app.

## 6. Settings

| Where | Setting | Notes |
| --- | --- | --- |
| Gateway | `RELAY_AGENT_PLUGINS=sia`, `RELAY_SIA_BRIDGE_URL`, `SIA_BRIDGE_TOKEN`, `SIA_BRIDGE_AGENTS`, `SIA_BRIDGE_TIMEOUT_SECONDS`, `SIA_BRIDGE_STREAM`, `RELAY_DEV_SESSIONS=1` | See `bridge/src/relay_sia_bridge/config.py` |
| SIA backend | `RELAY_ENABLED`, `RELAY_GATEWAY_URL`, `RELAY_PROJECT_ID`, `RELAY_BRIDGE_TOKEN`, `RELAY_LINK_TOKEN_SECRET` | Off by default |
| SIA web app | `VITE_RELAY=1`, `VITE_RELAY_GATEWAY_URL` | Off by default |

**DEVELOPMENT ONLY — NOT SECURE FOR PRODUCTION:** `RELAY_DEV_SESSIONS=1` lets anyone who can reach the gateway's `/dev/sessions` start a session. Keep the gateway's `/dev/*` on the private network (or blocked at the proxy) and never expose it publicly. Production needs Relay change 8.1 (plugin agents reachable with project keys).
