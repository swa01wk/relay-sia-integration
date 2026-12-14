"""A small server-sent events reader: ``event:`` + ``data:`` lines, dispatched on a blank line."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

logger = logging.getLogger(__name__)


async def iter_sse(lines: AsyncIterator[str]) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """Yield ``(event, data)`` pairs. Data must be a JSON object; anything else is dropped."""
    event = "message"
    data_lines: list[str] = []
    async for raw in lines:
        line = raw.rstrip("\r")
        if line == "":
            if data_lines:
                parsed = _parse(event, "\n".join(data_lines))
                if parsed is not None:
                    yield event, parsed
            event, data_lines = "message", []
            continue
        if line.startswith(":"):
            continue  # comment / keep-alive
        field, _, value = line.partition(":")
        value = value[1:] if value.startswith(" ") else value
        if field == "event":
            event = value.strip() or "message"
        elif field == "data":
            data_lines.append(value)
    if data_lines:
        parsed = _parse(event, "\n".join(data_lines))
        if parsed is not None:
            yield event, parsed


def _parse(event: str, data: str) -> dict[str, Any] | None:
    try:
        value = json.loads(data)
    except json.JSONDecodeError:
        logger.warning("sia bridge: dropped %s event with invalid JSON", event)
        return None
    if not isinstance(value, dict):
        logger.warning("sia bridge: dropped %s event whose data is not an object", event)
        return None
    return value
