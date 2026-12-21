"""Anthropic: models, chat with tools (ADR 0032)."""

from collections.abc import AsyncIterator, Sequence
from typing import Any

from trameo.ai.providers.base import (
    Calls,
    Delta,
    Done,
    Endpoint,
    Message,
    ModelInfo,
    StreamEvent,
    ToolParts,
    ToolSpec,
    Usage,
    int_of,
    request_json,
    stream_payloads,
)

ANTHROPIC_VERSION = "2023-06-01"
ANSWER_TOKENS = 4096


def _headers(endpoint: Endpoint) -> dict[str, str]:
    return {"x-api-key": endpoint.secret or "", "anthropic-version": ANTHROPIC_VERSION}


async def models(endpoint: Endpoint) -> list[ModelInfo]:
    payload = await request_json(
        endpoint,
        "GET",
        f"{endpoint.base_url}/v1/models",
        params={"limit": 1000},
        headers=_headers(endpoint),
    )
    found = []
    for raw in payload.get("data") or []:
        if isinstance(raw, dict) and isinstance(raw.get("id"), str):
            name = raw.get("display_name")
            context = int_of(raw.get("max_input_tokens")) or endpoint.preset.context
            found.append(
                ModelInfo(raw["id"], name if isinstance(name, str) and name else raw["id"], context)
            )
    return found


def _messages(messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "tool":
            block = {"type": "tool_result", "tool_use_id": m.call_id, "content": m.content}
            last = out[-1] if out else None
            if (
                last is not None
                and last["role"] == "user"
                and isinstance(last["content"], list)
                and last["content"][-1].get("type") == "tool_result"
            ):
                last["content"].append(block)
            else:
                out.append({"role": "user", "content": [block]})
        elif m.calls:
            content: list[dict[str, Any]] = (
                [{"type": "text", "text": m.content}] if m.content else []
            )
            content += [
                {"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments}
                for c in m.calls
            ]
            out.append({"role": "assistant", "content": content})
        else:
            out.append({"role": m.role, "content": m.content})
    return out


async def chat(
    endpoint: Endpoint,
    model: str,
    system: str,
    messages: list[Message],
    tools: Sequence[ToolSpec] = (),
) -> AsyncIterator[StreamEvent]:
    body: dict[str, Any] = {
        "model": model,
        "max_tokens": ANSWER_TOKENS,
        "system": system,
        "messages": _messages(messages),
        "stream": True,
    }
    if tools:
        body["tools"] = [
            {"name": t.name, "description": t.description, "input_schema": t.parameters}
            for t in tools
        ]
    usage = Usage()
    used = ToolParts()
    url = f"{endpoint.base_url}/v1/messages"
    async for event, payload in stream_payloads(
        endpoint, url, json=body, headers=_headers(endpoint)
    ):
        kind = payload.get("type") or event
        index = int_of(payload.get("index"))
        if kind == "message_start":
            message = payload.get("message") or {}
            usage.input_tokens = int_of((message.get("usage") or {}).get("input_tokens"))
        elif kind == "content_block_start":
            block = payload.get("content_block") or {}
            if block.get("type") == "tool_use":
                used.add(index, id=block.get("id"), name=block.get("name"))
        elif kind == "content_block_delta":
            delta = payload.get("delta") or {}
            if delta.get("type") == "text_delta" and isinstance(delta.get("text"), str):
                yield Delta(delta["text"])
            elif delta.get("type") == "input_json_delta":
                used.add(index, arguments=delta.get("partial_json"), new=False)
        elif kind == "message_delta":
            usage.output_tokens = int_of((payload.get("usage") or {}).get("output_tokens"))
    if calls := used.calls():
        yield Calls(calls)
    yield Done(usage)
