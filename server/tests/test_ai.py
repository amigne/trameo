"""AI providers and chatbot (ADR 0032, #77): encryption of the keys, the guard on custom
endpoints, the provider adapters, the prompts and the API (keys at three levels, settings,
chat, history, usage), writing, editing and images (#78-#80)."""

import asyncio
import base64
import ipaddress
import json
import os
import struct
import zlib
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc
from pydantic import ValidationError
from sqlalchemy import text

from tests.conftest import Account, MakeAccount
from tests.test_import import _wait, zip_bytes
from trameo.ai import (
    AiService,
    AiSettings,
    BlockedAddress,
    ContextPage,
    Delta,
    Done,
    InvalidUrl,
    KeyBox,
    Message,
    ProviderError,
    Unreadable,
    check_url,
    fit_history,
    fit_pages,
    fit_turns,
    providers,
    system_prompt,
)
from trameo.ai.providers import (
    Endpoint,
    ModelInfo,
    generate_image,
    image_capable,
    list_models,
    stream_chat,
)
from trameo.ai.service import period_bounds
from trameo.api.v1.ai import RESERVED_TOKENS, InFlight, Slot, in_flight
from trameo.core.config import Settings
from trameo.core.crypto import (
    Sealed,
    generate_master_key,
    hint,
    master_id,
    parse_master_key,
)
from trameo.core.network import AddressPolicy, GuardedTransport, client_for, public
from trameo.documents.tree import NewItem, add_items
from trameo.workspaces.service import root_doc_id

KEY = "sk-test-0123456789abcd"

# --- Encryption ---------------------------------------------------------------------------


def test_keys_are_sealed_to_their_row() -> None:
    box = KeyBox(os.urandom(32))
    sealed = box.seal(KEY, "row-1")
    assert KEY.encode() not in sealed.data
    assert box.open(sealed, "row-1") == KEY
    with pytest.raises(Unreadable):
        box.open(sealed, "row-2")
    with pytest.raises(Unreadable):
        box.open(Sealed(sealed.master_id, sealed.data[:-1] + bytes([sealed.data[-1] ^ 1])), "row-1")


def test_previous_master_key_still_reads() -> None:
    old, new = os.urandom(32), os.urandom(32)
    sealed = KeyBox(old).seal(KEY, "row")
    rotated = KeyBox(new, old)
    assert rotated.open(sealed, "row") == KEY
    assert rotated.seal(KEY, "row").master_id == master_id(new)
    with pytest.raises(Unreadable):
        KeyBox(new).open(sealed, "row")


def test_master_key_must_be_32_bytes() -> None:
    assert KeyBox.from_settings(None) is None
    assert KeyBox.from_settings("  ") is None
    with pytest.raises(ValueError, match="32 bytes"):
        parse_master_key("c2hvcnQ=")
    with pytest.raises(ValueError, match="base64"):
        parse_master_key("not base64 !")


def test_master_key_former_names_stop_the_start(monkeypatch: pytest.MonkeyPatch) -> None:
    """`TRAMEO_AI_KEY` (until 0.1.1) is no longer read since 0.3.5 (#558): still set, it
    stops the start with what to rename, rather than leave the secrets unreadable."""
    for name in ("SECRETS_KEY", "SECRETS_KEY_PREVIOUS", "AI_KEY", "AI_KEY_PREVIOUS"):
        monkeypatch.delenv(f"TRAMEO_{name}", raising=False)
    old, new = generate_master_key(), generate_master_key()
    monkeypatch.setenv("TRAMEO_SECRETS_KEY", new)
    monkeypatch.setenv("TRAMEO_SECRETS_KEY_PREVIOUS", old)
    current = Settings(_env_file=None)  # type: ignore[call-arg]
    assert (current.master_key, current.master_key_previous) == (new, old)
    monkeypatch.setenv("TRAMEO_AI_KEY", old)
    with pytest.raises(ValidationError, match="rename TRAMEO_AI_KEY to TRAMEO_SECRETS_KEY"):
        Settings(_env_file=None)  # type: ignore[call-arg]
    monkeypatch.delenv("TRAMEO_AI_KEY")
    monkeypatch.setenv("TRAMEO_AI_KEY_PREVIOUS", old)
    with pytest.raises(ValidationError, match="TRAMEO_AI_KEY_PREVIOUS to TRAMEO_SECRETS_KEY_PREV"):
        Settings(_env_file=None)  # type: ignore[call-arg]
    # Empty, as docker-compose.yml wrote them until 0.3.5: ignored.
    monkeypatch.setenv("TRAMEO_AI_KEY_PREVIOUS", "")
    monkeypatch.setenv("TRAMEO_AI_KEY", " ")
    assert Settings(_env_file=None).master_key == new  # type: ignore[call-arg]


def test_secrets_key_commands(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from trameo import cli

    monkeypatch.setattr(cli, "configure_logging", lambda level: None)
    cli.main(["generate-secrets-key"])
    out, err = capsys.readouterr()
    assert parse_master_key(out.strip())
    assert not err
    with pytest.raises(SystemExit):
        cli.main(["generate-ai-key"])


def test_hint_shows_the_end_of_long_keys_only() -> None:
    assert hint(KEY) == "abcd"
    assert hint("short") == ""


# --- Network guard ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("8.8.8.8", True),
        ("2001:4860:4860::8888", True),
        ("127.0.0.1", False),
        ("10.1.2.3", False),
        ("192.168.1.1", False),
        ("169.254.169.254", False),
        ("100.64.0.9", False),
        ("::1", False),
        ("fd00::1", False),
        ("::ffff:127.0.0.1", False),
        ("224.0.0.1", False),
        # #471: IPv4 addresses carried by IPv6 ones, and site-local addresses.
        ("64:ff9b::a9fe:a9fe", False),
        ("64:ff9b::7f00:1", False),
        ("64:ff9b:1::a00:1", False),
        ("::169.254.169.254", False),
        ("::127.0.0.1", False),
        ("fec0::1", False),
        ("64:ff9b::808:808", True),
        ("::", False),
        # #546: SIIT (RFC 2765), 6to4, Teredo, NAT64 for local use (RFC 8215).
        ("::ffff:0:7f00:1", False),
        ("::ffff:0:a9fe:a9fe", False),
        ("::ffff:0:808:808", True),
        ("2002:a00:1::1", False),
        ("2002:a9fe:a9fe::1", False),
        ("2002:808:808::1", True),
        ("2001:0:4136:e378:8000:63bf:3fff:fdd2", False),
        ("64:ff9b:1::808:808", False),
        ("64:ff9b:1:808:8:800::", False),
    ],
)
def test_public_addresses(address: str, expected: bool) -> None:
    assert public(ipaddress.ip_address(address)) is expected


def test_allowed_networks_and_hosts() -> None:
    policy = AddressPolicy.restricted(["192.168.10.0/24", "ollama.lan", ""])
    assert policy.allows(ipaddress.ip_address("192.168.10.5"))
    assert not policy.allows(ipaddress.ip_address("192.168.11.5"))
    # The same network through its IPv6 forms (#546).
    for form in (
        "::ffff:192.168.10.5",
        "::ffff:0:c0a8:a05",
        "2002:c0a8:a05::1",
        "64:ff9b::c0a8:a05",
    ):
        assert policy.allows(ipaddress.ip_address(form)), form
    assert not policy.allows(ipaddress.ip_address("2002:c0a8:b05::1"))
    assert AddressPolicy.restricted(["fd00::/8"]).allows(ipaddress.ip_address("fd00::1"))
    assert policy.host_allowed("Ollama.LAN.")
    assert not policy.host_allowed("other.lan")


def test_urls_are_checked() -> None:
    assert check_url(" https://llm.example.com/v1/ ") == "https://llm.example.com/v1"
    for bad in ("ftp://x", "https://user:pw@x", "https://x/?a=1", "javascript:alert(1)", "x"):
        with pytest.raises(InvalidUrl):
            check_url(bad)


async def test_guarded_transport_refuses_the_local_network() -> None:
    async with client_for(AddressPolicy.restricted([])) as client:
        assert isinstance(client._transport, GuardedTransport)
        for url in ("http://127.0.0.1:9/v1/models", "http://localhost:9/", "http://[::1]:9/"):
            with pytest.raises(BlockedAddress):
                await client.get(url)


async def test_allowed_network_reaches_the_local_network() -> None:
    async with client_for(AddressPolicy.restricted(["127.0.0.0/8"])) as client:
        # Allowed, so the connection is attempted: nothing listens on port 9.
        with pytest.raises(httpx.ConnectError):
            await client.get("http://127.0.0.1:9/")


async def test_a_local_policy_reaches_only_the_local_network() -> None:
    """A request for a local model (#682) reaches a local address, checked at connection, and
    refuses a public one — even if the host resolved to a local address when it was checked."""
    async with client_for(AddressPolicy(open=True).local()) as client:
        assert isinstance(client._transport, GuardedTransport)
        with pytest.raises(BlockedAddress):
            await client.get("http://8.8.8.8:9/")
        # A local address is reached: nothing listens on port 9.
        with pytest.raises(httpx.ConnectError):
            await client.get("http://127.0.0.1:9/")


@pytest.mark.parametrize(
    ("allowed", "reached"),
    [([], False), (["10.0.0.0/8"], False), (["127.0.0.0/8"], True), (["localhost"], True)],
)
async def test_a_local_request_stays_within_the_networks_allowed(
    allowed: list[str], reached: bool
) -> None:
    async with client_for(AddressPolicy.restricted(allowed).local()) as client:
        with pytest.raises(httpx.ConnectError if reached else BlockedAddress):
            await client.get(f"http://{'localhost' if 'localhost' in allowed else '127.0.0.1'}:9/")
    # A host trusted by its name leads nowhere else than to the local network.
    async with client_for(AddressPolicy.restricted(["8.8.8.8"]).local()) as client:
        with pytest.raises(BlockedAddress):
            await client.get("http://8.8.8.8:9/")


# --- Providers ----------------------------------------------------------------------------


def _sse(*events: tuple[str | None, Any]) -> bytes:
    out = []
    for name, data in events:
        head = f"event: {name}\n" if name else ""
        body = data if isinstance(data, str) else json.dumps(data)
        out.append(f"{head}data: {body}\n\n")
    return "".join(out).encode()


async def _collect(endpoint: Endpoint, model: str = "m") -> tuple[str, Any]:
    text_parts: list[str] = []
    usage = None
    async for event in stream_chat(endpoint, model, "system", [Message("user", "hello")]):
        if isinstance(event, Delta):
            text_parts.append(event.text)
        else:
            assert isinstance(event, Done)
            usage = event.usage
    return "".join(text_parts), usage


def _endpoint(provider: Any, handler: Any, base: str = "https://api.test") -> Endpoint:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return Endpoint(provider, base, KEY, client)


@pytest.mark.parametrize(
    "delta",
    [
        "text",
        {"tool_calls": 3},
        {"tool_calls": [{"index": 0, "function": ["search"]}]},
        {"tool_calls": [{"index": 0, "function": "search"}]},
    ],
)
async def test_a_malformed_answer_is_a_bad_answer(delta: Any) -> None:
    answer = _sse((None, {"choices": [{"delta": delta}]}), (None, "[DONE]"))
    endpoint = _endpoint("custom", lambda _: httpx.Response(200, content=answer))
    with pytest.raises(ProviderError) as caught:
        await _collect(endpoint)
    assert caught.value.reason == "bad_answer"


async def test_anthropic_stream_and_models() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "GET":
            return httpx.Response(
                200,
                json={"data": [{"id": "claude-x", "display_name": "Claude X"}]},
            )
        body = _sse(
            (
                "message_start",
                {"type": "message_start", "message": {"usage": {"input_tokens": 12}}},
            ),
            (
                "content_block_delta",
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Bon"}},
            ),
            (
                "content_block_delta",
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "jour"}},
            ),
            ("message_delta", {"type": "message_delta", "usage": {"output_tokens": 3}}),
            ("message_stop", {"type": "message_stop"}),
        )
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    endpoint = _endpoint("anthropic", handler)
    [model] = await list_models(endpoint)
    assert (model.id, model.label, model.context) == ("claude-x", "Claude X", 200_000)
    answer, usage = await _collect(endpoint)
    assert answer == "Bonjour"
    assert (usage.input_tokens, usage.output_tokens, usage.estimated) == (12, 3, False)
    sent = json.loads(seen[-1].content)
    assert sent["system"] == "system"
    assert sent["messages"] == [{"role": "user", "content": "hello"}]
    assert seen[-1].headers["x-api-key"] == KEY


async def test_openai_compatible_stream_estimates_missing_usage() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "GET":
            return httpx.Response(
                200,
                json={"data": [{"id": "mistral-large"}, {"id": "mistral-embed"}]},
            )
        body = _sse(
            (None, {"choices": [{"delta": {"content": "Hel"}}]}),
            (None, {"choices": [{"delta": {"content": "lo"}}]}),
            (None, "[DONE]"),
        )
        return httpx.Response(200, content=body)

    endpoint = _endpoint("mistral", handler, "https://api.mistral.ai/v1")
    models = await list_models(endpoint)
    assert [(m.id, m.chat) for m in models] == [("mistral-embed", False), ("mistral-large", True)]
    answer, usage = await _collect(endpoint)
    assert answer == "Hello"
    assert usage.estimated
    assert usage.output_tokens == 1
    sent = json.loads(seen[-1].content)
    # Mistral does not get the option it may refuse.
    assert "stream_options" not in sent
    assert sent["messages"][0] == {"role": "system", "content": "system"}
    assert seen[-1].headers["authorization"] == f"Bearer {KEY}"


async def test_openai_usage_and_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(401, text="<html>internal page</html>")
        body = _sse(
            (None, {"choices": [{"delta": {"content": "ok"}}]}),
            (None, {"choices": [], "usage": {"prompt_tokens": 7, "completion_tokens": 1}}),
            (None, "[DONE]"),
        )
        return httpx.Response(200, content=body)

    endpoint = _endpoint("openai", handler, "https://api.openai.com/v1")
    with pytest.raises(ProviderError) as refused:
        await list_models(endpoint)
    assert refused.value.reason == "key_refused"
    assert "internal" not in str(refused.value)
    answer, usage = await _collect(endpoint)
    assert answer == "ok"
    assert (usage.input_tokens, usage.output_tokens, usage.estimated) == (7, 1, False)


async def test_gemini_stream_and_models() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-x",
                            "displayName": "Gemini X",
                            "inputTokenLimit": 32_000,
                            "supportedGenerationMethods": ["generateContent"],
                        },
                        {
                            "name": "models/text-embedding",
                            "supportedGenerationMethods": ["embedContent"],
                        },
                    ]
                },
            )
        body = _sse(
            (None, {"candidates": [{"content": {"parts": [{"text": "Sa"}]}}]}),
            (
                None,
                {
                    "candidates": [{"content": {"parts": [{"text": "lut"}]}}],
                    "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 2},
                },
            ),
        )
        return httpx.Response(200, content=body)

    endpoint = _endpoint("gemini", handler)
    models = await list_models(endpoint)
    assert [(m.id, m.context, m.chat) for m in models] == [
        ("gemini-x", 32_000, True),
        ("text-embedding", 1_000_000, False),
    ]
    answer, usage = await _collect(endpoint, "gemini-x")
    assert answer == "Salut"
    assert (usage.input_tokens, usage.output_tokens) == (5, 2)
    assert seen[-1].url.path == "/v1beta/models/gemini-x:streamGenerateContent"
    assert seen[-1].headers["x-goog-api-key"] == KEY


# --- Prompts ------------------------------------------------------------------------------


def test_pages_are_cut_to_fit() -> None:
    pages = [ContextPage(uuid4(), f"P{i}", "x" * 3000) for i in range(3)]
    context = fit_pages(pages, context_tokens=3000)  # 6000 characters for the pages
    assert [p.title for p in context.pages] == ["P0", "P1"]
    assert context.truncated
    assert fit_pages(pages[:1], 100_000).truncated is False


def test_history_alternates_and_ends_with_the_question() -> None:
    history = [
        Message("assistant", "orphan answer"),
        Message("user", "q1"),
        Message("assistant", ""),
        Message("user", "q2"),
        Message("assistant", "a2"),
    ]
    messages = fit_history(history, "q3", 100_000)
    assert [(m.role, m.content) for m in messages] == [
        ("user", "q1\n\nq2"),
        ("assistant", "a2"),
        ("user", "q3"),
    ]


def test_turns_keep_the_first_request_and_the_last_proposal() -> None:
    assert fit_turns("ask", [], 1000) == [Message("user", "ask")]
    long = "x" * 4000  # 1000 tokens, more than the history's share of 1000 tokens
    turns = [(long, "r1"), ("p2", "r2"), ("p3", "r3"), (long, "r4")]
    messages = fit_turns("ask", turns, 1000)
    # The oldest proposal no longer fits: the exchange goes on from the next one, and the
    # last proposal is kept whatever its size.
    assert [(m.role, m.content) for m in messages] == [
        ("user", "ask"),
        ("assistant", "p2"),
        ("user", "r2"),
        ("assistant", "p3"),
        ("user", "r3"),
        ("assistant", long),
        ("user", "r4"),
    ]


def test_system_prompt_names_the_language_and_the_pages() -> None:
    page = ContextPage(uuid4(), 'Plan "B"', "# Plan\n\nText")
    prompt = system_prompt("fr", fit_pages([page], 10_000), "Équipe")
    assert "Answer in French" in prompt
    assert 'title="Plan &quot;B&quot;"' in prompt
    assert "Équipe" in prompt
    assert "No page is shared" in system_prompt("en", fit_pages([], 10), "W")


def test_settings_ignore_bad_values() -> None:
    settings = AiSettings.of(
        {
            "order": ["global", "personal", "workspace"],
            "retention_months": -1,
            "allowed_models": {"openai": ["gpt-x"], "unknown": ["y"]},
            "default_models": {"chat": "openai:gpt-x", "video": "z"},
        }
    )
    assert settings.order == ("global", "personal", "workspace")
    assert settings.retention_months == 12
    assert settings.allowed_models == {"openai": ("gpt-x",)}
    assert settings.default_models == {"chat": "openai:gpt-x"}
    assert settings.model_allowed("openai", "gpt-x")
    assert not settings.model_allowed("openai", "gpt-y")
    assert settings.model_allowed("anthropic", "anything")
    assert AiSettings.of({"order": ["global", "global", "personal"]}).order[0] == "personal"


# --- API ----------------------------------------------------------------------------------


def png(width: int = 2, height: int = 1) -> bytes:
    """A valid PNG, grey."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    rows = b"".join(b"\x00" + b"\x80" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


PNG_B64 = base64.b64encode(png()).decode()


def test_image_models_are_told_by_their_name() -> None:
    assert image_capable("openai", "gpt-image-1")
    assert image_capable("openai", "dall-e-3")
    assert not image_capable("openai", "gpt-4o")
    assert image_capable("gemini", "imagen-4.0-generate-001")
    assert image_capable("gemini", "gemini-2.5-flash-image")
    assert not image_capable("gemini", "gemini-2.5-pro")
    assert image_capable("custom", "flux-schnell")
    assert not image_capable("anthropic", "claude-image")
    assert not image_capable("mistral", "pixtral-image")
    # A list stored before images: told from the name; a stored value wins.
    old = ModelInfo.of({"id": "dall-e-3", "context": 1}, "openai")
    assert old is not None
    assert old.image
    stored = ModelInfo.of({"id": "dall-e-3", "image": False}, "openai")
    assert stored is not None
    assert not stored.image


async def test_self_hosted_image_models_do_not_chat() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"id": "flux-schnell"}, {"id": "qwen3:8b"}]})

    models = {m.id: m for m in await list_models(_endpoint("custom", handler))}
    assert (models["flux-schnell"].chat, models["flux-schnell"].image) == (False, True)
    assert (models["qwen3:8b"].chat, models["qwen3:8b"].image) == (True, False)


async def test_openai_images() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/images/generations"
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "data": [{"b64_json": PNG_B64}],
                "usage": {"input_tokens": 9, "output_tokens": 4},
            },
        )

    endpoint = _endpoint("openai", handler, "https://api.test/v1")
    image = await generate_image(endpoint, "gpt-image-1", "A tram", "landscape")
    assert image.media_type == "image/png"
    assert image.data == png()
    assert (image.usage.input_tokens, image.usage.output_tokens, image.usage.images) == (9, 4, 1)
    # The GPT image models refuse `response_format`; DALL-E needs it, with its own sizes.
    assert seen[0]["size"] == "1536x1024"
    assert "response_format" not in seen[0]
    await generate_image(endpoint, "dall-e-3", "A tram", "portrait")
    assert seen[1]["size"] == "1024x1792"
    assert seen[1]["response_format"] == "b64_json"
    # A cover (#650): the widest size of each model.
    await generate_image(endpoint, "gpt-image-1", "A tram", "cover")
    assert seen[2]["size"] == "1536x1024"
    await generate_image(endpoint, "dall-e-3", "A tram", "cover")
    assert seen[3]["size"] == "1792x1024"


async def test_bad_images_are_refused() -> None:
    answers = iter(
        [
            {"data": [{"b64_json": base64.b64encode(b"<html>not an image</html>").decode()}]},
            {"data": [{"url": "https://cdn.test/image.png"}]},
            {"data": [{"b64_json": "%%%"}]},
        ]
    )
    endpoint = _endpoint(
        "openai", lambda _: httpx.Response(200, json=next(answers)), "https://api.test/v1"
    )
    for _ in range(3):
        with pytest.raises(ProviderError) as caught:
            await generate_image(endpoint, "gpt-image-1", "A tram")
        assert caught.value.reason == "bad_answer"
    anthropic = _endpoint("anthropic", lambda _: httpx.Response(500))
    with pytest.raises(ProviderError) as refused:
        await generate_image(anthropic, "claude", "A tram")
    assert refused.value.reason == "not_supported"


class _Endless:
    """A body that never ends, counting the chunks read from it."""

    def __init__(self, chunk: bytes) -> None:
        self.chunk = chunk
        self.sent = 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        while True:
            self.sent += 1
            yield self.chunk


async def test_oversized_answers_are_cut_short(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(providers.base, "MAX_IMAGE", 1024)
    monkeypatch.setattr(providers.base, "MAX_ANSWER", 1024)
    endless = _Endless(b'{"data": "' + b"A" * 256)
    endpoint = _endpoint(
        "openai", lambda _: httpx.Response(200, content=endless), "https://api.test/v1"
    )
    with pytest.raises(ProviderError) as caught:
        await generate_image(endpoint, "gpt-image-1", "A tram")
    assert caught.value.reason == "provider_response_too_large"
    # Reading stops at the limit (2 KiB for an image answer): about 8 chunks of 266 bytes.
    assert endless.sent <= 10
    endless.sent = 0
    with pytest.raises(ProviderError) as listed:
        await list_models(endpoint)
    assert listed.value.reason == "provider_response_too_large"
    assert endless.sent <= 5
    # A length announced as too large is refused before reading.
    announced = _Endless(b"{}")
    told = _endpoint(
        "openai",
        lambda _: httpx.Response(200, content=announced, headers={"content-length": "9999"}),
        "https://api.test/v1",
    )
    with pytest.raises(ProviderError) as refused:
        await list_models(told)
    assert refused.value.reason == "provider_response_too_large"
    assert announced.sent == 0


async def test_endless_stream_line_is_cut_short(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(providers.base, "MAX_EVENT", 1024)
    endless = _Endless(b"data: " + b"A" * 256)
    endpoint = _endpoint("openai", lambda _: httpx.Response(200, content=endless))
    with pytest.raises(ProviderError) as caught:
        await _collect(endpoint)
    assert caught.value.reason == "provider_response_too_large"
    assert endless.sent <= 10
    # Many data lines of one event count together.
    many = _Endless(b"data: " + b"A" * 250 + b"\n")
    lines = _endpoint("openai", lambda _: httpx.Response(200, content=many))
    with pytest.raises(ProviderError) as joined:
        await _collect(lines)
    assert joined.value.reason == "provider_response_too_large"
    assert many.sent <= 10


async def test_stream_lines_split_between_chunks() -> None:
    body = _sse(
        (None, {"choices": [{"delta": {"content": "Hel"}}]}),
        (None, {"choices": [{"delta": {"content": "lo"}}]}),
        (None, "[DONE]"),
    ).replace(b"\n", b"\r\n")

    async def chunks() -> AsyncIterator[bytes]:
        for start in range(0, len(body), 7):
            yield body[start : start + 7]

    endpoint = _endpoint("openai", lambda _: httpx.Response(200, content=chunks()))
    answer, _ = await _collect(endpoint)
    assert answer == "Hello"


async def test_gemini_images() -> None:
    seen: list[tuple[str, dict[str, Any]]] = []
    refusal = {"candidates": [{"content": {"parts": [{"text": "I cannot draw that."}]}}]}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append((request.url.path, body))
        if request.url.path.endswith(":predict"):
            return httpx.Response(
                200, json={"predictions": [{"bytesBase64Encoded": PNG_B64, "mimeType": "x"}]}
            )
        if "refuse" in body["contents"][0]["parts"][0]["text"]:
            return httpx.Response(200, json=refusal)
        parts = [{"text": "Here it is"}, {"inlineData": {"mimeType": "image/png", "data": PNG_B64}}]
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": parts}}],
                "usageMetadata": {"promptTokenCount": 7, "candidatesTokenCount": 1290},
            },
        )

    endpoint = _endpoint("gemini", handler)
    imagen = await generate_image(endpoint, "imagen-4.0-generate-001", "A tram", "landscape")
    assert imagen.media_type == "image/png"
    assert seen[0][0] == "/v1beta/models/imagen-4.0-generate-001:predict"
    assert seen[0][1]["parameters"]["aspectRatio"] == "4:3"
    flash = await generate_image(endpoint, "gemini-2.5-flash-image", "A tram")
    assert flash.usage.output_tokens == 1290
    assert flash.usage.images == 1
    # Square: no image options, which older models refuse.
    assert "imageConfig" not in seen[1][1]["generationConfig"]
    with pytest.raises(ProviderError) as refused:
        await generate_image(endpoint, "gemini-2.5-flash-image", "refuse this", "portrait")
    assert refused.value.reason == "no_image"
    assert seen[2][1]["generationConfig"]["imageConfig"] == {"aspectRatio": "2:3"}
    # A cover (#650): the widest ratio of each model.
    await generate_image(endpoint, "imagen-4.0-generate-001", "A tram", "cover")
    assert seen[3][1]["parameters"]["aspectRatio"] == "16:9"
    await generate_image(endpoint, "gemini-2.5-flash-image", "A tram", "cover")
    assert seen[4][1]["generationConfig"]["imageConfig"] == {"aspectRatio": "21:9"}


@dataclass
class FakeProvider:
    """An OpenAI-compatible provider answering every key, recording the chat requests."""

    answer: list[str] = field(default_factory=lambda: ["Voici ", "la réponse."])
    chats: list[dict[str, Any]] = field(default_factory=list)
    fail_models: bool = False
    fail_chat: int | None = None
    # Models that generate images, listed after the chat models.
    image_models: list[str] = field(default_factory=list)
    images: list[dict[str, Any]] = field(default_factory=list)
    # The usage each chat reports; the default is 40 input and 4 output tokens.
    usage: dict[str, Any] | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            if self.fail_models:
                return httpx.Response(401)
            names = ["model-a", "model-b", *self.image_models]
            return httpx.Response(200, json={"data": [{"id": name} for name in names]})
        if request.url.path.endswith("/images/generations"):
            self.images.append(json.loads(request.content))
            return httpx.Response(200, json={"data": [{"b64_json": PNG_B64}]})
        self.chats.append({"url": str(request.url), "body": json.loads(request.content)})
        if self.fail_chat is not None:
            return httpx.Response(self.fail_chat)
        events = [(None, {"choices": [{"delta": {"content": part}}]}) for part in self.answer]
        counts = self.usage or {"prompt_tokens": 40, "completion_tokens": 4}
        events.append((None, {"choices": [], "usage": counts}))
        events.append((None, "[DONE]"))
        return httpx.Response(200, content=_sse(*events))


@pytest.fixture
async def fake(app: FastAPI) -> AsyncIterator[FakeProvider]:
    services = app.state.services
    previous = services.ai
    provider = FakeProvider()
    services.ai = AiService(services.engine, KeyBox(os.urandom(32)), httpx.MockTransport(provider))
    yield provider
    services.ai = previous
    async with services.engine.begin() as conn:
        await conn.execute(text("DELETE FROM ai_keys"))
        await conn.execute(text("DELETE FROM ai_settings"))
        await conn.execute(text("DELETE FROM ai_workspace_settings"))


async def _add(client: httpx.AsyncClient, account: Account, **body: Any) -> httpx.Response:
    payload = {"provider": "openai", "secret": KEY, "level": "personal", **body}
    return await client.post("/api/v1/ai/keys", headers=account.headers, json=payload)


async def _team(client: httpx.AsyncClient, owner: Account) -> tuple[str, list[UUID]]:
    """A shared workspace with a page and its child page, imported from Markdown."""
    created = await client.post("/api/v1/workspaces", headers=owner.headers, json={"name": "Team"})
    workspace = created.json()["id"]
    imported = await client.post(
        f"/api/v1/workspaces/{workspace}/imports?source=markdown",
        headers=owner.headers,
        content=zip_bytes(
            {
                "Notes/Projet.md": "Le budget est de **42** francs.",
                "Notes/Projet/Tâche.md": "Une tâche secrète.",
                "Notes/Autre.md": "Sans rapport.",
            }
        ),
    )
    assert (await _wait(client, owner, imported.json()["id"]))["status"] == "done"
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    pages = {p.title: p.id for p in await services.documents.list_pages(UUID(workspace))}
    return workspace, [pages["Projet"], pages["Tâche"], pages["Autre"]]


async def _chat(client: httpx.AsyncClient, account: Account, **body: Any) -> list[tuple[str, Any]]:
    response = await client.post("/api/v1/ai/chat", headers=account.headers, json=body)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    events = []
    for block in response.text.strip().split("\n\n"):
        name, data = block.split("\n", 1)
        events.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return events


@pytest.mark.db
async def test_ai_unavailable_without_master_key(client: httpx.AsyncClient, alice: Account) -> None:
    meta = await client.get("/api/v1/ai", headers=alice.headers)
    assert meta.json()["available"] is False
    assert {p["id"] for p in meta.json()["providers"]} == {
        "anthropic",
        "openai",
        "gemini",
        "mistral",
        "deepseek",
        "voyage",
        "custom",
    }
    refused = await _add(client, alice)
    assert refused.status_code == 409
    assert refused.json()["code"] == "ai_unavailable"
    status = await client.get(
        "/api/v1/ai/chat", headers=alice.headers, params={"workspace_id": alice.workspace_id}
    )
    assert status.json() == {
        "available": False,
        "reason": "no_master_key",
        "keys": [],
        "pages": [],
        "semantic": False,
        "template": None,
    }


@pytest.mark.db
async def test_personal_key_is_never_shown_and_only_to_its_owner(
    client: httpx.AsyncClient, fake: FakeProvider, alice: Account, make_account: MakeAccount
) -> None:
    bob = await make_account()
    added = await _add(client, alice, label="Mine", default_model="model-b")
    assert added.status_code == 201, added.text
    key = added.json()
    assert KEY not in added.text
    assert key["hint"] == "abcd"
    assert key["default_model"] == "model-b"
    assert [m["id"] for m in key["models"]] == ["model-a", "model-b"]
    async with client._transport.app.state.services.engine.connect() as conn:  # type: ignore[attr-defined]
        stored = (await conn.execute(text("SELECT secret FROM ai_keys"))).scalar_one()
    assert KEY.encode() not in stored

    mine = await client.get("/api/v1/ai/keys?level=personal", headers=alice.headers)
    assert [k["id"] for k in mine.json()] == [key["id"]]
    assert (await client.get("/api/v1/ai/keys?level=personal", headers=bob.headers)).json() == []
    for method, url in (
        ("PATCH", f"/api/v1/ai/keys/{key['id']}"),
        ("DELETE", f"/api/v1/ai/keys/{key['id']}"),
        ("GET", f"/api/v1/ai/keys/{key['id']}/usage"),
    ):
        response = await client.request(method, url, headers=bob.headers, json={})
        assert response.status_code == 404, (method, url)
    # Not even an administrator sees it.
    admin_view = await client.get("/api/v1/ai/keys?level=global", headers=bob.headers)
    assert admin_view.status_code == 403

    renamed = await client.patch(
        f"/api/v1/ai/keys/{key['id']}", headers=alice.headers, json={"label": "Renamed"}
    )
    assert renamed.json()["label"] == "Renamed"
    assert renamed.json()["default_model"] == "model-b"
    bad_model = await client.patch(
        f"/api/v1/ai/keys/{key['id']}", headers=alice.headers, json={"default_model": "nope"}
    )
    assert bad_model.status_code == 422
    assert (
        await client.delete(f"/api/v1/ai/keys/{key['id']}", headers=alice.headers)
    ).status_code == 204


@pytest.mark.db
async def test_embedding_only_provider_is_for_instance_keys(
    client: httpx.AsyncClient, alice: Account, fake: FakeProvider
) -> None:
    meta = (await client.get("/api/v1/ai", headers=alice.headers)).json()
    voyage = next(p for p in meta["providers"] if p["id"] == "voyage")
    assert voyage["embedding_only"] is True
    refused = await _add(client, alice, provider="voyage")
    assert refused.status_code == 422
    assert refused.json()["code"] == "ai_embedding_only"


@pytest.mark.db
async def test_key_refused_by_the_provider_is_not_stored(
    client: httpx.AsyncClient, fake: FakeProvider, alice: Account
) -> None:
    fake.fail_models = True
    refused = await _add(client, alice)
    assert refused.status_code == 422
    assert refused.json()["code"] == "ai_provider_refused"
    assert refused.json()["params"] == {"reason": "key_refused"}
    assert (await client.get("/api/v1/ai/keys?level=personal", headers=alice.headers)).json() == []
    missing = await _add(client, alice, secret="")
    assert missing.json()["code"] == "ai_secret_required"


@pytest.mark.db
async def test_custom_endpoints(
    client: httpx.AsyncClient, fake: FakeProvider, alice: Account, admin: Account
) -> None:
    no_url = await _add(client, alice, provider="custom", secret=None)
    assert no_url.json()["code"] == "ai_url_required"
    bad = await _add(client, alice, provider="custom", base_url="ftp://x", secret=None)
    assert bad.json()["code"] == "ai_bad_url"
    added = await _add(
        client, alice, provider="custom", base_url="https://llm.example.com/v1/", secret=None
    )
    assert added.status_code == 201, added.text
    assert added.json()["base_url"] == "https://llm.example.com/v1"
    assert added.json()["has_secret"] is False

    # The administrator withdraws the right: the key stays but is no longer used.
    settings = (await client.get("/api/v1/admin/ai/settings", headers=admin.headers)).json()
    settings["people_custom_urls"] = False
    saved = await client.put("/api/v1/admin/ai/settings", headers=admin.headers, json=settings)
    assert saved.status_code == 200, saved.text
    [key] = (await client.get("/api/v1/ai/keys?level=personal", headers=alice.headers)).json()
    assert key["usable"] is False
    forbidden = await _add(
        client, alice, provider="custom", base_url="https://other.example.com", secret=None
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == "ai_custom_url_forbidden"
    status = await client.get(
        "/api/v1/ai/chat", headers=alice.headers, params={"workspace_id": alice.workspace_id}
    )
    assert status.json()["reason"] == "no_key"


@pytest.mark.db
async def test_custom_endpoint_on_the_local_network_is_refused(
    client: httpx.AsyncClient, app: FastAPI, alice: Account
) -> None:
    services = app.state.services
    previous = services.ai
    # The real network: the guard must refuse before any connection.
    services.ai = AiService(services.engine, KeyBox(os.urandom(32)))
    try:
        refused = await _add(
            client, alice, provider="custom", base_url="http://127.0.0.1:11434/v1", secret=None
        )
    finally:
        services.ai = previous
    assert refused.status_code == 422
    assert refused.json()["code"] == "ai_address_blocked"


@pytest.mark.db
async def test_chat_with_page_context_history_and_usage(
    client: httpx.AsyncClient, fake: FakeProvider, alice: Account, make_account: MakeAccount
) -> None:
    workspace, (projet, tache, autre) = await _team(client, alice)
    bob = await make_account(workspace, "viewer")
    await _add(client, alice, label="Mine")

    status = await client.get(
        "/api/v1/ai/chat",
        headers=alice.headers,
        params={"workspace_id": workspace, "page_id": str(projet)},
    )
    body = status.json()
    assert body["available"] is True
    assert [p["title"] for p in body["pages"]] == ["Projet", "Tâche"]
    [key] = body["keys"]
    assert key["level"] == "personal"
    assert key["model"] == "model-a"

    events = await _chat(
        client,
        alice,
        workspace_id=workspace,
        page_id=str(projet),
        message="Quel est le budget ?",
    )
    names = [name for name, _ in events]
    assert names[0] == "meta"
    assert names[-1] == "done"
    meta = events[0][1]
    assert [p["title"] for p in meta["pages"]] == ["Projet", "Tâche"]
    assert "".join(d["text"] for n, d in events if n == "delta") == "Voici la réponse."
    assert events[-1][1] == {"input_tokens": 40, "output_tokens": 4}
    sent = fake.chats[-1]["body"]
    system = sent["messages"][0]["content"]
    assert "42" in system
    assert "Une tâche secrète" in system
    assert "Sans rapport" not in system
    assert sent["messages"][1:] == [{"role": "user", "content": "Quel est le budget ?"}]

    # The conversation continues with its history.
    conversation = meta["conversation_id"]
    await _chat(
        client,
        alice,
        workspace_id=workspace,
        page_id=str(autre),
        conversation_id=conversation,
        message="Et ensuite ?",
    )
    sent = fake.chats[-1]["body"]
    assert [m["role"] for m in sent["messages"][1:]] == ["user", "assistant", "user"]
    assert "Sans rapport" in sent["messages"][0]["content"]

    listed = await client.get(
        "/api/v1/ai/conversations", headers=alice.headers, params={"workspace_id": workspace}
    )
    assert [c["title"] for c in listed.json()] == ["Quel est le budget ?"]
    detail = await client.get(f"/api/v1/ai/conversations/{conversation}", headers=alice.headers)
    messages = detail.json()["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant", "user", "assistant"]
    assert messages[0]["pages"] == [str(projet), str(tache)]
    # Nobody else reads it, nor continues it.
    assert (
        await client.get(f"/api/v1/ai/conversations/{conversation}", headers=bob.headers)
    ).status_code == 404
    assert (
        await client.get(
            "/api/v1/ai/conversations", headers=bob.headers, params={"workspace_id": workspace}
        )
    ).json() == []

    usage = await client.get("/api/v1/ai/usage", headers=alice.headers)
    [line] = usage.json()
    assert (line["requests"], line["input_tokens"], line["output_tokens"]) == (2, 80, 8)

    assert (
        await client.delete(f"/api/v1/ai/conversations/{conversation}", headers=alice.headers)
    ).status_code == 204
    assert (
        await client.get(f"/api/v1/ai/conversations/{conversation}", headers=alice.headers)
    ).status_code == 404


@pytest.mark.db
async def test_provider_error_is_kept_in_the_history(
    client: httpx.AsyncClient, fake: FakeProvider, alice: Account
) -> None:
    await _add(client, alice)
    fake.fail_chat = 429
    events = await _chat(client, alice, workspace_id=alice.workspace_id, message="Bonjour")
    assert events[-1] == ("error", {"reason": "rate_limited"})
    conversation = events[0][1]["conversation_id"]
    detail = await client.get(f"/api/v1/ai/conversations/{conversation}", headers=alice.headers)
    assert detail.json()["messages"][-1]["error"] == "rate_limited"


@pytest.mark.db
async def test_deleting_a_conversation_follows_the_token_workspaces(
    client: httpx.AsyncClient, fake: FakeProvider, alice: Account
) -> None:
    """A token limited to some workspaces cannot delete a conversation of another (#721)."""
    await _add(client, alice)
    events = await _chat(client, alice, workspace_id=alice.workspace_id, message="Bonjour")
    conversation = events[0][1]["conversation_id"]

    other = await client.post("/api/v1/workspaces", headers=alice.headers, json={"name": "Autre"})
    assert other.status_code == 201, other.text

    async def token(workspace_ids: list[str]) -> dict[str, str]:
        created = await client.post(
            "/api/v1/me/tokens",
            headers=alice.headers,
            json={"name": "Script", "access": "write", "workspace_ids": workspace_ids},
        )
        assert created.status_code == 201, created.text
        return {"Authorization": f"Bearer {created.json()['token']}"}

    # Limited to the other workspace: the conversation is out of reach and still there.
    elsewhere = await token([other.json()["id"]])
    refused = await client.delete(f"/api/v1/ai/conversations/{conversation}", headers=elsewhere)
    assert refused.status_code == 404, refused.text
    assert (
        await client.get(f"/api/v1/ai/conversations/{conversation}", headers=alice.headers)
    ).status_code == 200

    # Covering the conversation's workspace, it deletes it.
    here = await token([alice.workspace_id])
    assert (
        await client.delete(f"/api/v1/ai/conversations/{conversation}", headers=here)
    ).status_code == 204


@pytest.mark.db
async def test_workspace_key_levels_roles_and_order(
    client: httpx.AsyncClient,
    fake: FakeProvider,
    alice: Account,
    admin: Account,
    make_account: MakeAccount,
) -> None:
    workspace, (projet, _, _) = await _team(client, alice)
    editor = await make_account(workspace, "editor")
    viewer = await make_account(workspace, "viewer")

    # Only an owner adds a workspace key, and only they see it.
    refused = await _add(client, editor, level="workspace", workspace_id=workspace)
    assert refused.status_code == 403
    team_key = await _add(client, alice, level="workspace", workspace_id=workspace, label="Team")
    assert team_key.status_code == 201
    assert team_key.json()["roles"] == ["owner", "editor"]
    listed = await client.get(
        "/api/v1/ai/keys",
        headers=alice.headers,
        params={"level": "workspace", "workspace_id": workspace},
    )
    assert [k["label"] for k in listed.json()] == ["Team"]

    async def keys_of(account: Account) -> list[str]:
        response = await client.get(
            "/api/v1/ai/chat",
            headers=account.headers,
            params={"workspace_id": workspace, "page_id": str(projet)},
        )
        return [f"{k['level']}:{k['label']}" for k in response.json()["keys"]]

    assert await keys_of(editor) == ["workspace:Team"]
    assert await keys_of(viewer) == []

    # A global key for every role, and a personal key of the editor.
    global_key = await _add(
        client,
        admin,
        level="global",
        label="Instance",
        roles=["owner", "editor", "commenter", "viewer"],
    )
    assert global_key.status_code == 201
    assert (await _add(client, editor, label="Own")).status_code == 201
    assert await keys_of(viewer) == ["global:Instance"]
    assert await keys_of(editor) == ["personal:Own", "workspace:Team", "global:Instance"]

    # The administrator changes the order: those who added a key are told.
    settings = (await client.get("/api/v1/admin/ai/settings", headers=admin.headers)).json()
    settings["order"] = ["global", "workspace", "personal"]
    await client.put("/api/v1/admin/ai/settings", headers=admin.headers, json=settings)
    assert await keys_of(editor) == ["global:Instance", "workspace:Team", "personal:Own"]
    for account, told in ((alice, True), (editor, True), (viewer, False)):
        notes = (await client.get("/api/v1/notifications", headers=account.headers)).json()
        kinds = [n["event_type"] for n in notes["items"]]
        assert ("ai.key_order" in kinds) is told

    # The owner turns AI off in the workspace, for every level.
    off = await client.put(
        f"/api/v1/ai/workspaces/{workspace}/settings",
        headers=alice.headers,
        json={"disabled": True},
    )
    assert off.json() == {"disabled": True}
    assert (
        await client.put(
            f"/api/v1/ai/workspaces/{workspace}/settings",
            headers=editor.headers,
            json={"disabled": False},
        )
    ).status_code == 403
    status = await client.get(
        "/api/v1/ai/chat", headers=editor.headers, params={"workspace_id": workspace}
    )
    assert status.json()["reason"] == "workspace_disabled"
    chat = await client.post(
        "/api/v1/ai/chat",
        headers=editor.headers,
        json={"workspace_id": workspace, "message": "hi"},
    )
    assert chat.status_code == 409
    # Elsewhere, the editor's personal key still works.
    elsewhere = await client.get(
        "/api/v1/ai/chat", headers=editor.headers, params={"workspace_id": editor.workspace_id}
    )
    assert elsewhere.json()["available"] is True

    # Usage of the workspace key, per person, for its owner only.
    await client.put(
        f"/api/v1/ai/workspaces/{workspace}/settings",
        headers=alice.headers,
        json={"disabled": False},
    )
    await _chat(
        client,
        editor,
        workspace_id=workspace,
        key_id=team_key.json()["id"],
        message="hello",
    )
    usage = await client.get(
        f"/api/v1/ai/keys/{team_key.json()['id']}/usage", headers=alice.headers
    )
    assert [(u["user_id"], u["output_tokens"]) for u in usage.json()] == [(editor.user_id, 4)]
    assert (
        await client.get(f"/api/v1/ai/keys/{team_key.json()['id']}/usage", headers=editor.headers)
    ).status_code == 404

    # The administrator turns AI off for the instance.
    settings["enabled"] = False
    await client.put("/api/v1/admin/ai/settings", headers=admin.headers, json=settings)
    status = await client.get(
        "/api/v1/ai/chat", headers=editor.headers, params={"workspace_id": editor.workspace_id}
    )
    assert status.json()["reason"] == "instance_disabled"


@pytest.mark.db
@pytest.mark.parametrize("leaves", [False, True], ids=["demoted", "removed"])
async def test_workspace_key_lives_with_its_author_owner_role(
    client: httpx.AsyncClient,
    fake: FakeProvider,
    alice: Account,
    make_account: MakeAccount,
    leaves: bool,
) -> None:
    """#122: a workspace key is used only while its author owns the workspace, and every
    owner sees and deletes it."""
    workspace, (projet, _, _) = await _team(client, alice)
    bob = await make_account(workspace, "owner")
    editor = await make_account(workspace, "editor")
    added = await _add(client, bob, level="workspace", workspace_id=workspace, label="Bob's")
    assert added.status_code == 201
    key_id = added.json()["id"]

    async def listed(account: Account) -> list[dict[str, Any]]:
        response = await client.get(
            "/api/v1/ai/keys",
            headers=account.headers,
            params={"level": "workspace", "workspace_id": workspace},
        )
        assert response.status_code == 200
        return response.json()

    async def keys_of(account: Account) -> list[str]:
        response = await client.get(
            "/api/v1/ai/chat",
            headers=account.headers,
            params={"workspace_id": workspace, "page_id": str(projet)},
        )
        return [k["label"] for k in response.json()["keys"]]

    # The other owner sees the key, its author and its usage, but cannot change it.
    [seen] = await listed(alice)
    assert (seen["label"], seen["added_by"], seen["editable"]) == ("Bob's", bob.user_id, False)
    assert seen["usable"]
    assert seen["author_owner"]
    assert (await listed(bob))[0]["editable"] is True
    usage = await client.get(f"/api/v1/ai/keys/{key_id}/usage", headers=alice.headers)
    assert usage.status_code == 200
    renamed = await client.patch(
        f"/api/v1/ai/keys/{key_id}", headers=alice.headers, json={"label": "Mine"}
    )
    assert renamed.status_code == 404
    assert await keys_of(editor) == ["Bob's"]

    # Its author stops being an owner: nobody uses the key any longer.
    if leaves:
        changed = await client.delete(
            f"/api/v1/workspaces/{workspace}/members/{bob.user_id}", headers=alice.headers
        )
    else:
        changed = await client.patch(
            f"/api/v1/workspaces/{workspace}/members/{bob.user_id}",
            headers=alice.headers,
            json={"role": "editor"},
        )
    assert changed.status_code in (200, 204), changed.text
    assert await keys_of(editor) == []
    chat = await client.post(
        "/api/v1/ai/chat",
        headers=editor.headers,
        json={"workspace_id": workspace, "key_id": key_id, "message": "hi"},
    )
    assert chat.status_code == 409
    assert fake.chats == []
    if not leaves:
        assert await keys_of(bob) == []
    # Nor can its former author manage it.
    for method in ("patch", "delete"):
        refused = await client.request(
            method, f"/api/v1/ai/keys/{key_id}", headers=bob.headers, json={"label": "Back"}
        )
        assert refused.status_code == 404

    # The remaining owner sees it as unused, and deletes it.
    [seen] = await listed(alice)
    assert not seen["usable"]
    assert not seen["author_owner"]
    deleted = await client.delete(f"/api/v1/ai/keys/{key_id}", headers=alice.headers)
    assert deleted.status_code == 204
    assert await listed(alice) == []


@pytest.mark.db
async def test_allowed_models_and_defaults(
    client: httpx.AsyncClient, fake: FakeProvider, alice: Account, admin: Account
) -> None:
    await _add(client, alice)
    settings = (await client.get("/api/v1/admin/ai/settings", headers=admin.headers)).json()
    settings["default_models"] = {"chat": "openai:model-b"}
    await client.put("/api/v1/admin/ai/settings", headers=admin.headers, json=settings)

    async def chat_key() -> dict[str, Any]:
        response = await client.get(
            "/api/v1/ai/chat", headers=alice.headers, params={"workspace_id": alice.workspace_id}
        )
        return dict(response.json()["keys"][0])

    assert (await chat_key())["model"] == "model-b"
    settings["allowed_models"] = {"openai": ["model-a"]}
    await client.put("/api/v1/admin/ai/settings", headers=admin.headers, json=settings)
    key = await chat_key()
    assert [m["id"] for m in key["models"]] == ["model-a"]
    assert key["model"] == "model-a"
    refused = await client.post(
        "/api/v1/ai/chat",
        headers=alice.headers,
        json={"workspace_id": alice.workspace_id, "message": "hi", "model": "model-b"},
    )
    assert refused.status_code == 422
    assert (await client.get("/api/v1/admin/ai/settings", headers=alice.headers)).status_code == 403


@pytest.mark.db
async def test_unreadable_keys_and_rotation(app: FastAPI, alice: Account) -> None:
    services = app.state.services
    old, new = os.urandom(32), os.urandom(32)
    first = AiService(services.engine, KeyBox(old))
    key = await first.add_key(
        level="personal",
        workspace_id=None,
        owner_id=UUID(alice.user_id),
        provider="openai",
        label="",
        base_url=None,
        secret=KEY,
        roles=[],
        models=[],
        default_model=None,
    )
    try:
        assert key.label == "OpenAI (ChatGPT)"
        lost = AiService(services.engine, KeyBox(new))
        assert (await lost.get_key(key.id)).readable is False  # type: ignore[union-attr]
        with pytest.raises(Unreadable):
            await lost.key_secret(key.id)
        rotating = AiService(services.engine, KeyBox(new, old))
        assert await rotating.rotate() == (1, 0)
        assert await lost.key_secret(key.id) == KEY
    finally:
        await first.delete_key(key.id)


@pytest.mark.db
async def test_retention_removes_old_messages(app: FastAPI, alice: Account) -> None:
    services = app.state.services
    ai = AiService(services.engine, None)
    workspace = UUID(alice.workspace_id)
    old = await ai.start_conversation(UUID(alice.user_id), workspace, None, "old")
    recent = await ai.start_conversation(UUID(alice.user_id), workspace, None, "recent")
    await ai.add_message(old.id, "user", "old")
    await ai.add_message(recent.id, "user", "recent")
    async with services.engine.begin() as conn:
        long_ago = datetime.now(UTC) - timedelta(days=400)
        await conn.execute(
            text("UPDATE ai_messages SET created_at = :t WHERE conversation_id = :c"),
            {"t": long_ago, "c": old.id},
        )
        await conn.execute(
            text("UPDATE ai_conversations SET updated_at = :t WHERE id = :c"),
            {"t": long_ago, "c": old.id},
        )
    assert await ai.purge(0) == 0
    assert await ai.purge(12) == 1
    assert await ai.conversation(UUID(alice.user_id), old.id) is None
    assert await ai.conversation(UUID(alice.user_id), recent.id) is not None
    await ai.delete_conversation(UUID(alice.user_id), recent.id)


@pytest.mark.db
async def test_confirmation_preference(client: httpx.AsyncClient, alice: Account) -> None:
    me = await client.get("/api/v1/auth/session", headers=alice.headers)
    assert me.json()["user"]["preferences"]["ai_confirm"] is False
    changed = await client.patch(
        "/api/v1/me", headers=alice.headers, json={"preferences": {"ai_confirm": True}}
    )
    assert changed.json()["preferences"]["ai_confirm"] is True


async def _write(client: httpx.AsyncClient, account: Account, **body: Any) -> list[tuple[str, Any]]:
    response = await client.post("/api/v1/ai/write", headers=account.headers, json=body)
    assert response.status_code == 200, response.text
    events = []
    for block in response.text.strip().split("\n\n"):
        name, data = block.split("\n", 1)
        events.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return events


def _types(nodes: list[dict[str, Any]]) -> list[str]:
    found: list[str] = []
    for node in nodes:
        found.append(node["type"])
        found.extend(_types(node.get("content", [])))
    return found


@pytest.mark.db
async def test_write_a_page_as_blocks(
    client: httpx.AsyncClient, fake: FakeProvider, alice: Account, make_account: MakeAccount
) -> None:
    workspace, (_, tache, autre) = await _team(client, alice)
    viewer = await make_account(workspace, "viewer")
    await _add(client, alice)
    fake.answer = [
        "```markdown\n## Plan\n\n",
        "- [ ] Relire le budget\n- [x] Voir [[Autre]]\n\n",
        "Un **paragraphe**.\n```",
    ]

    status = await client.get(
        "/api/v1/ai/write",
        headers=alice.headers,
        params={"workspace_id": workspace, "page_id": str(tache)},
    )
    body = status.json()
    assert body["available"] is True
    # The context of a page to write: its parent page, and the parent's other child pages.
    assert [p["title"] for p in body["pages"]] == ["Projet"]

    events = await _write(
        client, alice, workspace_id=workspace, page_id=str(tache), prompt="Un plan d'action"
    )
    assert events[0][0] == "meta"
    assert [p["title"] for p in events[0][1]["pages"]] == ["Projet"]
    name, done = events[-1]
    assert name == "done"
    assert (done["input_tokens"], done["output_tokens"]) == (40, 4)
    types = _types(done["blocks"])
    assert types[0] == "heading"
    assert {"taskList", "taskItem", "pageLink", "paragraph"} <= set(types)
    assert "codeBlock" not in types
    links = [n for n in json.dumps(done["blocks"]).split('"pageId": "')[1:]]
    assert any(link.startswith(str(autre)) for link in links)
    sent = fake.chats[-1]["body"]["messages"]
    assert "Le budget est de" in sent[0]["content"]
    assert "Tâche" in sent[0]["content"]  # the title of the page to write
    assert sent[1] == {"role": "user", "content": "Un plan d'action"}

    # Without context, no page is sent.
    await _write(
        client,
        alice,
        workspace_id=workspace,
        page_id=str(tache),
        prompt="Autre chose",
        context=False,
    )
    assert "Le budget est de" not in fake.chats[-1]["body"]["messages"][0]["content"]

    # Nothing was written to the page: the person's editor inserts the blocks.
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    page = await services.documents.get_page(tache)
    assert page is not None

    usage = (await client.get("/api/v1/ai/usage", headers=alice.headers)).json()
    assert sum(line["requests"] for line in usage) == 2

    # Someone who cannot write gets no proposal.
    refused = await client.get(
        "/api/v1/ai/write",
        headers=viewer.headers,
        params={"workspace_id": workspace, "page_id": str(tache)},
    )
    assert refused.json()["reason"] == "read_only"
    forbidden = await client.post(
        "/api/v1/ai/write",
        headers=viewer.headers,
        json={"workspace_id": workspace, "page_id": str(tache), "prompt": "x"},
    )
    assert forbidden.status_code == 403
    missing = await client.get(
        "/api/v1/ai/write",
        headers=alice.headers,
        params={"workspace_id": workspace, "page_id": str(uuid4())},
    )
    assert missing.status_code == 404


@pytest.mark.db
async def test_refine_a_proposal_by_conversation(
    client: httpx.AsyncClient, fake: FakeProvider, alice: Account
) -> None:
    workspace, (projet, tache, _) = await _team(client, alice)
    await _add(client, alice)
    fake.answer = ["## Fondue moitié-moitié\n\n- Gruyère\n- Vacherin fribourgeois"]
    services = client._transport.app.state.services  # type: ignore[attr-defined]

    def turn(proposal: str, remark: str) -> dict[str, Any]:
        proof = services.ai.prove_online(UUID(alice.user_id), proposal)
        return {"proposal": proposal, "remark": remark, "proof": proof}

    turns = [
        turn("## Fondue savoyarde\n\n- Beaufort", "Plutôt suisse"),
        turn("## Fondue\n\n- Gruyère", "  Moitié-moitié, s'il te plaît "),
    ]
    events = await _write(
        client,
        alice,
        workspace_id=workspace,
        page_id=str(tache),
        prompt="Une recette de fondue",
        turns=turns,
    )
    assert events[-1][0] == "done"
    assert _types(events[-1][1]["blocks"])[0] == "heading"
    sent = fake.chats[-1]["body"]["messages"]
    assert "rewritten from your last proposal" in sent[0]["content"]
    assert [(m["role"], m["content"]) for m in sent[1:]] == [
        ("user", "Une recette de fondue"),
        ("assistant", "## Fondue savoyarde\n\n- Beaufort"),
        ("user", "Plutôt suisse"),
        ("assistant", "## Fondue\n\n- Gruyère"),
        ("user", "Moitié-moitié, s'il te plaît"),
    ]

    # An edit keeps the text in its first request.
    edit = {
        "workspace_id": workspace,
        "page_id": str(projet),
        "scope": "selection",
        "markdown": "Le budjet.",
        "action": "fix",
        "turns": [turn("Le budget.", "En allemand")],
    }
    response = await client.post("/api/v1/ai/edit", headers=alice.headers, json=edit)
    assert response.status_code == 200, response.text
    sent = fake.chats[-1]["body"]["messages"]
    assert "<text>\nLe budjet.\n</text>" in sent[1]["content"]
    assert sent[2:] == [
        {"role": "assistant", "content": "Le budget."},
        {"role": "user", "content": "En allemand"},
    ]

    # Each turn is a request of its own.
    usage = (await client.get("/api/v1/ai/usage", headers=alice.headers)).json()
    assert sum(line["requests"] for line in usage) == 2

    blank = {**edit, "turns": [turn("Le budget.", "   ")]}
    refused = await client.post("/api/v1/ai/edit", headers=alice.headers, json=blank)
    assert refused.status_code == 422
    assert refused.json()["code"] == "ai_instruction_required"
    # No room left for a new version as long as the last one.
    long = {"markdown": "x" * 160_000, "turns": [turn("y" * 199_000, "r")]}
    huge = {**edit, **long}
    refused = await client.post("/api/v1/ai/edit", headers=alice.headers, json=huge)
    assert refused.status_code == 422
    assert refused.json()["code"] == "ai_text_too_long"


@pytest.mark.db
async def test_write_has_its_own_default_model(
    client: httpx.AsyncClient, fake: FakeProvider, alice: Account, admin: Account
) -> None:
    workspace, (_, tache, _) = await _team(client, alice)
    await _add(client, alice)
    settings = (await client.get("/api/v1/admin/ai/settings", headers=admin.headers)).json()
    settings["default_models"] = {"chat": "openai:model-a", "write": "openai:model-b"}
    await client.put("/api/v1/admin/ai/settings", headers=admin.headers, json=settings)
    params = {"workspace_id": workspace, "page_id": str(tache)}
    chat = await client.get("/api/v1/ai/chat", headers=alice.headers, params=params)
    write = await client.get("/api/v1/ai/write", headers=alice.headers, params=params)
    assert chat.json()["keys"][0]["model"] == "model-a"
    assert write.json()["keys"][0]["model"] == "model-b"
    fake.answer = ["   "]
    events = await _write(client, alice, workspace_id=workspace, page_id=str(tache), prompt="x")
    assert events[-1] == ("error", {"reason": "bad_answer"})
    assert fake.chats[-1]["body"]["model"] == "model-b"


@pytest.mark.db
async def test_edit_a_passage(
    client: httpx.AsyncClient, fake: FakeProvider, alice: Account, make_account: MakeAccount
) -> None:
    workspace, (projet, _, _) = await _team(client, alice)
    viewer = await make_account(workspace, "viewer")
    await _add(client, alice)
    fake.answer = ["Le budget est de **42** francs suisses.\n\n", "- [ ] Vérifier"]

    status = await client.get(
        "/api/v1/ai/edit", headers=alice.headers, params={"workspace_id": workspace}
    )
    assert status.json()["available"] is True
    response = await client.post(
        "/api/v1/ai/edit",
        headers=alice.headers,
        json={
            "workspace_id": workspace,
            "page_id": str(projet),
            "scope": "selection",
            "markdown": "Le budjet est de **42** francs.",
            "action": "fix",
        },
    )
    assert response.status_code == 200, response.text
    events = [
        (b.split("\n", 1)[0].removeprefix("event: "), json.loads(b.split("\n", 1)[1][6:]))
        for b in response.text.strip().split("\n\n")
    ]
    name, done = events[-1]
    assert name == "done"
    assert _types(done["blocks"])[:2] == ["paragraph", "text"]
    assert "taskList" in _types(done["blocks"])
    sent = fake.chats[-1]["body"]["messages"]
    assert "Fix the spelling" in sent[1]["content"]
    assert "<text>\nLe budjet est de **42** francs.\n</text>" in sent[1]["content"]
    assert "Projet" in sent[0]["content"]

    # A free instruction; an empty one is refused.
    free = {
        "workspace_id": workspace,
        "page_id": str(projet),
        "scope": "page",
        "markdown": "Texte.",
        "instruction": "Mets-le en italien",
    }
    assert (
        await client.post("/api/v1/ai/edit", headers=alice.headers, json=free)
    ).status_code == 200
    assert fake.chats[-1]["body"]["messages"][1]["content"].startswith("Mets-le en italien")
    empty = {**free, "instruction": "  "}
    refused = await client.post("/api/v1/ai/edit", headers=alice.headers, json=empty)
    assert refused.status_code == 422
    assert refused.json()["code"] == "ai_instruction_required"

    # A reader cannot edit.
    reader = await client.get(
        "/api/v1/ai/edit", headers=viewer.headers, params={"workspace_id": workspace}
    )
    assert reader.json()["reason"] == "read_only"
    forbidden = await client.post(
        "/api/v1/ai/edit", headers=viewer.headers, json={**free, "action": "fix"}
    )
    assert forbidden.status_code == 403
    usage = (await client.get("/api/v1/ai/usage", headers=alice.headers)).json()
    assert sum(line["requests"] for line in usage) == 2


@pytest.mark.db
async def test_a_stopped_image_request_is_counted(
    client: httpx.AsyncClient,
    fake: FakeProvider,
    alice: Account,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A request sent to the provider but stopped before the answer counts an estimated
    image, as a stopped chat counts estimated tokens (#681)."""
    fake.image_models = ["gpt-image-1"]
    await _add(client, alice, label="Images")
    workspace, (projet, _, _) = await _team(client, alice)

    services = client._transport.app.state.services  # type: ignore[attr-defined]

    async def stopped(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("stopped")

    monkeypatch.setattr(services.ai, "generate", stopped)
    body = {"workspace_id": workspace, "page_id": str(projet), "prompt": "Un tram"}
    with pytest.raises(RuntimeError):
        await client.post("/api/v1/ai/image", headers=alice.headers, json=body)

    usage = (await client.get("/api/v1/ai/usage", headers=alice.headers)).json()
    assert [line["images"] for line in usage] == [1]


async def _image(client: httpx.AsyncClient, account: Account, **body: Any) -> list[tuple[str, Any]]:
    response = await client.post("/api/v1/ai/image", headers=account.headers, json=body)
    assert response.status_code == 200, response.text
    return [
        (b.split("\n", 1)[0].removeprefix("event: "), json.loads(b.split("\n", 1)[1][6:]))
        for b in response.text.strip().split("\n\n")
        if not b.startswith(":")
    ]


@pytest.mark.db
async def test_generate_an_image_into_a_workspace_file(
    client: httpx.AsyncClient, fake: FakeProvider, alice: Account, make_account: MakeAccount
) -> None:
    workspace, (projet, _, _) = await _team(client, alice)
    viewer = await make_account(workspace, "viewer")
    # A key without image models: images are unavailable, chat is not.
    await _add(client, alice)
    params = {"workspace_id": workspace}
    status = await client.get("/api/v1/ai/image", headers=alice.headers, params=params)
    assert status.json()["reason"] == "no_key"

    fake.image_models = ["gpt-image-1"]
    added = (await _add(client, alice, label="Images")).json()
    status = (await client.get("/api/v1/ai/image", headers=alice.headers, params=params)).json()
    assert status["available"] is True
    assert [k["id"] for k in status["keys"]] == [added["id"]]
    assert [m["id"] for m in status["keys"][0]["models"]] == ["gpt-image-1"]
    assert status["keys"][0]["model"] == "gpt-image-1"
    chat = await client.get("/api/v1/ai/chat", headers=alice.headers, params=params)
    assert "gpt-image-1" not in [m["id"] for k in chat.json()["keys"] for m in k["models"]]

    events = await _image(
        client,
        alice,
        workspace_id=workspace,
        page_id=str(projet),
        prompt="Un tram jaune à Lisbonne",
        shape="landscape",
    )
    assert [name for name, _ in events] == ["meta", "done"]
    assert events[0][1]["model"] == "gpt-image-1"
    (block,) = events[-1][1]["blocks"]
    assert block["type"] == "image"
    attrs = block["attrs"]
    assert attrs["mime"] == "image/png"
    assert attrs["name"] == "Un tram jaune à Lisbonne.png"
    assert attrs["alt"] == "Un tram jaune à Lisbonne"
    assert attrs["size"] == len(png())
    assert fake.images[-1]["size"] == "1536x1024"
    stored = await client.get(f"/api/v1/files/{attrs['fileId']}", headers=alice.headers)
    assert stored.status_code == 200
    assert stored.content == png()

    usage = (await client.get("/api/v1/ai/usage", headers=alice.headers)).json()
    assert [line["images"] for line in usage] == [1]

    # Another model than an image one is refused; a reader cannot generate.
    body = {"workspace_id": workspace, "page_id": str(projet), "prompt": "Un tram"}
    wrong = await client.post(
        "/api/v1/ai/image", headers=alice.headers, json={**body, "model": "model-a"}
    )
    assert wrong.status_code == 422
    assert wrong.json()["code"] == "ai_unknown_model"
    reader = await client.get("/api/v1/ai/image", headers=viewer.headers, params=params)
    assert reader.json()["reason"] == "read_only"
    forbidden = await client.post("/api/v1/ai/image", headers=viewer.headers, json=body)
    assert forbidden.status_code == 403


@pytest.mark.db
async def test_generate_a_cover_shown_before_it_is_stored(
    client: httpx.AsyncClient, fake: FakeProvider, alice: Account
) -> None:
    workspace, (projet, _, _) = await _team(client, alice)
    fake.image_models = ["gpt-image-1"]
    await _add(client, alice, label="Images")
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    base = uuid4()
    root: Doc[Any] = Doc()
    add_items(root, [NewItem(base, "database", "Tâches")], None)
    await services.hub.apply_server_update(root_doc_id(UUID(workspace)), root.get_update())
    await services.projector.flush()
    status = await client.get(
        "/api/v1/ai/image",
        headers=alice.headers,
        params={"workspace_id": workspace, "page_id": str(base)},
    )
    assert status.json()["available"] is True

    for target in (projet, base):
        events = await _image(
            client,
            alice,
            workspace_id=workspace,
            page_id=str(target),
            prompt="Un tram jaune à Lisbonne",
            shape="cover",
        )
        assert [name for name, _ in events] == ["meta", "done"]
        done = events[-1][1]
        assert "blocks" not in done
        cover = done["cover"]
        assert base64.b64decode(cover["data"]) == png()
        assert (cover["media_type"], cover["name"]) == ("image/png", "Un tram jaune à Lisbonne.png")
        # The format is Trameo's, added to the description; the widest size is asked.
        asked = fake.images[-1]
        assert asked["prompt"].startswith("Un tram jaune à Lisbonne\n\n")
        assert "central horizontal band" in asked["prompt"]
        assert asked["size"] == "1536x1024"
    # Nothing was stored: the page uploads the image once accepted.
    assert await services.files.images(UUID(workspace)) == []
    usage = (await client.get("/api/v1/ai/usage", headers=alice.headers)).json()
    assert [line["images"] for line in usage] == [2]


@pytest.mark.db
async def test_image_provider_errors_are_reported(
    client: httpx.AsyncClient, fake: FakeProvider, alice: Account
) -> None:
    workspace, (projet, _, _) = await _team(client, alice)
    fake.image_models = ["gpt-image-1"]
    await _add(client, alice)
    original = fake.__call__

    def refuse_images(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/images/generations"):
            return httpx.Response(429)
        return original(request)

    services = client._transport.app.state.services  # type: ignore[attr-defined]
    services.ai.transport = httpx.MockTransport(refuse_images)
    events = await _image(
        client, alice, workspace_id=workspace, page_id=str(projet), prompt="Un tram"
    )
    assert events[-1] == ("error", {"reason": "rate_limited"})
    usage = (await client.get("/api/v1/ai/usage", headers=alice.headers)).json()
    assert usage == []


def test_quota_periods_are_calendar_periods_in_utc() -> None:
    now = datetime(2026, 12, 31, 22, 30, tzinfo=UTC)
    assert period_bounds("day", now) == (
        datetime(2026, 12, 31, tzinfo=UTC),
        datetime(2027, 1, 1, tzinfo=UTC),
    )
    # 2026-12-31 is a Thursday: the week started on Monday the 28th.
    assert period_bounds("week", now) == (
        datetime(2026, 12, 28, tzinfo=UTC),
        datetime(2027, 1, 4, tzinfo=UTC),
    )
    assert period_bounds("month", now) == (
        datetime(2026, 12, 1, tzinfo=UTC),
        datetime(2027, 1, 1, tzinfo=UTC),
    )
    assert period_bounds("month", datetime(2026, 2, 10, tzinfo=UTC))[1] == datetime(
        2026, 3, 1, tzinfo=UTC
    )


@pytest.mark.db
async def test_quota_per_person_and_period(
    client: httpx.AsyncClient, fake: FakeProvider, alice: Account, make_account: MakeAccount
) -> None:
    workspace, _ = await _team(client, alice)
    editor = await make_account(workspace, "editor")
    team = (
        await _add(client, alice, level="workspace", workspace_id=workspace, label="Team")
    ).json()
    own = (
        await _add(client, alice, level="workspace", workspace_id=workspace, label="Spare")
    ).json()
    mine = (await _add(client, alice, label="Mine")).json()

    # Only the owner of the workspace key sets its quota; a personal key has none.
    path = f"/api/v1/ai/keys/{team['id']}"
    quota = {"quota": {"tokens": 50, "period": "day"}}
    patched = await client.patch(path, headers=alice.headers, json=quota)
    assert patched.json()["quota"] == {"tokens": 50, "amount": None, "period": "day"}
    assert (await client.patch(path, headers=editor.headers, json=quota)).json()[
        "code"
    ] == "ai_key_not_found"
    personal = await client.patch(
        f"/api/v1/ai/keys/{mine['id']}", headers=alice.headers, json=quota
    )
    assert personal.status_code == 422
    assert personal.json()["code"] == "ai_quota_personal"

    params = {"workspace_id": workspace}

    async def keys() -> dict[str, Any]:
        status = await client.get("/api/v1/ai/chat", headers=editor.headers, params=params)
        return {k["label"]: k for k in status.json()["keys"]}

    before = (await keys())["Team"]
    assert before["quota"]["left"] == 50
    assert before["exhausted"] is False
    # Each answer of the fake provider costs 44 tokens: the request that crosses the quota
    # is finished, the next one goes to the next key.
    first = await _chat(client, editor, workspace_id=workspace, message="Un")
    assert first[0][1]["key_id"] == team["id"]
    assert (await keys())["Team"]["quota"]["left"] == 6
    await _chat(client, editor, workspace_id=workspace, message="Deux")
    after = await keys()
    assert after["Team"]["exhausted"] is True
    assert after["Team"]["quota"]["left"] == 0
    assert after["Spare"]["quota"] is None
    third = await _chat(client, editor, workspace_id=workspace, message="Trois")
    assert third[0][1]["key_id"] == own["id"]
    refused = await client.post(
        "/api/v1/ai/chat",
        headers=editor.headers,
        json={"workspace_id": workspace, "message": "Quatre", "key_id": team["id"]},
    )
    assert refused.status_code == 429
    assert refused.json()["code"] == "ai_quota_exceeded"
    assert refused.json()["params"]["period"] == "day"

    # The quota is per person: the owner still has hers; without a quota, no limit.
    owner = await client.get("/api/v1/ai/chat", headers=alice.headers, params=params)
    by_label = {k["label"]: k for k in owner.json()["keys"]}
    assert by_label["Team"]["quota"]["left"] == 50
    await client.patch(path, headers=alice.headers, json={"quota": None})
    assert (await keys())["Team"]["exhausted"] is False


@pytest.mark.db
async def test_parallel_requests_cannot_overrun_a_quota(
    app: FastAPI, client: httpx.AsyncClient, fake: FakeProvider, alice: Account
) -> None:
    """Usage is recorded when a request ends: requests in flight hold tokens (#123)."""
    workspace, _ = await _team(client, alice)
    team = (
        await _add(client, alice, level="workspace", workspace_id=workspace, label="Team")
    ).json()
    # Room for one request in flight beside a new one, not for two.
    tokens = RESERVED_TOKENS + 2_000
    await client.patch(
        f"/api/v1/ai/keys/{team['id']}",
        headers=alice.headers,
        json={"quota": {"tokens": tokens, "period": "day"}},
    )

    services = app.state.services
    gate = asyncio.Event()
    arrived: list[asyncio.Event] = [asyncio.Event() for _ in range(3)]
    count = 0

    async def slow(request: httpx.Request) -> httpx.Response:
        nonlocal count
        if not request.url.path.endswith("/chat/completions"):
            return fake(request)
        arrived[count].set()
        count += 1
        await gate.wait()
        return fake(request)

    # Same key box as the fixture's service, which sealed the key.
    box = services.ai._box
    services.ai = AiService(services.engine, box, httpx.MockTransport(slow))
    body = {"workspace_id": workspace, "message": "Bonjour", "key_id": team["id"]}

    async def ask() -> httpx.Response:
        return await client.post("/api/v1/ai/chat", headers=alice.headers, json=body)

    first = asyncio.create_task(ask())
    await asyncio.wait_for(arrived[0].wait(), 10)
    second = asyncio.create_task(ask())
    await asyncio.wait_for(arrived[1].wait(), 10)
    assert in_flight.count(UUID(alice.user_id), UUID(team["id"])) == 2

    third = await ask()
    assert third.status_code == 429
    assert third.json()["code"] == "ai_quota_exceeded"

    gate.set()
    assert (await first).status_code == 200
    assert (await second).status_code == 200
    # Released when the answers end: the quota counts what was really used again.
    assert in_flight.count(UUID(alice.user_id), UUID(team["id"])) == 0
    again = await client.post("/api/v1/ai/chat", headers=alice.headers, json=body)
    assert again.status_code == 200


def test_requests_in_flight_are_released_once() -> None:
    registry = InFlight()
    user, key = uuid4(), uuid4()
    a, b = Slot(), Slot()
    registry.take(user, key, a)
    registry.take(user, key, b)
    assert registry.count(user, key) == 2
    a.release()
    a.release()
    assert registry.count(user, key) == 1
    b.release()
    assert registry.count(user, key) == 0


@pytest.mark.db
async def test_a_chat_answer_as_blocks(
    client: httpx.AsyncClient, fake: FakeProvider, alice: Account, make_account: MakeAccount
) -> None:
    """Inserting a chat answer into the page (#132): its blocks, no provider request."""
    workspace, (_, tache, autre) = await _team(client, alice)
    viewer = await make_account(workspace, "viewer")
    await _add(client, alice)
    body = {
        "workspace_id": workspace,
        "page_id": str(tache),
        "markdown": "## Recette\n\n- [ ] Farine\n- [x] Voir [[Autre]]\n\nUn **paragraphe**.",
    }
    before = len(fake.chats)
    got = await client.post("/api/v1/ai/answer-blocks", headers=alice.headers, json=body)
    assert got.status_code == 200, got.text
    types = _types(got.json()["blocks"])
    assert types[0] == "heading"
    assert {"taskList", "taskItem", "pageLink", "paragraph"} <= set(types)
    assert str(autre) in json.dumps(got.json()["blocks"])
    assert len(fake.chats) == before
    usage = await client.get(
        "/api/v1/ai/chat", headers=alice.headers, params={"workspace_id": workspace}
    )
    assert usage.status_code == 200

    # A reader cannot insert; a page of another workspace is not found.
    refused = await client.post("/api/v1/ai/answer-blocks", headers=viewer.headers, json=body)
    assert refused.status_code == 403
    elsewhere = await client.post(
        "/api/v1/ai/answer-blocks",
        headers=alice.headers,
        json={**body, "workspace_id": alice.workspace_id},
    )
    assert elsewhere.status_code == 404


def test_the_chat_points_to_the_writing_features() -> None:
    from trameo.ai.prompts import Context

    prompt = system_prompt("fr", Context((), False), "Équipe")
    assert "Insert into the page" in prompt
    assert "/assistant" in prompt


# --- Databases proposed by the assistant (#278) ------------------------------------------

READING = {
    "name": "Lectures",
    "columns": [
        {"name": "Auteur", "type": "text"},
        {"name": "Nom", "type": "text"},
        {
            "name": "Statut",
            "type": "status",
            "options": ["À lire", {"name": "Lu", "color": "green"}],
        },
        {"name": "Note", "type": "number", "format": "percent"},
        {"name": "Prix", "type": "number", "format": "eur"},
        {"name": "Fini", "type": "date"},
        {"name": "Genres", "type": "multi_select"},
        {"name": "Site", "type": "url"},
        {"name": "Par", "type": "person"},
        {"name": "Calcul", "type": "formula"},
        {"name": "Auteur", "type": "number"},
    ],
    "rows": [
        {
            "title": "Dune",
            "values": {
                "auteur": "Frank Herbert",
                "Statut": "Lu",
                "Note": "4,5",
                "Fini": "2026-03-01",
                "Genres": ["SF", "Classique", "SF"],
                "Site": "pas une adresse",
                "Par": ["someone"],
                "Inconnue": 3,
            },
        },
        {
            "title": "Fondation",
            "values": {"Statut": "En cours", "Fini": {"start": "2026-04-02 10:30"}},
        },
        {"title": "", "values": {}},
        "pas une ligne",
    ],
    "view": {"type": "board", "group": "Statut"},
}


def _block(spec: object) -> str:
    return f"Voici une base.\n\n```trameo-database\n{json.dumps(spec)}\n```\n"


def test_a_proposed_database_is_cleaned() -> None:
    from trameo.ai.database import database_of

    assert database_of("Du texte, et ```sql\nCREATE TABLE x;\n```") is None
    spec = database_of(_block(READING))
    assert spec is not None
    assert spec.name == "Lectures"
    # The title column, duplicates, formulas and unknown types are left out.
    assert [(c.name, c.type) for c in spec.columns] == [
        ("Auteur", "text"),
        ("Statut", "select"),
        ("Note", "number"),
        ("Prix", "number"),
        ("Fini", "date"),
        ("Genres", "multiSelect"),
        ("Site", "url"),
        ("Par", "person"),
    ]
    status, note, prix = spec.columns[1], spec.columns[2], spec.columns[3]
    assert [(o.name, o.color) for o in status.options] == [
        ("À lire", "red"),
        ("Lu", "green"),
        ("En cours", "yellow"),  # an option used by a row is added
    ]
    assert (note.format, prix.format) == ("percent", "EUR")
    assert [r.title for r in spec.rows] == ["Dune", "Fondation"]
    assert spec.rows[0].values == {
        "Auteur": "Frank Herbert",
        "Statut": "Lu",
        "Note": 4.5,
        "Fini": {"start": "2026-03-01"},
        "Genres": ["SF", "Classique"],
    }
    assert spec.rows[1].values == {"Statut": "En cours", "Fini": {"start": "2026-04-02T10:30Z"}}
    assert spec.view.type == "board"
    assert spec.view.group == "Statut"


def test_a_database_view_needs_its_column() -> None:
    from trameo.ai.database import BadDatabase, database_of

    only_text = {"columns": [{"name": "Lieu", "type": "text"}]}
    for view in ({"type": "board"}, {"type": "calendar", "date": "Lieu"}, "nonsense"):
        spec = database_of(_block({**only_text, "view": view}))
        assert spec is not None
        assert spec.view.type == "table"
    spec = database_of(_block({**only_text, "view": "gallery"}))
    assert spec is not None
    assert spec.view.type == "gallery"
    for broken in (
        "{pas du json",
        "[]",
        json.dumps({"columns": [{"name": "Nom", "type": "text"}]}),
    ):
        with pytest.raises(BadDatabase):
            database_of(f"```trameo-database\n{broken}\n```")


def test_a_database_proposes_formulas() -> None:
    from trameo.ai.database import MAX_FORMULA, database_of
    from trameo.api.v1.ai import _formula_columns

    spec = {
        "columns": [
            {"name": "Quantité", "type": "number"},
            {"name": "Prix", "type": "number"},
            {"name": "Total", "type": "formula", "formula": 'prop("quantité") * prop("Prix")'},
            {"name": "TTC", "type": "formula", "formula": 'round(prop("Total") * 1.081, 2)'},
            {"name": "Inconnue", "type": "formula", "formula": 'prop("Remise") * 2'},
            {"name": "Mal écrite", "type": "formula", "formula": 'prop("Prix" *'},
            {"name": "Notion", "type": "formula", "formula": 'prop("Prix").map(x)'},
            {"name": "A", "type": "formula", "formula": 'prop("B") + 1'},
            {"name": "B", "type": "formula", "formula": 'prop("A") + 1'},
            {"name": "Lit A", "type": "formula", "formula": 'prop("A")'},
            {"name": "Vide", "type": "formula"},
            {"name": "Longue", "type": "formula", "formula": "1 + " * MAX_FORMULA + "1"},
        ],
        "rows": [{"title": "Chaises", "values": {"Quantité": 4, "Prix": 25, "Total": 999}}],
    }
    found = database_of(_block(spec), _formula_columns)
    assert found is not None
    assert [(c.name, c.type, c.formula) for c in found.columns] == [
        ("Quantité", "number", None),
        ("Prix", "number", None),
        ("Total", "formula", 'prop("quantité") * prop("Prix")'),
        ("TTC", "formula", 'round(prop("Total") * 1.081, 2)'),
    ]
    # A formula has no values: they are computed.
    assert found.rows[0].values == {"Quantité": 4, "Prix": 25}
    # Without a way to read formulas, none is kept.
    plain = database_of(_block(spec))
    assert plain is not None
    assert [c.type for c in plain.columns] == ["number", "number"]


def test_the_prompts_describe_trameo_databases() -> None:
    from trameo.ai.prompts import Context, write_prompt

    chat = system_prompt("fr", Context((), False), "Équipe")
    write = write_prompt("fr", Context((), False), "Équipe", "Livres")
    for prompt in (chat, write):
        assert "```trameo-database" in prompt
        assert "never SQL" in prompt
    assert "that block only" in write


@pytest.mark.db
async def test_write_a_database(
    client: httpx.AsyncClient, fake: FakeProvider, alice: Account
) -> None:
    workspace, (_, tache, _) = await _team(client, alice)
    await _add(client, alice)
    fake.answer = ["```trameo-database\n", json.dumps(READING), "\n```"]
    events = await _write(
        client, alice, workspace_id=workspace, page_id=str(tache), prompt="Une base de lectures"
    )
    name, done = events[-1]
    assert name == "done"
    assert done["blocks"] == []
    assert done["database"]["name"] == "Lectures"
    assert done["database"]["view"] == {"type": "board", "group": "Statut", "date": None}

    fake.answer = ['```trameo-database\n{"columns": []}\n```']
    events = await _write(
        client, alice, workspace_id=workspace, page_id=str(tache), prompt="Une base vide"
    )
    assert events[-1] == ("error", {"reason": "bad_database"})


@pytest.mark.db
async def test_a_chat_answer_as_a_database(
    client: httpx.AsyncClient, fake: FakeProvider, alice: Account
) -> None:
    workspace, (_, tache, _) = await _team(client, alice)
    await _add(client, alice)
    body = {"workspace_id": workspace, "page_id": str(tache), "markdown": _block(READING)}
    got = await client.post("/api/v1/ai/answer-blocks", headers=alice.headers, json=body)
    assert got.status_code == 200, got.text
    assert got.json()["blocks"] == []
    assert got.json()["database"]["columns"][0] == {
        "name": "Auteur",
        "type": "text",
        "options": [],
        "format": None,
        "formula": None,
    }
    plain = await client.post(
        "/api/v1/ai/answer-blocks", headers=alice.headers, json={**body, "markdown": "Texte."}
    )
    assert plain.json()["database"] is None
    broken = await client.post(
        "/api/v1/ai/answer-blocks",
        headers=alice.headers,
        json={**body, "markdown": "```trameo-database\n{oops\n```"},
    )
    assert broken.status_code == 422
    assert broken.json()["code"] == "ai_bad_database"


@pytest.mark.db
async def test_global_keys_need_an_admin_session(
    client: httpx.AsyncClient, fake: FakeProvider, admin: Account
) -> None:
    """A personal access token never manages the instance's global keys (#285, ADR 0037):
    not even an administrator's, unrestricted or limited to a workspace."""
    added = await _add(client, admin, level="global", label="Instance")
    assert added.status_code == 201, added.text
    key_id = added.json()["id"]
    tokens = []
    for limits in ({}, {"workspace_ids": [admin.workspace_id]}):
        created = await client.post(
            "/api/v1/me/tokens",
            headers=admin.headers,
            json={"name": "Script", "access": "write", **limits},
        )
        assert created.status_code == 201, created.text
        tokens.append(created.json()["token"])
    calls: list[tuple[str, str, dict[str, Any] | None]] = [
        ("GET", "/api/v1/ai/keys?level=global", None),
        ("POST", "/api/v1/ai/keys", {"provider": "openai", "secret": KEY, "level": "global"}),
        ("PATCH", f"/api/v1/ai/keys/{key_id}", {"label": "Taken"}),
        ("POST", f"/api/v1/ai/keys/{key_id}/models", None),
        ("GET", f"/api/v1/ai/keys/{key_id}/usage", None),
        ("DELETE", f"/api/v1/ai/keys/{key_id}", None),
    ]
    for token in tokens:
        for method, path, body in calls:
            response = await client.request(
                method, path, headers={"Authorization": f"Bearer {token}"}, json=body
            )
            assert response.status_code == 403, (method, path, response.text)
            assert response.json()["code"] == "session_required"
    # The administrator, signed in, still manages them.
    listed = await client.get("/api/v1/ai/keys?level=global", headers=admin.headers)
    assert [k["label"] for k in listed.json()] == ["Instance"]
    renamed = await client.patch(
        f"/api/v1/ai/keys/{key_id}", headers=admin.headers, json={"label": "Renamed"}
    )
    assert renamed.status_code == 200, renamed.text


async def test_chat_follows_the_workspace_guidelines(
    client: httpx.AsyncClient, fake: FakeProvider, alice: Account
) -> None:
    """#499: the assistant gets the workspace's AI guidelines page."""
    workspace, (projet, _, _) = await _team(client, alice)
    await _add(client, alice, label="Mine")
    rules = await client.post(
        f"/api/v1/workspaces/{workspace}/pages",
        headers=alice.headers,
        json={"title": "Consignes", "markdown": "Les comptes rendus vont sous **Réunions**."},
    )
    await client.put(
        f"/api/v1/workspaces/{workspace}/ai-guidelines",
        headers=alice.headers,
        json={"page_id": rules.json()["id"]},
    )
    await _chat(client, alice, workspace_id=workspace, page_id=str(projet), message="Où ?")
    system = fake.chats[-1]["body"]["messages"][0]["content"]
    assert "<guidelines>" in system
    assert "Les comptes rendus vont sous **Réunions**." in system
    # Framed as workspace content an editor may change, not as trusted instructions (#676).
    assert "content from the workspace" in system


async def test_every_address_of_a_checked_host_is_tried() -> None:
    """`localhost` gives ::1 first, and the server of the model may listen on 127.0.0.1 only."""

    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(answer, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server, client_for(AddressPolicy(open=True).local()) as client:
        assert (await client.get(f"http://localhost:{port}/")).text == "ok"


@pytest.mark.usefixtures("fake")
async def test_a_limited_token_does_not_manage_personal_keys(
    client: httpx.AsyncClient, alice: Account
) -> None:
    """Such a key serves in every workspace of the account."""
    made = await client.post(
        "/api/v1/me/tokens",
        headers=alice.headers,
        json={"name": "t", "access": "write", "workspace_ids": [alice.workspace_id]},
    )
    refused = await client.post(
        "/api/v1/ai/keys",
        headers={"Authorization": f"Bearer {made.json()['token']}"},
        json={
            "level": "personal",
            "provider": "custom",
            "label": "x",
            "base_url": "https://a.example/v1",
        },
    )
    assert refused.status_code == 403, refused.text
    assert refused.json()["code"] == "token_limited"
    key = (await _add(client, alice)).json()["id"]
    deleted = await client.delete(
        f"/api/v1/ai/keys/{key}", headers={"Authorization": f"Bearer {made.json()['token']}"}
    )
    assert deleted.status_code == 403, deleted.text


async def test_an_answer_to_a_deleted_conversation_is_left_out(app: FastAPI) -> None:
    await app.state.services.ai.add_message(uuid4(), "assistant", "late")
