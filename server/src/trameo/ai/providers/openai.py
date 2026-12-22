"""OpenAI and the servers that speak its format (Mistral, DeepSeek, custom): models,
chat with tools, images (#80), embeddings (ADR 0033)."""

import json
from collections.abc import AsyncIterator, Sequence
from typing import Any, Final

from trameo.ai.providers.base import (
    Calls,
    Delta,
    Done,
    Embedded,
    Endpoint,
    GeneratedImage,
    Message,
    ModelInfo,
    ProviderError,
    Shape,
    StreamEvent,
    ToolParts,
    ToolSpec,
    Usage,
    chat_capable,
    decode_image,
    embedding_capable,
    estimate_tokens,
    estimated_usage,
    image_capable,
    int_of,
    post_json,
    request_json,
    stream_payloads,
    vector_of,
)


def _headers(endpoint: Endpoint) -> dict[str, str]:
    return {"Authorization": f"Bearer {endpoint.secret}"} if endpoint.secret else {}


async def models(endpoint: Endpoint) -> list[ModelInfo]:
    payload = await request_json(
        endpoint, "GET", f"{endpoint.base_url}/models", headers=_headers(endpoint)
    )
    found = []
    for raw in payload.get("data") or []:
        if isinstance(raw, dict) and isinstance(raw.get("id"), str):
            context = (
                int_of(raw.get("context_length"))
                or int_of(raw.get("max_context_length"))
                or int_of(raw.get("max_model_len"))
                or endpoint.preset.context
            )
            image = image_capable(endpoint.provider, raw["id"])
            embedding = endpoint.provider != "deepseek" and embedding_capable(raw["id"])
            # A model that draws does not chat, even when its name does not say so (Flux).
            found.append(
                ModelInfo(
                    raw["id"],
                    raw["id"],
                    context,
                    chat_capable(raw["id"]) and not image,
                    image,
                    embedding,
                )
            )
    return found


def _message(m: Message) -> dict[str, Any]:
    if m.role == "tool":
        return {"role": "tool", "tool_call_id": m.call_id, "content": m.content}
    if not m.calls:
        return {"role": m.role, "content": m.content}
    return {
        "role": "assistant",
        "content": m.content or None,
        "tool_calls": [
            {
                "id": c.id,
                "type": "function",
                "function": {"name": c.name, "arguments": json.dumps(c.arguments)},
            }
            for c in m.calls
        ],
    }


def _chat_body(
    endpoint: Endpoint,
    model: str,
    system: str,
    messages: list[Message],
    tools: Sequence[ToolSpec],
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "system", "content": system}] + [_message(m) for m in messages],
        "stream": True,
    }
    if tools:
        body["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.parameters,
                },
            }
            for t in tools
        ]
    if endpoint.preset.usage_option:
        body["stream_options"] = {"include_usage": True}
    return body


async def chat(
    endpoint: Endpoint,
    model: str,
    system: str,
    messages: list[Message],
    tools: Sequence[ToolSpec] = (),
) -> AsyncIterator[StreamEvent]:
    body = _chat_body(endpoint, model, system, messages, tools)
    used = ToolParts()
    usage = Usage()
    written: list[str] = []
    async for _, payload in stream_payloads(
        endpoint, f"{endpoint.base_url}/chat/completions", json=body, headers=_headers(endpoint)
    ):
        counts = payload.get("usage")
        if isinstance(counts, dict):
            usage.input_tokens = int_of(counts.get("prompt_tokens"))
            usage.output_tokens = int_of(counts.get("completion_tokens"))
        for choice in payload.get("choices") or []:
            delta = choice.get("delta") if isinstance(choice, dict) else None
            text = delta.get("content") if isinstance(delta, dict) else None
            if isinstance(text, str) and text:
                written.append(text)
                yield Delta(text)
            for call in (delta or {}).get("tool_calls") or []:
                if not isinstance(call, dict):
                    continue
                function = call.get("function") or {}
                arguments = function.get("arguments")
                used.add(
                    int_of(call.get("index")),
                    id=call.get("id"),
                    name=function.get("name"),
                    arguments=arguments,
                )
                if isinstance(arguments, str):
                    written.append(arguments)
    if not usage.input_tokens and not usage.output_tokens:
        usage = Usage(
            sum(estimate_tokens(m.content) for m in messages) + estimate_tokens(system),
            estimate_tokens("".join(written)),
            estimated=True,
        )
    if calls := used.calls():
        yield Calls(calls)
    yield Done(usage)


_OPENAI_SIZES: Final[dict[Shape, str]] = {
    "square": "1024x1024",
    "landscape": "1536x1024",
    "portrait": "1024x1536",
    "cover": "1536x1024",
}
_DALL_E_3_SIZES: Final[dict[Shape, str]] = {
    "square": "1024x1024",
    "landscape": "1792x1024",
    "portrait": "1024x1792",
    "cover": "1792x1024",
}


async def image(endpoint: Endpoint, model: str, prompt: str, shape: Shape) -> GeneratedImage:
    gpt_image = not model.lower().startswith("dall-e") and endpoint.provider == "openai"
    if model.lower().startswith("dall-e-2"):
        size = "1024x1024"
    elif model.lower().startswith("dall-e-3"):
        size = _DALL_E_3_SIZES[shape]
    else:
        size = _OPENAI_SIZES[shape]
    body: dict[str, Any] = {"model": model, "prompt": prompt, "n": 1, "size": size}
    # The GPT image models always answer in base64 and refuse the option.
    if not gpt_image:
        body["response_format"] = "b64_json"
    payload = await post_json(
        endpoint, f"{endpoint.base_url}/images/generations", body, _headers(endpoint)
    )
    data = payload.get("data")
    first = data[0] if isinstance(data, list) and data and isinstance(data[0], dict) else {}
    counts = payload.get("usage")
    usage = Usage()
    if isinstance(counts, dict):
        usage.input_tokens = int_of(counts.get("input_tokens"))
        usage.output_tokens = int_of(counts.get("output_tokens"))
    return decode_image(first.get("b64_json"), usage)


async def embed(endpoint: Endpoint, model: str, texts: list[str]) -> Embedded:
    payload = await request_json(
        endpoint,
        "POST",
        f"{endpoint.base_url}/embeddings",
        json={"model": model, "input": texts},
        headers=_headers(endpoint),
    )
    data = payload.get("data")
    if not isinstance(data, list) or len(data) != len(texts):
        raise ProviderError("bad_answer")
    items = sorted((d for d in data if isinstance(d, dict)), key=lambda d: int_of(d.get("index")))
    vectors = [vector_of(d.get("embedding")) for d in items]
    if len(vectors) != len(texts):
        raise ProviderError("bad_answer")
    counts = payload.get("usage")
    tokens = int_of(counts.get("prompt_tokens")) if isinstance(counts, dict) else 0
    return Embedded(vectors, Usage(tokens, 0) if tokens else estimated_usage(texts))
