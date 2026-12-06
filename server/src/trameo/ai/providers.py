"""Provider adapters behind one interface (ADR 0032).

- `anthropic`, `openai`, `gemini`: their own API each.
- `openai_compatible`: any server that speaks the OpenAI chat format. Mistral and DeepSeek
  are offered as providers with their URL filled in; `custom` is a self-hosted model (Qwen,
  Llama… served by Ollama, vLLM, LM Studio) at a URL given with the key.

An adapter lists the models of a key and streams a chat answer: text deltas, then the
token counts. Image generation comes with #80.
"""

import json
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Final, Literal, get_args

import httpx

Provider = Literal["anthropic", "openai", "gemini", "mistral", "deepseek", "custom"]
PROVIDERS: Final[tuple[Provider, ...]] = get_args(Provider)

Role = Literal["user", "assistant"]


@dataclass(frozen=True, slots=True)
class Preset:
    label: str
    family: Literal["anthropic", "openai", "gemini", "openai_compatible"]
    base_url: str | None
    # Context size assumed for a model whose list does not give one.
    context: int
    # Asks for the token counts at the end of a stream (`stream_options`): servers that do
    # not know the option may refuse it.
    usage_option: bool = True
    key_required: bool = True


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
    "custom": Preset("Self-hosted", "openai_compatible", None, 8_192, key_required=False),
}

# Models that cannot chat, recognised by their name: embeddings, speech, images, moderation.
_NOT_CHAT = re.compile(
    r"embed|tts|whisper|transcri|speech|audio|dall-e|image|imagen|moderation|realtime|rerank|ocr",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class ModelInfo:
    id: str
    label: str
    context: int
    chat: bool = True

    def as_json(self) -> dict[str, Any]:
        return {"id": self.id, "label": self.label, "context": self.context, "chat": self.chat}

    @classmethod
    def of(cls, raw: object) -> ModelInfo | None:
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
        )


def chat_capable(model_id: str) -> bool:
    return _NOT_CHAT.search(model_id) is None


@dataclass(frozen=True, slots=True)
class Message:
    role: Role
    content: str


@dataclass(slots=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    # Counts not given by the provider, estimated from the length of the texts.
    estimated: bool = False


@dataclass(frozen=True, slots=True)
class Delta:
    text: str


@dataclass(frozen=True, slots=True)
class Done:
    usage: Usage


type StreamEvent = Delta | Done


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


async def _check(response: httpx.Response) -> None:
    if response.status_code >= 400:
        await response.aread()
        raise ProviderError(_status_reason(response.status_code), response.status_code)


async def _sse(response: httpx.Response) -> AsyncIterator[tuple[str | None, str]]:
    """Server-sent events: (event name, data) for each event."""
    event: str | None = None
    data: list[str] = []
    async for line in response.aiter_lines():
        if line == "":
            if data:
                yield event, "\n".join(data)
            event, data = None, []
        elif line.startswith(":"):
            continue
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].lstrip())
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
    response = await endpoint.client.get(
        f"{endpoint.base_url}/v1/models",
        params={"limit": 1000},
        headers=_anthropic_headers(endpoint),
    )
    await _check(response)
    found = []
    for raw in _json(response.text).get("data") or []:
        if isinstance(raw, dict) and isinstance(raw.get("id"), str):
            name = raw.get("display_name")
            context = _int(raw.get("max_input_tokens")) or endpoint.preset.context
            found.append(
                ModelInfo(raw["id"], name if isinstance(name, str) and name else raw["id"], context)
            )
    return found


async def _anthropic_chat(
    endpoint: Endpoint, model: str, system: str, messages: list[Message]
) -> AsyncIterator[StreamEvent]:
    body = {
        "model": model,
        "max_tokens": ANSWER_TOKENS,
        "system": system,
        "messages": [{"role": m.role, "content": m.content} for m in messages],
        "stream": True,
    }
    usage = Usage()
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
            elif kind == "content_block_delta":
                delta = payload.get("delta") or {}
                if delta.get("type") == "text_delta" and isinstance(delta.get("text"), str):
                    yield Delta(delta["text"])
            elif kind == "message_delta":
                usage.output_tokens = _int((payload.get("usage") or {}).get("output_tokens"))
            elif kind == "error":
                raise ProviderError("provider_error")
    yield Done(usage)


# --- OpenAI and compatible servers --------------------------------------------------------


def _openai_headers(endpoint: Endpoint) -> dict[str, str]:
    return {"Authorization": f"Bearer {endpoint.secret}"} if endpoint.secret else {}


async def _openai_models(endpoint: Endpoint) -> list[ModelInfo]:
    response = await endpoint.client.get(
        f"{endpoint.base_url}/models", headers=_openai_headers(endpoint)
    )
    await _check(response)
    found = []
    for raw in _json(response.text).get("data") or []:
        if isinstance(raw, dict) and isinstance(raw.get("id"), str):
            context = (
                _int(raw.get("context_length"))
                or _int(raw.get("max_context_length"))
                or _int(raw.get("max_model_len"))
                or endpoint.preset.context
            )
            found.append(ModelInfo(raw["id"], raw["id"], context, chat_capable(raw["id"])))
    return found


async def _openai_chat(
    endpoint: Endpoint, model: str, system: str, messages: list[Message]
) -> AsyncIterator[StreamEvent]:
    body: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "system", "content": system}]
        + [{"role": m.role, "content": m.content} for m in messages],
        "stream": True,
    }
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
    if not usage.input_tokens and not usage.output_tokens:
        usage = Usage(
            sum(estimate_tokens(m.content) for m in messages) + estimate_tokens(system),
            estimate_tokens("".join(written)),
            estimated=True,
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
        response = await endpoint.client.get(
            f"{endpoint.base_url}/v1beta/models", params=params, headers=_gemini_headers(endpoint)
        )
        await _check(response)
        payload = _json(response.text)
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
                )
            )
        token = payload.get("nextPageToken")
        if not isinstance(token, str) or not token:
            break
    return found


async def _gemini_chat(
    endpoint: Endpoint, model: str, system: str, messages: list[Message]
) -> AsyncIterator[StreamEvent]:
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [
            {"role": "model" if m.role == "assistant" else "user", "parts": [{"text": m.content}]}
            for m in messages
        ],
    }
    usage = Usage()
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
    yield Done(usage)


# --- Interface ----------------------------------------------------------------------------


async def list_models(endpoint: Endpoint) -> list[ModelInfo]:
    family = endpoint.preset.family
    try:
        if family == "anthropic":
            found = await _anthropic_models(endpoint)
        elif family == "gemini":
            found = await _gemini_models(endpoint)
        else:
            found = await _openai_models(endpoint)
    except httpx.TimeoutException as exc:
        raise ProviderError("timeout") from exc
    except httpx.HTTPError as exc:
        raise ProviderError("unreachable") from exc
    return sorted({m.id: m for m in found}.values(), key=lambda m: m.id)


async def stream_chat(
    endpoint: Endpoint, model: str, system: str, messages: list[Message]
) -> AsyncIterator[StreamEvent]:
    family = endpoint.preset.family
    if family == "anthropic":
        stream = _anthropic_chat(endpoint, model, system, messages)
    elif family == "gemini":
        stream = _gemini_chat(endpoint, model, system, messages)
    else:
        stream = _openai_chat(endpoint, model, system, messages)
    try:
        async for event in stream:
            yield event
    except httpx.TimeoutException as exc:
        raise ProviderError("timeout") from exc
    except httpx.HTTPError as exc:
        raise ProviderError("unreachable") from exc
