"""Turn latency: SIA's chat directly vs through Relay (evaluation E0 / H8).

Drives a running SIA backend and Relay gateway (with the SIA bridge) the way the web app does,
and times each typed message:

- direct: ``POST /api/sessions/{id}/chat`` (SSE). First text = the first ``token``; turn = ``done``.
- relay: ``POST /api/sessions/{id}/relay``, then the gateway WebSocket (``USER_TEXT``). First
  text = the first ``RESPONSE_DELTA``; turn = ``TURN_COMPLETED``.

The bridge holds a reply until SIA's guard has accepted it (rule 3), so through Relay the first
text arrives close to the end of the turn by design; the report shows both numbers.

Usage (servers already running, e.g. ``make e2e-relay``'s or the stack's)::

    python eval/latency.py --runs 5 --scenario flow-v2-s1 --out eval/results/latency.json

``--scenario`` sends ``X-Test-Scenario`` (SIA in scripted mode); leave it out with a real model.
Never prints message text from SIA, only timings.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import httpx
import websockets

# The flow v2 S1 messages (docs/flow-v2/scenarios.json in SIA), in order.
DEFAULT_MESSAGES = [
    "a store",
    "we sell specialty coffee and pastries",
    (
        "Sara Ali, Bean Street Trading Co., King Fahd Road Al Olaya Riyadh, brand Bean Street, "
        "sara@beanstreet.example, 0501234567"
    ),
    "Riyadh Mall A, 30 to 50 sqm, up to 250k a year, 3 years",
]


@dataclass
class Turn:
    mode: str
    run: int
    index: int
    first_text_ms: float | None
    turn_ms: float | None
    ok: bool


@dataclass
class Report:
    started_at: str
    sia: str
    gateway: str
    scenario: str | None
    runs: int
    messages: int
    turns: list[Turn] = field(default_factory=list)


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


async def _new_sia_session(http: httpx.AsyncClient, scenario: str | None) -> str:
    headers = {"X-Test-Scenario": scenario} if scenario else {}
    res = await http.post("/api/sessions", headers=headers)
    res.raise_for_status()
    return str(res.json()["session_id"])


async def _direct_turn(http: httpx.AsyncClient, session_id: str, text: str) -> tuple[float | None, float | None, bool]:
    start = time.perf_counter()
    first: float | None = None
    event = ""
    async with http.stream("POST", f"/api/sessions/{session_id}/chat", json={"type": "message", "text": text}) as res:
        if res.status_code != 200:
            return None, None, False
        async for line in res.aiter_lines():
            if line.startswith("event:"):
                event = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                if event == "token" and first is None:
                    first = _ms(start)
                elif event == "done":
                    return first, _ms(start), True
                elif event == "error":
                    return first, _ms(start), False
    return first, None, False


async def run_direct(http: httpx.AsyncClient, run: int, messages: list[str], scenario: str | None) -> list[Turn]:
    session_id = await _new_sia_session(http, scenario)
    turns = []
    for i, text in enumerate(messages):
        first, total, ok = await _direct_turn(http, session_id, text)
        turns.append(Turn("direct", run, i, first, total, ok))
    return turns


async def run_relay(
    http: httpx.AsyncClient, gateway: str, run: int, messages: list[str], scenario: str | None, timeout: float
) -> list[Turn]:
    session_id = await _new_sia_session(http, scenario)
    res = await http.post(f"/api/sessions/{session_id}/relay")
    res.raise_for_status()
    grant = res.json()
    ws_url = gateway.replace("http", "ws", 1).rstrip("/") + f"/ws/sessions/{grant['relay_session_id']}"
    turns = []
    async with websockets.connect(
        ws_url,
        subprotocols=["relay.v1", f"relay.token.{grant['relay_token']}"],  # type: ignore[list-item]
    ) as ws:
        for i, text in enumerate(messages):
            start = time.perf_counter()
            first: float | None = None
            total: float | None = None
            errored = False
            await ws.send(json.dumps({"type": "USER_TEXT", "text": text}))
            try:
                while True:
                    frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=timeout))
                    kind = frame.get("type")
                    if kind == "RESPONSE_DELTA" and first is None:
                        first = _ms(start)
                    elif kind == "SESSION_ERROR":
                        errored = True
                    elif kind == "TURN_COMPLETED":
                        total = _ms(start)
                        break
            except TimeoutError:
                errored = True
            turns.append(Turn("relay", run, i, first, total, not errored and total is not None))
    return turns


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    if len(values) == 1:
        return values[0]
    return round(statistics.quantiles(values, n=100, method="inclusive")[int(q) - 1], 1)


def summarise(report: Report) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for mode in ("direct", "relay"):
        turns = [t for t in report.turns if t.mode == mode]
        if not turns:
            continue
        first = [t.first_text_ms for t in turns if t.ok and t.first_text_ms is not None]
        total = [t.turn_ms for t in turns if t.ok and t.turn_ms is not None]
        out[mode] = {
            "turns": len(turns),
            "failed": sum(1 for t in turns if not t.ok),
            "first_text_ms_p50": _pct(first, 50),
            "first_text_ms_p95": _pct(first, 95),
            "turn_ms_p50": _pct(total, 50),
            "turn_ms_p95": _pct(total, 95),
        }
    if "direct" in out and "relay" in out:
        d, r = out["direct"], out["relay"]
        out["relay_minus_direct_ms"] = {
            key: round(r[key] - d[key], 1)
            for key in ("first_text_ms_p50", "turn_ms_p50", "turn_ms_p95")
            if r.get(key) is not None and d.get(key) is not None
        }
    return out


def markdown(report: Report, summary: dict[str, Any], label: str) -> str:
    rows = [
        "| Path | Turns (failed) | First text p50 | First text p95 | Turn p50 | Turn p95 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for mode in ("direct", "relay"):
        s = summary.get(mode)
        if s:
            rows.append(
                f"| {mode} | {s['turns']} ({s['failed']}) | {s['first_text_ms_p50']} ms | {s['first_text_ms_p95']} ms "
                f"| {s['turn_ms_p50']} ms | {s['turn_ms_p95']} ms |"
            )
    extra = summary.get("relay_minus_direct_ms")
    added = f"\n\nAdded by Relay (p50 turn): **{extra['turn_ms_p50']} ms**" if extra and "turn_ms_p50" in extra else ""
    return (
        f"### Turn latency, {label}\n\n{report.runs} runs × {report.messages} messages · scenario `{report.scenario or 'live model'}`\n\n"
        + "\n".join(rows)
        + added
        + "\n"
    )


async def measure(args: argparse.Namespace) -> Report:
    report = Report(
        started_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        sia=args.sia,
        gateway=args.gateway,
        scenario=args.scenario,
        runs=args.runs,
        messages=len(DEFAULT_MESSAGES),
    )
    async with httpx.AsyncClient(base_url=args.sia, timeout=args.timeout) as http:
        for run in range(args.runs):
            # Alternate which path goes first so warm-up and caches don't favour one.
            order = ["direct", "relay"] if run % 2 == 0 else ["relay", "direct"]
            for mode in order:
                if args.mode not in ("both", mode):
                    continue
                if mode == "direct":
                    report.turns += await run_direct(http, run, DEFAULT_MESSAGES, args.scenario)
                else:
                    report.turns += await run_relay(
                        http, args.gateway, run, DEFAULT_MESSAGES, args.scenario, args.timeout
                    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--sia", default=os.environ.get("SIA_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--gateway", default=os.environ.get("RELAY_GATEWAY_URL", "http://127.0.0.1:8080"))
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--scenario", default=None, help="X-Test-Scenario for SIA's scripted mode")
    parser.add_argument("--mode", choices=("both", "direct", "relay"), default="both")
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--label", default="")
    parser.add_argument("--out", default="eval/results/latency.json")
    args = parser.parse_args()

    report = asyncio.run(measure(args))
    summary = summarise(report)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"report": asdict(report), "summary": summary}, indent=2), encoding="utf-8")
    text = markdown(report, summary, args.label or ("scripted model" if args.scenario else "live model"))
    print(text)
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as fh:
            fh.write(text + "\n")
    failed = sum(1 for t in report.turns if not t.ok)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
