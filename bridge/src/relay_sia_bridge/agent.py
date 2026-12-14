"""The bridge agent: one Relay turn = one SIA turn.

Contract with SIA: ``docs/contract.md``. Rules this module keeps:

- It never calls a model and never changes inquiry state; SIA does both.
- It never logs or forwards message text, link tokens or the bridge token to anything but SIA.
- Reply text is held until SIA's ``done`` event, so a reply SIA's guard withdraws
  (``message_remove``) is never shown or spoken (unless ``SIA_BRIDGE_STREAM=1``).
- Every turn ends with text, even when SIA fails, so Relay always completes the turn.
"""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx

from relay_runtime.ports.agent import AgentAdapter

from relay_sia_bridge.config import BridgeConfig
from relay_sia_bridge.sse import iter_sse
from relay_sia_bridge.surfaces import PRESENT_UI_ACTION, surfaces_from_draft, surfaces_from_review

logger = logging.getLogger(__name__)

# Page actions the SIA app registers (without a spec, so the model-facing catalogue never sees them).
ACTION_UI_CARD = "SIA_UI_CARD"
ACTION_DRAFT = "SIA_DRAFT"
ACTION_TURN_DONE = "SIA_TURN_DONE"

TEXT_NO_LINK = "This conversation isn't linked to an inquiry. Please reload the page and try again."
TEXT_EXPIRED = "This conversation has expired. Please reload the page to start again."
TEXT_UNAVAILABLE = "Sorry, I can't reach the inquiry service right now. Please try again in a moment."
TEXT_TIMEOUT = "Sorry, that took too long. Please try again."
TEXT_BUSY = "I'm still working on your last message. Please wait a moment and try again."

EndUserLookup = Callable[[str], "dict[str, Any] | None"]


class SiaBridgeAgent(AgentAdapter):
    def __init__(
        self,
        config: BridgeConfig,
        *,
        agent_id: str,
        end_user_for_session: EndUserLookup,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config
        self.agent_id = agent_id
        self._end_user = end_user_for_session
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(config.timeout_seconds, connect=5.0),
            transport=transport,
            follow_redirects=False,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def on_turn(self, session_id: str, *, context: dict[str, Any]) -> list[Any]:
        # The runtime prefers stream_turn; on_turn is required by the port only.
        del session_id, context
        return []

    async def stream_turn(self, session_id: str, *, context: dict[str, Any]) -> AsyncIterator[str]:
        link = str((self._end_user(session_id) or {}).get("id") or "")
        if not link:
            logger.warning("sia bridge: session_id=%s has no link token", session_id)
            yield TEXT_NO_LINK
            return

        request_action = context.get("request_action")
        record_metric = context.get("record_stage_metric")
        turn_id = str(context.get("turn_id") or "")
        body = {"type": "message", "text": str(context.get("user_text", "")), "source": "typed"}
        headers = {
            "X-Relay-Bridge": self.config.token,
            "X-Relay-Link": link,
            "X-Relay-Session": session_id,
            "X-Relay-Turn": turn_id,
            "Accept": "text/event-stream",
        }

        held: dict[str, list[str]] = {}  # message_id -> text parts, in arrival order
        error_text = ""
        phase: str | None = None
        surfaces: dict[str, Any] | None = None  # latest inquiry summary as PRESENT_UI params (E2)
        yielded = False
        started = time.monotonic()
        first_byte_ms: float | None = None

        try:
            async with self._client.stream("POST", self.config.chat_url, json=body, headers=headers) as response:
                if response.status_code != 200:
                    code = await _error_code(response)
                    logger.warning("sia bridge: session_id=%s turn_id=%s sia_status=%s code=%s", session_id, turn_id, response.status_code, code)
                    yield _text_for_status(response.status_code)
                    return
                async for event, data in iter_sse(response.aiter_lines()):
                    if first_byte_ms is None:
                        first_byte_ms = (time.monotonic() - started) * 1000
                    if event == "token":
                        message_id, text = str(data.get("message_id", "")), str(data.get("text", ""))
                        held.setdefault(message_id, []).append(text)
                        if self.config.stream_tokens and text:
                            yielded = True
                            yield text
                    elif event == "message_remove":
                        held.pop(str(data.get("message_id", "")), None)
                    elif event == "ui_card":
                        if request_action is not None:
                            await request_action(ACTION_UI_CARD, data)
                        if self.config.surfaces:
                            surfaces = surfaces_from_review(data) or surfaces
                    elif event == "draft":
                        if request_action is not None:
                            await request_action(ACTION_DRAFT, data)
                        if self.config.surfaces:
                            surfaces = surfaces_from_draft(data) or surfaces
                    elif event == "error":
                        error_text = str(data.get("message") or TEXT_UNAVAILABLE)
                        logger.warning("sia bridge: session_id=%s turn_id=%s sia_error=%s", session_id, turn_id, data.get("code"))
                    elif event == "done":
                        phase = str(data.get("phase") or "") or None
                        break
                    else:
                        logger.debug("sia bridge: ignored %s event", event)
        except httpx.TimeoutException:
            logger.warning("sia bridge: session_id=%s turn_id=%s timeout", session_id, turn_id)
            if not yielded:
                yield TEXT_TIMEOUT
            return
        except httpx.HTTPError as exc:
            logger.warning("sia bridge: session_id=%s turn_id=%s transport_error=%s", session_id, turn_id, type(exc).__name__)
            if not yielded:
                yield TEXT_UNAVAILABLE
            return

        if not self.config.stream_tokens:
            replies = ["".join(parts).strip() for parts in held.values()]
            text = "\n\n".join(r for r in replies if r)
            if text:
                yielded = True
                yield text
        if error_text:
            yield ("\n\n" if yielded else "") + error_text
            yielded = True
        if not yielded and phase is None:
            # The stream ended without done or any reply: treat as a failure, never as silence.
            yield TEXT_UNAVAILABLE
        if phase is not None and request_action is not None:
            if surfaces is not None:
                await request_action(PRESENT_UI_ACTION, surfaces)
            await request_action(ACTION_TURN_DONE, {"phase": phase})
        if record_metric is not None:
            total_ms = (time.monotonic() - started) * 1000
            await record_metric("sia.turn_ms", total_ms, {"agent": self.agent_id})
            if first_byte_ms is not None:
                await record_metric("sia.first_byte_ms", first_byte_ms, {"agent": self.agent_id})


def _text_for_status(status: int) -> str:
    if status in (404, 410):
        return TEXT_EXPIRED
    if status == 409:
        return TEXT_BUSY
    if status == 504:
        return TEXT_TIMEOUT
    return TEXT_UNAVAILABLE


async def _error_code(response: httpx.Response) -> str:
    try:
        await response.aread()
        payload = response.json()
        return str((payload.get("error") or {}).get("code", ""))[:64]
    except Exception:
        return ""
