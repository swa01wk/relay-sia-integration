"""A scripted OpenAI-compatible model for E4 runs without a model key.

Relay's own agent (``ToolUsingAgent``) calls ``POST {OPENAI_BASE_URL}/chat/completions`` with
``stream: true``. This server answers like a model would, from simple rules, so the whole Relay
path (tool discovery, signed tool calls, tool rounds, streamed reply) runs in CI with no key:

- a user message → one tool call: ``get_help`` with a topic picked by keywords, otherwise
  ``get_my_inquiry_status``;
- after a tool result → a reply built from the result's ``headline`` / ``answer`` / ``error``.

It only fakes the model: every fact in a reply comes from SIA's tool result. DEVELOPMENT ONLY.

    python eval/fake_openai.py --port 8765    # then OPENAI_BASE_URL=http://127.0.0.1:8765/v1
"""

from __future__ import annotations

import argparse
import json
import re
import time
import uuid
from collections.abc import Iterator
from typing import Any

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

# First match wins; checked against the user's last message, lower-cased.
HELP_TOPICS: list[tuple[str, str]] = [
    (r"how long|review time|when will|timeline", "review_time"),
    (r"change|edit|update my|correct", "edit_after_submit"),
    (r"document|file|upload", "document_handling"),
    (r"steps|process|what happens", "process_steps"),
    (r"track", "track_inquiry"),
]


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    return ""


def plan(messages: list[dict[str, Any]], tool_names: set[str]) -> dict[str, Any]:
    """``{"tool": name, "arguments": {...}}`` or ``{"text": reply}`` for this request."""
    last = messages[-1] if messages else {}
    if last.get("role") == "tool":
        try:
            result = json.loads(_text(last.get("content")))
        except ValueError:
            result = {}
        if isinstance(result, dict):
            for key in ("error", "headline", "answer"):
                if result.get(key):
                    return {"text": str(result[key])}
        return {"text": "Sorry, I couldn't find that."}
    question = next((_text(m.get("content")).lower() for m in reversed(messages) if m.get("role") == "user"), "")
    if "get_help" in tool_names:
        for pattern, topic in HELP_TOPICS:
            if re.search(pattern, question):
                return {"tool": "get_help", "arguments": {"topic": topic}}
    if "get_my_inquiry_status" in tool_names:
        return {"tool": "get_my_inquiry_status", "arguments": {}}
    return {"text": "I can only help with your inquiry's status."}


def _chunk(model: str, delta: dict[str, Any], finish: str | None = None) -> str:
    body = {
        "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    return f"data: {json.dumps(body)}\n\n"


def stream(model: str, step: dict[str, Any], usage: bool) -> Iterator[str]:
    if "tool" in step:
        call = {
            "index": 0,
            "id": f"call_{uuid.uuid4().hex[:10]}",
            "type": "function",
            "function": {"name": step["tool"], "arguments": json.dumps(step["arguments"])},
        }
        yield _chunk(model, {"role": "assistant", "tool_calls": [call]})
        yield _chunk(model, {}, "tool_calls")
    else:
        words = step["text"].split(" ")
        for i, word in enumerate(words):
            yield _chunk(model, {"content": word + (" " if i < len(words) - 1 else "")})
        yield _chunk(model, {}, "stop")
    if usage:
        tail = {
            "id": "usage",
            "object": "chat.completion.chunk",
            "choices": [],
            "model": model,
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        }
        yield f"data: {json.dumps(tail)}\n\n"
    yield "data: [DONE]\n\n"


async def completions(request: Request) -> StreamingResponse | JSONResponse:
    if not request.headers.get("authorization", "").startswith("Bearer "):
        return JSONResponse({"error": {"message": "missing key"}}, status_code=401)
    body = await request.json()
    tool_names = {str((t.get("function") or {}).get("name")) for t in body.get("tools") or [] if isinstance(t, dict)}
    step = plan(body.get("messages") or [], tool_names)
    usage = bool((body.get("stream_options") or {}).get("include_usage"))
    return StreamingResponse(stream(str(body.get("model") or "fake"), step, usage), media_type="text/event-stream")


async def health(_request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


app = Starlette(routes=[Route("/v1/chat/completions", completions, methods=["POST"]), Route("/health", health)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
