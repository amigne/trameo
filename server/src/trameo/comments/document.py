"""The comments document of a page (ADR 0031): reading, checking and writing.

```
threads: Y.Map<threadId, {createdAt, createdBy, anchor?, resolvedAt?, resolvedBy?}>
comments: Y.Map<commentId, {thread, author, createdAt, editedAt?, body}>
```

Values are plain objects, replaced whole. Everything here is pure: no database, no hub.
"""

import json
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Final
from uuid import UUID, uuid4

from pycrdt import Array, Doc, Map

from trameo.core.errors import UserError

PREFIX: Final = "comments-"
THREADS: Final = "threads"
COMMENTS: Final = "comments"
ROOTS: Final = frozenset({THREADS, COMMENTS})

# Size of a comment's body once serialized, and of a quoted passage.
MAX_BODY_CHARS: Final = 20_000
MAX_QUOTE_CHARS: Final = 500
MAX_TEXT_CHARS: Final = 10_000
# What a device may write (#545): ids, the position of an anchor, entries of a document.
MAX_ID_CHARS: Final = 64
MAX_ANCHOR_CHARS: Final = 4_000
MAX_COMMENTS: Final = 10_000
MAX_THREADS: Final = 10_000
# Size of all the comments of a page, as their document is stored: each change is checked
# against the whole of it.
MAX_DOCUMENT_BYTES: Final = 8 * 2**20
# What resolving or reopening a thread may add past this size: its new state, and the trace
# of the former ones.
RESOLUTION_BYTES: Final = 2_000
# And all of them together.
MAX_RESOLUTIONS_BYTES: Final = 2**20
# Instants, in milliseconds: those a date can hold.
MAX_TIME_MS: Final = 253_402_300_799_000.0  # the end of 9999

COMMENT_KEYS: Final = frozenset({"thread", "author", "createdAt", "editedAt", "body"})
THREAD_KEYS: Final = frozenset({"createdAt", "createdBy", "anchor", "resolvedAt", "resolvedBy"})
ANCHOR_KEYS: Final = frozenset({"start", "end", "quote"})

BLOCK_NODES: Final = frozenset({"paragraph"})
INLINE_NODES: Final = frozenset({"text", "hardBreak", "mention"})
MARKS: Final = frozenset({"bold", "italic", "strike", "code", "link"})


def comments_doc_id(page_id: UUID) -> str:
    return f"{PREFIX}{page_id}"


def parse_comments_doc_id(doc_id: str) -> UUID | None:
    """The page of a comments document, or None if `doc_id` is not one."""
    if not doc_id.startswith(PREFIX):
        return None
    raw = doc_id.removeprefix(PREFIX)
    try:
        page_id = UUID(raw)
    except ValueError:
        return None
    return page_id if str(page_id) == raw else None


class CommentError(UserError):
    code = "invalid_comment"


# --- Reading ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Anchor:
    start: Any
    end: Any
    quote: str


@dataclass(frozen=True, slots=True)
class Comment:
    id: str
    thread: str
    author: str
    created_at_ms: float
    edited_at_ms: float | None
    body: dict[str, Any]


@dataclass(frozen=True, slots=True)
class Thread:
    id: str
    created_at_ms: float
    created_by: str
    anchor: Anchor | None
    resolved_at_ms: float | None
    resolved_by: str | None
    # Oldest first.
    comments: tuple[Comment, ...]


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _time(value: object) -> float | None:
    """An instant, brought back into those a date can hold."""
    number = _number(value)
    return None if number is None or number != number else min(max(number, 0.0), MAX_TIME_MS)


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _entries(doc: Doc[Any], name: str) -> dict[str, Any]:
    if name not in list(doc.keys()):
        return {}
    value = doc.get(name, type=Map).to_py()
    return value if isinstance(value, dict) else {}


def _anchor(value: object) -> Anchor | None:
    if not isinstance(value, dict):
        return None
    quote = value.get("quote")
    return Anchor(
        start=value.get("start"),
        end=value.get("end"),
        quote=quote[:MAX_QUOTE_CHARS] if isinstance(quote, str) else "",
    )


def _comment(comment_id: str, value: object) -> Comment | None:
    if not isinstance(value, dict):
        return None
    thread, author = _text(value.get("thread")), _text(value.get("author"))
    created = _time(value.get("createdAt"))
    body = value.get("body")
    if not _id(comment_id) or not _id(thread) or not _id(author):
        return None
    if thread is None or author is None or created is None or not isinstance(body, dict):
        return None
    return Comment(comment_id, thread, author, created, _time(value.get("editedAt")), body)


def read_threads(doc: Doc[Any]) -> list[Thread]:
    """The threads that still have comments, oldest first; malformed entries ignored."""
    by_thread: dict[str, list[Comment]] = {}
    for comment_id, value in _entries(doc, COMMENTS).items():
        comment = _comment(comment_id, value)
        if comment is not None:
            by_thread.setdefault(comment.thread, []).append(comment)
    threads: list[Thread] = []
    for thread_id, value in _entries(doc, THREADS).items():
        comments = by_thread.get(thread_id)
        if not comments or not isinstance(value, dict) or not _id(value.get("createdBy")):
            continue
        created_by = _text(value.get("createdBy"))
        created = _time(value.get("createdAt"))
        if created_by is None or created is None:
            continue
        comments.sort(key=lambda c: (c.created_at_ms, c.id))
        resolved = _time(value.get("resolvedAt"))
        threads.append(
            Thread(
                id=thread_id,
                created_at_ms=created,
                created_by=created_by,
                anchor=_anchor(value.get("anchor")),
                resolved_at_ms=resolved,
                resolved_by=_text(value.get("resolvedBy")) if resolved is not None else None,
                comments=tuple(comments),
            )
        )
    threads.sort(key=lambda t: (t.created_at_ms, t.id))
    return threads


# --- Bodies -------------------------------------------------------------------


def _walk(node: object) -> Iterator[dict[str, Any]]:
    if not isinstance(node, dict):
        return
    yield node
    children = node.get("content")
    for child in children if isinstance(children, list) else []:
        yield from _walk(child)


def _attrs(node: dict[str, Any]) -> dict[str, Any]:
    attrs = node.get("attrs")
    return attrs if isinstance(attrs, dict) else {}


def _nodes(node: object) -> list[Any]:
    content = node.get("content") if isinstance(node, dict) else None
    return content if isinstance(content, list) else []


def mentioned(body: object) -> set[str]:
    """Accounts named by the mentions of a body."""
    named = (_attrs(n).get("userId") for n in _walk(body) if n.get("type") == "mention")
    return {user_id for user_id in named if isinstance(user_id, str) and _id(user_id)}


def plain_text(body: object) -> str:
    """The text of a body, one line per paragraph; a mention gives `@name`."""
    lines: list[str] = []
    for block in _nodes(body):
        parts: list[str] = []
        for node in _nodes(block):
            if not isinstance(node, dict):
                continue
            kind = node.get("type")
            if kind == "text" and isinstance(node.get("text"), str):
                parts.append(node["text"])
            elif kind == "hardBreak":
                parts.append("\n")
            elif kind == "mention":
                parts.append("@" + (_text(_attrs(node).get("label")) or "?"))
        lines.append("".join(parts))
    return "\n".join(lines).replace("\x00", "").strip()


def body_from_text(text: str) -> dict[str, Any]:
    """A body of plain text: one paragraph per line."""
    paragraphs = [
        {"type": "paragraph", "content": [{"type": "text", "text": line}]}
        if line
        else {"type": "paragraph"}
        for line in text.strip().split("\n")
    ]
    return {"type": "doc", "content": paragraphs}


def _kind(node: dict[str, Any], kinds: frozenset[str]) -> bool:
    kind = node.get("type")
    return isinstance(kind, str) and kind in kinds


def _is(value: object, kind: type) -> bool:
    """Absent, or of its kind: an empty value of another kind is not one."""
    return value is None or isinstance(value, kind)


def _check_inline(node: object) -> None:
    if (
        not isinstance(node, dict)
        or not _kind(node, INLINE_NODES)
        or "content" in node
        or not _is(node.get("attrs"), dict)
        or not _is(node.get("marks"), list)
    ):
        raise CommentError("Unsupported content in a comment")
    if node["type"] == "text":
        if not isinstance(node.get("text"), str) or not node["text"]:
            raise CommentError("Unsupported content in a comment")
        for mark in node.get("marks") or []:
            if (
                not isinstance(mark, dict)
                or not _kind(mark, MARKS)
                or not _is(mark.get("attrs"), dict)
            ):
                raise CommentError("Unsupported content in a comment")
    if node["type"] == "mention":
        attrs = node.get("attrs")
        if not isinstance(attrs, dict) or not _id(attrs.get("userId")):
            raise CommentError("A mention must name an account")


def _check_nodes(body: object) -> dict[str, Any]:
    """A document of paragraphs of text and mentions, not too long."""
    if not isinstance(body, dict) or body.get("type") != "doc":
        raise CommentError("A comment must be a document")
    blocks = body.get("content")
    if not isinstance(blocks, list) or not blocks:
        raise CommentError("A comment cannot be empty")
    for block in blocks:
        if not isinstance(block, dict) or not _kind(block, BLOCK_NODES):
            raise CommentError("Unsupported content in a comment")
        if not _is(block.get("content"), list):
            raise CommentError("Unsupported content in a comment")
        for node in block.get("content") or []:
            _check_inline(node)
    try:
        written = json.dumps(body)
        # Half a surrogate pair cannot be stored.
        json.dumps(body, ensure_ascii=False).encode("utf-8")
    except (TypeError, ValueError, RecursionError) as exc:
        raise CommentError("Unsupported content in a comment") from exc
    if len(written) > MAX_BODY_CHARS:
        raise CommentError("This comment is too long", max=MAX_BODY_CHARS)
    return body


def check_body(body: object) -> dict[str, Any]:
    """A body written through the API: a document of paragraphs, not empty, not too long."""
    checked = _check_nodes(body)
    if not plain_text(checked) and not mentioned(checked):
        raise CommentError("A comment cannot be empty")
    return checked


# --- Checking a device's update -----------------------------------------------


def _same(before: Mapping[str, Any], after: Mapping[str, Any], *keys: str) -> bool:
    return all(before.get(key) == after.get(key) for key in keys)


def _id(value: object) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= MAX_ID_CHARS
        and "\x00" not in value
        and value.isprintable()
    )


def _instant(value: object, *, optional: bool = False) -> bool:
    if value is None:
        return optional
    number = _number(value)
    return number is not None and 0 <= number <= MAX_TIME_MS


def _valid_comment(value: object) -> bool:
    """A comment as a device may write it: only its own keys, each of its kind (#545)."""
    if not isinstance(value, dict) or not COMMENT_KEYS.issuperset(value):
        return False
    try:
        _check_nodes(value.get("body"))
    except CommentError:
        return False
    return (
        _id(value.get("thread"))
        and _id(value.get("author"))
        and _instant(value.get("createdAt"))
        and _instant(value.get("editedAt"), optional=True)
    )


def _valid_anchor(value: object) -> bool:
    if value is None:
        return True
    if not isinstance(value, dict) or not ANCHOR_KEYS.issuperset(value):
        return False
    quote = value.get("quote", "")
    return (
        isinstance(quote, str)
        and len(quote) <= MAX_QUOTE_CHARS
        and len(json.dumps([value.get("start"), value.get("end")])) <= MAX_ANCHOR_CHARS
    )


def _valid_thread(value: object) -> bool:
    """A thread as a device may write it: only its own keys, each of its kind (#545)."""
    if not isinstance(value, dict) or not THREAD_KEYS.issuperset(value):
        return False
    resolved_by = value.get("resolvedBy")
    return (
        _id(value.get("createdBy"))
        and _instant(value.get("createdAt"))
        and _valid_anchor(value.get("anchor"))
        and _instant(value.get("resolvedAt"), optional=True)
        and (resolved_by is None or _id(resolved_by))
    )


def _roots(doc: Doc[Any]) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """The threads and comments of a document; None if it holds another top-level type,
    or one of them as something else than a map (its content would go unchecked)."""
    names = set(doc.keys())
    if names - ROOTS:
        return None
    for name in names:
        if len(doc.get(name, type=Array)) > 0:
            return None
    return _entries(doc, THREADS), _entries(doc, COMMENTS)


def _comment_refusal(
    old: object, value: object, actor: str, threads: Mapping[str, Any]
) -> str | None:
    """Why a device may not write this comment (new or changed), None if it may."""
    if not isinstance(value, dict) or not _valid_comment(value):
        return "malformed comment"
    if old is None:
        if value["author"] != actor:
            return "comment written for another account"
        if value["thread"] not in threads:
            return "comment of an unknown thread"
        return None
    if not isinstance(old, dict) or old.get("author") != actor:
        return "comment of another account changed"
    if not _same(old, value, "author", "thread", "createdAt"):
        return "comment moved or re-dated"
    return None


def _thread_refusal(old: object, value: object, actor: str) -> str | None:
    """Why a device may not write this thread (new or changed), None if it may."""
    if not isinstance(value, dict) or not _valid_thread(value):
        return "malformed thread"
    if old is None:
        return None if value["createdBy"] == actor else "thread opened for another account"
    if not isinstance(old, dict) or not _same(old, value, "createdBy", "createdAt", "anchor"):
        return "thread changed"
    if value.get("resolvedAt") is not None and value.get("resolvedBy") != actor:
        return "thread resolved for another account"
    return None


def _removal_refusal(
    before: Mapping[str, Any], after: Mapping[str, Any], actor: str, may_manage: bool
) -> str | None:
    """Why a device may not remove these comments, None if it may."""
    if may_manage:
        return None
    for comment_id, old in before.items():
        if comment_id not in after and not (isinstance(old, dict) and old.get("author") == actor):
            return "comment of another account removed"
    return None


def _changes(before: Mapping[str, Any], after: Mapping[str, Any]) -> Iterator[tuple[Any, Any]]:
    for key, value in after.items():
        old = before.get(key)
        if old != value:
            yield old, value


def refusal(doc: Doc[Any], update: bytes, actor: str, may_manage: bool) -> str | None:
    """Why a device's update of a comments document is refused (ADR 0031), None if it is
    accepted. `doc` is left untouched: the update is applied to a copy."""
    return review(doc, update, actor, may_manage)[0]


def review(doc: Doc[Any], update: bytes, actor: str, may_manage: bool) -> tuple[str | None, bytes]:
    """`review_stored` of a document at hand."""
    return review_stored(doc.get_update(), update, actor, may_manage)


def review_stored(
    stored: bytes, update: bytes, actor: str, may_manage: bool
) -> tuple[str | None, bytes]:
    """`refusal`, and the update to apply when it is accepted: what the check has seen, and
    nothing else. A part that waits for changes not received yet is left out, since it would
    take effect later without a check; the device sends it again when it reconnects."""
    copy: Doc[Any] = Doc()
    copy.apply_update(stored)
    before = copy.get_state()
    reason = _refusal(copy, update, actor, may_manage, len(stored))
    return reason, b"" if reason is not None else copy.get_update(before)


def _outgrown(doc: Doc[Any], size_before: int, resolutions: int = 0) -> bool:
    """Whether the comments take more than a page may hold, and more than they did: what
    makes room is always accepted, and so are `resolutions`, threads resolved or reopened."""
    size = len(doc.get_update())
    if size <= MAX_DOCUMENT_BYTES or size <= size_before:
        return False
    return (
        size > MAX_DOCUMENT_BYTES + MAX_RESOLUTIONS_BYTES
        or size > size_before + resolutions * RESOLUTION_BYTES
    )


def whole(doc: Doc[Any]) -> Doc[Any]:
    """A copy of a document without the changes that wait for others."""
    copy: Doc[Any] = Doc()
    copy.apply_update(doc.get_update())
    return copy


def restored(doc: Doc[Any]) -> Doc[Any] | None:
    """The threads and comments of a document that comes from elsewhere (an archive, #1237),
    in a new one: what a device could have written, and nothing else. They get new ids, since
    the comment index knows each by its id alone. None when they take more than a page may
    hold."""
    threads = {k: v for k, v in _entries(doc, THREADS).items() if _valid_thread(v)}
    comments = [
        c for c in _entries(doc, COMMENTS).values() if _valid_comment(c) and c["thread"] in threads
    ]
    ids = {c["thread"]: str(uuid4()) for c in comments}
    if len(comments) > MAX_COMMENTS or len(ids) > MAX_THREADS:
        return None
    out: Doc[Any] = Doc()
    with out.transaction():
        kept = out.get(THREADS, type=Map)
        for old, new in ids.items():
            kept[new] = threads[old]
        written = out.get(COMMENTS, type=Map)
        for comment in comments:
            written[str(uuid4())] = {**comment, "thread": ids[comment["thread"]]}
    return None if len(out.get_update()) > MAX_DOCUMENT_BYTES else out


def _refusal(
    copy: Doc[Any], update: bytes, actor: str, may_manage: bool, size_before: int
) -> str | None:
    threads_before, comments_before = _entries(copy, THREADS), _entries(copy, COMMENTS)
    try:
        copy.apply_update(update)
    except ValueError:
        return "invalid update"
    roots = _roots(copy)
    if roots is None:
        return "unknown top-level type"
    threads_after, comments_after = roots
    if len(comments_after) > max(MAX_COMMENTS, len(comments_before)) or (
        len(threads_after) > max(MAX_THREADS, len(threads_before))
    ):
        return "too many comments"
    for old, value in _changes(comments_before, comments_after):
        if reason := _comment_refusal(old, value, actor, threads_after):
            return reason
    if reason := _removal_refusal(comments_before, comments_after, actor, may_manage):
        return reason
    resolutions = 0
    for old, value in _changes(threads_before, threads_after):
        if reason := _thread_refusal(old, value, actor):
            return reason
        resolutions += old is not None
    if not may_manage:
        left = {v.get("thread") for v in comments_after.values() if isinstance(v, dict)}
        if any(t not in threads_after and t in left for t in threads_before):
            return "thread removed with its comments"
    # With a new or changed comment, the whole update has to fit.
    if comments_before != comments_after or threads_after.keys() - threads_before.keys():
        resolutions = 0
    return "too many comments" if _outgrown(copy, size_before, resolutions) else None


# --- Writing (API) ------------------------------------------------------------


def _now() -> float:
    return float(int(time.time() * 1000))


def _write(doc: Doc[Any], change: Any, *, adds: bool = False) -> bytes:
    """Applies `change` to `doc` and returns the update it made. `adds`: the change may be
    refused for want of room (`CommentError`)."""
    before = doc.get_state()
    size = len(doc.get_update()) if adds else 0
    with doc.transaction():
        change()
    if adds and (len(_entries(doc, COMMENTS)) > MAX_COMMENTS or _outgrown(doc, size)):
        raise CommentError("This page has too many comments", max=MAX_COMMENTS)
    return doc.get_update(before)


def find_thread(doc: Doc[Any], thread_id: str) -> Thread | None:
    return next((t for t in read_threads(doc) if t.id == thread_id), None)


def find_comment(doc: Doc[Any], comment_id: str) -> Comment | None:
    value = _entries(doc, COMMENTS).get(comment_id)
    return _comment(comment_id, value) if value is not None else None


def add_comment(
    doc: Doc[Any], author: str, body: dict[str, Any], thread_id: str | None = None
) -> tuple[str, bytes]:
    """A new page thread with its first comment, or a reply in `thread_id`. Returns the
    thread id and the update."""
    now = _now()
    thread = thread_id or str(uuid4())
    comment_id = str(uuid4())

    def change() -> None:
        if thread_id is None:
            doc.get(THREADS, type=Map)[thread] = {"createdAt": now, "createdBy": author}
        doc.get(COMMENTS, type=Map)[comment_id] = {
            "thread": thread,
            "author": author,
            "createdAt": now,
            "body": body,
        }

    return thread, _write(doc, change, adds=True)


def edit_comment(doc: Doc[Any], comment: Comment, body: dict[str, Any]) -> bytes:
    def change() -> None:
        doc.get(COMMENTS, type=Map)[comment.id] = {
            "thread": comment.thread,
            "author": comment.author,
            "createdAt": comment.created_at_ms,
            "editedAt": _now(),
            "body": body,
        }

    return _write(doc, change, adds=True)


def remove_comment(doc: Doc[Any], comment: Comment) -> bytes:
    """Removes the comment, and its thread when it was the last one."""
    thread = find_thread(doc, comment.thread)
    others = [c for c in thread.comments if c.id != comment.id] if thread else []

    def change() -> None:
        del doc.get(COMMENTS, type=Map)[comment.id]
        threads = doc.get(THREADS, type=Map)
        if not others and comment.thread in threads:
            del threads[comment.thread]

    return _write(doc, change)


def resolve_thread(doc: Doc[Any], thread_id: str, actor: str, resolved: bool) -> bytes | None:
    """Resolves or reopens a thread; None if it already is."""
    threads = doc.get(THREADS, type=Map)
    value = threads.get(thread_id)
    current = value.to_py() if hasattr(value, "to_py") else value
    if not isinstance(current, dict):
        return None
    if (current.get("resolvedAt") is not None) == resolved:
        return None
    entry = {k: v for k, v in current.items() if k not in ("resolvedAt", "resolvedBy")}
    if resolved:
        entry |= {"resolvedAt": _now(), "resolvedBy": actor}

    def change() -> None:
        threads[thread_id] = entry

    return _write(doc, change)
