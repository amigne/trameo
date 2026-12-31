"""Values no route takes (#901): refused with 422 by the common schemas, never a 500."""

from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from tests.conftest import Account

pytestmark = pytest.mark.db


async def _send(
    client: httpx.AsyncClient, method: str, path: str, account: Account | None, body: str
) -> httpx.Response:
    headers = {**(account.headers if account else {}), "Content-Type": "application/json"}
    return await client.request(method, path, headers=headers, content=body)


@pytest.mark.parametrize("bad", ["a\\u0000b", "a\\ud800b", "\\udfff"])
async def test_texts_in_bodies(client: httpx.AsyncClient, alice: Account, bad: str) -> None:
    signed_out = f'{{"email": "{bad}@example.org", "password": "a password"}}'
    password = f'{{"email": "a@example.org", "password": "{bad}"}}'
    for response in (
        await _send(client, "POST", "/api/v1/auth/login", None, signed_out),
        await _send(client, "POST", "/api/v1/auth/login", None, password),
        await _send(
            client, "POST", "/api/v1/auth/device", None, password[:-1] + f', "device": "{bad}"}}'
        ),
        await _send(client, "POST", "/api/v1/workspaces", alice, f'{{"name": "{bad}"}}'),
        await _send(client, "PATCH", "/api/v1/me", alice, f'{{"name": "{bad}"}}'),
        await _send(
            client, "POST", "/api/v1/me/tokens", alice, f'{{"name": "{bad}", "access": "read"}}'
        ),
    ):
        assert response.status_code == 422, response.text
        # The value is not sent back: it may be a password.
        assert "input" not in response.json()["detail"][0]


async def test_a_whole_emoji_is_a_text(client: httpx.AsyncClient, alice: Account) -> None:
    body = '{"name": "\\ud83c\\udf1e NaN \\\\u0000"}'
    created = await _send(client, "POST", "/api/v1/workspaces", alice, body)
    assert created.status_code == 201, created.text
    assert created.json()["name"] == "🌞 NaN \\u0000"


async def test_addresses(client: httpx.AsyncClient, alice: Account) -> None:
    images = f"/api/v1/workspaces/{alice.workspace_id}/images"
    huge = 2**63
    year_one = "0001-01-01T00:00:00%2B14:00"
    for path in (
        f"{images}?q=a%00b",
        f"{images}?offset={huge}",
        f"/api/v1/me/activity?start={year_one}&end=2026-01-01T00:00:00Z",
        "/api/v1/me/activity?start=2026-01-01T00:00:00Z&end=9999-12-31T23:59:59-14:00",
        "/api/v1/covers/external?url=https://%5B::1%5D:port/a.png",
        "/api/v1/covers/external?url=https://a%09b/a.png",
        f"/api/v1/covers/external?url=https://{'a' * 70}..example/a.png",
    ):
        response = await client.get(path, headers=alice.headers)
        assert response.status_code in (422, 502), (path, response.text)
        assert response.status_code == 422 or "covers" in path
    assert (
        await client.get(f"{images}?offset={huge - 1}", headers=alice.headers)
    ).status_code == 200
    read = await client.post(
        "/api/v1/notifications/read", headers=alice.headers, json={"ids": [huge]}
    )
    assert read.status_code == 422


def _numbers(schema: Any, schemas: dict[str, Any], path: str, seen: tuple[str, ...]) -> list[str]:
    """Where a schema takes an integer without a greatest value."""
    if not isinstance(schema, dict):
        return []
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        return [] if name in seen else _numbers(schemas[name], schemas, path, (*seen, name))
    found = []
    if schema.get("type") == "integer" and not {"maximum", "exclusiveMaximum"} & schema.keys():
        found.append(path)
    for part in ("anyOf", "allOf", "oneOf"):
        for item in schema.get(part, []):
            found += _numbers(item, schemas, path, seen)
    for name, item in schema.get("properties", {}).items():
        found += _numbers(item, schemas, f"{path}.{name}", seen)
    for part in ("items", "additionalProperties"):
        found += _numbers(schema.get(part), schemas, f"{path}[]", seen)
    return found


def test_every_whole_number_has_a_limit(app: FastAPI) -> None:
    """One that reaches the database without it answers 500 beyond a `bigint`."""
    api = app.openapi()
    schemas = api["components"]["schemas"]
    found: list[str] = []
    for path, operations in api["paths"].items():
        for method, operation in operations.items():
            for parameter in operation.get("parameters", []):
                if parameter["in"] != "header":
                    name = f"{method} {path} {parameter['name']}"
                    found += _numbers(parameter["schema"], schemas, name, ())
            for content in operation.get("requestBody", {}).get("content", {}).values():
                found += _numbers(content["schema"], schemas, f"{method} {path}", ())
    # Brought back between 1 and 200 by the route.
    assert found == ["get /api/v1/automations/{automation_id}/runs limit"]
