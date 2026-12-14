"""E2 probes: Relay's screen features, driven by an outside agent (pattern I2).

Each probe runs a real Relay ``SessionManager`` with a small custom agent standing in for the SIA
bridge, and pins down how the feature behaves for an agent that is not Relay's own model loop.
The verdicts they back are on ``eval/scorecard.md`` (E2). No model, no network.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import pytest
from relay_protocol import EventType
from relay_runtime import AgentRuntime, MemoryEventStore, ModelRouter, PersistingEventGateway, SessionManager
from relay_runtime.ports.agent import AgentAdapter
from relay_runtime.registry_tool_executor import RegistryToolExecutor
from relay_runtime.tool_registry import ToolClassification, ToolDefinition, ToolRegistry
from relay_runtime.ui_surfaces import PRESENT_UI_ACTION

pytestmark = pytest.mark.asyncio

Step = Callable[[dict[str, Any]], Awaitable[None]]


class ProbeAgent(AgentAdapter):
    """Runs ``step(context)`` on each turn, then answers "ok"."""

    def __init__(self, step: Step) -> None:
        self.step = step
        self.contexts: list[dict[str, Any]] = []

    async def on_turn(self, session_id: str, *, context: dict[str, Any]) -> list[Any]:
        return []

    async def stream_turn(self, session_id: str, *, context: dict[str, Any]) -> AsyncIterator[str]:
        self.contexts.append(context)
        await self.step(context)
        yield "ok"


class RecordingTools:
    """Stands in for a tool that would call SIA; records every call."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def execute(
        self, session_id: str, *, tool_name: str, arguments: dict[str, Any], idempotency_key: str | None = None
    ) -> dict[str, Any]:
        self.calls.append((tool_name, arguments))
        return {"ok": True, "commit_id": "c-1"}


def manager_for(agent: ProbeAgent, *, tools: RecordingTools | None = None) -> tuple[SessionManager, MemoryEventStore]:
    executor = None
    if tools is not None:
        registry = ToolRegistry()
        registry.register(ToolDefinition(name="submit_inquiry", classification=ToolClassification.SIDE_EFFECTING))
        executor = RegistryToolExecutor(registry=registry, delegate=tools)
    runtime = AgentRuntime(model_router=ModelRouter(None), agent=agent, tool_executor=executor)  # type: ignore[arg-type]
    store = MemoryEventStore()
    manager = SessionManager(
        event_gateway=PersistingEventGateway(store),
        agent_runtime=runtime,
        agent_runtimes={"probe": runtime},
        session_lock=None,
        idle_grace_seconds=0,
    )
    return manager, store


def of_type(store: MemoryEventStore, kind: EventType) -> list[Any]:
    return [e for e in store.all_events() if e.type == kind]


async def test_client_state_reaches_an_outside_agent_on_the_next_turn():
    """Shared state: works. The app's sendState lands in the agent's context["state"]."""

    async def step(context: dict[str, Any]) -> None:
        return None

    agent = ProbeAgent(step)
    manager, _ = manager_for(agent)
    session, _ = await manager.create_dev_session(project_id="eval", agent_id="probe", end_user={"id": "u"})
    try:
        await manager.submit_client_state_snapshot(session.session_id, {"page": "/inquiry", "section": "basic_info"})
        await manager.submit_user_text(session.session_id, "hello")
    finally:
        await manager.end_session(session.session_id)
    state = agent.contexts[-1]["state"]
    assert "basic_info" in str(state)


async def test_screen_actions_from_an_outside_agent_go_to_the_app_as_requested():
    """NAVIGATE: works. An outside agent can request any page action; the app decides."""

    async def step(context: dict[str, Any]) -> None:
        await context["request_action"]("NAVIGATE", {"path": "/inquiry/track"})

    manager, store = manager_for(ProbeAgent(step))
    session, _ = await manager.create_dev_session(project_id="eval", agent_id="probe", end_user={"id": "u"})
    try:
        await manager.submit_user_text(session.session_id, "where is my inquiry")
    finally:
        await manager.end_session(session.session_id)
    requested = [e.payload for e in of_type(store, EventType.ACTION_REQUESTED)]
    assert requested[0]["action"] == "NAVIGATE"
    assert requested[0]["params"] == {"path": "/inquiry/track"}


async def test_present_ui_from_an_outside_agent_is_not_capped_by_the_server():
    """Surfaces: works, but Relay's surface limits apply only to its own model's present_ui.

    An outside agent's PRESENT_UI reaches the app as sent (10 surfaces here, limit 4), so the agent
    must apply ``sanitize_present_ui_arguments`` itself (the SIA bridge does).
    """
    many = {"surfaces": [{"kind": "kv", "title": f"s{i}", "items": []} for i in range(10)], "replace": True}

    async def step(context: dict[str, Any]) -> None:
        await context["request_action"](PRESENT_UI_ACTION, many)

    manager, store = manager_for(ProbeAgent(step))
    session, _ = await manager.create_dev_session(project_id="eval", agent_id="probe", end_user={"id": "u"})
    try:
        await manager.submit_user_text(session.session_id, "show me")
    finally:
        await manager.end_session(session.session_id)
    sent = of_type(store, EventType.ACTION_REQUESTED)[0].payload["params"]
    assert len(sent["surfaces"]) == 10


@pytest.fixture
def approver_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RELAY_DEV_APPROVER_TOKEN", raising=False)


async def test_approval_runs_the_tool_only_after_a_grant_and_the_grant_is_a_shared_default(approver_token: None):
    """Approvals: the mechanics work for an outside agent's own tool, but the grant is weak.

    The tool runs only after ``approval.grant``; a wrong proof is refused. But the proof is one
    gateway-wide value (``RELAY_DEV_APPROVER_TOKEN``, default ``dev-approver``, which the web SDK's
    ``grantApproval`` also sends by default), not tied to the end user. That is why Submit stays
    SIA's own review-card action (golden rule 4): see the E2 verdict on the scorecard.
    """
    tools = RecordingTools()

    async def step(context: dict[str, Any]) -> None:
        await context["request_hitl_approval"]("submit_inquiry", {"ref": "probe"}, summary="Submit the inquiry")

    manager, store = manager_for(ProbeAgent(step), tools=tools)
    session, _ = await manager.create_dev_session(project_id="eval", agent_id="probe", end_user={"id": "u"})
    try:
        await manager.submit_user_text(session.session_id, "submit it")
        requested = of_type(store, EventType.APPROVAL_REQUESTED)
        assert len(requested) == 1 and tools.calls == []
        approval_id = requested[0].payload["approval_id"]

        await manager.submit_client_app_event(
            session.session_id, name="approval.grant", payload={"approval_id": approval_id, "auth_proof": "wrong"}
        )
        assert tools.calls == []
        assert any(e.payload.get("message") == "invalid_approver_credentials" for e in of_type(store, EventType.ERROR))

        await manager.submit_client_app_event(
            session.session_id,
            name="approval.grant",
            payload={"approval_id": approval_id, "auth_proof": "dev-approver"},
        )
    finally:
        await manager.end_session(session.session_id)
    assert tools.calls == [("submit_inquiry", {"ref": "probe"})]
    assert of_type(store, EventType.COMMIT_VERIFIED)
