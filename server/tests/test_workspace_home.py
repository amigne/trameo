"""The home page of a workspace (#99): chosen by an owner, opened by Home."""

from uuid import uuid4

import httpx
import pytest

from tests.conftest import Account, MakeAccount
from tests.test_ai import _team

pytestmark = pytest.mark.db


async def test_owners_choose_the_home_page(
    client: httpx.AsyncClient, alice: Account, make_account: MakeAccount
) -> None:
    workspace, (projet, _, _) = await _team(client, alice)
    editor = await make_account(workspace, "editor")
    path = f"/api/v1/workspaces/{workspace}/home"

    async def listed(account: Account) -> object:
        found = await client.get("/api/v1/workspaces", headers=account.headers)
        return next(w for w in found.json() if w["id"] == workspace)["home_page_id"]

    assert await listed(alice) is None
    refused = await client.put(path, headers=editor.headers, json={"page_id": str(projet)})
    assert refused.status_code == 403
    for wrong in (str(uuid4()), alice.workspace_id):
        bad = await client.put(path, headers=alice.headers, json={"page_id": wrong})
        assert bad.status_code == 422
        assert bad.json()["code"] == "home_not_a_page"

    chosen = await client.put(path, headers=alice.headers, json={"page_id": str(projet)})
    assert chosen.status_code == 200, chosen.text
    assert chosen.json()["home_page_id"] == str(projet)
    # Every member sees it.
    assert await listed(editor) == str(projet)

    cleared = await client.put(path, headers=alice.headers, json={"page_id": None})
    assert cleared.json()["home_page_id"] is None
    assert await listed(editor) is None
