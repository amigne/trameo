"""AI usage counted in money (#76): prices, the cost stored with each request, quotas in
money next to quotas in tokens."""

from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI

from tests.conftest import Account, MakeAccount
from tests.test_ai import FakeProvider, _add, _chat, _team, fake  # noqa: F401
from trameo.ai.prices import SHIPPED, Price, cost_of, find_price
from trameo.ai.settings import AiSettings


def test_prices_and_costs() -> None:
    prices = [
        Price("openai", "gpt-x", Decimal(2), Decimal(8)),
        Price("openai", "gpt-x-mini", Decimal("0.5"), Decimal(1)),
        Price("openai", "draw", image=Decimal("0.04")),
    ]
    assert find_price(prices, "openai", "gpt-x") == prices[0]
    # A dated version takes the price of its model; the longest name wins.
    assert find_price(prices, "openai", "gpt-x-2026-01-01") == prices[0]
    assert find_price(prices, "openai", "gpt-x-mini-2026") == prices[1]
    # A named variant without its own price takes no shorter name's price (#700).
    assert find_price(prices, "openai", "gpt-x-pro") is None
    assert find_price(prices, "openai", "gpt-xl") is None
    assert find_price(prices, "anthropic", "gpt-x") is None
    assert cost_of(prices[0], 1_000_000, 500_000) == Decimal(6)
    assert cost_of(prices[2], 0, 0, 3) == Decimal("0.12")
    # A part without a price: the cost is unknown.
    assert cost_of(prices[2], 10, 0) is None
    assert cost_of(None, 10, 10) is None


def test_settings_prices() -> None:
    default = AiSettings()
    assert default.currency == "USD"
    assert default.prices is None
    assert default.price_list == SHIPPED
    assert any(p.provider == "anthropic" for p in SHIPPED)
    # Another currency: the shipped list (in dollars) no longer applies.
    assert AiSettings.of({"currency": "eur"}).price_list == ()
    custom = AiSettings.of(
        {
            "currency": "CHF",
            "prices": [
                {"provider": "openai", "model": "m", "input": 1.5, "output": "3"},
                {"provider": "openai", "model": "bad", "input": -1},
                {"provider": "openai", "model": "m", "input": 2},
                "junk",
            ],
        }
    )
    assert custom.currency == "CHF"
    assert custom.price_list == (Price("openai", "m", Decimal(2)),)
    assert AiSettings.of(custom.as_json()) == custom


async def _prices(client: httpx.AsyncClient, admin: Account, prices: Any, currency: str) -> None:
    settings = (await client.get("/api/v1/admin/ai/settings", headers=admin.headers)).json()
    assert settings["shipped_currency"] == "USD"
    assert settings["shipped_prices"]
    for name in ("available", "index", "shipped_prices", "shipped_currency", "shipped_date"):
        settings.pop(name)
    settings |= {"prices": prices, "currency": currency}
    saved = await client.put("/api/v1/admin/ai/settings", headers=admin.headers, json=settings)
    assert saved.status_code == 200, saved.text
    assert saved.json()["currency"] == currency


@pytest.mark.db
async def test_cost_usage_and_money_quota(
    client: httpx.AsyncClient,
    fake: FakeProvider,  # noqa: F811
    alice: Account,
    admin: Account,
    make_account: MakeAccount,
) -> None:
    # Each answer of the fake provider is 40 input and 4 output tokens: 0.08 CHF here.
    await _prices(
        client,
        admin,
        [{"provider": "openai", "model": "model-a", "input": 1000, "output": 10000}],
        "CHF",
    )
    workspace, _ = await _team(client, alice)
    editor = await make_account(workspace, "editor")
    team = (
        await _add(client, alice, level="workspace", workspace_id=workspace, label="Team")
    ).json()
    path = f"/api/v1/ai/keys/{team['id']}"
    empty = await client.patch(path, headers=alice.headers, json={"quota": {"period": "day"}})
    assert empty.status_code == 422
    patched = await client.patch(
        path,
        headers=alice.headers,
        json={"quota": {"tokens": 1000, "amount": 0.1, "period": "day"}},
    )
    assert patched.json()["quota"] == {"tokens": 1000, "amount": 0.1, "period": "day"}

    params = {"workspace_id": workspace}

    async def state() -> dict[str, Any]:
        status = await client.get("/api/v1/ai/chat", headers=editor.headers, params=params)
        return {k["label"]: k for k in status.json()["keys"]}["Team"]

    await _chat(client, editor, workspace_id=workspace, message="Un", model="model-a")
    first = await state()
    assert first["quota"]["spent"] == pytest.approx(0.08)
    assert first["quota"]["amount_left"] == pytest.approx(0.02)
    assert first["quota"]["currency"] == "CHF"
    assert first["exhausted"] is False
    # The money quota is reached first, though tokens are left.
    await _chat(client, editor, workspace_id=workspace, message="Deux", model="model-a")
    second = await state()
    assert second["exhausted"] is True
    assert second["quota"]["left"] == 1000 - 88
    refused = await client.post(
        "/api/v1/ai/chat",
        headers=editor.headers,
        json={"workspace_id": workspace, "message": "Trois", "key_id": team["id"]},
    )
    assert refused.json()["code"] == "ai_quota_exceeded"

    # A model without a price: counted in tokens only.
    await client.patch(path, headers=alice.headers, json={"quota": None})
    await _chat(client, editor, workspace_id=workspace, message="Quatre", model="model-b")
    usage = (await client.get(f"{path}/usage", headers=alice.headers)).json()
    [line] = [u for u in usage if u["name"]]
    assert line["requests"] == 3
    assert line["cost"] == pytest.approx(0.16)
    assert line["unpriced"] == 1
    assert line["currency"] == "CHF"

    # A later price change does not rewrite the past.
    await _prices(
        client,
        admin,
        [{"provider": "openai", "model": "model-a", "input": 0, "output": 0}],
        "CHF",
    )
    again = (await client.get(f"{path}/usage", headers=alice.headers)).json()
    assert next(u for u in again if u["name"])["cost"] == pytest.approx(0.16)


async def test_a_request_in_progress_counts_toward_the_quota(
    client: httpx.AsyncClient,
    fake: FakeProvider,  # noqa: F811
    alice: Account,
) -> None:
    """A request still running counts toward the quota, so a request starting at the same
    time cannot slip past an exhausted quota. It is then replaced by its real cost, or
    dropped if it produced nothing (#737)."""
    ai = client._transport.app.state.services.ai  # type: ignore[attr-defined]
    workspace, _ = await _team(client, alice)
    team = (
        await _add(client, alice, level="workspace", workspace_id=workspace, label="Team")
    ).json()
    await client.patch(
        f"/api/v1/ai/keys/{team['id']}",
        headers=alice.headers,
        json={"quota": {"tokens": 1000, "period": "day"}},
    )
    user = UUID(alice.user_id)
    [key] = [k for k in await ai.workspace_keys(UUID(workspace)) if str(k.id) == team["id"]]

    async def used() -> int:
        state = (await ai.quota_states(user, [key]))[key.id]
        return state.used

    assert await used() == 0
    # A request in progress counts its known input tokens at once.
    reservation = await ai.reserve_usage(
        user_id=user,
        workspace_id=UUID(workspace),
        key=key,
        model="model-a",
        feature="write",
        input_tokens=120,
    )
    assert await used() == 120
    # Settled with the real cost, it no longer double-counts.
    await ai.settle_usage(
        reservation, key=key, model="model-a", input_tokens=40, output_tokens=4, estimated=False
    )
    assert await used() == 44
    # A reservation whose request produced nothing is dropped.
    nothing = await ai.reserve_usage(
        user_id=user,
        workspace_id=UUID(workspace),
        key=key,
        model="model-a",
        feature="write",
        input_tokens=200,
    )
    assert await used() == 244
    await ai.drop_usage(nothing)
    assert await used() == 44


async def test_absurd_usage_from_a_provider_is_bounded(
    client: httpx.AsyncClient,
    fake: FakeProvider,  # noqa: F811
    alice: Account,
) -> None:
    """A custom provider cannot distort usage with absurd figures (#690)."""
    from trameo.ai.service import MAX_RECORDED_TOKENS

    fake.usage = {"prompt_tokens": 10**18, "completion_tokens": -5}
    team = (await _add(client, alice, label="Mine")).json()
    workspace, _ = await _team(client, alice)
    await _chat(client, alice, workspace_id=workspace, message="Hi")
    usage = (await client.get(f"/api/v1/ai/keys/{team['id']}/usage", headers=alice.headers)).json()
    [line] = [u for u in usage if u["name"]]
    assert line["input_tokens"] == MAX_RECORDED_TOKENS
    assert line["output_tokens"] == 0


def test_money_only_quota_offers_priced_models() -> None:
    """A quota in money only cannot count a request of unknown cost: models without a
    price for the feature are not offered then (#672)."""
    from datetime import UTC, datetime
    from uuid import uuid4

    from trameo.ai.providers.base import ModelInfo
    from trameo.ai.service import KeyInfo, Quota

    settings = AiSettings.of(
        {
            "currency": "CHF",
            "prices": [
                {"provider": "openai", "model": "gpt-x", "input": 2, "output": 8},
                {"provider": "openai", "model": "half", "input": 2},
                {"provider": "openai", "model": "draw", "image": "0.04"},
            ],
        }
    )
    models = (
        ModelInfo("gpt-x", "X", 1000),
        ModelInfo("half", "Half", 1000),
        ModelInfo("free", "Free", 1000),
        ModelInfo("draw", "Draw", 0, chat=False, image=True),
        ModelInfo("paint", "Paint", 0, chat=False, image=True),
    )

    def key(quota: Quota | None) -> KeyInfo:
        return KeyInfo(
            uuid4(), "instance", None, None, "openai", "K", None, "1234", True, True,
            ("editor",), models, "free", datetime.now(UTC), quota,
        )  # fmt: skip

    def ids(k: KeyInfo, feature: Any) -> list[str]:
        return [m.id for m in k.models_for(settings, feature)]

    money = key(Quota(None, "month", Decimal(10)))
    assert ids(money, "chat") == ["gpt-x"]
    assert ids(money, "image") == ["draw"]
    picked = money.pick_model(settings)
    assert picked is not None
    assert picked.id == "gpt-x"
    assert money.pick_model(settings, "free") is None
    # Tokens count as well, or no quota: every model.
    both = key(Quota(1000, "month", Decimal(10)))
    assert ids(both, "chat") == ["gpt-x", "half", "free"]
    assert ids(key(None), "image") == ["draw", "paint"]


@pytest.mark.parametrize("stopped", [True, False])
async def test_an_answer_cut_after_a_tool_is_counted(
    monkeypatch: pytest.MonkeyPatch, stopped: bool
) -> None:
    """The rounds before were counted by the provider; the one interrupted is estimated."""
    from types import SimpleNamespace

    from trameo.ai.providers import Calls, Delta, Done, ProviderError, ToolCall, Usage
    from trameo.api.v1 import ai as chat

    recorded: list[tuple[int, int, bool]] = []

    class Ai:
        rounds = 0

        async def stream(self, *args: Any, **kwargs: Any) -> Any:
            self.rounds += 1
            if self.rounds == 1:
                yield Calls((ToolCall("1", "t", {}),))
                yield Done(Usage(100, 5))
                return
            for _ in range(100):
                yield Delta("word " * 80)
            if not stopped:
                raise ProviderError("unavailable")
            yield Done(Usage(50_000, 50_000))

        async def add_message(self, *args: Any, **kwargs: Any) -> None:
            # Counted before anything that may fail.
            assert recorded

        async def record_usage(self, **usage: Any) -> None:
            recorded.append((usage["input_tokens"], usage["output_tokens"], usage["estimated"]))

    class Tools:
        unavailable = ()
        specs = ()

        def __init__(self, services: Any) -> None: ...

        async def open(self, workspace_id: Any) -> None: ...

        async def close(self) -> None: ...

        def find(self, name: str) -> Any:
            return SimpleNamespace(
                confirms=lambda arguments: False, server="s", remote=SimpleNamespace(title="t")
            )

        async def call(self, tool: Any, call: Any) -> Any:
            return SimpleNamespace(failed=False, text="result " * 10_000)

    monkeypatch.setattr(chat, "Toolbox", Tools)
    events = chat._turn(
        SimpleNamespace(ai=Ai()),  # type: ignore[arg-type]
        user=SimpleNamespace(user=SimpleNamespace(id=uuid4())),  # type: ignore[arg-type]
        workspace_id=uuid4(),
        conversation_id=uuid4(),
        key=SimpleNamespace(level="global", provider="openai", id=uuid4()),  # type: ignore[arg-type]
        model="m",
        settings=None,  # type: ignore[arg-type]
        system="s",
        messages=[],
        meta={},
    )
    deltas = 0
    async for event in events:
        deltas += b"event: delta" in event
        if stopped and deltas == 99:
            break
    await events.aclose()  # type: ignore[attr-defined]
    [(asked, told, estimated)] = recorded
    assert asked > 10_000
    assert told > 5_000
    assert estimated


async def test_an_answer_of_a_key_deleted_meanwhile_is_counted(
    app: FastAPI,
    client: httpx.AsyncClient,
    alice: Account,
    fake: FakeProvider,  # noqa: F811
) -> None:
    ai = app.state.services.ai
    key = await ai.get_key(UUID((await _add(client, alice)).json()["id"]))
    await ai.delete_key(key.id)
    await ai.record_usage(
        user_id=UUID(alice.user_id),
        workspace_id=UUID(alice.workspace_id),
        key=key,
        model="m",
        feature="chat",
        input_tokens=1,
        output_tokens=1,
        estimated=False,
    )
