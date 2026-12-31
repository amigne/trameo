"""What the provider adapters share: types, HTTP reading with its limits, streamed
events (ADR 0032)."""

import base64
import binascii
import codecs
import json
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Final, Literal, get_args

import httpx

from trameo.core.network import body_pieces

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

# "cover": a page cover (#650), the widest format the model makes.
Shape = Literal["square", "landscape", "portrait", "cover"]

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


def arguments_of(raw: str) -> dict[str, Any]:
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


async def check_status(response: httpx.Response) -> None:
    """Refuses an error status. The body is never read: the response is closed with its
    stream."""
    if response.status_code >= 400:
        raise ProviderError(_status_reason(response.status_code), response.status_code)


async def read_body(response: httpx.Response, limit: int) -> bytes:
    """The body of a streamed response, read up to `limit` bytes: a custom URL could send an
    endless one."""
    length = response.headers.get("content-length", "")
    if length.isdigit() and int(length) > limit:
        raise ProviderError("provider_response_too_large")
    body = bytearray()
    async for chunk in body_pieces(response):
        body += chunk
        if len(body) > limit:
            raise ProviderError("provider_response_too_large")
    return bytes(body)


async def request_json(
    endpoint: Endpoint, method: str, url: str, limit: int | None = None, **kwargs: Any
) -> dict[str, Any]:
    async with endpoint.client.stream(method, url, **kwargs) as response:
        await check_status(response)
        body = await read_body(response, MAX_ANSWER if limit is None else limit)
    try:
        return json_object(body.decode())
    except UnicodeDecodeError as exc:
        raise ProviderError("bad_answer") from exc


async def read_lines(response: httpx.Response) -> AsyncIterator[str]:
    """The lines of a streamed response, none longer than `MAX_EVENT`, `MAX_ANSWER` in all."""
    pieces: list[str] = []  # the line being received
    size = total = 0
    after_cr = False
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    async for chunk in body_pieces(response):
        text = decoder.decode(chunk)
        if not text:
            continue
        total += len(text)
        if total > MAX_ANSWER:
            raise ProviderError("provider_response_too_large")
        # The "\n" of a "\r\n" split between two chunks.
        if after_cr:
            text = text.removeprefix("\n")
        after_cr = text.endswith("\r")
        first, *others = re.split(r"\r\n|\r|\n", text)
        pieces.append(first)
        size += len(first)
        for piece in others:
            yield "".join(pieces)
            pieces, size = [piece], len(piece)
        if size > MAX_EVENT:
            raise ProviderError("provider_response_too_large")
    if size:
        yield "".join(pieces)


async def sse_events(response: httpx.Response) -> AsyncIterator[tuple[str | None, str]]:
    """Server-sent events: (event name, data) for each event."""
    event: str | None = None
    data: list[str] = []
    size = 0
    async for line in read_lines(response):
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


def json_object(data: str) -> dict[str, Any]:
    try:
        value = json.loads(data)
    except ValueError as exc:
        raise ProviderError("bad_answer") from exc
    if not isinstance(value, dict):
        raise ProviderError("bad_answer")
    return value


def int_of(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4) if text else 0


MAX_IMAGE = 30 * 1024 * 1024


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


def decode_image(encoded: object, usage: Usage) -> GeneratedImage:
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


async def post_json(
    endpoint: Endpoint, url: str, body: dict[str, Any], headers: dict[str, str], **kwargs: Any
) -> dict[str, Any]:
    return await request_json(
        endpoint, "POST", url, MAX_IMAGE * 2, json=body, headers=headers, **kwargs
    )


def vector_of(raw: object) -> list[float]:
    if not isinstance(raw, list) or not raw:
        raise ProviderError("bad_answer")
    try:
        return [float(v) for v in raw]
    except (TypeError, ValueError) as exc:
        raise ProviderError("bad_answer") from exc


def estimated_usage(texts: list[str]) -> Usage:
    return Usage(sum(estimate_tokens(t) for t in texts), 0, estimated=True)


async def stream_payloads(
    endpoint: Endpoint, url: str, **kwargs: Any
) -> AsyncIterator[tuple[str | None, dict[str, Any]]]:
    """The events of a streamed answer, as (event name, JSON object), up to OpenAI's
    `[DONE]`. An error event of the provider ends it with `ProviderError` (#571)."""
    async with endpoint.client.stream("POST", url, **kwargs) as response:
        await check_status(response)
        async for event, data in sse_events(response):
            if data.strip() == "[DONE]":
                return
            payload = json_object(data)
            if payload.get("error") or "error" in (event, payload.get("type")):
                raise ProviderError("provider_error")
            yield event, payload


@dataclass(slots=True)
class _CallParts:
    id: str = ""
    name: str = ""
    arguments: list[str] = field(default_factory=list)


class ToolParts:
    """Tool calls streamed in parts, by index: the id and the name come once, the arguments
    in pieces of JSON (#571)."""

    def __init__(self) -> None:
        self._calls: dict[int, _CallParts] = {}

    def add(
        self,
        index: int,
        *,
        id: object = None,
        name: object = None,
        arguments: object = None,
        new: bool = True,
    ) -> None:
        """Adds what a piece says of call `index`; `new=False` ignores a call not seen yet."""
        call = self._calls.get(index)
        if call is None:
            if not new:
                return
            call = self._calls[index] = _CallParts()
        if isinstance(id, str) and not call.id:
            call.id = id
        if isinstance(name, str) and not call.name:
            call.name = name
        if isinstance(arguments, str):
            call.arguments.append(arguments)

    def calls(self) -> tuple[ToolCall, ...]:
        return tuple(
            ToolCall(c.id or f"call_{i}", c.name, arguments_of("".join(c.arguments)))
            for i, c in sorted(self._calls.items())
        )
