"""Provider adapters behind one interface (ADR 0032).

- `anthropic`, `openai`, `gemini`: their own API each.
- `openai_compatible`: any server that speaks the OpenAI chat format. Mistral and DeepSeek
  are offered as providers with their URL filled in; `custom` is a self-hosted model (Qwen,
  Llama… served by Ollama, vLLM, LM Studio) at a URL given with the key.

An adapter lists the models of a key, streams a chat answer (text deltas, then the token
counts), generates images (#80) and embeds texts for semantic search (ADR 0033).
"""

import logging
from collections.abc import AsyncIterator, Sequence

import httpx

from trameo.ai.providers import anthropic, gemini, openai, voyage
from trameo.ai.providers.base import (
    MAX_ANSWER,
    MAX_EVENT,
    MAX_IMAGE,
    PRESETS,
    PROVIDERS,
    Calls,
    Delta,
    Done,
    Embedded,
    Endpoint,
    GeneratedImage,
    Message,
    ModelInfo,
    Preset,
    Provider,
    ProviderError,
    Purpose,
    Role,
    Shape,
    StreamEvent,
    ToolCall,
    ToolSpec,
    Usage,
    arguments_of,
    chat_capable,
    check_status,
    decode_image,
    embedding_capable,
    estimate_tokens,
    estimated_usage,
    image_capable,
    image_type,
    int_of,
    json_object,
    post_json,
    read_body,
    read_lines,
    request_json,
    sse_events,
    vector_of,
)

logger = logging.getLogger(__name__)


async def list_models(endpoint: Endpoint) -> list[ModelInfo]:
    family = endpoint.preset.family
    try:
        if family == "anthropic":
            found = await anthropic.models(endpoint)
        elif family == "gemini":
            found = await gemini.models(endpoint)
        elif family == "voyage":
            return await voyage.models(endpoint)
        else:
            found = await openai.models(endpoint)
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
        stream = anthropic.chat(endpoint, model, system, messages, tools)
    elif family == "gemini":
        stream = gemini.chat(endpoint, model, system, messages, tools)
    elif family == "voyage":
        raise ProviderError("not_supported")
    else:
        stream = openai.chat(endpoint, model, system, messages, tools)
    try:
        async for event in stream:
            yield event
    except httpx.TimeoutException as exc:
        raise ProviderError("timeout") from exc
    except httpx.HTTPError as exc:
        raise ProviderError("unreachable") from exc
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        # Values of another shape than the API of the provider gives (#923).
        logger.warning("ai: malformed answer of %s", endpoint.provider, exc_info=exc)
        raise ProviderError("bad_answer") from exc


async def generate_image(
    endpoint: Endpoint, model: str, prompt: str, shape: Shape = "square"
) -> GeneratedImage:
    """One image from a prompt: PNG, JPEG or WebP bytes."""
    family = endpoint.preset.family
    try:
        if family == "gemini":
            return await gemini.image(endpoint, model, prompt, shape)
        if family == "openai" or endpoint.provider == "custom":
            return await openai.image(endpoint, model, prompt, shape)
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
            found = await gemini.embed(endpoint, model, texts, purpose)
        elif family == "voyage":
            found = await voyage.embed(endpoint, model, texts, purpose)
        elif family in ("openai", "openai_compatible") and endpoint.provider != "deepseek":
            found = await openai.embed(endpoint, model, texts)
        else:
            raise ProviderError("not_supported")
    except httpx.TimeoutException as exc:
        raise ProviderError("timeout") from exc
    except httpx.HTTPError as exc:
        raise ProviderError("unreachable") from exc
    if len({len(v) for v in found.vectors}) > 1:
        raise ProviderError("bad_answer")
    return found


__all__ = [
    "MAX_ANSWER",
    "MAX_EVENT",
    "MAX_IMAGE",
    "PRESETS",
    "PROVIDERS",
    "Calls",
    "Delta",
    "Done",
    "Embedded",
    "Endpoint",
    "GeneratedImage",
    "Message",
    "ModelInfo",
    "Preset",
    "Provider",
    "ProviderError",
    "Purpose",
    "Role",
    "Shape",
    "StreamEvent",
    "ToolCall",
    "ToolSpec",
    "Usage",
    "arguments_of",
    "chat_capable",
    "check_status",
    "decode_image",
    "embed",
    "embedding_capable",
    "estimate_tokens",
    "estimated_usage",
    "generate_image",
    "image_capable",
    "image_type",
    "int_of",
    "json_object",
    "list_models",
    "post_json",
    "read_body",
    "read_lines",
    "request_json",
    "sse_events",
    "stream_chat",
    "vector_of",
]
