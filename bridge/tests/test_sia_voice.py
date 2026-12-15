"""E3/E5 voice: spoken turns are marked for SIA, a busy SIA is waited for, speech key terms."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx

from relay_runtime import AgentPluginContext
from relay_sia_bridge import BridgeConfig, SiaBridgeAgent, register
from relay_sia_bridge.agent import TEXT_BUSY

CONFIG = BridgeConfig(base_url="http://sia:8000", token="bridge-secret", busy_wait_seconds=0)


def sse(*events: tuple[str, dict[str, Any]]) -> bytes:
    return "".join(f"event: {n}\ndata: {json.dumps(d)}\n\n" for n, d in events).encode()


def agent_with(responses: list[httpx.Response], config: BridgeConfig = CONFIG) -> tuple[SiaBridgeAgent, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return responses.pop(0) if len(responses) > 1 else responses[0]

    agent = SiaBridgeAgent(config, agent_id="sia-intake", end_user_for_session=lambda s: {"id": "link"}, transport=httpx.MockTransport(handler))
    return agent, seen


async def turn(agent: SiaBridgeAgent, **context: Any) -> str:
    try:
        return "".join([c async for c in agent.stream_turn("s-1", context={"user_text": "hi", "turn_id": "t", **context})])
    finally:
        await agent.aclose()


async def test_spoken_turn_is_sent_as_voice_and_typed_as_typed():
    ok = httpx.Response(200, content=sse(("done", {"phase": "p"})))
    agent, seen = agent_with([ok])
    await turn(agent, input_mode="voice")
    assert json.loads(seen[0].content)["source"] == "voice"
    agent, seen = agent_with([ok])
    await turn(agent)  # older Relay: no input_mode
    assert json.loads(seen[0].content)["source"] == "typed"


async def test_busy_sia_is_waited_for_then_answers():
    responses = [
        httpx.Response(409, json={"error": {"code": "turn_in_progress"}}),
        httpx.Response(409, json={"error": {"code": "turn_in_progress"}}),
        httpx.Response(200, content=sse(("token", {"message_id": "m", "text": "Got it."}), ("done", {"phase": "p"}))),
    ]
    agent, seen = agent_with(responses, replace(CONFIG, busy_wait_seconds=5))
    assert await turn(agent, input_mode="voice") == "Got it."
    assert len(seen) == 3


async def test_still_busy_after_the_wait_says_so():
    agent, seen = agent_with([httpx.Response(409, json={})], replace(CONFIG, busy_wait_seconds=0.3))
    assert await turn(agent) == TEXT_BUSY
    assert len(seen) >= 2


def test_keyterms_file_feeds_every_agent(tmp_path: Path):
    terms = tmp_path / "sia-en.txt"
    terms.write_text("Cenomi\n  Riyadh   Mall A \n\nTenant Central\n", encoding="utf-8")
    env = {"RELAY_SIA_BRIDGE_URL": "http://sia:8000", "SIA_BRIDGE_TOKEN": "t", "SIA_BRIDGE_KEYTERMS_FILE": str(terms)}
    config = BridgeConfig.from_env(env)
    assert config is not None and config.keyterms == ("Cenomi", "Riyadh Mall A", "Tenant Central")
    plugins = register(AgentPluginContext(model_router=None, end_user_for_session=lambda s: None), config=config)  # type: ignore[arg-type]
    assert all(p.speech_keyterms == config.keyterms for p in plugins)


def test_generated_keyterm_lists_fit_relays_limits():
    root = Path(__file__).resolve().parents[2] / "stack" / "keyterms"
    for name in ("sia-en.txt", "sia-ar.txt"):
        lines = [line for line in (root / name).read_text(encoding="utf-8").splitlines() if line]
        assert 0 < len(lines) <= 100 and all(len(line) <= 50 for line in lines)
