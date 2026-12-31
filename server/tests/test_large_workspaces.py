"""Large workspaces, and values no interface writes: reading, exporting, indexing and
running their automations takes a time and a size in line with what they hold."""

import asyncio
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from pycrdt import Doc, Map, Text
from sqlalchemy import text

import trameo.jobs.semantic as semantic
from tests.conftest import Account, MakeAccount
from trameo.ai import ProviderError
from trameo.automations import (
    Action,
    AutomationService,
    Context,
    DefinitionError,
    Draft,
    Limits,
    Setting,
)
from trameo.automations.service import LEASE, MAX_RESUMED
from trameo.automations.variables import (
    MAX_KEPT,
    MAX_RESOLVED,
    TooLong,
    kept,
    kept_part,
    resolve,
    size,
)
from trameo.blocks import BlockRegistry, Node, installed_modules
from trameo.blocks.markdown import MAX_ADDED
from trameo.comments.document import Comment, Thread
from trameo.documents.history import MAX_MATCHES, block_diff
from trameo.documents.markdown_export import MAX_DIRECTORY, RootFacts, export_layout, front_matter
from trameo.documents.page_lists import listed_pages
from trameo.documents.properties import MAX_TITLE
from trameo.documents.search_text import root_props
from trameo.documents.tree import TagIndex, TagNode, read_tree
from trameo.search.semantic import MAX_LABEL, PendingPage, embedding_input
from trameo.sync.touched import tracking


def _tree(
    count: int, title: str = "x", *, nested: bool = False, **fields: Any
) -> tuple[Doc[Any], list[UUID]]:
    doc: Doc[Any] = Doc()
    pages = doc.get("pages", type=Map)
    ids = [uuid4() for _ in range(count)]
    with doc.transaction():
        for i, page_id in enumerate(ids):
            parent = str(ids[i - 1]) if nested and i else None
            entry = {"kind": "page", "parent": parent, "order": "a0", "title": Text(title)}
            pages[str(page_id)] = Map({**entry, **fields})
    return doc, ids


# --- Reading a workspace ---------------------------------------------------------------


def test_the_values_of_many_pages_are_read_at_once() -> None:
    doc, ids = _tree(2000)
    properties = doc.get("properties", type=Map)
    first = str(uuid4())
    with doc.transaction():
        for i in range(100):
            key = first if i == 0 else str(uuid4())
            properties[key] = Map({"name": f"p{i}", "type": "text", "order": f"a{i:03}"})
        doc.get("pages", type=Map)[str(ids[0])]["prop:" + first] = "found\0"
    start = time.perf_counter()
    found = root_props(doc, {})
    assert time.perf_counter() - start < 5
    assert found[ids[0]].props == "found"


def test_dates_and_texts_that_cannot_be_written_are_left_out() -> None:
    doc, ids = _tree(1, "x", createdAt=1e300, editedAt=1e300, aliases=["a\0b"])
    doc.get("properties", type=Map)[str(uuid4())] = Map(
        {"name": "Created", "type": "createdTime", "order": "a"}
    )
    assert "\0" not in root_props(doc, {})[ids[0]].props
    assert "created" not in front_matter(doc, ids[0], {}, identity=True)


def test_a_very_long_title_is_cut() -> None:
    doc, _ = _tree(1, "t" * 100_000)
    assert len(read_tree(doc)[0].title) == MAX_TITLE


# --- Exporting it ----------------------------------------------------------------------


def test_pages_of_one_name_get_their_numbers_at_once() -> None:
    doc, _ = _tree(5000, "Same")
    start = time.perf_counter()
    paths = {item.path for item in export_layout(doc).items}
    assert time.perf_counter() - start < 5
    assert len(paths) == 5000
    assert {"Same.md", "Same (2).md", "Same (5000).md"} <= paths


def test_pages_nested_very_deep_are_exported_and_listed() -> None:
    doc, ids = _tree(1500, "n" * 100, nested=True, **{f"tag:{(tag := uuid4())}": True})
    layout = export_layout(doc)
    assert [item.node.id for item in layout.items] == ids
    assert len({item.path for item in layout.items}) == 1500
    assert all(len(item.directory) <= MAX_DIRECTORY for item in layout.items)
    listed = listed_pages(doc, "tagged", uuid4(), prop="tags", value=str(tag))
    assert [page.id for page in listed] == ids[:100]


def test_front_matter_reads_the_workspace_once() -> None:
    doc, ids = _tree(2000)
    facts = RootFacts.of(doc)
    start = time.perf_counter()
    for page_id in ids:
        assert front_matter(doc, page_id, {}, identity=True, facts=facts)
    assert time.perf_counter() - start < 5


def _heading(level: Any) -> dict[str, Any]:
    return {
        "type": "heading",
        "attrs": {"level": level},
        "content": [{"type": "text", "text": "Heading"}],
    }


def test_many_tables_of_contents_and_long_titles_do_not_grow_the_export() -> None:
    blocks = BlockRegistry(installed_modules())
    contents = [_heading(1) for _ in range(1000)] + [{"type": "tableOfContents"}] * 1000
    start = time.perf_counter()
    out = blocks.to_markdown({"type": "doc", "content": contents})
    assert time.perf_counter() - start < 5
    assert "- [Heading](#heading)" in out
    assert len(out) < MAX_ADDED * 1.1

    link = {"type": "pageLink", "attrs": {"pageId": str(uuid4()), "title": "Kept"}}
    page = {"type": "doc", "content": [{"type": "paragraph", "content": [link] * 5000}]}
    out = blocks.to_markdown(page, lambda _: "t" * 1000)
    assert len(out) < MAX_ADDED * 1.5
    assert "[Kept]" in out


def test_levels_and_numbers_out_of_bounds_do_not_indent_forever() -> None:
    blocks = BlockRegistry(installed_modules())
    item = {"type": "listItem", "content": [{"type": "paragraph"}]}
    doc = {
        "type": "doc",
        "content": [
            _heading(1),
            _heading(1e9),
            {"type": "tableOfContents"},
            {"type": "orderedList", "attrs": {"start": 1e308}, "content": [item]},
        ],
    }
    assert len(blocks.to_markdown(doc)) < 200


# --- Its history -----------------------------------------------------------------------


def test_versions_full_of_equal_blocks_are_compared_quickly() -> None:
    same, new = {"type": "paragraph"}, {"type": "heading"}
    start = time.perf_counter()
    diff = block_diff([same] * 4000, [same] * 2000 + [new] + [same] * 2000)
    assert (diff.added, diff.edited, diff.removed) == ([2000], [], 0)
    count = int(MAX_MATCHES**0.5) + 10
    mixed = block_diff([new] + [same] * count, [same] * count + [{"type": "quote"}])
    assert time.perf_counter() - start < 5
    assert mixed.removed == 0


def test_a_value_nested_very_deep_is_applied_and_recorded() -> None:
    source: Doc[Any] = Doc()
    page = str(uuid4())
    source.get("pages", type=Map)[page] = Map({"title": Text("x")})
    room: Doc[Any] = Doc()
    room.apply_update(source.get_update())
    value: Any = "x"
    for _ in range(2000):
        value = [value]
    before = source.get_state()
    source.get("pages", type=Map)[page]["prop:a"] = value
    with tracking(room, "pages") as tracked:
        room.apply_update(source.get_update(before))
    tracked.record()
    tracked.changes()
    assert room.get_state() == source.get_state()


# --- Its projection --------------------------------------------------------------------


@pytest.mark.db
async def test_more_tags_than_one_statement_takes(app: FastAPI, admin: Account) -> None:
    services, workspace = app.state.services, UUID(admin.workspace_id)
    root = (await services.store.load(f"workspace-{workspace}")).doc
    nodes = read_tree(root)
    tags = [TagNode(uuid4(), f"tag {i}", "gray") for i in range(9000)]
    ids = {tag.id: tag.id for tag in tags}
    tagged = [SimpleNamespace(**{f: getattr(n, f) for f in n.__slots__}) for n in nodes]
    for node in tagged:
        node.tag_ids = tuple(ids)
    for _ in range(2):  # the second time, the tags are already there
        await services.documents.replace_tree(workspace, tagged, TagIndex(tags, ids))
    async with services.engine.connect() as conn:
        count = await conn.scalar(
            text("SELECT count(*) FROM tags WHERE workspace_id = :id"), {"id": workspace}
        )
        links = await conn.scalar(
            text(
                "SELECT count(*) FROM page_tags t JOIN pages p ON p.id = t.page_id"
                " WHERE p.workspace_id = :id"
            ),
            {"id": workspace},
        )
    assert (count, links) == (9000, 9000 * len(nodes))
    await services.documents.replace_tree(workspace, nodes, TagIndex([], {}))


# --- Its index by meaning --------------------------------------------------------------


def test_a_long_title_does_not_fill_each_passage() -> None:
    text = embedding_input("t" * 60_000, "passage", "p" * 60_000)
    assert len(text) < 2 * MAX_LABEL + 50
    assert text.endswith("\n\npassage")


async def _index(
    monkeypatch: pytest.MonkeyPatch, pages: list[PendingPage], refuses: Any
) -> tuple[dict[UUID, int], str | None]:
    """Pages stored (id → passages) by one run, `refuses(text)` telling what the model does
    not take."""
    stored: dict[UUID, int] = {}

    class Index:
        def __init__(self, _engine: Any) -> None: ...

        async def cleanup(self, *_: Any) -> int:
            return 0

        async def pending(self, _tag: str, _ex: Any, limit: int, *_: Any) -> list[PendingPage]:
            return [p for p in pages if p.page_id not in stored][:limit]

        async def write(self, page_id: UUID, _tag: str, _hash: str, chunks: list[Any]) -> None:
            stored[page_id] = len(chunks)

    class Ai:
        async def settings(self) -> Any:
            return SimpleNamespace(embedding_key="k", embedding_model="m")

        async def embedding_key(self, _settings: Any) -> Any:
            return SimpleNamespace(id=str(uuid4()), base_url=None), SimpleNamespace(id="m")

        async def disabled_workspaces(self) -> list[UUID]:
            return []

        async def record_usage(self, **_: Any) -> None: ...

        async def embed(
            self, _key: Any, _model: str, texts: list[str], _settings: Any, *, local: bool
        ) -> Any:
            if any(refuses(t) for t in texts):
                raise ProviderError("request_refused", 400)
            usage = SimpleNamespace(input_tokens=1, output_tokens=0, estimated=False)
            return SimpleNamespace(vectors=[[0.1]] * len(texts), usage=usage)

    async def not_local(_url: Any) -> bool:
        return False

    monkeypatch.setattr(semantic, "SemanticIndex", Index)
    monkeypatch.setattr(semantic, "local_url", not_local)
    report = await semantic.run_semantic_index(None, Ai())  # type: ignore[arg-type]
    return stored, report.error


async def test_a_page_the_model_refuses_does_not_stop_the_others(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pages = [
        PendingPage(uuid4(), f"page {i}", "refused" if i in (0, 1, 7) else "text", "h")
        for i in range(40)
    ]
    stored, error = await _index(monkeypatch, pages, lambda t: "refused" in t)
    assert error is None
    assert [stored[p.page_id] for p in pages] == [0 if i in (0, 1, 7) else 1 for i in range(40)]


async def test_a_model_that_refuses_everything_blames_no_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pages = [PendingPage(uuid4(), "page", "text", "h") for _ in range(3)]
    assert await _index(monkeypatch, pages, lambda _: True) == ({}, "request_refused")


# --- Its automations -------------------------------------------------------------------


def test_the_variables_of_a_step_have_a_limit() -> None:
    now = datetime.now(UTC)
    variables = {"trigger": {"x": "a" * 100_000, "list": ["b"] * 10}}
    assert resolve("{{trigger.x}}{{trigger.x}}", variables, now) == "a" * 200_000
    for config in ({"t": "{{trigger.x}} " * 3}, {"t": ["{{trigger.x}}"] * 3}):
        with pytest.raises(TooLong):
            resolve(config, variables, now)
    assert size("x" * MAX_RESOLVED) > MAX_RESOLVED


def test_what_a_run_keeps_has_a_limit() -> None:
    deep: Any = "x"
    for _ in range(5000):
        deep = [deep]
    found = kept(
        {"a": "x\0y", "n": float("nan"), "deep": deep, "z": "z" * (2 * MAX_KEPT), "end": 1}
    )
    assert (found["a"], found["n"]) == ("xy", None)
    assert "end" not in found
    assert size(found) < MAX_KEPT + 100
    assert kept({"cut\ud83d": ["party \ud83c", "🎉"]}) == {"cut": ["party ", "🎉"]}
    assert kept({"n": 3, "list": [1, "b"], "o": {"k": True}}) == {
        "n": 3,
        "list": [1, "b"],
        "o": {"k": True},
    }


@pytest.mark.parametrize(
    ("values", "limit", "cut"),
    [
        ({"a": "abc", "n": [1, {"b": None}]}, 100, False),
        ({"a": "x\0y", "n": float("nan")}, 100, False),
        ({"a": "x" * 101}, 100, True),
        ({"a": [1] * 50}, 100, True),
        ({"a": "x" * 90, "after": 1}, 100, True),
        ({"a": 1}, 0, True),
        ({}, 0, False),
    ],
)
def test_what_is_left_out_of_a_result_is_known(
    values: dict[str, Any], limit: int, cut: bool
) -> None:
    assert kept_part(values, limit)[1] is cut


class _Clock:
    def __init__(self) -> None:
        self.now = datetime.now(UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
async def runner(app: FastAPI) -> tuple[AutomationService, _Clock, list[str], asyncio.Event]:
    """A service of its own with an action that waits for `gate`; the runs other tests left
    in the database are ended."""
    services = app.state.services
    async with services.engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE automation_runs SET state = 'stopped', due_at = NULL"
                " WHERE due_at IS NOT NULL"
            )
        )
    calls: list[str] = []
    gate = asyncio.Event()
    clock = _Clock()

    async def wait(_context: Context, config: dict[str, Any]) -> dict[str, Any]:
        calls.append(str(config.get("name"))[:20])
        if config.get("name") == "slow":
            await gate.wait()
        return {"text": "o" * (3 * MAX_KEPT)}

    registry = services.automations.registry
    registry.actions["test.wait"] = Action(
        "test.wait", "Wait", settings=(Setting("name"),), run=wait
    )
    service = AutomationService(
        services.engine,
        registry,
        services.automations.rights,
        notifier=services.notifications,
        writer=services.automations.writer,
        limits=Limits(max_seconds=300),
        clock=clock,
    )
    return service, clock, calls, gate


async def _started(service: AutomationService, owner: Account, *names: str) -> UUID:
    steps = [
        {"id": f"s{i}", "type": "action", "action": "test.wait", "config": {"name": name}}
        for i, name in enumerate(names)
    ]
    draft = Draft(name="Test", trigger={"type": "core.manual"}, steps=steps)
    automation = await service.create(UUID(owner.workspace_id), UUID(owner.user_id), draft)
    run = await service.start(automation.id, {}, triggered_by=UUID(owner.user_id))
    assert run is not None
    return run.id


@pytest.mark.db
async def test_a_long_run_does_not_hold_back_other_workspaces(
    runner: Any, make_account: MakeAccount
) -> None:
    service, clock, calls, gate = runner
    one, two = await make_account(), await make_account()
    slow = await _started(service, one, "slow")
    clock.now += timedelta(seconds=1)
    behind = await _started(service, one, "behind")
    clock.now += timedelta(seconds=1)
    other = await _started(service, two, "other")
    task = asyncio.create_task(service.run_due())
    for _ in range(100):
        if (await service.get_run(other)).state == "succeeded":
            break
        await asyncio.sleep(0.05)
    assert calls == ["slow", "other"]
    # Its own workspace waits: its runs keep their order.
    assert (await service.get_run(behind)).state == "queued"
    gate.set()
    assert await task == 3
    for run_id in (slow, behind):
        run = await service.get_run(run_id)
        assert run.state == "succeeded"
        # Their results are longer than what a run keeps (#884).
        assert [(entry["result"], entry.get("cut")) for entry in run.log] == [("ok", True)]


@pytest.mark.db
async def test_a_run_left_halfway_is_not_taken_again_forever(
    runner: Any, make_account: MakeAccount
) -> None:
    service, clock, calls, _ = runner
    run_id = await _started(service, await make_account(), "never")
    for _ in range(MAX_RESUMED + 1):  # the server stops each time before the first step ends
        assert (await service.take_due())[0] == run_id
        assert await service.take_due() is None
        clock.now += LEASE + timedelta(seconds=1)
    await service.run_due()
    run = await service.get_run(run_id)
    assert (run.state, run.reason, calls) == ("stopped", "time", [])


@pytest.mark.db
async def test_the_outputs_and_settings_of_a_run_have_a_limit(
    runner: Any, make_account: MakeAccount
) -> None:
    service, _, calls, _ = runner
    owner = await make_account()
    run_id = await _started(service, owner, "first", "{{steps.s0.text}}", "{{steps.s0.text}}" * 2)
    await service.run_due()
    run = await service.get_run(run_id)
    assert run.state == "failed"
    assert "too long" in str(run.error)
    assert calls == ["first", "o" * 20]
    with pytest.raises(DefinitionError, match="characters in all"):
        await _started(service, owner, "{{trigger.x}}" * 100_000)


@pytest.mark.db
async def test_the_comments_of_a_page_are_recorded_whatever_their_number(
    app: FastAPI, admin: Account
) -> None:
    now = datetime.now(UTC).timestamp() * 1000
    body = {"type": "doc", "content": [{"type": "paragraph"}]}
    comments = tuple(
        Comment(uuid4().hex, "t", admin.user_id, now + n, None, body) for n in range(6000)
    )
    thread = Thread("t", now, admin.user_id, None, None, None, comments)
    service = app.state.services.comments
    page = uuid4()
    start = time.perf_counter()
    assert await service.project(page, [thread], {admin.user_id}) == 0
    assert time.perf_counter() - start < 15
    async with app.state.engine.connect() as conn:
        count = text("SELECT count(*) FROM comment_index WHERE page_id = :page")
        assert (await conn.execute(count, {"page": page})).scalar_one() == 6000
    await service.project(page, [], {admin.user_id})
    async with app.state.engine.connect() as conn:
        assert (await conn.execute(count, {"page": page})).scalar_one() == 0


@pytest.mark.parametrize("count", [100, 1000, 6000])
def test_two_edits_of_a_long_page_mark_two_blocks(count: int) -> None:
    """The same answer whether the versions are compared whole or in parts."""
    blank: Node = {"type": "paragraph"}

    def line(value: str) -> Node:
        return {"type": "paragraph", "content": [{"type": "text", "text": value}]}

    before = [line(str(n // 2)) if n % 2 else blank for n in range(count)]
    after = [line("first"), *before[1:-1], line("last")]
    start = time.perf_counter()
    diff = block_diff(before, after)
    assert time.perf_counter() - start < 5
    assert (diff.added, diff.edited, diff.removed) == ([], [0, count - 1], 0)
    moved = block_diff(before, [line("first"), *before[1:50], line("new"), *before[50:-3]])
    assert (moved.added, moved.edited, moved.removed) == ([50], [0], 3)
