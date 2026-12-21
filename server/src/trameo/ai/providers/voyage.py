"""Voyage: embeddings only (ADR 0033)."""

from typing import Final

from trameo.ai.providers.base import (
    Embedded,
    Endpoint,
    ModelInfo,
    ProviderError,
    Purpose,
    Usage,
    estimated_usage,
    int_of,
    request_json,
    vector_of,
)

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


def _headers(endpoint: Endpoint) -> dict[str, str]:
    return {"Authorization": f"Bearer {endpoint.secret or ''}"}


async def embed(endpoint: Endpoint, model: str, texts: list[str], purpose: Purpose) -> Embedded:
    payload = await request_json(
        endpoint,
        "POST",
        f"{endpoint.base_url}/embeddings",
        json={"model": model, "input": texts, "input_type": purpose},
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
    tokens = int_of(counts.get("total_tokens")) if isinstance(counts, dict) else 0
    return Embedded(vectors, Usage(tokens, 0) if tokens else estimated_usage(texts))


async def models(endpoint: Endpoint) -> list[ModelInfo]:
    await embed(endpoint, _VOYAGE_PROBE, ["ping"], "query")
    return [
        ModelInfo(model_id, model_id, context, chat=False, embedding=True)
        for model_id, context in VOYAGE_MODELS
    ]
