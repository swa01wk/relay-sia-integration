"""Bridge settings, read from the gateway's environment.

| Variable | Default | Meaning |
| --- | --- | --- |
| ``RELAY_SIA_BRIDGE_URL`` | — (bridge off) | SIA backend base URL on the private network, e.g. ``http://sia-backend:8000`` |
| ``SIA_BRIDGE_TOKEN`` | — (bridge off) | Service credential SIA expects in ``X-Relay-Bridge``. From a secret store; never committed |
| ``SIA_BRIDGE_AGENTS`` | all of ``AGENT_IDS`` | Comma-separated Relay agent ids to serve |
| ``SIA_BRIDGE_TIMEOUT_SECONDS`` | ``60`` | Whole-turn timeout for one SIA request |
| ``SIA_BRIDGE_STREAM`` | ``0`` | ``1`` yields SIA's tokens as they arrive (latency experiments only: a reply SIA's guard later withdraws would already be shown or spoken) |
| ``SIA_BRIDGE_BUSY_WAIT_SECONDS`` | ``8`` | How long a turn waits while SIA is still answering the previous one (409), retrying, before the "still working" reply. Spoken words that arrive mid-turn become the next turn, so they must not be dropped (E3) |
| ``SIA_BRIDGE_KEYTERMS_FILE`` | — | One phrase per line (``scripts/keyterms.py``): the agents' speech key terms (mall names, categories, Cenomi's words). Up to 100 |
| ``SIA_BRIDGE_SURFACES`` | ``0`` | ``1`` also sends SIA's inquiry summary as Relay ``PRESENT_UI`` ``kv`` surfaces once per turn (evaluation E2; ``surfaces.py``). The client must handle ``PRESENT_UI`` |
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

# Relay agent ids the bridge can serve, one per SIA chat. All of them reach SIA through the same
# bridge endpoint; SIA picks the chat (public intake, call centre, case, reviewer assistant) from
# the link token.
AGENT_IDS = ("sia-intake", "sia-assisted", "sia-case", "sia-reviewer")


class BridgeConfigError(ValueError):
    pass


@dataclass(frozen=True)
class BridgeConfig:
    base_url: str
    token: str
    agent_ids: tuple[str, ...] = AGENT_IDS
    timeout_seconds: float = 60.0
    stream_tokens: bool = False
    surfaces: bool = False
    busy_wait_seconds: float = 8.0
    keyterms: tuple[str, ...] = ()

    @property
    def chat_url(self) -> str:
        return f"{self.base_url.rstrip('/')}/api/relay/chat"

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> BridgeConfig | None:
        """``None`` when the bridge is not configured (no URL or no token)."""
        env = dict(os.environ) if env is None else env
        base_url = env.get("RELAY_SIA_BRIDGE_URL", "").strip()
        token = env.get("SIA_BRIDGE_TOKEN", "").strip()
        if not base_url or not token:
            return None
        parsed = urlparse(base_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise BridgeConfigError("RELAY_SIA_BRIDGE_URL must be an http(s) URL")
        raw_agents = env.get("SIA_BRIDGE_AGENTS", ",".join(AGENT_IDS))
        agent_ids = tuple(a.strip() for a in raw_agents.split(",") if a.strip())
        unknown = [a for a in agent_ids if a not in AGENT_IDS]
        if unknown or not agent_ids:
            raise BridgeConfigError(f"SIA_BRIDGE_AGENTS: unknown agent ids {unknown}; choose from {list(AGENT_IDS)}")
        try:
            timeout = float(env.get("SIA_BRIDGE_TIMEOUT_SECONDS", "60"))
        except ValueError as exc:
            raise BridgeConfigError("SIA_BRIDGE_TIMEOUT_SECONDS must be a number") from exc
        if timeout <= 0:
            raise BridgeConfigError("SIA_BRIDGE_TIMEOUT_SECONDS must be positive")
        stream = env.get("SIA_BRIDGE_STREAM", "0").strip().lower() in ("1", "true", "yes")
        surfaces = env.get("SIA_BRIDGE_SURFACES", "0").strip().lower() in ("1", "true", "yes")
        try:
            busy_wait = float(env.get("SIA_BRIDGE_BUSY_WAIT_SECONDS", "8"))
        except ValueError as exc:
            raise BridgeConfigError("SIA_BRIDGE_BUSY_WAIT_SECONDS must be a number") from exc
        if busy_wait < 0:
            raise BridgeConfigError("SIA_BRIDGE_BUSY_WAIT_SECONDS must not be negative")
        keyterms: tuple[str, ...] = ()
        keyterms_file = env.get("SIA_BRIDGE_KEYTERMS_FILE", "").strip()
        if keyterms_file:
            try:
                lines = Path(keyterms_file).read_text(encoding="utf-8").splitlines()
            except OSError as exc:
                raise BridgeConfigError(f"SIA_BRIDGE_KEYTERMS_FILE can't be read: {exc.strerror}") from exc
            keyterms = tuple(t for t in (" ".join(line.split()) for line in lines) if t)[:100]
        return cls(
            base_url=base_url,
            token=token,
            agent_ids=agent_ids,
            timeout_seconds=timeout,
            stream_tokens=stream,
            surfaces=surfaces,
            busy_wait_seconds=busy_wait,
            keyterms=keyterms,
        )
