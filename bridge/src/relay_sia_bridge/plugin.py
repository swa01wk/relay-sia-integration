"""Entry point the Relay gateway calls (``relay.agents`` group, name ``sia``)."""

from __future__ import annotations

import logging

from relay_runtime import AgentPlugin, AgentPluginContext

from relay_sia_bridge.agent import SiaBridgeAgent
from relay_sia_bridge.config import BridgeConfig

logger = logging.getLogger(__name__)


def register(context: AgentPluginContext, *, config: BridgeConfig | None = None) -> list[AgentPlugin]:
    """One Relay agent per configured id; none when the bridge isn't configured."""
    config = config or BridgeConfig.from_env()
    if config is None:
        logger.warning("sia bridge: RELAY_SIA_BRIDGE_URL or SIA_BRIDGE_TOKEN not set; no agents registered")
        return []
    plugins: list[AgentPlugin] = []
    for agent_id in config.agent_ids:
        agent = SiaBridgeAgent(config, agent_id=agent_id, end_user_for_session=context.end_user_for_session)
        plugins.append(
            AgentPlugin(agent_id=agent_id, agent=agent, speech_keyterms=config.keyterms, aclose=agent.aclose)
        )
    return plugins
