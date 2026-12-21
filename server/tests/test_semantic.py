"""Semantic search (ADR 0033, #121): chunking, embedding adapters, the index kept by the
worker, permission filtering, hybrid ranking, the chatbot's passages and sources, and the
template of a location sent to the assistant."""

import json
import os
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc, Map, XmlFragment
from sqlalchemy import text

from tests.conftest import Account, MakeAccount
from tests.test_search import _page_doc, _paragraphs, _settle, _write
from trameo.ai import AiService, AiSettings, KeyBox, ProviderError
from trameo.ai.providers import Endpoint, ModelInfo, embed, list_models
from trameo.blocks import write_fragment
from trameo.documents.tree import CONTENT, NewItem, add_items
from trameo.jobs.semantic import call_size, run_semantic_index
from trameo.search.semantic import (
    CHUNK_CHARS,
    MAX_CHUNKS,
    SemanticIndex,
    chunk_text,
    embedding_input,
    model_tag,
    page_label,
)

KEY = "sk-test-0123456789abcd"
EMBEDDING_MODEL = "text-embedding-3-small"

# --- Chunking -------------------------------------------------------------------------------


def test_short_text_is_one_chunk() -> None:
    assert chunk_text("Une ligne.\n\nUne autre.") == ["Une ligne.\n\nUne autre."]
    assert chunk_text("   ") == []
    assert embedding_input("Titre", "texte") == "Titre\n\ntexte"
    assert embedding_input("  ", "texte") == "texte"


def test_long_text_is_cut_on_boundaries_with_overlap() -> None:
    paragraphs = [f"Paragraphe {i}. " + "mot " * 60 for i in range(40)]
    chunks = chunk_text("\n\n".join(paragraphs))
    assert len(chunks) > 5
    assert all(len(c) <= CHUNK_CHARS + 50 for c in chunks)
    # Nothing is lost, and consecutive chunks share their boundary paragraph when short.
    for i in range(40):
        assert any(f"Paragraphe {i}." in c for c in chunks)
    # A paragraph longer than a chunk is cut on sentences, then words.
    sentences = " ".join(f"Phrase numéro {i} assez longue pour remplir." for i in range(200))
    long = chunk_text(sentences)
    assert all(len(c) <= CHUNK_CHARS + 50 for c in long)
    assert long[0].startswith("Phrase numéro 0")
    words = chunk_text("x" * (CHUNK_CHARS * 3))
    assert [len(c) for c in words] == [CHUNK_CHARS] * 3


def test_very_long_page_is_cut_at_the_chunk_limit() -> None:
    chunks = chunk_text("\n\n".join("y " * 500 for _ in range(MAX_CHUNKS * 2)))
    assert len(chunks) == MAX_CHUNKS


# --- Adapters -------------------------------------------------------------------------------


def test_embedding_models_are_listed_but_never_chat() -> None:
    stored = ModelInfo.of({"id": "text-embedding-3-small", "context": 8191}, "openai")
    assert stored is not None
    assert stored.embedding
    assert stored.chat
    assert not ModelInfo.of({"id": "gpt-5"}, "openai").embedding  # type: ignore[union-attr]
    assert not ModelInfo.of({"id": "embed-x"}, "anthropic").embedding  # type: ignore[union-attr]
    assert ModelInfo.of({"id": "m", "embedding": True}, "custom").embedding  # type: ignore[union-attr]


async def test_openai_and_gemini_embeddings() -> None:
    seen: list[tuple[str, dict[str, Any]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        seen.append((request.url.path, body))
        if request.url.path == "/v1/models":
            return httpx.Response(
                200, json={"data": [{"id": "gpt-5"}, {"id": "text-embedding-3-small"}]}
            )
        if request.url.path == "/v1/embeddings":
            # Out of order: the adapter sorts by index.
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"index": 1, "embedding": [0.0, 1.0]},
                        {"index": 0, "embedding": [1.0, 0.0]},
                    ],
                    "usage": {"prompt_tokens": 7, "total_tokens": 7},
                },
            )
        if request.url.path.endswith(":batchEmbedContents"):
            return httpx.Response(
                200, json={"embeddings": [{"values": [0.5, 0.5]} for _ in body["requests"]]}
            )
        if request.url.path == "/v1beta/models":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-embedding-001",
                            "supportedGenerationMethods": ["embedContent"],
                        }
                    ]
                },
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        openai = Endpoint("openai", "https://api.openai.com/v1", KEY, client)
        models = {m.id: m for m in await list_models(openai)}
        assert models["text-embedding-3-small"].embedding
        assert not models["text-embedding-3-small"].chat
        assert not models["gpt-5"].embedding
        found = await embed(openai, "text-embedding-3-small", ["a", "b"])
        assert found.vectors == [[1.0, 0.0], [0.0, 1.0]]
        assert found.usage.input_tokens == 7
        assert seen[-1][1] == {"model": "text-embedding-3-small", "input": ["a", "b"]}

        gemini = Endpoint("gemini", "https://generativelanguage.googleapis.com", KEY, client)
        assert [m.embedding for m in await list_models(gemini)] == [True]
        found = await embed(gemini, "gemini-embedding-001", ["un texte"])
        assert found.vectors == [[0.5, 0.5]]
        assert found.usage.estimated
        assert seen[-1][1]["requests"][0]["model"] == "models/gemini-embedding-001"

        with pytest.raises(ProviderError) as refused:
            await embed(Endpoint("anthropic", "https://x", KEY, client), "m", ["a"])
        assert refused.value.reason == "not_supported"
        assert (await embed(openai, "m", [])).vectors == []


async def test_voyage_embeddings() -> None:
    seen: list[tuple[str, dict[str, Any], str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append((request.url.path, body, request.headers.get("authorization")))
        if request.url.path != "/v1/embeddings":
            return httpx.Response(404)
        return httpx.Response(
            200,
            json={
                "object": "list",
                "data": [
                    {"object": "embedding", "index": i, "embedding": [float(i), 1.0]}
                    for i in reversed(range(len(body["input"])))
                ],
                "model": body["model"],
                "usage": {"total_tokens": 11},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        voyage = Endpoint("voyage", "https://api.voyageai.com/v1", KEY, client)
        # No model list: the key is proved by a one-word request, the models are known.
        models = await list_models(voyage)
        assert seen[-1][1] == {"model": "voyage-4-lite", "input": ["ping"], "input_type": "query"}
        assert seen[-1][2] == f"Bearer {KEY}"
        assert models[0].id == "voyage-4-large"
        assert all(m.embedding and not m.chat for m in models)
        # Passages and questions are told apart.
        found = await embed(voyage, "voyage-4-large", ["a", "b"])
        assert found.vectors == [[0.0, 1.0], [1.0, 1.0]]
        assert (found.usage.input_tokens, found.usage.estimated) == (11, False)
        assert seen[-1][1]["input_type"] == "document"
        await embed(voyage, "voyage-4-large", ["une question"], "query")
        assert seen[-1][1]["input_type"] == "query"
    # A stored Voyage model is an embedding model whatever its name.
    assert ModelInfo.of({"id": "voyage-4-large", "chat": False}, "voyage").embedding  # type: ignore[union-attr]


def test_embedding_settings() -> None:
    settings = AiSettings.of({"embedding_key": "k", "embedding_model": "m"})
    assert settings.embedding == ("k", "m")
    assert AiSettings.of({"embedding_key": "k"}).embedding is None
    off = AiSettings.of({"embedding_key": "k", "embedding_model": "m", "semantic_enabled": False})
    assert off.embedding is None
    assert off.as_json()["embedding_model"] == "m"


# --- A provider that embeds by meaning --------------------------------------------------------

# Words of the same subject share a dimension: "mettre fin à un contrat" is close to
# "résilier un abonnement" without a word in common.
SUBJECTS = [
    ("résili", "annul", "fin", "contrat", "abonnement", "termin"),
    ("budget", "franc", "argent", "dépense"),
    ("recette", "cuisine", "gâteau", "farine"),
    ("réunion", "ordre du jour", "participant", "décision"),
]


def meaning(value: str) -> list[float]:
    folded = value.lower()
    return [float(sum(folded.count(w) for w in words)) for words in SUBJECTS] + [0.1]


def _sse(*events: Any) -> bytes:
    return b"".join(
        f"data: {e if isinstance(e, str) else json.dumps(e)}\n\n".encode() for e in events
    )


@dataclass
class Embedder:
    """An OpenAI-compatible provider: one chat model, one embedding model."""

    embedded: list[str] = field(default_factory=list)
    chats: list[dict[str, Any]] = field(default_factory=list)
    fail: bool = False
    # Refuses calls of more texts, like a provider's rate limit on tokens per minute.
    limit: int | None = None
    # Refuses every call after this many (then accepts again): a limit per minute.
    fail_after: int | None = None
    _calls: int = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "model-a"}, {"id": EMBEDDING_MODEL}]})
        body = json.loads(request.content)
        if request.url.path.endswith("/embeddings"):
            if self.fail:
                return httpx.Response(503)
            if self.limit is not None and len(body["input"]) > self.limit:
                return httpx.Response(429)
            if self.fail_after is not None:
                self._calls += 1
                if self._calls > self.fail_after:
                    self._calls = 0
                    return httpx.Response(429)
            self.embedded += body["input"]
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"index": i, "embedding": meaning(t)} for i, t in enumerate(body["input"])
                    ],
                    "usage": {"prompt_tokens": 3 * len(body["input"])},
                },
            )
        self.chats.append(body)
        return httpx.Response(
            200,
            content=_sse(
                {"choices": [{"delta": {"content": "Voir la page."}}]},
                {"choices": [], "usage": {"prompt_tokens": 40, "completion_tokens": 4}},
                "[DONE]",
            ),
        )


@pytest.fixture
async def embedder(app: FastAPI) -> AsyncIterator[Embedder]:
    services = app.state.services
    previous = services.ai
    provider = Embedder()
    services.ai = AiService(services.engine, KeyBox(os.urandom(32)), httpx.MockTransport(provider))
    services.indexer.delay = 0.05
    yield provider
    services.ai = previous
    async with services.engine.begin() as conn:
        for table in (
            "page_embeddings",
            "page_embedding_sources",
            "ai_usage",
            "ai_keys",
            "ai_settings",
            "ai_workspace_settings",
        ):
            await conn.execute(text(f"DELETE FROM {table}"))  # noqa: S608 - fixed names


async def _global_key(client: httpx.AsyncClient, admin: Account) -> dict[str, Any]:
    added = await client.post(
        "/api/v1/ai/keys",
        headers=admin.headers,
        json={"provider": "openai", "secret": KEY, "level": "global", "default_model": "model-a"},
    )
    assert added.status_code == 201, added.text
    return dict(added.json())


async def _settings(client: httpx.AsyncClient, admin: Account, **changes: Any) -> httpx.Response:
    settings = (await client.get("/api/v1/admin/ai/settings", headers=admin.headers)).json()
    settings.pop("available")
    settings.pop("index")
    settings.update(changes)
    return await client.put("/api/v1/admin/ai/settings", headers=admin.headers, json=settings)


@dataclass
class Workspace:
    id: str
    root: str
    pages: dict[str, UUID]


async def _workspace(app: FastAPI, client: httpx.AsyncClient, owner: Account) -> Workspace:
    """A workspace of the owner: pages on several subjects, a trashed page, a template, and
    a folder whose new pages are made from a template inheriting from another one."""
    created = await client.post(
        "/api/v1/workspaces", headers=owner.headers, json={"name": "Sémantique"}
    )
    assert created.status_code == 201, created.text
    workspace = created.json()
    ids = {
        name: uuid4()
        for name in (
            "resilier",
            "budget",
            "recette",
            "corbeille",
            "modele",
            "reunions",
            "lundi",
            "modele_reunion",
            "modele_base",
        )
    }
    root: Doc[Any] = Doc()
    add_items(
        root,
        [
            NewItem(ids["resilier"], "page", "Résilier un abonnement"),
            NewItem(ids["budget"], "page", "Budget"),
            NewItem(ids["recette"], "page", "Recette du gâteau"),
            NewItem(ids["corbeille"], "page", "Annulation jetée"),
            NewItem(ids["modele"], "page", "Modèle de résiliation", template=True),
            NewItem(ids["reunions"], "folder", "Réunions"),
            NewItem(ids["lundi"], "page", "Réunion du lundi", parent_id=ids["reunions"]),
            NewItem(ids["modele_reunion"], "page", "Modèle réunion", template=True),
            NewItem(ids["modele_base"], "page", "Base de réunion", template=True),
        ],
        None,
    )
    entries = root.get("pages", type=Map)
    entries[str(ids["corbeille"])]["trashedAt"] = 1.0
    entries[str(ids["reunions"])]["defaultTemplate"] = str(ids["modele_reunion"])
    entries[str(ids["modele_reunion"])]["templateParent"] = str(ids["modele_base"])
    await _write(app, workspace["root_doc_id"], root)
    contents = {
        "resilier": ("Pour annuler l'abonnement, écrire au service client avant la fin du mois.",),
        "budget": ("Le budget est de 42 francs.",),
        "recette": ("Farine, sucre et œufs pour la recette.",),
        "corbeille": ("Annuler un abonnement, fin du contrat.",),
        "modele": ("Résilier le contrat : annulation de l'abonnement.",),
        "lundi": ("Réunion d'équipe.",),
        "modele_reunion": ("{{PARENT}}", "Participants", "Décisions"),
        "modele_base": ("Ordre du jour",),
    }
    for name, paragraphs in contents.items():
        await _write(app, str(ids[name]), _page_doc(*paragraphs))
    await _settle(app)
    return Workspace(workspace["id"], workspace["root_doc_id"], ids)


async def _edit(app: FastAPI, page_id: UUID, *paragraphs: str) -> None:
    """Replaces the content of a page, as an editor does. (Writing a new document would add
    its paragraphs to the old ones, in an order that depends on the random ids of clients.)"""
    doc: Doc[Any] = Doc()
    doc.apply_update((await app.state.services.load_doc(str(page_id))).get_update())
    with doc.transaction():
        fragment = doc.get(CONTENT, type=XmlFragment)
        while len(fragment.children):
            del fragment.children[0]
        write_fragment(fragment, _paragraphs(*paragraphs))
    await _write(app, str(page_id), doc)


async def _indexed(app: FastAPI, workspace: Workspace) -> dict[UUID, int]:
    async with app.state.services.engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT e.page_id, count(*) FROM page_embeddings e "
                "JOIN pages p ON p.id = e.page_id WHERE p.workspace_id = :w GROUP BY e.page_id"
            ),
            {"w": UUID(workspace.id)},
        )
        return {row[0]: int(row[1]) for row in rows}


async def _by_meaning(
    client: httpx.AsyncClient, account: Account, q: str, workspace_id: str
) -> dict[str, Any]:
    response = await client.get(
        "/api/v1/search/semantic",
        params={"q": q, "workspace_id": workspace_id},
        headers=account.headers,
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


def _events(response: httpx.Response) -> list[tuple[str, Any]]:
    assert response.status_code == 200, response.text
    events = []
    for block in response.text.strip().split("\n\n"):
        name, data = block.split("\n", 1)
        events.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return events


# --- The index and search by meaning ----------------------------------------------------------


@pytest.mark.db
async def test_index_search_and_permissions(
    app: FastAPI,
    client: httpx.AsyncClient,
    embedder: Embedder,
    admin: Account,
    alice: Account,
    make_account: MakeAccount,
) -> None:
    services = app.state.services
    space = await _workspace(app, client, alice)
    key = await _global_key(client, admin)
    models = {m["id"]: m for m in key["models"]}
    assert models[EMBEDDING_MODEL]["embedding"] is True
    assert models[EMBEDDING_MODEL]["chat"] is False

    # Off until the administrator chooses a model: nothing is sent.
    assert (await run_semantic_index(services.engine, services.ai, only=UUID(space.id))).pages == 0
    assert embedder.embedded == []
    assert (await _by_meaning(client, alice, "contrat", space.id)) == {
        "available": False,
        "hits": [],
    }

    # Only an embedding model of a global key can be chosen.
    refused = await _settings(client, admin, embedding_key=key["id"], embedding_model="model-a")
    assert refused.status_code == 422
    assert refused.json()["code"] == "ai_bad_embedding"
    saved = await _settings(client, admin, embedding_key=key["id"], embedding_model=EMBEDDING_MODEL)
    assert saved.status_code == 200, saved.text
    assert saved.json()["index"]["pending"] >= 5

    report = await run_semantic_index(services.engine, services.ai, only=UUID(space.id))
    assert report.error is None
    assert report.pages >= 5
    indexed = await _indexed(app, space)
    p = space.pages
    # Trash and templates are left out; the folder has no text but is indexed (no chunk).
    assert set(indexed) == {p["resilier"], p["budget"], p["recette"], p["lundi"]}
    # Each chunk is embedded with its page title first.
    assert any(t.startswith("Résilier un abonnement\n\n") for t in embedder.embedded)
    # Indexing is counted on the key, without a person.
    async with services.engine.connect() as conn:
        usage = (
            await conn.execute(
                text("SELECT user_id, feature, input_tokens FROM ai_usage WHERE feature = 'embed'")
            )
        ).all()
    assert usage
    assert all(row.user_id is None for row in usage)

    # Nothing changed: nothing is sent again.
    embedder.embedded.clear()
    assert (await run_semantic_index(services.engine, services.ai, only=UUID(space.id))).pages == 0
    assert embedder.embedded == []

    # Found by meaning, not by words.
    lexical = await client.get(
        "/api/v1/search",
        params={"q": "mettre fin à un contrat", "workspace_id": space.id},
        headers=alice.headers,
    )
    assert lexical.json()["hits"] == []
    found = await _by_meaning(client, alice, "mettre fin à un contrat", space.id)
    assert found["available"] is True
    assert found["hits"][0]["title"] == "Résilier un abonnement"
    assert "annuler" in found["hits"][0]["snippet"]
    titles = [h["title"] for h in found["hits"]]
    assert "Annulation jetée" not in titles
    assert "Modèle de résiliation" not in titles
    assert len(titles) == len(set(titles))
    # The question is a request of the person, on their quota of the key.
    async with services.engine.connect() as conn:
        mine = await conn.scalar(
            text("SELECT count(*) FROM ai_usage WHERE feature = 'embed' AND user_id = :u"),
            {"u": UUID(alice.user_id)},
        )
    assert mine == 1
    # The same query again comes from the cache.
    embedder.embedded.clear()
    await _by_meaning(client, alice, "mettre fin à un contrat", space.id)
    assert embedder.embedded == []

    # Another account sees nothing of this workspace, even naming it.
    bob = await make_account()
    assert (await _by_meaning(client, bob, "contrat abonnement", space.id))["hits"] == []
    # A viewer of the workspace sees its pages.
    viewer = await make_account(space.id, "viewer")
    hits = (await _by_meaning(client, viewer, "recette de cuisine", space.id))["hits"]
    assert hits[0]["title"] == "Recette du gâteau"

    # An edit is embedded again, once (the new accounts' own pages first).
    await _settle(app)
    await run_semantic_index(services.engine, services.ai, only=UUID(space.id))
    await _edit(app, p["budget"], "Le budget de la cuisine : farine.")
    await _settle(app)
    embedder.embedded.clear()
    edited = await run_semantic_index(services.engine, services.ai, only=UUID(space.id))
    assert edited.pages == 1, embedder.embedded
    assert all(t.startswith("Budget\n\n") for t in embedder.embedded)

    # A page moved to the trash leaves the index and the results at once.
    root = await services.load_doc(space.root)
    trashed: Doc[Any] = Doc()
    trashed.apply_update(root.get_update())
    trashed.get("pages", type=Map)[str(p["recette"])]["trashedAt"] = 2.0
    await _write(app, space.root, trashed)
    await _settle(app)
    hits = (await _by_meaning(client, alice, "recette gâteau farine", space.id))["hits"]
    assert "Recette du gâteau" not in [h["title"] for h in hits]
    await run_semantic_index(services.engine, services.ai, only=UUID(space.id))
    assert p["recette"] not in await _indexed(app, space)

    # A provider error stops the run: the next one tries again.
    await _edit(app, p["lundi"], "Réunion : décisions prises.")
    await _settle(app)
    embedder.fail = True
    failed = await run_semantic_index(services.engine, services.ai, only=UUID(space.id))
    assert failed.error == "provider_unavailable"
    assert failed.pages == 0
    # The question then falls back on words alone.
    hits = (await _by_meaning(client, alice, "abonnement résilier nouveau", space.id))["hits"]
    assert hits[0]["title"] == "Résilier un abonnement"
    embedder.fail = False
    assert (await run_semantic_index(services.engine, services.ai, only=UUID(space.id))).pages == 1

    # The owner turns AI off in the workspace: its pages leave the index.
    off = await client.put(
        f"/api/v1/ai/workspaces/{space.id}/settings",
        headers=alice.headers,
        json={"disabled": True},
    )
    assert off.status_code == 200, off.text
    assert (await _by_meaning(client, alice, "contrat", space.id))["hits"] == []
    await run_semantic_index(services.engine, services.ai, only=UUID(space.id))
    assert await _indexed(app, space) == {}
    await client.put(
        f"/api/v1/ai/workspaces/{space.id}/settings",
        headers=alice.headers,
        json={"disabled": False},
    )
    await run_semantic_index(services.engine, services.ai, only=UUID(space.id))
    assert p["resilier"] in await _indexed(app, space)

    # Turned off: kept, neither updated nor searched.
    assert (await _settings(client, admin, semantic_enabled=False)).status_code == 200
    assert (await _by_meaning(client, alice, "contrat", space.id))["available"] is False
    assert p["resilier"] in await _indexed(app, space)
    # Without a model, the index is removed.
    assert (
        await _settings(
            client, admin, semantic_enabled=True, embedding_key=None, embedding_model=None
        )
    ).status_code == 200
    await run_semantic_index(services.engine, services.ai, only=UUID(space.id))
    assert await _indexed(app, space) == {}


def test_a_page_is_named_with_its_parents() -> None:
    assert page_label("Installation", "Services › AFFiNE") == "Services › AFFiNE › Installation"
    assert page_label("Installation") == "Installation"
    assert embedding_input("Installation", "docker compose up", "AFFiNE") == (
        "AFFiNE › Installation\n\ndocker compose up"
    )


@pytest.mark.db
async def test_passages_carry_the_path_and_calls_shrink_on_rate_limits(
    app: FastAPI,
    client: httpx.AsyncClient,
    embedder: Embedder,
    admin: Account,
    alice: Account,
) -> None:
    services = app.state.services
    space = await _workspace(app, client, alice)
    key = await _global_key(client, admin)
    await _settings(client, admin, embedding_key=key["id"], embedding_model=EMBEDDING_MODEL)
    tag = model_tag(key["id"], EMBEDDING_MODEL)

    # The provider refuses calls of more than 2 texts: each run that is refused at once
    # sends smaller calls next time, until they fit; then everything is indexed.
    embedder.limit = 2
    first = await run_semantic_index(services.engine, services.ai, only=UUID(space.id))
    # (Only pages without text, which need no call, may be stored.)
    assert (first.error, first.chunks, call_size(tag)) == ("rate_limited", 0, 16)
    for _ in range(5):
        report = await run_semantic_index(services.engine, services.ai, only=UUID(space.id))
        if report.error is None:
            break
    assert report.error is None
    assert report.pages > 0
    # A run without refusal lets calls grow back.
    assert call_size(tag) == 4
    assert space.pages["lundi"] in await _indexed(app, space)

    # The page is embedded and found with the titles of its parents.
    assert any(t.startswith("Réunions › Réunion du lundi\n\n") for t in embedder.embedded)
    found = await SemanticIndex(services.engine).passages(
        model=tag,
        vector=None,
        query="réunion équipe",
        workspaces=[UUID(space.id)],
    )
    lundi = next(p for p in found if p.page_id == space.pages["lundi"])
    assert lundi.path == "Réunions"

    # A page longer than a call is accepted is embedded over several runs: what was
    # received is never asked again.
    long_text = "\n\n".join(f"Paragraphe {i} sur le budget. " + "mot " * 250 for i in range(6))
    await _edit(app, space.pages["budget"], long_text)
    await _settle(app)
    parts = len(chunk_text(long_text))
    assert parts >= 3
    embedder.embedded.clear()
    embedder.limit = None
    embedder.fail_after = 1  # one call per run, then refused

    async def stored() -> int:
        async with services.engine.connect() as conn:
            found = await conn.scalar(
                text(
                    "SELECT count(*) FROM page_embeddings"
                    " WHERE page_id = :p AND content LIKE 'Paragraphe%'"
                ),
                {"p": space.pages["budget"]},
            )
        return int(found or 0)

    runs = 0
    while await stored() == 0:
        await run_semantic_index(services.engine, services.ai, only=UUID(space.id))
        runs += 1
        assert runs < 20
    assert await stored() == parts
    assert runs > 1
    sent = [t for t in embedder.embedded if t.startswith("Budget\n\n")]
    assert len(sent) == len(set(sent)) == parts
    embedder.fail_after = None


@pytest.mark.db
async def test_model_change_indexes_again(
    app: FastAPI, client: httpx.AsyncClient, embedder: Embedder, admin: Account, alice: Account
) -> None:
    services = app.state.services
    space = await _workspace(app, client, alice)
    first = await _global_key(client, admin)
    await _settings(client, admin, embedding_key=first["id"], embedding_model=EMBEDDING_MODEL)
    await run_semantic_index(services.engine, services.ai, only=UUID(space.id))
    second = await _global_key(client, admin)
    await _settings(client, admin, embedding_key=second["id"], embedding_model=EMBEDDING_MODEL)
    async with services.engine.connect() as conn:
        models = set((await conn.scalars(text("SELECT DISTINCT model FROM page_embeddings"))).all())
    assert models == {f"{first['id']}:{EMBEDDING_MODEL}"}
    # Rows of the old model are no longer searched: the question falls back on words.
    embedder.embedded.clear()
    await run_semantic_index(services.engine, services.ai, only=UUID(space.id))
    async with services.engine.connect() as conn:
        models = set((await conn.scalars(text("SELECT DISTINCT model FROM page_embeddings"))).all())
    assert models == {f"{second['id']}:{EMBEDDING_MODEL}"}
    assert space.pages["resilier"] in await _indexed(app, space)


# --- The chatbot over the workspace -------------------------------------------------------------


@pytest.mark.db
async def test_chat_gets_passages_and_lists_its_sources(
    app: FastAPI, client: httpx.AsyncClient, embedder: Embedder, admin: Account, alice: Account
) -> None:
    services = app.state.services
    space = await _workspace(app, client, alice)
    key = await _global_key(client, admin)
    p = space.pages

    # Without an index, the chatbot reads the current page only.
    status = await client.get(
        "/api/v1/ai/chat",
        headers=alice.headers,
        params={"workspace_id": space.id, "page_id": str(p["budget"])},
    )
    assert status.json()["semantic"] is False
    events = _events(
        await client.post(
            "/api/v1/ai/chat",
            headers=alice.headers,
            json={
                "workspace_id": space.id,
                "page_id": str(p["budget"]),
                "message": "Comment mettre fin à un contrat ?",
            },
        )
    )
    assert events[0][1]["sources"] == []
    system = embedder.chats[-1]["messages"][0]["content"]
    assert "<passage" not in system
    assert "cannot see other pages" in system

    await _settings(client, admin, embedding_key=key["id"], embedding_model=EMBEDDING_MODEL)
    await run_semantic_index(services.engine, services.ai, only=UUID(space.id))
    status = await client.get(
        "/api/v1/ai/chat",
        headers=alice.headers,
        params={"workspace_id": space.id, "page_id": str(p["budget"])},
    )
    assert status.json()["semantic"] is True

    events = _events(
        await client.post(
            "/api/v1/ai/chat",
            headers=alice.headers,
            json={
                "workspace_id": space.id,
                "page_id": str(p["budget"]),
                "message": "Comment mettre fin à un contrat ?",
            },
        )
    )
    meta = events[0][1]
    assert next(s["title"] for s in meta["sources"]) == "Résilier un abonnement"
    # The current page is sent whole, never again as a passage.
    assert str(p["budget"]) not in [s["id"] for s in meta["sources"]]
    assert [page["id"] for page in meta["pages"]] == [str(p["budget"])]
    system = embedder.chats[-1]["messages"][0]["content"]
    assert f'<passage page="{p["resilier"]}" title="Résilier un abonnement">' in system
    assert "(page:" in system
    assert f'<passage page="{p["budget"]}"' not in system
    # Trash and templates are never sent.
    assert "Annulation jetée" not in system
    assert "Modèle de résiliation" not in system
    # The pages of the passages are kept with the question.
    detail = (
        await client.get(
            f"/api/v1/ai/conversations/{meta['conversation_id']}", headers=alice.headers
        )
    ).json()
    assert str(p["resilier"]) in detail["messages"][0]["pages"]


@pytest.mark.db
async def test_chat_passages_stay_in_the_workspace(
    app: FastAPI,
    client: httpx.AsyncClient,
    embedder: Embedder,
    admin: Account,
    alice: Account,
    make_account: MakeAccount,
) -> None:
    services = app.state.services
    space = await _workspace(app, client, alice)
    key = await _global_key(client, admin)
    await _settings(client, admin, embedding_key=key["id"], embedding_model=EMBEDDING_MODEL)
    await run_semantic_index(services.engine, services.ai, only=UUID(space.id))
    # Bob's own workspace: Alice's passages are never sent to him.
    bob = await make_account()
    events = _events(
        await client.post(
            "/api/v1/ai/chat",
            headers=bob.headers,
            json={"workspace_id": bob.workspace_id, "message": "résilier un abonnement"},
        )
    )
    assert events[0][1]["sources"] == []
    assert "Résilier un abonnement" not in embedder.chats[-1]["messages"][0]["content"]


# --- Templates of a location ----------------------------------------------------------------


@pytest.mark.db
async def test_writing_follows_the_template_of_the_location(
    app: FastAPI, client: httpx.AsyncClient, embedder: Embedder, admin: Account, alice: Account
) -> None:
    space = await _workspace(app, client, alice)
    await _global_key(client, admin)
    p = space.pages

    status = await client.get(
        "/api/v1/ai/write",
        headers=alice.headers,
        params={"workspace_id": space.id, "page_id": str(p["lundi"])},
    )
    assert status.json()["template"] == {
        "id": str(p["modele_reunion"]),
        "title": "Modèle réunion",
    }
    events = _events(
        await client.post(
            "/api/v1/ai/write",
            headers=alice.headers,
            json={"workspace_id": space.id, "page_id": str(p["lundi"]), "prompt": "Compte rendu"},
        )
    )
    assert events[0][1]["template"] == {"id": str(p["modele_reunion"]), "title": "Modèle réunion"}
    system = embedder.chats[-1]["messages"][0]["content"]
    template = re.search(r'<template title="Modèle réunion">\n(.*?)\n</template>', system, re.S)
    assert template is not None
    # `{{PARENT}}` is replaced by the parent template's content.
    assert template.group(1).split("\n\n") == ["Ordre du jour", "Participants", "Décisions"]
    assert "{{PARENT}}" not in system
    assert "Réunions" in system
    assert "“Réunion du lundi”" in system

    # A page outside the folder has no template.
    status = await client.get(
        "/api/v1/ai/write",
        headers=alice.headers,
        params={"workspace_id": space.id, "page_id": str(p["budget"])},
    )
    assert status.json()["template"] is None
    _events(
        await client.post(
            "/api/v1/ai/write",
            headers=alice.headers,
            json={"workspace_id": space.id, "page_id": str(p["budget"]), "prompt": "x"},
        )
    )
    assert "<template" not in embedder.chats[-1]["messages"][0]["content"]

    # The chatbot gets the template of the current page's location, and of a folder.
    for page in ("lundi", "reunions"):
        status = await client.get(
            "/api/v1/ai/chat",
            headers=alice.headers,
            params={"workspace_id": space.id, "page_id": str(p[page])},
        )
        assert status.json()["template"]["title"] == "Modèle réunion", page
    _events(
        await client.post(
            "/api/v1/ai/chat",
            headers=alice.headers,
            json={
                "workspace_id": space.id,
                "page_id": str(p["reunions"]),
                "message": "Prépare la prochaine réunion",
            },
        )
    )
    assert '<template title="Modèle réunion">' in embedder.chats[-1]["messages"][0]["content"]

    # A trashed template is no longer followed.
    root = await app.state.services.load_doc(space.root)
    trashed: Doc[Any] = Doc()
    trashed.apply_update(root.get_update())
    trashed.get("pages", type=Map)[str(p["modele_reunion"])]["trashedAt"] = 3.0
    await _write(app, space.root, trashed)
    await _settle(app)
    status = await client.get(
        "/api/v1/ai/write",
        headers=alice.headers,
        params={"workspace_id": space.id, "page_id": str(p["lundi"])},
    )
    assert status.json()["template"] is None
