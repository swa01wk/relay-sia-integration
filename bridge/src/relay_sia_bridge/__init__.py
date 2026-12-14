"""Relay agent plugin: carries Send Inquiry Agent (SIA) conversations through Relay.

The bridge never calls a model and never decides anything. For each Relay turn it forwards the
user's text to SIA's bridge endpoint and turns SIA's server-sent events back into Relay output:
reply text (held until SIA's guard has accepted it) and page actions for cards and the draft.
"""

from relay_sia_bridge.agent import SiaBridgeAgent
from relay_sia_bridge.config import BridgeConfig
from relay_sia_bridge.plugin import register

__all__ = ["BridgeConfig", "SiaBridgeAgent", "register"]
