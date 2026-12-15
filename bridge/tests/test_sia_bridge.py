"""The SIA bridge against a fake SIA: event mapping, held replies, failures, and a real Relay session."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from relay_protocol import EventType
from relay_runtime import AgentPluginContext, AgentRuntime, MemoryEventStore, ModelRouter, PersistingEventGateway, SessionManager
from relay_sia_bridge import BridgeConfig, SiaBridgeAgent, register
from relay_sia_bridge.agent import (
    ACTION_DRAFT,
    ACTION_TURN_DONE,
    ACTION_UI_CARD,
    TEXT_BUSY,
    TEXT_EXPIRED,
    TEXT_NO_LINK,
    TEXT_TIMEOUT,
    TEXT_UNAVAILABLE,
)
from relay_sia_bridge.config import BridgeConfigError

CONFIG = BridgeConfig(base_url="http://sia:8000", token="bridge-secret", busy_wait_seconds=0)


def sse(*events: tuple[str, dict[str, Any]]) -> bytes:
    return "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events).encode()


class FakeSia:
    """Records each request and answers with a fixed response."""

    def __init__(self, response: httpx.Response | Exception) -> None:
        self.response = response
        self.requests: list[httpx.Request] = []

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            if isinstance(self.response, Exception):
                raise self.response
            return self.response

        return httpx.MockTransport(handler)


def agent_for(fake: FakeSia, *, link: str | None = "link-abc", config: BridgeConfig = CONFIG) -> SiaBridgeAgent:
    return SiaBridgeAgent(
        config,
        agent_id="sia-intake",
        end_user_for_session=lambda sid: {"id": link} if link else None,
        transport=fake.transport(),
    )


async def run_turn(agent: SiaBridgeAgent, text: str = "We run Bean Street") -> tuple[str, list[tuple[str, dict]], list[str]]:
    actions: list[tuple[str, dict]] = []
    metrics: list[str] = []

    async def request_action(name: str, params: dict, *, wait: bool = False) -> None:
        actions.append((name, params))

    async def record_stage_metric(name: str, value_ms: float, details: dict | None = None) -> None:
        metrics.append(name)

    context = {"user_text": text, "turn_id": "t-1", "request_action": request_action, "record_stage_metric": record_stage_metric}
    out = [chunk async for chunk in agent.stream_turn("relay-s-1", context=context)]
    return "".join(out), actions, metrics


# --- happy path and mapping ---------------------------------------------------------------


async def test_reply_cards_and_draft_are_mapped_in_order():
    fake = FakeSia(httpx.Response(200, content=sse(
        ("token", {"message_id": "m1", "text": "Thanks! "}),
        ("ui_card", {"card_id": "confirm-1", "card_type": "confirm_fields", "payload": {}}),
        ("token", {"message_id": "m1", "text": "Is Bean Street right?"}),
        ("draft", {"changed_keys": ["brand_name"]}),
        ("done", {"phase": "collecting"}),
    )))
    text, actions, metrics = await run_turn(agent_for(fake))
    assert text == "Thanks! Is Bean Street right?"
    assert [name for name, _ in actions] == [ACTION_UI_CARD, ACTION_DRAFT, ACTION_TURN_DONE]
    assert actions[0][1]["card_id"] == "confirm-1"
    assert actions[2][1] == {"phase": "collecting"}
    assert set(metrics) == {"sia.turn_ms", "sia.first_byte_ms"}


async def test_request_carries_text_and_correlation_headers_never_the_session_id():
    fake = FakeSia(httpx.Response(200, content=sse(("done", {"phase": "collecting"}))))
    await run_turn(agent_for(fake), "hello")
    request = fake.requests[0]
    assert str(request.url) == "http://sia:8000/api/relay/chat"
    assert json.loads(request.content) == {"type": "message", "text": "hello", "source": "typed"}
    assert request.headers["X-Relay-Bridge"] == "bridge-secret"
    assert request.headers["X-Relay-Link"] == "link-abc"
    assert request.headers["X-Relay-Session"] == "relay-s-1"
    assert request.headers["X-Relay-Turn"] == "t-1"


async def test_withdrawn_reply_is_never_yielded():
    fake = FakeSia(httpx.Response(200, content=sse(
        ("token", {"message_id": "m1", "text": "Your inquiry is submitted!"}),
        ("message_remove", {"message_id": "m1"}),
        ("token", {"message_id": "m2", "text": "Please accept the terms on the review card first."}),
        ("done", {"phase": "review"}),
    )))
    text, _, _ = await run_turn(agent_for(fake))
    assert text == "Please accept the terms on the review card first."
    assert "submitted" not in text


async def test_stream_mode_yields_tokens_as_they_arrive():
    fake = FakeSia(httpx.Response(200, content=sse(
        ("token", {"message_id": "m1", "text": "a"}),
        ("token", {"message_id": "m1", "text": "b"}),
        ("done", {"phase": "collecting"}),
    )))
    agent = agent_for(fake, config=BridgeConfig(base_url="http://sia:8000", token="t", stream_tokens=True))
    chunks = [c async for c in agent.stream_turn("s", context={"user_text": "x"})]
    assert chunks == ["a", "b"]


async def test_sia_error_event_becomes_the_reply():
    fake = FakeSia(httpx.Response(200, content=sse(
        ("error", {"code": "turn_conflict", "message": "Something changed, please try again."}),
        ("done", {"phase": "collecting"}),
    )))
    text, actions, _ = await run_turn(agent_for(fake))
    assert text == "Something changed, please try again."
    assert actions[-1][0] == ACTION_TURN_DONE


async def test_unknown_events_and_bad_json_are_ignored():
    body = b"event: token\ndata: {not json}\n\n" + sse(("mystery", {"x": 1}), ("token", {"message_id": "m", "text": "ok"}), ("done", {"phase": "p"}))
    text, _, _ = await run_turn(agent_for(FakeSia(httpx.Response(200, content=body))))
    assert text == "ok"


# --- failures always end the turn with text ----------------------------------------------


@pytest.mark.parametrize(("status", "expected"), [(404, TEXT_EXPIRED), (409, TEXT_BUSY), (401, TEXT_UNAVAILABLE), (503, TEXT_UNAVAILABLE), (504, TEXT_TIMEOUT)])
async def test_http_errors_give_friendly_text(status, expected):
    fake = FakeSia(httpx.Response(status, json={"error": {"code": "x", "message": "internal detail"}}))
    text, actions, _ = await run_turn(agent_for(fake))
    assert text == expected
    assert "internal detail" not in text
    assert actions == []


async def test_timeout_and_connection_errors():
    text, _, _ = await run_turn(agent_for(FakeSia(httpx.ReadTimeout("slow"))))
    assert text == TEXT_TIMEOUT
    text, _, _ = await run_turn(agent_for(FakeSia(httpx.ConnectError("down"))))
    assert text == TEXT_UNAVAILABLE


async def test_stream_that_ends_without_done_or_text_is_a_failure():
    text, actions, _ = await run_turn(agent_for(FakeSia(httpx.Response(200, content=b""))))
    assert text == TEXT_UNAVAILABLE
    assert actions == []


async def test_session_without_link_never_calls_sia():
    fake = FakeSia(httpx.Response(200, content=sse(("done", {"phase": "p"}))))
    text, _, _ = await run_turn(agent_for(fake, link=None))
    assert text == TEXT_NO_LINK
    assert fake.requests == []


# --- configuration and plugin registration -----------------------------------------------


def test_config_off_without_url_or_token():
    assert BridgeConfig.from_env({}) is None
    assert BridgeConfig.from_env({"RELAY_SIA_BRIDGE_URL": "http://sia:8000"}) is None
    assert BridgeConfig.from_env({"SIA_BRIDGE_TOKEN": "t"}) is None


def test_config_validation():
    env = {"RELAY_SIA_BRIDGE_URL": "http://sia:8000", "SIA_BRIDGE_TOKEN": "t"}
    config = BridgeConfig.from_env(env)
    assert config is not None and not config.stream_tokens
    assert config.agent_ids == ("sia-intake", "sia-assisted", "sia-case", "sia-reviewer")
    only = BridgeConfig.from_env({**env, "SIA_BRIDGE_AGENTS": "sia-intake"})
    assert only is not None and only.agent_ids == ("sia-intake",)
    with pytest.raises(BridgeConfigError):
        BridgeConfig.from_env({**env, "RELAY_SIA_BRIDGE_URL": "ftp://sia"})
    with pytest.raises(BridgeConfigError):
        BridgeConfig.from_env({**env, "SIA_BRIDGE_AGENTS": "sia-intake,other"})
    with pytest.raises(BridgeConfigError):
        BridgeConfig.from_env({**env, "SIA_BRIDGE_TIMEOUT_SECONDS": "0"})


def _context(users: dict[str, Any]) -> AgentPluginContext:
    return AgentPluginContext(model_router=ModelRouter(None), end_user_for_session=lambda sid: users.get(sid))  # type: ignore[arg-type]


def test_plugin_registers_nothing_when_unconfigured(monkeypatch):
    monkeypatch.delenv("RELAY_SIA_BRIDGE_URL", raising=False)
    monkeypatch.delenv("SIA_BRIDGE_TOKEN", raising=False)
    assert register(_context({})) == []


def test_plugin_registers_one_agent_per_id():
    config = BridgeConfig(base_url="http://sia:8000", token="t", agent_ids=("sia-intake", "sia-case"))
    plugins = register(_context({}), config=config)
    assert [p.agent_id for p in plugins] == ["sia-intake", "sia-case"]
    assert all(p.aclose is not None for p in plugins)


# --- through a real Relay session ---------------------------------------------------------


async def test_relay_session_runs_a_sia_turn_end_to_end():
    fake = FakeSia(httpx.Response(200, content=sse(
        ("token", {"message_id": "m1", "text": "Which mall?"}),
        ("ui_card", {"card_id": "malls", "card_type": "mall_picker", "payload": {}}),
        ("done", {"phase": "collecting"}),
    )))
    users: dict[str, Any] = {}
    agent = SiaBridgeAgent(CONFIG, agent_id="sia-intake", end_user_for_session=lambda sid: users.get(sid), transport=fake.transport())
    store = MemoryEventStore()
    manager = SessionManager(
        event_gateway=PersistingEventGateway(store),
        agent_runtime=AgentRuntime(model_router=ModelRouter(None), agent=agent),  # type: ignore[arg-type]
        agent_runtimes={"sia-intake": AgentRuntime(model_router=ModelRouter(None), agent=agent)},  # type: ignore[arg-type]
        session_lock=None,
        idle_grace_seconds=0,
    )
    session, _ = await manager.create_dev_session(project_id="eval", agent_id="sia-intake", end_user={"id": "link-xyz"})
    users[session.session_id] = {"id": "link-xyz"}
    try:
        await manager.submit_user_text(session.session_id, "a store in Riyadh")
    finally:
        await manager.end_session(session.session_id)
        await agent.aclose()

    events = store.all_events()
    completed = [e for e in events if e.type == EventType.RESPONSE_COMPLETED]
    assert completed[-1].payload["text"] == "Which mall?"
    requested = [e.payload["action"] for e in events if e.type == EventType.ACTION_REQUESTED]
    assert requested == [ACTION_UI_CARD, ACTION_TURN_DONE]
    assert any(e.type == EventType.TURN_COMPLETED for e in events)
    assert fake.requests[0].headers["X-Relay-Link"] == "link-xyz"
