"""E2: SIA's inquiry summary as Relay PRESENT_UI surfaces (SIA_BRIDGE_SURFACES=1)."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx

from relay_protocol import EventType
from relay_runtime import AgentRuntime, MemoryEventStore, ModelRouter, PersistingEventGateway, SessionManager
from relay_sia_bridge import BridgeConfig, SiaBridgeAgent
from relay_sia_bridge.agent import ACTION_DRAFT, ACTION_TURN_DONE, ACTION_UI_CARD
from relay_sia_bridge.surfaces import PRESENT_UI_ACTION, surfaces_from_draft, surfaces_from_review

# A real `draft` event from SIA (scripted S1 after four typed messages; test persona only).
DRAFT = json.loads((Path(__file__).parent / "fixtures" / "sia_draft_s1.json").read_text(encoding="utf-8"))
CONFIG = BridgeConfig(base_url="http://sia:8000", token="bridge-secret", surfaces=True)


def sse(*events: tuple[str, dict[str, Any]]) -> bytes:
    return "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events).encode()


def transport(body: bytes) -> httpx.MockTransport:
    return httpx.MockTransport(lambda request: httpx.Response(200, content=body))


def items(surface: dict[str, Any]) -> dict[str, str]:
    return {i["label"]: i["value"] for i in surface["items"]}


def test_draft_becomes_two_read_only_kv_surfaces():
    params = surfaces_from_draft(DRAFT)
    assert params is not None and params["replace"] is True
    assert [s["kind"] for s in params["surfaces"]] == ["kv", "kv"]
    inquiry, progress = params["surfaces"]
    shown = items(inquiry)
    assert shown["Company name"] == "Bean Street Trading Co."
    assert shown["Mall"] == "Riyadh Mall A"
    assert shown["Sales category"].endswith("(not confirmed yet)")  # derived, not confirmed yet in S1
    assert "CR number" not in shown  # no value yet: left out
    assert set(items(progress)) >= {"Required details", "Contact verified", "Required documents", "Ready to submit"}


def test_no_form_surfaces_and_no_document_file_names():
    summary = {
        **DRAFT,
        "documents": [{"doc_type": "cr", "label": "CR", "required": True, "uploaded": True, "file_name": "secret-cr.pdf"}],
    }
    params = surfaces_from_draft(summary)
    assert params is not None
    assert all(s["kind"] == "kv" for s in params["surfaces"])
    assert "secret-cr.pdf" not in json.dumps(params)


def test_review_card_rows_map_like_the_draft():
    card = {
        "card_id": "review",
        "card_type": "review",
        "payload": {
            "groups": [{"title": "Company", "rows": [{"key": "company_name", "label": "Company name", "display": "Bean Street Trading Co.", "confirmed": True}]}],
            "checks": {"required_filled": 11, "required_total": 11, "contact_verified": True, "terms_accepted": True,
                       "required_docs_uploaded": 2, "required_docs_total": 2},
            "can_submit": True,
        },
    }
    params = surfaces_from_review(card)
    assert params is not None
    assert items(params["surfaces"][0]) == {"Company name": "Bean Street Trading Co."}
    assert items(params["surfaces"][1])["Ready to submit"] == "Yes"
    assert surfaces_from_review({"card_type": "verification", "payload": {}}) is None


def test_empty_summary_gives_no_surfaces():
    assert surfaces_from_draft({}) is None


async def _turn(config: BridgeConfig, body: bytes) -> list[tuple[str, dict[str, Any]]]:
    agent = SiaBridgeAgent(config, agent_id="sia-intake", end_user_for_session=lambda sid: {"id": "link"}, transport=transport(body))
    actions: list[tuple[str, dict[str, Any]]] = []

    async def request_action(name: str, params: dict, *, wait: bool = False) -> None:
        actions.append((name, params))

    try:
        _ = [c async for c in agent.stream_turn("s-1", context={"user_text": "hi", "turn_id": "t", "request_action": request_action})]
    finally:
        await agent.aclose()
    return actions


async def test_surfaces_sent_once_per_turn_before_turn_done():
    body = sse(("token", {"message_id": "m1", "text": "Thanks"}), ("draft", DRAFT), ("draft", DRAFT), ("done", {"phase": "gate"}))
    names = [name for name, _ in await _turn(CONFIG, body)]
    assert names == [ACTION_DRAFT, ACTION_DRAFT, PRESENT_UI_ACTION, ACTION_TURN_DONE]


async def test_surfaces_off_by_default_and_never_sent_on_a_failed_turn():
    body = sse(("draft", DRAFT), ("done", {"phase": "gate"}))
    names = [name for name, _ in await _turn(replace(CONFIG, surfaces=False), body)]
    assert PRESENT_UI_ACTION not in names
    failed = sse(("ui_card", {"card_type": "review", "payload": {"groups": []}}), ("draft", DRAFT), ("error", {"code": "x", "message": "m"}))
    names = [name for name, _ in await _turn(CONFIG, failed)]
    assert names == [ACTION_UI_CARD, ACTION_DRAFT]


def test_config_reads_the_surfaces_flag():
    env = {"RELAY_SIA_BRIDGE_URL": "http://sia:8000", "SIA_BRIDGE_TOKEN": "t"}
    assert BridgeConfig.from_env(env).surfaces is False  # type: ignore[union-attr]
    assert BridgeConfig.from_env({**env, "SIA_BRIDGE_SURFACES": "1"}).surfaces is True  # type: ignore[union-attr]


async def test_surfaces_reach_the_client_through_a_real_relay_session():
    body = sse(("token", {"message_id": "m1", "text": "Which mall?"}), ("draft", DRAFT), ("done", {"phase": "gate"}))
    agent = SiaBridgeAgent(CONFIG, agent_id="sia-intake", end_user_for_session=lambda sid: {"id": "link"}, transport=transport(body))
    store = MemoryEventStore()
    runtime = AgentRuntime(model_router=ModelRouter(None), agent=agent)  # type: ignore[arg-type]
    manager = SessionManager(
        event_gateway=PersistingEventGateway(store),
        agent_runtime=runtime,
        agent_runtimes={"sia-intake": runtime},
        session_lock=None,
        idle_grace_seconds=0,
    )
    session, _ = await manager.create_dev_session(project_id="eval", agent_id="sia-intake", end_user={"id": "link"})
    try:
        await manager.submit_user_text(session.session_id, "Riyadh Mall A")
    finally:
        await manager.end_session(session.session_id)
        await agent.aclose()
    presented = [
        e.payload["params"]
        for e in store.all_events()
        if e.type == EventType.ACTION_REQUESTED and e.payload["action"] == PRESENT_UI_ACTION
    ]
    assert len(presented) == 1
    assert items(presented[0]["surfaces"][0])["Mall"] == "Riyadh Mall A"
