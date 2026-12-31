"""Translating a page without changing it (#1017, ADR 0063)."""

import asyncio
import base64
import json
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from pycrdt import Doc, Map, Text, XmlElement, XmlFragment

from tests.conftest import Account, MakeAccount
from tests.test_ai import FakeProvider, _add, _sse, _team, fake  # noqa: F401
from tests.test_ai_access import _restrict
from trameo.ai.languages import RIGHT_TO_LEFT, TRANSLATION_LANGUAGES
from trameo.ai.translation import (
    TranslationStore,
    batches,
    translation_answers,
    translation_prompt,
    translation_request,
)
from trameo.api.page_translation import forget_expired
from trameo.blocks import BlockRegistry, Node, fragment_to_json, installed_modules
from trameo.blocks.translation import (
    flattened,
    joined,
    rebuilt,
    segments_of,
    single_runs,
    translated,
)
from trameo.documents.tree import PAGES, SYNCED
from trameo.workspaces import root_doc_id

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "blocks"
registry = BlockRegistry(installed_modules())

TAG = re.compile(r"(</?[gx]\d+/?>|&\w+;)")


def upper(text: str) -> str:
    """A translation that keeps the tags."""
    return "".join(p if TAG.fullmatch(p) else p.upper() for p in TAG.split(text))


def _text_of(node: Any) -> str:
    return str(node.get("text", "")) + "".join(_text_of(c) for c in node.get("content") or [])


def _merged(node: Any) -> Any:
    """The same content with the texts of one format in one piece."""
    if not isinstance(node, dict) or not node.get("content"):
        return node
    out: list[Any] = []
    for child in map(_merged, node["content"]):
        last = out[-1] if out else None
        if (
            last
            and child.get("type") == last.get("type") == "text"
            and child.get("marks") == last.get("marks")
        ):
            out[-1] = {**last, "text": last["text"] + child["text"]}
        else:
            out.append(child)
    return {**node, "content": out}


def _translate(doc: Node, change: Callable[[str], str]) -> Node:
    answers = []
    for segment in segments_of(doc, registry):
        value = translated(segment, change(segment.text))
        assert value is not None, segment
        answers.append((segment, value))
    return rebuilt(doc, answers)


# --- Texts out of a content, and back ------------------------------------------------------


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("*.json")), ids=lambda p: p.stem)
def test_every_block_comes_back_as_it_was(path: Path) -> None:
    doc = json.loads(path.read_text(encoding="utf-8"))["doc"]
    before = json.dumps(doc)
    assert _merged(_translate(doc, lambda text: text)) == _merged(doc)
    assert json.dumps(doc) == before, "the original is not changed"


def _paragraph(*content: Any) -> Node:
    return {"type": "doc", "content": [{"type": "paragraph", "content": list(content)}]}


def _run(text: str, *marks: dict[str, Any]) -> dict[str, Any]:
    return {"type": "text", "text": text, **({"marks": list(marks)} if marks else {})}


LINK = {"type": "link", "attrs": {"href": "https://trameo.org"}}
CODE = {"type": "code"}


def test_only_words_are_sent() -> None:
    doc = _paragraph(
        _run("See "),
        _run("the site", LINK),
        _run(" or https://example.org/a?b=1, run "),
        _run("rm -rf", CODE),
        {"type": "mathInline", "attrs": {"latex": "a_1"}},
        {"type": "footnote", "attrs": {"note": "A <note>"}},
    )
    doc["content"].append({"type": "codeBlock", "content": [_run("print('hello')")]})
    doc["content"].append({"type": "paragraph", "content": [_run("42 %")]})
    texts = [s.text for s in segments_of(doc, registry)]
    assert texts == [
        "See <g1>the site</g1> or <x2/> run <x3/><x4/><x5/>",
        "A &lt;note&gt;",
    ]


def test_words_change_and_the_rest_stays() -> None:
    doc = _paragraph(
        _run("See "),
        _run("the site", LINK),
        _run(" & "),
        _run("code", CODE),
        {"type": "footnote", "attrs": {"note": "a note"}},
    )
    out = _translate(doc, upper)
    assert out["content"][0]["content"] == [
        _run("SEE "),
        _run("THE SITE", LINK),
        _run(" & "),
        _run("code", CODE),
        {"type": "footnote", "attrs": {"note": "A NOTE"}},
    ]


def test_an_answer_can_move_words_but_not_change_the_page() -> None:
    [segment] = segments_of(_paragraph(_run("a "), _run("red", LINK), _run(" car")), registry)
    assert segment.text == "a <g1>red</g1> car"
    assert translated(segment, "une voiture <g1>rouge</g1>") == [
        _run("une voiture "),
        _run("rouge", LINK),
    ]
    # A tag lost, doubled, unknown, badly closed or changed: refused.
    for bad in (
        "une voiture rouge",
        "<g1>une</g1> <g1>voiture</g1>",
        "<g1>rouge</g1> <g2>x</g2>",
        "<g1>rouge",
        "rouge</g1>",
        "<x1/> rouge",
        "<g1> </g1>",
        "",
    ):
        assert translated(segment, bad) is None, bad
    # Markup in an answer is only text.
    out = translated(segment, 'une <a href="javascript:x">voiture</a> <g1>rouge</g1>')
    assert isinstance(out, list)
    assert out[0]["text"] == 'une <a href="javascript:x">voiture</a> '
    assert "marks" not in out[0]


@pytest.mark.parametrize("text", ["a" * 400_000, "a@" + "." * 400_000, "a@" + "b." * 200_000])
def test_a_long_text_without_spaces_is_read_at_once(text: str) -> None:
    started = time.perf_counter()
    segments_of(_paragraph(_run(text)), registry)
    assert time.perf_counter() - started < 5


def test_a_text_whose_tags_are_lost_is_translated_run_by_run() -> None:
    [segment] = segments_of(
        _paragraph(_run("a "), _run("red", LINK), _run(" car "), _run("x", CODE)), registry
    )
    runs = single_runs(segment)
    assert [run.text for run in runs] == ["a ", "red", " car "]
    answers = ["une", "<g9>rouge", "voiture"]
    value = translated(segment, joined(segment, list(zip(runs, answers, strict=True))))
    assert value == [
        _run("une "),
        _run("<g9>rouge", LINK),
        _run(" voiture "),
        _run("x", CODE),
    ]


def test_blocks_from_elsewhere_become_part_of_the_page() -> None:
    synced = {"type": "syncedBlock", "attrs": {"syncId": "x"}}
    inner = {"type": "paragraph", "content": [_run("in")]}
    doc = {
        "type": "doc",
        "content": [
            {**synced, "content": [{**synced, "content": [inner]}, inner]},
            {"type": "blockquote", "content": [synced]},
        ],
    }
    assert flattened(doc, frozenset({"syncedBlock"}))["content"] == [
        inner,
        inner,
        {"type": "blockquote", "content": [{"type": "paragraph"}]},
    ]


# --- Requests ------------------------------------------------------------------------------


def test_requests_and_answers() -> None:
    assert batches({1: "a" * 6, 2: "b" * 6, 3: "c" * 30, 4: "d"}, 12) == [
        [(1, "a" * 6), (2, "b" * 6)],
        [(3, "c" * 30)],
        [(4, "d")],
    ]
    assert batches({}) == []
    asked = translation_request([(1, "un"), (2, "deux")])
    assert asked == '<s id="1">un</s>\n<s id="2">deux</s>'
    answer = 'Sure:\n<s id="1">one</s><s id="1">uno</s>\n<s id="7">seven</s><s id="2">two'
    assert translation_answers(answer, [1, 2]) == {1: "one"}
    assert "Arabic" in translation_prompt("ar")
    assert set(TRANSLATION_LANGUAGES) > RIGHT_TO_LEFT


# --- The API -------------------------------------------------------------------------------


class Translator(FakeProvider):
    """A model that writes every text in capitals; `spoil` changes its answers."""

    spoil: Callable[[str], str] | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if not request.url.path.endswith("/chat/completions"):
            return super().__call__(request)
        asked = json.loads(request.content)["messages"][-1]["content"]
        answer = re.sub(
            r'(<s id="\d+">)(.*?)(</s>)',
            lambda m: m[1] + upper(m[2]) + m[3],
            asked,
            flags=re.DOTALL,
        )
        self.answer = [self.spoil(answer) if self.spoil else answer]
        return super().__call__(request)

    @property
    def requests(self) -> int:
        return len(self.chats)


@pytest.fixture
def model(fake: FakeProvider, app: Any) -> Translator:  # noqa: F811
    translator = Translator()
    app.state.services.ai.transport = httpx.MockTransport(translator)
    return translator


async def _write(
    client: httpx.AsyncClient, doc_id: str, change: Callable[[Doc[Any]], None]
) -> None:
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    doc: Doc[Any] = Doc()
    doc.apply_update((await services.load_doc(doc_id)).get_update())
    before = doc.get_state()
    with doc.transaction():
        change(doc)
    await services.hub.apply_server_update(doc_id, doc.get_update(before), None)
    await services.projector.flush()


def _add_paragraph(text: str, name: str = "paragraph") -> Callable[[Doc[Any]], None]:
    def change(doc: Doc[Any]) -> None:
        from pycrdt import XmlText

        fragment = doc.get("content", type=XmlFragment)
        element = fragment.children.append(XmlElement(name))
        element.children.append(XmlText(text))

    return change


async def _ask(
    client: httpx.AsyncClient, user: Account, workspace: str, page: UUID, **body: Any
) -> list[tuple[str, Any]]:
    response = await client.post(
        "/api/v1/ai/translation",
        headers=user.headers,
        json={"workspace_id": workspace, "page_id": str(page), "language": "de", **body},
    )
    assert response.status_code == 200, response.text
    return [
        (b.split("\n", 1)[0].removeprefix("event: "), json.loads(b.split("\n", 1)[1][6:]))
        for b in response.text.strip().split("\n\n")
    ]


async def _look(
    client: httpx.AsyncClient, user: Account, workspace: str, page: UUID, language: str = "de"
) -> Any:
    response = await client.get(
        "/api/v1/ai/translation",
        headers=user.headers,
        params={"workspace_id": workspace, "page_id": str(page), "language": language},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _content(translation: Any) -> Any:
    doc: Doc[Any] = Doc()
    doc.apply_update(base64.b64decode(translation["content"]))
    return fragment_to_json(doc.get("content", type=XmlFragment))


@pytest.mark.db
async def test_a_translation_is_shared_and_leaves_the_page_alone(
    client: httpx.AsyncClient, model: Translator, alice: Account, make_account: MakeAccount
) -> None:
    workspace, (page, _, _) = await _team(client, alice)
    reader = await make_account(workspace, "viewer")
    await _add(client, alice)
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    before = [
        (await services.load_doc(d)).get_update() for d in (str(page), root_doc_id(UUID(workspace)))
    ]

    params = {"workspace_id": workspace, "page_id": str(page)}
    offered = await client.get("/api/v1/ai/translation", headers=alice.headers, params=params)
    assert offered.json()["available"]
    status = await _look(client, alice, workspace, page)
    assert status["available"]
    assert status["ready"] == []
    assert status["translation"] is None
    assert "de" in status["languages"]

    events = await _ask(client, alice, workspace, page)
    assert [name for name, _ in events] == ["meta", "progress", "progress", "done"]
    assert events[-2][1] == {"done": 2, "total": 2}
    done = events[-1][1]["translation"]
    assert (done["title"], done["language"], done["direction"]) == ("PROJET", "de", "ltr")
    assert _text_of(_content(done)) == "LE BUDGET EST DE 42 FRANCS."
    assert model.requests == 1
    assert "German" in model.chats[0]["body"]["messages"][0]["content"]

    # The page did not change, and the usage is counted.
    after = [
        (await services.load_doc(d)).get_update() for d in (str(page), root_doc_id(UUID(workspace)))
    ]
    assert after == before
    usage = await client.get("/api/v1/ai/usage", headers=alice.headers)
    assert usage.json()[0]["input_tokens"] == 40

    # Again, and for a reader without a key: no request.
    assert [name for name, _ in await _ask(client, alice, workspace, page)] == ["done"]
    seen = await _look(client, reader, workspace, page)
    assert seen["reason"] == "no_key"
    assert seen["ready"] == ["de"]
    assert seen["translation"]["title"] == "PROJET"
    assert (await _ask(client, reader, workspace, page))[0][1]["translation"] == done
    assert model.requests == 1
    # Another language is another translation.
    refused = await client.post(
        "/api/v1/ai/translation",
        headers=reader.headers,
        json={"workspace_id": workspace, "page_id": str(page), "language": "it"},
    )
    assert (refused.status_code, refused.json()["code"]) == (409, "ai_no_key")


@pytest.mark.db
async def test_a_change_expires_the_translations(
    client: httpx.AsyncClient, model: Translator, alice: Account
) -> None:
    workspace, (page, other, _) = await _team(client, alice)
    await _add(client, alice)
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    root = root_doc_id(UUID(workspace))
    synced = str(uuid4())

    def register(doc: Doc[Any]) -> None:
        doc.get(SYNCED, type=Map)[synced] = Map({"createdAt": 1.0})

    def show(doc: Doc[Any]) -> None:
        doc.get("content", type=XmlFragment).children.append(
            XmlElement("syncedBlock", {"syncId": synced})
        )

    await _write(client, root, register)
    await _write(client, synced, _add_paragraph("Partagé."))
    await _write(client, str(page), show)
    done = (await _ask(client, alice, workspace, page))[-1][1]["translation"]
    assert _text_of(_content(done)).endswith("PARTAGÉ.")
    assert "syncedBlock" not in json.dumps(_content(done))

    async def fresh() -> bool:
        return (await _look(client, alice, workspace, page))["translation"] is not None

    # Another page changes nothing.
    await _write(client, str(other), _add_paragraph("Plus."))
    assert await fresh()

    def rename(doc: Doc[Any]) -> None:
        title = doc.get(PAGES, type=Map)[str(page)]["title"]
        title += " 2"

    for doc_id, change in (
        (root, rename),
        (str(page), _add_paragraph("Fin.")),
        (synced, _add_paragraph("Encore.")),
        (str(page), _add_paragraph("Titre", "heading")),
    ):
        assert await fresh()
        await _write(client, doc_id, change)
        assert not await fresh()
        assert (await _look(client, alice, workspace, page))["ready"] == []
        await _ask(client, alice, workspace, page)

    # The clean-up only removes what expired, and a page deleted for good takes the rest.
    store = TranslationStore(services.engine)
    await _ask(client, alice, workspace, other)
    assert await store.count() >= 2
    await _write(client, str(other), _add_paragraph("Changé."))
    assert await forget_expired(services) >= 1
    assert await fresh()

    def purge(doc: Doc[Any]) -> None:
        del doc.get(PAGES, type=Map)[str(page)]

    await _write(client, root, purge)
    assert page not in await store.pages(None, 1000)


@pytest.mark.db
async def test_a_translation_is_whole_or_not_kept(
    client: httpx.AsyncClient, model: Translator, alice: Account
) -> None:
    workspace, (page, _, _) = await _team(client, alice)
    await _add(client, alice)
    # Several requests, and texts left out of the first answers.
    for i in range(12):
        await _write(client, str(page), _add_paragraph(f"Texte {i} " + "mot " * 300))
    model.spoil = lambda answer: (
        answer.replace('<s id="5">', "<z>") if len(answer) > 2000 else answer
    )
    events = await _ask(client, alice, workspace, page)
    assert events[-1][0] == "done"
    assert _text_of(_content(events[-1][1]["translation"])).count("TEXTE") == 12
    assert model.requests > 4

    # A model that never keeps the tags: run by run.
    await _write(client, str(page), _add_paragraph("Fin."))
    model.spoil = lambda answer: re.sub(r"</?[gx]\d+/?>", "", answer)
    events = await _ask(client, alice, workspace, page)
    assert events[-1][0] == "done"
    marks = [
        n for n in _content(events[-1][1]["translation"])["content"][0]["content"] if n.get("marks")
    ]
    assert marks[0]["text"] == "42"
    assert marks[0]["marks"][0]["type"] == "bold"

    # One text never translated: nothing is kept.
    await _write(client, str(page), _add_paragraph("Impossible."))
    model.spoil = lambda answer: re.sub(r'<s id="\d+">IMPOSSIBLE.*?</s>', "", answer)
    events = await _ask(client, alice, workspace, page)
    assert events[-1] == ("error", {"reason": "translation_incomplete"})
    assert (await _look(client, alice, workspace, page))["translation"] is None

    # A refusal of the provider.
    model.fail_chat = 429
    events = await _ask(client, alice, workspace, page)
    assert events[-1][0] == "error"
    assert (await _look(client, alice, workspace, page))["ready"] == []


@pytest.mark.db
async def test_two_readers_at_once_make_one_translation(
    client: httpx.AsyncClient, model: Translator, alice: Account
) -> None:
    workspace, (page, _, _) = await _team(client, alice)
    await _add(client, alice)
    both = await asyncio.gather(*(_ask(client, alice, workspace, page) for _ in range(2)))
    assert [events[-1][0] for events in both] == ["done", "done"]
    assert model.requests == 1


@pytest.mark.db
async def test_the_rules_of_ai_apply(
    client: httpx.AsyncClient,
    model: Translator,
    alice: Account,
    make_account: MakeAccount,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, (page, _, _) = await _team(client, alice)
    await _add(client, alice)
    await _ask(client, alice, workspace, page)
    body = {"workspace_id": workspace, "page_id": str(page), "language": "de"}

    async def refused(user: Account = alice, **change: Any) -> tuple[int, str]:
        response = await client.post(
            "/api/v1/ai/translation", headers=user.headers, json={**body, **change}
        )
        return response.status_code, response.json()["code"]

    assert await refused(language="xx") == (422, "ai_unknown_language")
    stranger = await make_account()
    assert (await refused(stranger))[0] in (403, 404)

    # A page closed to AI: not even what was translated before.
    await _restrict(client, workspace, page, "off")
    status = await _look(client, alice, workspace, page)
    assert (status["reason"], status["ready"], status["translation"]) == ("page_disabled", [], None)
    assert await refused() == (409, "ai_page_disabled")

    # Local models only: shown from the translations made, not made again online.
    await _restrict(client, workspace, page, "local")
    status = await _look(client, alice, workspace, page)
    assert status["reason"] == "no_local_key"
    assert status["translation"] is not None
    assert await refused(language="it") == (409, "ai_no_local_key")

    # Turned off in the workspace.
    await _restrict(client, workspace, page, "all")
    off = await client.put(
        f"/api/v1/ai/workspaces/{workspace}/settings",
        headers=alice.headers,
        json={"disabled": True},
    )
    assert off.status_code == 200, off.text
    assert (await _look(client, alice, workspace, page))["translation"] is None
    assert await refused() == (409, "ai_workspace_disabled")


@pytest.mark.db
async def test_the_model_at_an_address_of_ones_own_translates_for_oneself(
    client: httpx.AsyncClient,
    model: Translator,
    alice: Account,
    make_account: MakeAccount,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, (page, _, _) = await _team(client, alice)
    reader = await make_account(workspace, "viewer")
    added = await _add(client, reader, provider="custom", base_url="https://8.8.8.8/v1")
    assert added.status_code == 201, added.text
    assert (await _ask(client, reader, workspace, page))[-1][0] == "done"
    assert (await _look(client, reader, workspace, page))["translation"] is not None
    status = await _look(client, alice, workspace, page)
    assert status["ready"] == []
    assert status["translation"] is None
    # Hers is shared, and theirs is no longer shown to them.
    await _add(client, alice)
    model.spoil = lambda answer: answer.replace("PROJET", "PROJEKT")
    await _ask(client, alice, workspace, page)
    assert (await _look(client, reader, workspace, page))["translation"]["title"] == "PROJEKT"


@pytest.mark.db
async def test_a_page_showing_what_ai_may_not_read_is_refused(
    client: httpx.AsyncClient, model: Translator, alice: Account
) -> None:
    """A row shows the content of a template closed to AI (#347, #670)."""
    workspace, _ = await _team(client, alice)
    await _add(client, alice)
    database, template, row = str(uuid4()), str(uuid4()), str(uuid4())

    def tree(doc: Doc[Any]) -> None:
        pages = doc.get(PAGES, type=Map)
        pages[database] = Map(
            {"kind": "database", "title": Text("Base"), "contentTemplate": template, "order": "a8"}
        )
        pages[template] = Map(
            {"title": Text("Modèle"), "parent": database, "template": True, "order": "a0"}
        )
        pages[row] = Map({"title": Text("Ligne"), "parent": database, "order": "a1"})

    await _write(client, root_doc_id(UUID(workspace)), tree)
    await _write(client, template, _add_paragraph("Depuis le modèle."))
    await _write(
        client,
        row,
        lambda doc: doc.get("content", type=XmlFragment).children.append(
            XmlElement("templateContent")
        ),
    )
    events = await _ask(client, alice, workspace, UUID(row))
    assert _text_of(_content(events[-1][1]["translation"])) == "DEPUIS LE MODÈLE."
    await _restrict(client, workspace, UUID(template), "off")
    sent = model.requests
    events = await _ask(client, alice, workspace, UUID(row), language="it")
    assert events[-1] == ("error", {"reason": "page_restricted"})
    assert model.requests == sent
