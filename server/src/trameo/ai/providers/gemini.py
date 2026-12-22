"""Gemini: models, chat with tools, images (#80), embeddings (ADR 0033)."""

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
    Purpose,
    Shape,
    StreamEvent,
    ToolCall,
    ToolSpec,
    Usage,
    chat_capable,
    decode_image,
    estimated_usage,
    image_capable,
    int_of,
    post_json,
    request_json,
    stream_payloads,
    vector_of,
)


def _headers(endpoint: Endpoint) -> dict[str, str]:
    return {"x-goog-api-key": endpoint.secret or ""}


async def models(endpoint: Endpoint) -> list[ModelInfo]:
    found = []
    token: str | None = None
    for _ in range(20):
        params: dict[str, Any] = {"pageSize": 1000}
        if token:
            params["pageToken"] = token
        payload = await request_json(
            endpoint,
            "GET",
            f"{endpoint.base_url}/v1beta/models",
            params=params,
            headers=_headers(endpoint),
        )
        for raw in payload.get("models") or []:
            if not isinstance(raw, dict) or not isinstance(raw.get("name"), str):
                continue
            model_id = raw["name"].removeprefix("models/")
            methods = raw.get("supportedGenerationMethods") or []
            name = raw.get("displayName")
            found.append(
                ModelInfo(
                    model_id,
                    name if isinstance(name, str) and name else model_id,
                    int_of(raw.get("inputTokenLimit")) or endpoint.preset.context,
                    "generateContent" in methods and chat_capable(model_id),
                    image_capable("gemini", model_id)
                    and ("predict" in methods or "generateContent" in methods),
                    "embedContent" in methods or "batchEmbedContents" in methods,
                )
            )
        token = payload.get("nextPageToken")
        if not isinstance(token, str) or not token:
            break
    return found


def _contents(messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "tool":
            part = {"functionResponse": {"name": m.call_name, "response": {"content": m.content}}}
            last = out[-1] if out else None
            if (
                last is not None
                and last["role"] == "user"
                and "functionResponse" in last["parts"][-1]
            ):
                last["parts"].append(part)
            else:
                out.append({"role": "user", "parts": [part]})
        elif m.calls:
            parts: list[dict[str, Any]] = [{"text": m.content}] if m.content else []
            for c in m.calls:
                call: dict[str, Any] = {"functionCall": {"name": c.name, "args": c.arguments}}
                if c.signature:
                    call["thoughtSignature"] = c.signature
                parts.append(call)
            out.append({"role": "model", "parts": parts})
        else:
            role = "model" if m.role == "assistant" else "user"
            out.append({"role": role, "parts": [{"text": m.content}]})
    return out


def _call(part: dict[str, Any], count: int) -> ToolCall | None:
    """The tool call of a part of Gemini's answer, if it is one (`count` calls before it)."""
    function = part.get("functionCall")
    if not isinstance(function, dict) or not isinstance(function.get("name"), str):
        return None
    args = function.get("args")
    signature = part.get("thoughtSignature")
    return ToolCall(
        str(function.get("id") or f"call_{count}"),
        function["name"],
        args if isinstance(args, dict) else {},
        signature if isinstance(signature, str) else None,
    )


async def chat(
    endpoint: Endpoint,
    model: str,
    system: str,
    messages: list[Message],
    tools: Sequence[ToolSpec] = (),
) -> AsyncIterator[StreamEvent]:
    body: dict[str, Any] = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": _contents(messages),
    }
    if tools:
        body["tools"] = [
            {
                "functionDeclarations": [
                    {
                        "name": t.name,
                        "description": t.description,
                        "parametersJsonSchema": t.parameters,
                    }
                    for t in tools
                ]
            }
        ]
    usage = Usage()
    calls: list[ToolCall] = []
    url = f"{endpoint.base_url}/v1beta/models/{model}:streamGenerateContent"
    async for _, payload in stream_payloads(
        endpoint, url, params={"alt": "sse"}, json=body, headers=_headers(endpoint)
    ):
        counts = payload.get("usageMetadata")
        if isinstance(counts, dict):
            usage.input_tokens = int_of(counts.get("promptTokenCount"))
            usage.output_tokens = int_of(counts.get("candidatesTokenCount"))
        for candidate in payload.get("candidates") or []:
            content = candidate.get("content") if isinstance(candidate, dict) else None
            for part in (content or {}).get("parts") or []:
                if not isinstance(part, dict):
                    continue
                text = part.get("text")
                if isinstance(text, str) and text and not part.get("thought"):
                    yield Delta(text)
                call = _call(part, len(calls))
                if call is not None:
                    calls.append(call)
    if calls:
        yield Calls(tuple(calls))
    yield Done(usage)


_IMAGEN_RATIOS: Final[dict[Shape, str]] = {
    "square": "1:1",
    "landscape": "4:3",
    "portrait": "3:4",
    "cover": "16:9",
}
_GEMINI_RATIOS: Final[dict[Shape, str]] = {
    "square": "1:1",
    "landscape": "3:2",
    "portrait": "2:3",
    "cover": "21:9",
}


async def image(endpoint: Endpoint, model: str, prompt: str, shape: Shape) -> GeneratedImage:
    if model.lower().startswith("imagen"):
        payload = await post_json(
            endpoint,
            f"{endpoint.base_url}/v1beta/models/{model}:predict",
            {
                "instances": [{"prompt": prompt}],
                "parameters": {"sampleCount": 1, "aspectRatio": _IMAGEN_RATIOS[shape]},
            },
            _headers(endpoint),
        )
        predictions = payload.get("predictions")
        first = (
            predictions[0]
            if isinstance(predictions, list) and predictions and isinstance(predictions[0], dict)
            else {}
        )
        return decode_image(first.get("bytesBase64Encoded"), Usage())
    config: dict[str, Any] = {"responseModalities": ["TEXT", "IMAGE"]}
    # Older image models know no image options: only asked for when needed.
    if shape != "square":
        config["imageConfig"] = {"aspectRatio": _GEMINI_RATIOS[shape]}
    payload = await post_json(
        endpoint,
        f"{endpoint.base_url}/v1beta/models/{model}:generateContent",
        {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": config},
        _headers(endpoint),
    )
    usage = Usage()
    counts = payload.get("usageMetadata")
    if isinstance(counts, dict):
        usage.input_tokens = int_of(counts.get("promptTokenCount"))
        usage.output_tokens = int_of(counts.get("candidatesTokenCount"))
    for candidate in payload.get("candidates") or []:
        content = candidate.get("content") if isinstance(candidate, dict) else None
        for part in (content or {}).get("parts") or []:
            inline = part.get("inlineData") if isinstance(part, dict) else None
            if isinstance(inline, dict) and inline.get("data"):
                return decode_image(inline["data"], usage)
    # A refusal (safety, for example) comes as text only.
    raise ProviderError("no_image")


_GEMINI_TASKS: Final[dict[Purpose, str]] = {
    "document": "RETRIEVAL_DOCUMENT",
    "query": "RETRIEVAL_QUERY",
}


async def embed(endpoint: Endpoint, model: str, texts: list[str], purpose: Purpose) -> Embedded:
    payload = await request_json(
        endpoint,
        "POST",
        f"{endpoint.base_url}/v1beta/models/{model}:batchEmbedContents",
        json={
            "requests": [
                {
                    "model": f"models/{model}",
                    "content": {"parts": [{"text": t}]},
                    "taskType": _GEMINI_TASKS[purpose],
                }
                for t in texts
            ]
        },
        headers=_headers(endpoint),
    )
    data = payload.get("embeddings")
    if not isinstance(data, list) or len(data) != len(texts):
        raise ProviderError("bad_answer")
    vectors = [vector_of(d.get("values") if isinstance(d, dict) else None) for d in data]
    return Embedded(vectors, estimated_usage(texts))


# Voyage AI lists no models: its text embedding models, best first (docs.voyageai.com).
