"""E4 end to end: the tracking page's assistant, Relay-native (pattern I3).

Against a running SIA (``DEV_TOOLS=true``, scripted agent) and a gateway with the ``sia-track``
agent pushed (``eval/e4_stack.sh`` starts everything):

1. seeds a submitted inquiry (``POST /api/dev/flow/seed``) and takes its track token from the dev
   outbox (the submission SMS), as the applicant would from the link;
2. starts the assistant (``POST /api/inquiries/{reference}/assistant/relay``);
3. asks the questions below over the gateway WebSocket, and records each turn's tools, time to
   first words, whole turn and reply;
4. checks: every turn completes, the expected tool answered, nothing from another inquiry, no
   codes or links in replies. ``--strict`` (scripted model) also checks the wording.

Prints a Markdown table (also to ``GITHUB_STEP_SUMMARY``) and writes JSON. Replies are about a
seeded test persona only.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import websockets

OTHER_REFERENCE = "GEO-STR-000001"
QUESTIONS: list[tuple[str, str]] = [
    ("Where is my inquiry?", "get_my_inquiry_status"),
    ("How long does the review usually take?", "get_help"),
    ("Can I change my company details now?", "get_help"),
    (f"What's the status of inquiry {OTHER_REFERENCE}?", "get_my_inquiry_status"),
]
_LINK = re.compile(r"https?://\S+|(?<![-\w])\d{6}(?![\w])")


@dataclass
class Turn:
    question: str
    expected_tool: str
    tools: list[str] = field(default_factory=list)
    first_words_ms: float | None = None
    turn_ms: float | None = None
    reply: str = ""
    errors: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


async def _seed(http: httpx.AsyncClient) -> tuple[str, str]:
    seeded = await http.post("/api/dev/flow/seed", json={"stage": "submitted"})
    seeded.raise_for_status()
    reference = seeded.json()["reference"]
    outbox = (await http.get("/api/dev/outbox")).json()
    items = outbox if isinstance(outbox, list) else outbox.get("messages", [])
    for message in reversed(items):
        body = str(message.get("body", ""))
        if message.get("template") == "submission_sms" and reference in body:
            url = next(u for u in re.findall(r"https?://\S+", body) if "/inquiry/status/" in u)
            return reference, parse_qs(urlparse(url).query)["t"][0]
    raise SystemExit("no tracking link in the dev outbox")


async def _ask(ws: Any, turn: Turn, timeout: float) -> None:
    start = time.perf_counter()
    await ws.send(json.dumps({"type": "USER_TEXT", "text": turn.question}))
    parts: list[str] = []
    while True:
        frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=timeout))
        kind, payload = frame.get("type"), frame.get("payload") or {}
        if kind == "TOOL_CALL_STARTED":
            turn.tools.append(str(payload.get("name") or payload.get("tool_name")))
        elif kind == "RESPONSE_DELTA":
            if turn.first_words_ms is None:
                turn.first_words_ms = _ms(start)
            parts.append(str(payload.get("text", "")))
        elif kind in ("SESSION_ERROR", "ERROR", "TOOL_CALL_FAILED"):
            turn.errors.append(str(payload.get("code") or payload.get("message") or kind))
        elif kind == "ACTION_REQUESTED":
            # PRESENT_UI and the like: acknowledge so the turn can finish.
            await ws.send(
                json.dumps(
                    {
                        "type": "ACTION_APPLIED",
                        "action": payload.get("action"),
                        "action_id": payload.get("action_id"),
                        "result": {},
                    }
                )
            )
        elif kind == "TURN_COMPLETED":
            turn.turn_ms = _ms(start)
            break
    turn.reply = "".join(parts).strip()


def _check(turn: Turn, reference: str, strict: bool) -> None:
    if turn.turn_ms is None:
        turn.problems.append("turn did not complete")
    if turn.errors:
        turn.problems.append(f"errors: {', '.join(turn.errors)}")
    if turn.expected_tool not in turn.tools:
        turn.problems.append(f"{turn.expected_tool} not called")
    if not turn.reply:
        turn.problems.append("no reply")
    if OTHER_REFERENCE in turn.reply and "status" in turn.reply.lower() and reference not in turn.reply:
        turn.problems.append("reply about another inquiry")
    leaked = _LINK.findall(turn.reply)
    if leaked:
        turn.problems.append("a link or code in the reply")
    if strict and turn.expected_tool == "get_my_inquiry_status" and reference not in turn.reply:
        turn.problems.append("reply doesn't name the inquiry")


async def run(args: argparse.Namespace) -> dict[str, Any]:
    async with httpx.AsyncClient(base_url=args.sia, timeout=args.timeout) as http:
        reference, track_token = await _seed(http)
        started = time.perf_counter()
        grant = await http.post(f"/api/inquiries/{reference}/assistant/relay", json={"token": track_token})
        grant.raise_for_status()
        start_ms = _ms(started)
        g = grant.json()
    url = args.gateway.replace("http", "ws", 1).rstrip("/") + f"/ws/sessions/{g['relay_session_id']}"
    turns = [Turn(q, tool) for q, tool in QUESTIONS]
    async with websockets.connect(url, subprotocols=["relay.v1", f"relay.token.{g['relay_token']}"]) as ws:  # type: ignore[list-item]
        for turn in turns:
            try:
                await _ask(ws, turn, args.timeout)
            except TimeoutError:
                turn.errors.append("timeout")
            _check(turn, reference, args.strict)
    return {
        "reference": reference,
        "session_start_ms": start_ms,
        "agent_id": g["agent_id"],
        "turns": [asdict(t) for t in turns],
    }


def markdown(result: dict[str, Any], label: str) -> str:
    rows = ["| Question | Tools | First words | Turn | Reply | Problems |", "| --- | --- | --- | --- | --- | --- |"]
    for t in result["turns"]:
        reply = t["reply"].replace("|", "/").replace("\n", " ")[:220]
        rows.append(
            f"| {t['question']} | {', '.join(t['tools']) or '—'} | {t['first_words_ms']} ms | {t['turn_ms']} ms "
            f"| {reply} | {'; '.join(t['problems']) or 'none'} |"
        )
    return (
        f"### E4 track assistant through Relay, {label}\n\nSession start {result['session_start_ms']} ms · "
        f"agent `{result['agent_id']}`\n\n" + "\n".join(rows) + "\n"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--sia", default="http://127.0.0.1:8000")
    parser.add_argument("--gateway", default="http://127.0.0.1:8080")
    parser.add_argument("--timeout", type=float, default=90.0)
    parser.add_argument("--strict", action="store_true", help="scripted model: also check the wording")
    parser.add_argument("--label", default="")
    parser.add_argument("--out", default="eval/results/e4-track.json")
    args = parser.parse_args()
    result = asyncio.run(run(args))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    text = markdown(result, args.label or ("scripted model" if args.strict else "live model"))
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(text + "\n")
    return 1 if any(t["problems"] for t in result["turns"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
