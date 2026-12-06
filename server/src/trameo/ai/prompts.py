"""Prompts of the chatbot (ADR 0032), in English and versioned with the code.

The context is the current page and its child pages, as Markdown, cut to fit the model:
the pages come first in tree order, and a page that no longer fits is cut, then left out.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from trameo.ai.providers import Message, estimate_tokens

# Share of the model's context given to the pages, the rest goes to the conversation
# and the answer.
PAGES_SHARE = 0.5
HISTORY_SHARE = 0.25
MIN_PAGE_CHARS = 400

LANGUAGES = {"en": "English", "fr": "French"}


@dataclass(frozen=True, slots=True)
class ContextPage:
    id: UUID
    title: str
    markdown: str


@dataclass(frozen=True, slots=True)
class Context:
    pages: tuple[ContextPage, ...]
    # Pages left out or cut for lack of room.
    truncated: bool


def fit_pages(pages: Sequence[ContextPage], context_tokens: int) -> Context:
    budget = int(context_tokens * PAGES_SHARE) * 4
    kept: list[ContextPage] = []
    truncated = False
    for page in pages:
        size = len(page.markdown)
        if size <= budget:
            kept.append(page)
            budget -= size
            continue
        truncated = True
        if budget >= MIN_PAGE_CHARS:
            kept.append(ContextPage(page.id, page.title, page.markdown[:budget] + "\n\n[…]"))
        break
    return Context(tuple(kept), truncated or len(kept) < len(pages))


def system_prompt(language: str, context: Context, workspace: str) -> str:
    name = LANGUAGES.get(language, "English")
    parts = [
        "You are the assistant of Trameo, a notes application. You help the person with "
        f"the pages of their workspace “{workspace}”.",
        f"Answer in {name}, unless the person asks for another language or writes in one.",
        "Answer with Markdown. Be concise.",
        "Base your answers on the pages below when the question is about them; say so when "
        "they do not hold the answer. You cannot change pages, open links, nor see other "
        "pages of the workspace.",
    ]
    if context.truncated:
        parts.append("Some pages were cut or left out to fit: say so if it matters.")
    if context.pages:
        parts.append("The current page comes first, then its child pages.")
        for page in context.pages:
            parts.append(
                f'<page id="{page.id}" title="{_attr(page.title)}">\n{page.markdown}\n</page>'
            )
    else:
        parts.append("No page is shared with you for this question.")
    return "\n\n".join(parts)


def _attr(text: str) -> str:
    return text.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")


def fit_history(history: Sequence[Message], question: str, context_tokens: int) -> list[Message]:
    """The latest messages of the conversation that fit, then the question."""
    budget = int(context_tokens * HISTORY_SHARE)
    kept: list[Message] = []
    for message in reversed(history):
        cost = estimate_tokens(message.content)
        if cost > budget:
            break
        kept.append(message)
        budget -= cost
    kept.reverse()
    # Providers want the conversation to start with the person.
    while kept and kept[0].role != "user":
        kept.pop(0)
    # Roles must alternate: an answer that failed leaves two questions in a row.
    merged: list[Message] = []
    for message in [*kept, Message("user", question)]:
        if not message.content.strip():
            continue
        if merged and merged[-1].role == message.role:
            merged[-1] = Message(message.role, f"{merged[-1].content}\n\n{message.content}")
        else:
            merged.append(message)
    return merged
