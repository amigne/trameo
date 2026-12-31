"""PDF made by the server (#2, ADR 0038), with a stand-in rendering service."""

import json
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text

from tests.conftest import Account, MakeAccount, attach_page
from trameo.api.v1.pages import _unwrap_synced
from trameo.pdf import PdfRenderer

pytestmark = pytest.mark.db

Handler = Callable[[httpx.Request], Any]


class FakeGotenberg:
    """Answers the health probe, and runs `on_render` for each conversion."""

    def __init__(self) -> None:
        self.up = True
        self.forms: list[dict[str, str]] = []
        self.on_render: Callable[[dict[str, str]], Any] | None = None

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200 if self.up else 503)
        assert request.url.path == "/forms/chromium/convert/url"
        form = _form(request)
        self.forms.append(form)
        if self.on_render is not None:
            await self.on_render(form)
        return httpx.Response(
            200, content=b"%PDF-1.7 fake", headers={"Content-Type": "application/pdf"}
        )


def _form(request: httpx.Request) -> dict[str, str]:
    """The text fields of a multipart body."""
    boundary = request.headers["content-type"].split("boundary=")[1].encode()
    fields: dict[str, str] = {}
    for part in request.content.split(b"--" + boundary):
        head, _, body = part.partition(b"\r\n\r\n")
        if b'name="' not in head:
            continue
        name = head.split(b'name="')[1].split(b'"')[0].decode()
        fields[name] = body.rstrip(b"\r\n").decode()
    return fields


@pytest.fixture
async def gotenberg(app: FastAPI) -> AsyncIterator[FakeGotenberg]:
    services = app.state.services
    fake = FakeGotenberg()
    real = services.pdf
    services.pdf = PdfRenderer(
        "http://gotenberg:3000", "http://caddy:8081", transport=httpx.MockTransport(fake)
    )
    try:
        yield fake
    finally:
        services.pdf = real
        await services.instance.set_pdf_export("browser", None)


async def _mode(client: httpx.AsyncClient, admin: Account, mode: str) -> httpx.Response:
    return await client.put("/api/v1/admin/pdf", headers=admin.headers, json={"mode": mode})


async def test_setting_needs_the_service(
    client: httpx.AsyncClient, admin: Account, alice: Account, gotenberg: FakeGotenberg
) -> None:
    shown = await client.get("/api/v1/admin/pdf", headers=admin.headers)
    assert shown.json() == {"mode": "browser", "renderer_available": True}
    instance = (await client.get("/api/v1/instance", headers=alice.headers)).json()
    assert instance["pdf_export"] == "browser"
    assert (await client.get("/api/v1/instance")).json()["pdf_export"] is None

    assert (await _mode(client, alice, "server")).status_code == 403
    chosen = await _mode(client, admin, "server")
    assert chosen.json() == {"mode": "server", "renderer_available": True}
    instance = (await client.get("/api/v1/instance", headers=alice.headers)).json()
    assert instance["pdf_export"] == "server"

    # The service goes away: browsers print again, the choice stays.
    gotenberg.up = False
    app_pdf = client._transport.app.state.services.pdf  # type: ignore[attr-defined]
    app_pdf.forget_health()
    instance = (await client.get("/api/v1/instance", headers=alice.headers)).json()
    assert instance["pdf_export"] == "browser"
    shown = await client.get("/api/v1/admin/pdf", headers=admin.headers)
    assert shown.json() == {"mode": "server", "renderer_available": False}
    refused = await _mode(client, admin, "server")
    assert refused.status_code == 409
    assert refused.json()["code"] == "pdf_renderer_unavailable"
    assert (await _mode(client, admin, "browser")).status_code == 200


async def test_pdf_of_a_page(
    migrated: str,
    client: httpx.AsyncClient,
    admin: Account,
    make_account: MakeAccount,
    gotenberg: FakeGotenberg,
) -> None:
    alice = await make_account()
    page_id = await attach_page(migrated, alice.workspace_id)
    other = await client.post("/api/v1/workspaces", headers=alice.headers, json={"name": "Other"})
    other_id = other.json()["id"]

    refused = await client.get(f"/api/v1/pages/{page_id}/pdf", headers=alice.headers)
    assert refused.status_code == 409
    assert refused.json()["code"] == "pdf_server_unavailable"
    assert (await _mode(client, admin, "server")).status_code == 200

    seen: dict[str, Any] = {}

    async def while_rendering(form: dict[str, str]) -> None:
        # The service prints with a read-only ticket, limited to the page's workspace.
        ticket = json.loads(form["extraHttpHeaders"])["Authorization"].removeprefix("Bearer ")
        seen["ticket"] = ticket
        bearer = {"Authorization": f"Bearer {ticket}"}
        printed = await client.get(f"/api/v1/pages/{page_id}/print-content", headers=bearer)
        seen["content"] = printed.status_code, printed.json()
        write = await client.patch(
            f"/api/v1/workspaces/{alice.workspace_id}", headers=bearer, json={"name": "No"}
        )
        seen["write"] = write.status_code
        elsewhere = await client.get(f"/api/v1/workspaces/{other_id}/pages", headers=bearer)
        seen["elsewhere"] = elsewhere.status_code
        again = await client.get(f"/api/v1/pages/{page_id}/pdf", headers=bearer)
        seen["again"] = again.status_code

    gotenberg.on_render = while_rendering
    response = await client.get(
        f"/api/v1/pages/{page_id}/pdf", headers={**alice.headers, "Accept-Language": "fr-CH"}
    )
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"%PDF")
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == "attachment; filename*=UTF-8''test.pdf"

    form = gotenberg.forms[-1]
    assert form["url"] == f"http://caddy:8081/print/{page_id}"
    assert form["waitForExpression"] == "window.trameoPrintReady === true"
    assert json.loads(form["extraHttpHeaders"])["Accept-Language"] == "fr-CH"
    assert seen["ticket"].startswith("trp_")
    status, content = seen["content"]
    assert status == 200
    assert content["title"] == "test"
    assert seen["write"] == 403
    assert seen["elsewhere"] == 404
    assert seen["again"] == 403

    # The ticket is dropped once the PDF is made.
    after = await client.get(
        f"/api/v1/pages/{page_id}/print-content",
        headers={"Authorization": f"Bearer {seen['ticket']}"},
    )
    assert after.status_code == 401

    # Another account cannot print a page it cannot read.
    bob = await make_account()
    hidden = await client.get(f"/api/v1/pages/{page_id}/pdf", headers=bob.headers)
    assert hidden.status_code == 404


@pytest.mark.parametrize("what", ["pdf", "print-content"])
async def test_a_page_in_the_trash_is_not_exported(
    migrated: str, app: FastAPI, client: httpx.AsyncClient, alice: Account, what: str
) -> None:
    """#871: as for the Markdown and CSV exports."""
    page_id = await attach_page(migrated, alice.workspace_id)
    async with app.state.services.engine.begin() as conn:
        await conn.execute(
            text("UPDATE pages SET trashed_at = now(), in_trash = true WHERE id = :id"),
            {"id": page_id},
        )
    refused = await client.get(f"/api/v1/pages/{page_id}/{what}", headers=alice.headers)
    assert (refused.status_code, refused.json()["code"]) == (404, "page_not_found")


async def test_rendering_failure(
    migrated: str,
    client: httpx.AsyncClient,
    admin: Account,
    alice: Account,
    gotenberg: FakeGotenberg,
) -> None:
    page_id = await attach_page(migrated, alice.workspace_id)
    assert (await _mode(client, admin, "server")).status_code == 200

    async def fail(form: dict[str, str]) -> None:
        raise httpx.ConnectError("down")

    gotenberg.on_render = fail
    response = await client.get(f"/api/v1/pages/{page_id}/pdf", headers=alice.headers)
    assert response.status_code == 502
    assert response.json()["code"] == "pdf_failed"


def test_synced_blocks_are_printed_as_their_content() -> None:
    paragraph = {"type": "paragraph", "content": [{"type": "text", "text": "shared"}]}
    doc = {
        "type": "doc",
        "content": [
            {"type": "heading", "attrs": {"level": 1}},
            {
                "type": "syncedBlock",
                "attrs": {"syncId": "x"},
                "content": [paragraph, {"type": "syncedBlock", "content": [paragraph]}],
            },
            {"type": "syncedBlock", "attrs": {"syncId": "empty"}},
            # The template content of a row (#347), and an empty one.
            {"type": "templateContent", "content": [paragraph]},
            {"type": "templateContent"},
        ],
    }
    assert _unwrap_synced(doc) == {
        "type": "doc",
        "content": [{"type": "heading", "attrs": {"level": 1}}, paragraph, paragraph, paragraph],
    }
