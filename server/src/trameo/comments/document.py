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

from pycrdt import Doc, Map

from trameo.core.errors import UserError

PREFIX: Final = "comments-"
THREADS: Final = "threads"
COMMENTS: Final = "comments"
ROOTS: Final = frozenset({THREADS, COMMENTS})

# Size of a comment's body once serialized, and of a quoted passage.
MAX_BODY_CHARS: Final = 20_000
MAX_QUOTE_CHARS: Final = 500
MAX_TEXT_CHARS: Final = 10_000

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
    created = _number(value.get("createdAt"))
    body = value.get("body")
    if thread is None or author is None or created is None or not isinstance(body, dict):
        return None
    return Comment(comment_id, thread, author, created, _number(value.get("editedAt")), body)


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
        if not comments or not isinstance(value, dict):
            continue
        created_by = _text(value.get("createdBy"))
        created = _number(value.get("createdAt"))
        if created_by is None or created is None:
            continue
        comments.sort(key=lambda c: (c.created_at_ms, c.id))
        resolved = _number(value.get("resolvedAt"))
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
    for child in node.get("content") or []:
        yield from _walk(child)


def mentioned(body: object) -> set[str]:
    """Accounts named by the mentions of a body."""
    return {
        user_id
        for node in _walk(body)
        if node.get("type") == "mention"
        and (user_id := _text((node.get("attrs") or {}).get("userId"))) is not None
    }


def plain_text(body: object) -> str:
    """The text of a body, one line per paragraph; a mention gives `@name`."""
    lines: list[str] = []
    for block in (body.get("content") or []) if isinstance(body, dict) else []:
        parts: list[str] = []
        for node in (block.get("content") or []) if isinstance(block, dict) else []:
            if not isinstance(node, dict):
                continue
            kind = node.get("type")
            if kind == "text" and isinstance(node.get("text"), str):
                parts.append(node["text"])
            elif kind == "hardBreak":
                parts.append("\n")
            elif kind == "mention":
                parts.append("@" + (_text((node.get("attrs") or {}).get("label")) or "?"))
        lines.append("".join(parts))
    return "\n".join(lines).strip()


def body_from_text(text: str) -> dict[str, Any]:
    """A body of plain text: one paragraph per line."""
    paragraphs = [
        {"type": "paragraph", "content": [{"type": "text", "text": line}]}
        if line
        else {"type": "paragraph"}
        for line in text.strip().split("\n")
    ]
    return {"type": "doc", "content": paragraphs}


def _check_inline(node: object) -> None:
    if not isinstance(node, dict) or node.get("type") not in INLINE_NODES:
        raise CommentError("Unsupported content in a comment")
    if node["type"] == "text":
        if not isinstance(node.get("text"), str) or not node["text"]:
            raise CommentError("Unsupported content in a comment")
        for mark in node.get("marks") or []:
            if not isinstance(mark, dict) or mark.get("type") not in MARKS:
                raise CommentError("Unsupported content in a comment")
    if node["type"] == "mention":
        attrs = node.get("attrs")
        if not isinstance(attrs, dict) or _text(attrs.get("userId")) is None:
            raise CommentError("A mention must name an account")


def check_body(body: object) -> dict[str, Any]:
    """A body written through the API: a document of paragraphs, not empty, not too long."""
    if not isinstance(body, dict) or body.get("type") != "doc":
        raise CommentError("A comment must be a document")
    blocks = body.get("content")
    if not isinstance(blocks, list) or not blocks:
        raise CommentError("A comment cannot be empty")
    for block in blocks:
        if not isinstance(block, dict) or block.get("type") not in BLOCK_NODES:
            raise CommentError("Unsupported content in a comment")
        for node in block.get("content") or []:
            _check_inline(node)
    if not plain_text(body) and not mentioned(body):
        raise CommentError("A comment cannot be empty")
    if len(json.dumps(body)) > MAX_BODY_CHARS:
        raise CommentError("This comment is too long", max=MAX_BODY_CHARS)
    return body


# --- Checking a device's update -----------------------------------------------


def _same(before: Mapping[str, Any], after: Mapping[str, Any], *keys: str) -> bool:
    return all(before.get(key) == after.get(key) for key in keys)


def _valid_comment(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    body = value.get("body")
    return (
        _text(value.get("thread")) is not None
        and _text(value.get("author")) is not None
        and _number(value.get("createdAt")) is not None
        and isinstance(body, dict)
        and len(json.dumps(body)) <= MAX_BODY_CHARS
    )


def _valid_thread(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    anchor = value.get("anchor")
    if anchor is not None and not (
        isinstance(anchor, dict) and len(str(anchor.get("quote", ""))) <= MAX_QUOTE_CHARS * 2
    ):
        return False
    return _text(value.get("createdBy")) is not None and _number(value.get("createdAt")) is not None


def refusal(doc: Doc[Any], update: bytes, actor: str, may_manage: bool) -> str | None:
    """Why a device's update of a comments document is refused (ADR 0031), None if it is
    accepted. `doc` is left untouched: the update is applied to a copy."""
    copy: Doc[Any] = Doc()
    copy.apply_update(doc.get_update())
    threads_before, comments_before = _entries(copy, THREADS), _entries(copy, COMMENTS)
    try:
        copy.apply_update(update)
    except ValueError:
        return "invalid update"
    if set(copy.keys()) - ROOTS:
        return "unknown top-level type"
    threads_after, comments_after = _entries(copy, THREADS), _entries(copy, COMMENTS)

    for comment_id, value in comments_after.items():
        old = comments_before.get(comment_id)
        if old == value:
            continue
        if not _valid_comment(value):
            return "malformed comment"
        if old is None:
            if value["author"] != actor:
                return "comment written for another account"
            if value["thread"] not in threads_after:
                return "comment of an unknown thread"
        elif not isinstance(old, dict) or old.get("author") != actor:
            return "comment of another account changed"
        elif not _same(old, value, "author", "thread", "createdAt"):
            return "comment moved or re-dated"
    for comment_id, old in comments_before.items():
        if comment_id in comments_after:
            continue
        author = old.get("author") if isinstance(old, dict) else None
        if author != actor and not may_manage:
            return "comment of another account removed"

    for thread_id, value in threads_after.items():
        old = threads_before.get(thread_id)
        if old == value:
            continue
        if not _valid_thread(value):
            return "malformed thread"
        if old is None:
            if value["createdBy"] != actor:
                return "thread opened for another account"
            continue
        if not isinstance(old, dict) or not _same(old, value, "createdBy", "createdAt", "anchor"):
            return "thread changed"
        if value.get("resolvedAt") is not None and value.get("resolvedBy") != actor:
            return "thread resolved for another account"
    left = {v.get("thread") for v in comments_after.values() if isinstance(v, dict)}
    for thread_id in threads_before:
        if thread_id not in threads_after and thread_id in left and not may_manage:
            return "thread removed with its comments"
    return None


# --- Writing (API) ------------------------------------------------------------


def _now() -> float:
    return float(int(time.time() * 1000))


def _write(doc: Doc[Any], change: Any) -> bytes:
    """Applies `change` to `doc` and returns the update it made."""
    before = doc.get_state()
    with doc.transaction():
        change()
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

    return thread, _write(doc, change)


def edit_comment(doc: Doc[Any], comment: Comment, body: dict[str, Any]) -> bytes:
    def change() -> None:
        doc.get(COMMENTS, type=Map)[comment.id] = {
            "thread": comment.thread,
            "author": comment.author,
            "createdAt": comment.created_at_ms,
            "editedAt": _now(),
            "body": body,
        }

    return _write(doc, change)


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
