"""Provider adapters behind one interface (ADR 0032).

- `anthropic`, `openai`, `gemini`: their own API each.
- `openai_compatible`: any server that speaks the OpenAI chat format. Mistral and DeepSeek
  are offered as providers with their URL filled in; `custom` is a self-hosted model (Qwen,
  Llama… served by Ollama, vLLM, LM Studio) at a URL given with the key.

An adapter lists the models of a key, streams a chat answer (text deltas, then the token
counts), generates images (#80) and embeds texts for semantic search (ADR 0033).
"""

import base64
import binascii
import json
import re
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Literal, get_args

import httpx

Provider = Literal["anthropic", "openai", "gemini", "mistral", "deepseek", "voyage", "custom"]
PROVIDERS: Final[tuple[Provider, ...]] = get_args(Provider)

Role = Literal["user", "assistant", "tool"]


@dataclass(frozen=True, slots=True)
class Preset:
    label: str
    family: Literal["anthropic", "openai", "gemini", "openai_compatible", "voyage"]
    base_url: str | None
    # Context size assumed for a model whose list does not give one.
    context: int
    # Asks for the token counts at the end of a stream (`stream_options`): servers that do
    # not know the option may refuse it.
    usage_option: bool = True
    key_required: bool = True
    # Offers embeddings only (semantic search, ADR 0033): instance keys only.
    embedding_only: bool = False


PRESETS: Final[dict[Provider, Preset]] = {
    "anthropic": Preset("Anthropic (Claude)", "anthropic", "https://api.anthropic.com", 200_000),
    "openai": Preset("OpenAI (ChatGPT)", "openai", "https://api.openai.com/v1", 128_000),
    "gemini": Preset(
        "Google (Gemini)", "gemini", "https://generativelanguage.googleapis.com", 1_000_000
    ),
    "mistral": Preset(
        "Mistral", "openai_compatible", "https://api.mistral.ai/v1", 128_000, usage_option=False
    ),
    "deepseek": Preset("DeepSeek", "openai_compatible", "https://api.deepseek.com/v1", 64_000),
    "voyage": Preset(
        "Voyage AI", "voyage", "https://api.voyageai.com/v1", 32_000, embedding_only=True
    ),
    "custom": Preset("Self-hosted", "openai_compatible", None, 8_192, key_required=False),
}

Shape = Literal["square", "landscape", "portrait"]

# What a text is embedded for: an indexed passage, or a question searched among them.
Purpose = Literal["document", "query"]

# Models that cannot chat, recognised by their name: embeddings, speech, images, moderation.
_NOT_CHAT = re.compile(
    r"embed|tts|whisper|transcri|speech|audio|dall-e|image|imagen|moderation|realtime|rerank|ocr",
    re.IGNORECASE,
)


# Models that generate images, recognised by their name, per API family. Mistral and
# DeepSeek have no image API.
_IMAGE_MODELS: Final[dict[Provider, re.Pattern[str]]] = {
    "openai": re.compile(r"^(gpt-image|chatgpt-image|dall-e-[23])", re.IGNORECASE),
    "gemini": re.compile(r"^imagen|-image", re.IGNORECASE),
    "custom": re.compile(
        r"image|dall-e|flux|stable-diffusion|sdxl|sd3|sd-|imagen|kandinsky", re.IGNORECASE
    ),
}


# Models that embed texts, recognised by their name (Gemini says it in the model list).
_EMBEDDING = re.compile(r"embed", re.IGNORECASE)


def embedding_capable(model_id: str) -> bool:
    return _EMBEDDING.search(model_id) is not None


def image_capable(provider: Provider, model_id: str) -> bool:
    pattern = _IMAGE_MODELS.get(provider)
    return pattern is not None and pattern.search(model_id) is not None


@dataclass(frozen=True, slots=True)
class ModelInfo:
    id: str
    label: str
    context: int
    chat: bool = True
    image: bool = False
    """Generates images."""
    embedding: bool = False
    """Embeds texts (semantic search, ADR 0033)."""

    def as_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "context": self.context,
            "chat": self.chat,
            "image": self.image,
            "embedding": self.embedding,
        }

    @classmethod
    def of(cls, raw: object, provider: Provider | None = None) -> ModelInfo | None:
        """A model as stored with its key. Lists made before images had no `image`, before
        semantic search no `embedding`: they are then told from the name."""
        if not isinstance(raw, dict):
            return None
        model_id = raw.get("id")
        context = raw.get("context")
        if not isinstance(model_id, str) or not model_id:
            return None
        label = raw.get("label")
        return cls(
            id=model_id,
            label=label if isinstance(label, str) and label else model_id,
            context=context if isinstance(context, int) and context > 0 else 8_192,
            chat=raw.get("chat") is not False,
            image=raw["image"]
            if isinstance(raw.get("image"), bool)
            else provider is not None and image_capable(provider, model_id),
            embedding=raw["embedding"]
            if isinstance(raw.get("embedding"), bool)
            else provider == "voyage"
            or (provider not in (None, "anthropic", "deepseek") and embedding_capable(model_id)),
        )


def chat_capable(model_id: str) -> bool:
    return _NOT_CHAT.search(model_id) is None


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """A tool the model may call (#217): its name, what it does, its JSON schema."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    # Opaque data a provider needs back with the call (Gemini's thought signature).
    signature: str | None = None


@dataclass(frozen=True, slots=True)
class Message:
    role: Role
    content: str
    # An assistant message: the tools it called.
    calls: tuple[ToolCall, ...] = ()
    # A tool message: the call it answers.
    call_id: str | None = None
    call_name: str | None = None


@dataclass(slots=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    images: int = 0
    # Counts not given by the provider, estimated from the length of the texts.
    estimated: bool = False


@dataclass(frozen=True, slots=True)
class Delta:
    text: str


@dataclass(frozen=True, slots=True)
class Calls:
    """The tools the model calls, at the end of its answer."""

    calls: tuple[ToolCall, ...]


@dataclass(frozen=True, slots=True)
class Done:
    usage: Usage


type StreamEvent = Delta | Calls | Done


def _arguments(raw: str) -> dict[str, Any]:
    try:
        value = json.loads(raw) if raw.strip() else {}
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


@dataclass(frozen=True, slots=True)
class Embedded:
    """The vectors of some texts, in the order of the texts."""

    vectors: list[list[float]] = field(repr=False)
    usage: Usage


@dataclass(frozen=True, slots=True)
class GeneratedImage:
    data: bytes = field(repr=False)
    media_type: str
    usage: Usage


class ProviderError(Exception):
    """The provider refused or failed. `reason` is short and safe to show: never the body
    of the provider's answer, which a custom URL could fill with an internal page."""

    def __init__(self, reason: str, status: int | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status


@dataclass(frozen=True, slots=True)
class Endpoint:
    provider: Provider
    base_url: str
    secret: str | None
    client: httpx.AsyncClient = field(repr=False)

    @property
    def preset(self) -> Preset:
        return PRESETS[self.provider]


def _status_reason(status: int) -> str:
    if status in (401, 403):
        return "key_refused"
    if status == 404:
        return "not_found"
    if status == 429:
        return "rate_limited"
    if status >= 500:
        return "provider_unavailable"
    return "request_refused"


# The largest answer read from a provider: model lists and embeddings (a few MiB at most).
MAX_ANSWER = 32 * 1024 * 1024
# The largest event of a streamed answer: a few words of text and their counts.
MAX_EVENT = 4 * 1024 * 1024


async def _check(response: httpx.Response) -> None:
    """Refuses an error status. The body is never read: the response is closed with its
    stream."""
    if response.status_code >= 400:
        raise ProviderError(_status_reason(response.status_code), response.status_code)


async def _read(response: httpx.Response, limit: int) -> bytes:
    """The body of a streamed response, read up to `limit` bytes: a custom URL could send an
    endless one."""
    length = response.headers.get("content-length", "")
    if length.isdigit() and int(length) > limit:
        raise ProviderError("provider_response_too_large")
    body = bytearray()
    async for chunk in response.aiter_bytes():
        body += chunk
        if len(body) > limit:
            raise ProviderError("provider_response_too_large")
    return bytes(body)


async def _request_json(
    endpoint: Endpoint, method: str, url: str, limit: int | None = None, **kwargs: Any
) -> dict[str, Any]:
    async with endpoint.client.stream(method, url, **kwargs) as response:
        await _check(response)
        body = await _read(response, MAX_ANSWER if limit is None else limit)
    try:
        return _json(body.decode())
    except UnicodeDecodeError as exc:
        raise ProviderError("bad_answer") from exc


async def _lines(response: httpx.Response) -> AsyncIterator[str]:
    """The lines of a streamed response, none longer than `MAX_EVENT`."""
    pending = ""
    async for text in response.aiter_text():
        pending += text
        # A "\r" at the end may be the first half of a "\r\n" split between two chunks.
        cut = len(pending) - 1 if pending.endswith("\r") else len(pending)
        *complete, rest = re.split(r"\r\n|\r|\n", pending[:cut])
        pending = rest + pending[cut:]
        for line in complete:
            yield line
        if len(pending) > MAX_EVENT:
            raise ProviderError("provider_response_too_large")
    if pending:
        yield pending


async def _sse(response: httpx.Response) -> AsyncIterator[tuple[str | None, str]]:
    """Server-sent events: (event name, data) for each event."""
    event: str | None = None
    data: list[str] = []
    size = 0
    async for line in _lines(response):
        if line == "":
            if data:
                yield event, "\n".join(data)
            event, data, size = None, [], 0
        elif line.startswith(":"):
            continue
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].lstrip())
            size += len(line)
            if size > MAX_EVENT:
                raise ProviderError("provider_response_too_large")
    if data:
        yield event, "\n".join(data)


def _json(data: str) -> dict[str, Any]:
    try:
        value = json.loads(data)
    except ValueError as exc:
        raise ProviderError("bad_answer") from exc
    if not isinstance(value, dict):
        raise ProviderError("bad_answer")
    return value


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4) if text else 0


# --- Anthropic ----------------------------------------------------------------------------

ANTHROPIC_VERSION = "2023-06-01"
ANSWER_TOKENS = 4096


def _anthropic_headers(endpoint: Endpoint) -> dict[str, str]:
    return {"x-api-key": endpoint.secret or "", "anthropic-version": ANTHROPIC_VERSION}


async def _anthropic_models(endpoint: Endpoint) -> list[ModelInfo]:
    payload = await _request_json(
        endpoint,
        "GET",
        f"{endpoint.base_url}/v1/models",
        params={"limit": 1000},
        headers=_anthropic_headers(endpoint),
    )
    found = []
    for raw in payload.get("data") or []:
        if isinstance(raw, dict) and isinstance(raw.get("id"), str):
            name = raw.get("display_name")
            context = _int(raw.get("max_input_tokens")) or endpoint.preset.context
            found.append(
                ModelInfo(raw["id"], name if isinstance(name, str) and name else raw["id"], context)
            )
    return found


def _anthropic_messages(messages: list[Message]) -> list[dict[str, Any]]:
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


async def _anthropic_chat(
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
        "messages": _anthropic_messages(messages),
        "stream": True,
    }
    if tools:
        body["tools"] = [
            {"name": t.name, "description": t.description, "input_schema": t.parameters}
            for t in tools
        ]
    usage = Usage()
    used: dict[int, tuple[str, str, list[str]]] = {}
    async with endpoint.client.stream(
        "POST", f"{endpoint.base_url}/v1/messages", json=body, headers=_anthropic_headers(endpoint)
    ) as response:
        await _check(response)
        async for event, data in _sse(response):
            payload = _json(data)
            kind = payload.get("type") or event
            if kind == "message_start":
                message = payload.get("message") or {}
                usage.input_tokens = _int((message.get("usage") or {}).get("input_tokens"))
            elif kind == "content_block_start":
                block = payload.get("content_block") or {}
                if block.get("type") == "tool_use":
                    index = _int(payload.get("index"))
                    used[index] = (str(block.get("id") or ""), str(block.get("name") or ""), [])
            elif kind == "content_block_delta":
                delta = payload.get("delta") or {}
                if delta.get("type") == "text_delta" and isinstance(delta.get("text"), str):
                    yield Delta(delta["text"])
                elif delta.get("type") == "input_json_delta":
                    index = _int(payload.get("index"))
                    if index in used and isinstance(delta.get("partial_json"), str):
                        used[index][2].append(delta["partial_json"])
            elif kind == "message_delta":
                usage.output_tokens = _int((payload.get("usage") or {}).get("output_tokens"))
            elif kind == "error":
                raise ProviderError("provider_error")
    if used:
        yield Calls(
            tuple(
                ToolCall(id or f"call_{i}", name, _arguments("".join(parts)))
                for i, (id, name, parts) in sorted(used.items())
            )
        )
    yield Done(usage)


# --- OpenAI and compatible servers --------------------------------------------------------


def _openai_headers(endpoint: Endpoint) -> dict[str, str]:
    return {"Authorization": f"Bearer {endpoint.secret}"} if endpoint.secret else {}


async def _openai_models(endpoint: Endpoint) -> list[ModelInfo]:
    payload = await _request_json(
        endpoint, "GET", f"{endpoint.base_url}/models", headers=_openai_headers(endpoint)
    )
    found = []
    for raw in payload.get("data") or []:
        if isinstance(raw, dict) and isinstance(raw.get("id"), str):
            context = (
                _int(raw.get("context_length"))
                or _int(raw.get("max_context_length"))
                or _int(raw.get("max_model_len"))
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


def _openai_message(m: Message) -> dict[str, Any]:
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


async def _openai_chat(
    endpoint: Endpoint,
    model: str,
    system: str,
    messages: list[Message],
    tools: Sequence[ToolSpec] = (),
) -> AsyncIterator[StreamEvent]:
    body: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "system", "content": system}]
        + [_openai_message(m) for m in messages],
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
    used: dict[int, tuple[list[str], list[str], list[str]]] = {}
    if endpoint.preset.usage_option:
        body["stream_options"] = {"include_usage": True}
    usage = Usage()
    written: list[str] = []
    async with endpoint.client.stream(
        "POST",
        f"{endpoint.base_url}/chat/completions",
        json=body,
        headers=_openai_headers(endpoint),
    ) as response:
        await _check(response)
        async for _, data in _sse(response):
            if data.strip() == "[DONE]":
                break
            payload = _json(data)
            if payload.get("error"):
                raise ProviderError("provider_error")
            counts = payload.get("usage")
            if isinstance(counts, dict):
                usage.input_tokens = _int(counts.get("prompt_tokens"))
                usage.output_tokens = _int(counts.get("completion_tokens"))
            for choice in payload.get("choices") or []:
                delta = choice.get("delta") if isinstance(choice, dict) else None
                text = delta.get("content") if isinstance(delta, dict) else None
                if isinstance(text, str) and text:
                    written.append(text)
                    yield Delta(text)
                for call in (delta or {}).get("tool_calls") or []:
                    if not isinstance(call, dict):
                        continue
                    ids, names, parts = used.setdefault(_int(call.get("index")), ([], [], []))
                    if isinstance(call.get("id"), str) and not ids:
                        ids.append(call["id"])
                    function = call.get("function") or {}
                    if isinstance(function.get("name"), str) and not names:
                        names.append(function["name"])
                    if isinstance(function.get("arguments"), str):
                        parts.append(function["arguments"])
                        written.append(function["arguments"])
    if not usage.input_tokens and not usage.output_tokens:
        usage = Usage(
            sum(estimate_tokens(m.content) for m in messages) + estimate_tokens(system),
            estimate_tokens("".join(written)),
            estimated=True,
        )
    if used:
        yield Calls(
            tuple(
                ToolCall(ids[0] if ids else f"call_{i}", "".join(names), _arguments("".join(parts)))
                for i, (ids, names, parts) in sorted(used.items())
            )
        )
    yield Done(usage)


# --- Gemini -------------------------------------------------------------------------------


def _gemini_headers(endpoint: Endpoint) -> dict[str, str]:
    return {"x-goog-api-key": endpoint.secret or ""}


async def _gemini_models(endpoint: Endpoint) -> list[ModelInfo]:
    found = []
    token: str | None = None
    for _ in range(20):
        params: dict[str, Any] = {"pageSize": 1000}
        if token:
            params["pageToken"] = token
        payload = await _request_json(
            endpoint,
            "GET",
            f"{endpoint.base_url}/v1beta/models",
            params=params,
            headers=_gemini_headers(endpoint),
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
                    _int(raw.get("inputTokenLimit")) or endpoint.preset.context,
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


def _gemini_contents(messages: list[Message]) -> list[dict[str, Any]]:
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


async def _gemini_chat(
    endpoint: Endpoint,
    model: str,
    system: str,
    messages: list[Message],
    tools: Sequence[ToolSpec] = (),
) -> AsyncIterator[StreamEvent]:
    body: dict[str, Any] = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": _gemini_contents(messages),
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
    async with endpoint.client.stream(
        "POST",
        f"{endpoint.base_url}/v1beta/models/{model}:streamGenerateContent",
        params={"alt": "sse"},
        json=body,
        headers=_gemini_headers(endpoint),
    ) as response:
        await _check(response)
        async for _, data in _sse(response):
            payload = _json(data)
            if payload.get("error"):
                raise ProviderError("provider_error")
            counts = payload.get("usageMetadata")
            if isinstance(counts, dict):
                usage.input_tokens = _int(counts.get("promptTokenCount"))
                usage.output_tokens = _int(counts.get("candidatesTokenCount"))
            for candidate in payload.get("candidates") or []:
                content = candidate.get("content") if isinstance(candidate, dict) else None
                for part in (content or {}).get("parts") or []:
                    text = part.get("text") if isinstance(part, dict) else None
                    if isinstance(text, str) and text and not part.get("thought"):
                        yield Delta(text)
                    function = part.get("functionCall") if isinstance(part, dict) else None
                    if isinstance(function, dict) and isinstance(function.get("name"), str):
                        args = function.get("args")
                        signature = part.get("thoughtSignature")
                        calls.append(
                            ToolCall(
                                str(function.get("id") or f"call_{len(calls)}"),
                                function["name"],
                                args if isinstance(args, dict) else {},
                                signature if isinstance(signature, str) else None,
                            )
                        )
    if calls:
        yield Calls(tuple(calls))
    yield Done(usage)


# --- Images -------------------------------------------------------------------------------

MAX_IMAGE = 30 * 1024 * 1024

_OPENAI_SIZES: Final[dict[Shape, str]] = {
    "square": "1024x1024",
    "landscape": "1536x1024",
    "portrait": "1024x1536",
}
_DALL_E_3_SIZES: Final[dict[Shape, str]] = {
    "square": "1024x1024",
    "landscape": "1792x1024",
    "portrait": "1024x1792",
}
_IMAGEN_RATIOS: Final[dict[Shape, str]] = {"square": "1:1", "landscape": "4:3", "portrait": "3:4"}
_GEMINI_RATIOS: Final[dict[Shape, str]] = {"square": "1:1", "landscape": "3:2", "portrait": "2:3"}


def image_type(data: bytes) -> str | None:
    """The type of an image from its first bytes: only PNG, JPEG and WebP are kept, whatever
    the provider claims."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _decode_image(encoded: object, usage: Usage) -> GeneratedImage:
    if not isinstance(encoded, str) or not encoded or len(encoded) > MAX_IMAGE * 4 // 3 + 4:
        raise ProviderError("bad_answer")
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ProviderError("bad_answer") from exc
    media_type = image_type(data)
    if media_type is None:
        raise ProviderError("bad_answer")
    usage.images = 1
    return GeneratedImage(data, media_type, usage)


async def _post_json(
    endpoint: Endpoint, url: str, body: dict[str, Any], headers: dict[str, str], **kwargs: Any
) -> dict[str, Any]:
    return await _request_json(
        endpoint, "POST", url, MAX_IMAGE * 2, json=body, headers=headers, **kwargs
    )


async def _openai_image(
    endpoint: Endpoint, model: str, prompt: str, shape: Shape
) -> GeneratedImage:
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
    payload = await _post_json(
        endpoint, f"{endpoint.base_url}/images/generations", body, _openai_headers(endpoint)
    )
    data = payload.get("data")
    first = data[0] if isinstance(data, list) and data and isinstance(data[0], dict) else {}
    counts = payload.get("usage")
    usage = Usage()
    if isinstance(counts, dict):
        usage.input_tokens = _int(counts.get("input_tokens"))
        usage.output_tokens = _int(counts.get("output_tokens"))
    return _decode_image(first.get("b64_json"), usage)


async def _gemini_image(
    endpoint: Endpoint, model: str, prompt: str, shape: Shape
) -> GeneratedImage:
    if model.lower().startswith("imagen"):
        payload = await _post_json(
            endpoint,
            f"{endpoint.base_url}/v1beta/models/{model}:predict",
            {
                "instances": [{"prompt": prompt}],
                "parameters": {"sampleCount": 1, "aspectRatio": _IMAGEN_RATIOS[shape]},
            },
            _gemini_headers(endpoint),
        )
        predictions = payload.get("predictions")
        first = (
            predictions[0]
            if isinstance(predictions, list) and predictions and isinstance(predictions[0], dict)
            else {}
        )
        return _decode_image(first.get("bytesBase64Encoded"), Usage())
    config: dict[str, Any] = {"responseModalities": ["TEXT", "IMAGE"]}
    # Older image models know no image options: only asked for when needed.
    if shape != "square":
        config["imageConfig"] = {"aspectRatio": _GEMINI_RATIOS[shape]}
    payload = await _post_json(
        endpoint,
        f"{endpoint.base_url}/v1beta/models/{model}:generateContent",
        {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": config},
        _gemini_headers(endpoint),
    )
    usage = Usage()
    counts = payload.get("usageMetadata")
    if isinstance(counts, dict):
        usage.input_tokens = _int(counts.get("promptTokenCount"))
        usage.output_tokens = _int(counts.get("candidatesTokenCount"))
    for candidate in payload.get("candidates") or []:
        content = candidate.get("content") if isinstance(candidate, dict) else None
        for part in (content or {}).get("parts") or []:
            inline = part.get("inlineData") if isinstance(part, dict) else None
            if isinstance(inline, dict) and inline.get("data"):
                return _decode_image(inline["data"], usage)
    # A refusal (safety, for example) comes as text only.
    raise ProviderError("no_image")


# --- Embeddings ---------------------------------------------------------------------------


def _vector(raw: object) -> list[float]:
    if not isinstance(raw, list) or not raw:
        raise ProviderError("bad_answer")
    try:
        return [float(v) for v in raw]
    except (TypeError, ValueError) as exc:
        raise ProviderError("bad_answer") from exc


def _estimated(texts: list[str]) -> Usage:
    return Usage(sum(estimate_tokens(t) for t in texts), 0, estimated=True)


async def _openai_embed(endpoint: Endpoint, model: str, texts: list[str]) -> Embedded:
    payload = await _request_json(
        endpoint,
        "POST",
        f"{endpoint.base_url}/embeddings",
        json={"model": model, "input": texts},
        headers=_openai_headers(endpoint),
    )
    data = payload.get("data")
    if not isinstance(data, list) or len(data) != len(texts):
        raise ProviderError("bad_answer")
    items = sorted((d for d in data if isinstance(d, dict)), key=lambda d: _int(d.get("index")))
    vectors = [_vector(d.get("embedding")) for d in items]
    if len(vectors) != len(texts):
        raise ProviderError("bad_answer")
    counts = payload.get("usage")
    tokens = _int(counts.get("prompt_tokens")) if isinstance(counts, dict) else 0
    return Embedded(vectors, Usage(tokens, 0) if tokens else _estimated(texts))


_GEMINI_TASKS: Final[dict[Purpose, str]] = {
    "document": "RETRIEVAL_DOCUMENT",
    "query": "RETRIEVAL_QUERY",
}


async def _gemini_embed(
    endpoint: Endpoint, model: str, texts: list[str], purpose: Purpose
) -> Embedded:
    payload = await _request_json(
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
        headers=_gemini_headers(endpoint),
    )
    data = payload.get("embeddings")
    if not isinstance(data, list) or len(data) != len(texts):
        raise ProviderError("bad_answer")
    vectors = [_vector(d.get("values") if isinstance(d, dict) else None) for d in data]
    return Embedded(vectors, _estimated(texts))


# Voyage AI lists no models: its text embedding models, best first (docs.voyageai.com).
VOYAGE_MODELS: Final[tuple[tuple[str, int], ...]] = (
    ("voyage-4-large", 32_000),
    ("voyage-4", 32_000),
    ("voyage-4-lite", 32_000),
    ("voyage-code-4", 32_000),
    ("voyage-3-large", 32_000),
    ("voyage-3.5", 32_000),
    ("voyage-3.5-lite", 32_000),
    ("voyage-code-3", 32_000),
    ("voyage-finance-2", 32_000),
    ("voyage-law-2", 16_000),
)
# The cheapest model, to prove a key with a one-word request.
_VOYAGE_PROBE = "voyage-4-lite"


def _voyage_headers(endpoint: Endpoint) -> dict[str, str]:
    return {"Authorization": f"Bearer {endpoint.secret or ''}"}


async def _voyage_embed(
    endpoint: Endpoint, model: str, texts: list[str], purpose: Purpose
) -> Embedded:
    payload = await _request_json(
        endpoint,
        "POST",
        f"{endpoint.base_url}/embeddings",
        json={"model": model, "input": texts, "input_type": purpose},
        headers=_voyage_headers(endpoint),
    )
    data = payload.get("data")
    if not isinstance(data, list) or len(data) != len(texts):
        raise ProviderError("bad_answer")
    items = sorted((d for d in data if isinstance(d, dict)), key=lambda d: _int(d.get("index")))
    vectors = [_vector(d.get("embedding")) for d in items]
    if len(vectors) != len(texts):
        raise ProviderError("bad_answer")
    counts = payload.get("usage")
    tokens = _int(counts.get("total_tokens")) if isinstance(counts, dict) else 0
    return Embedded(vectors, Usage(tokens, 0) if tokens else _estimated(texts))


async def _voyage_models(endpoint: Endpoint) -> list[ModelInfo]:
    await _voyage_embed(endpoint, _VOYAGE_PROBE, ["ping"], "query")
    return [
        ModelInfo(model_id, model_id, context, chat=False, embedding=True)
        for model_id, context in VOYAGE_MODELS
    ]


# --- Interface ----------------------------------------------------------------------------


async def list_models(endpoint: Endpoint) -> list[ModelInfo]:
    family = endpoint.preset.family
    try:
        if family == "anthropic":
            found = await _anthropic_models(endpoint)
        elif family == "gemini":
            found = await _gemini_models(endpoint)
        elif family == "voyage":
            return await _voyage_models(endpoint)
        else:
            found = await _openai_models(endpoint)
    except httpx.TimeoutException as exc:
        raise ProviderError("timeout") from exc
    except httpx.HTTPError as exc:
        raise ProviderError("unreachable") from exc
    return sorted({m.id: m for m in found}.values(), key=lambda m: m.id)


async def stream_chat(
    endpoint: Endpoint,
    model: str,
    system: str,
    messages: list[Message],
    tools: Sequence[ToolSpec] = (),
) -> AsyncIterator[StreamEvent]:
    """The answer of a model: text deltas, then the tools it calls (if `tools` were
    offered), then the token counts."""
    family = endpoint.preset.family
    if family == "anthropic":
        stream = _anthropic_chat(endpoint, model, system, messages, tools)
    elif family == "gemini":
        stream = _gemini_chat(endpoint, model, system, messages, tools)
    elif family == "voyage":
        raise ProviderError("not_supported")
    else:
        stream = _openai_chat(endpoint, model, system, messages, tools)
    try:
        async for event in stream:
            yield event
    except httpx.TimeoutException as exc:
        raise ProviderError("timeout") from exc
    except httpx.HTTPError as exc:
        raise ProviderError("unreachable") from exc


async def generate_image(
    endpoint: Endpoint, model: str, prompt: str, shape: Shape = "square"
) -> GeneratedImage:
    """One image from a prompt: PNG, JPEG or WebP bytes."""
    family = endpoint.preset.family
    try:
        if family == "gemini":
            return await _gemini_image(endpoint, model, prompt, shape)
        if family == "openai" or endpoint.provider == "custom":
            return await _openai_image(endpoint, model, prompt, shape)
    except httpx.TimeoutException as exc:
        raise ProviderError("timeout") from exc
    except httpx.HTTPError as exc:
        raise ProviderError("unreachable") from exc
    raise ProviderError("not_supported")


async def embed(
    endpoint: Endpoint, model: str, texts: list[str], purpose: Purpose = "document"
) -> Embedded:
    """The vectors of some texts, with one model: all of the same dimension. Providers that
    tell passages from questions are told which they are."""
    if not texts:
        return Embedded([], Usage())
    family = endpoint.preset.family
    try:
        if family == "gemini":
            found = await _gemini_embed(endpoint, model, texts, purpose)
        elif family == "voyage":
            found = await _voyage_embed(endpoint, model, texts, purpose)
        elif family in ("openai", "openai_compatible") and endpoint.provider != "deepseek":
            found = await _openai_embed(endpoint, model, texts)
        else:
            raise ProviderError("not_supported")
    except httpx.TimeoutException as exc:
        raise ProviderError("timeout") from exc
    except httpx.HTTPError as exc:
        raise ProviderError("unreachable") from exc
    if len({len(v) for v in found.vectors}) > 1:
        raise ProviderError("bad_answer")
    return found
