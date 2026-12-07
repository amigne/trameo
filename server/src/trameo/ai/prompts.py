"""Prompts of the chatbot and of page writing (ADR 0032), in English and versioned with
the code.

The context is a page and its child pages, as Markdown, cut to fit the model:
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


def write_prompt(language: str, context: Context, workspace: str, title: str) -> str:
    """The prompt for writing a new page: the answer is the page itself, in Markdown."""
    name = LANGUAGES.get(language, "English")
    parts = [
        "You are the writing assistant of Trameo, a notes application. You write a new page "
        f"of the workspace “{workspace}” from the person's request.",
        f"Write in {name}, unless the person asks for another language or writes in one.",
        "Answer with the content of the page only, in Markdown: no introduction, no comment "
        "about what you wrote, no code fence around it. Do not repeat the title of the page "
        "as a first heading: start with the content. Use headings, lists, task lists "
        "(`- [ ]`), tables and quotes where they help.",
        "The person reviews your proposal and decides whether to keep it. If they ask for "
        "changes, answer with the whole new version, rewritten from your last proposal: keep "
        "what they did not criticise.",
    ]
    if title.strip():
        parts.append(f"The page is titled “{title.strip()}”.")
    if context.truncated:
        parts.append("Some pages below were cut or left out to fit.")
    if context.pages:
        parts.append(
            "The pages below give the context: the parent page of the new page first, then "
            "its other child pages. Use them when the request is about them."
        )
        for page in context.pages:
            parts.append(
                f'<page id="{page.id}" title="{_attr(page.title)}">\n{page.markdown}\n</page>'
            )
    return "\n\n".join(parts)


def edit_prompt(title: str, scope: str) -> str:
    """The prompt for rewriting a passage or a page, given as Markdown in the request. The
    answer keeps the language of the text, not the interface's."""
    what = "a whole page" if scope == "page" else "a passage of a page"
    parts = [
        f"You are the editing assistant of Trameo, a notes application. You rewrite {what} "
        "following the person's instruction. The text is given between <text> and </text>.",
        "Answer with the rewritten text only, in Markdown: no introduction, no comment about "
        "your changes, no code fence around it, no <text> tags.",
        "Keep the language of the text unless the instruction asks for a translation. Keep "
        "its Markdown structure (headings, lists, task lists, tables, links, `[[Page]]` "
        "links, footnotes, math) unless the instruction asks to change it.",
        "If the instruction is unclear, apply it as best you can.",
        "The person reviews your proposal and decides whether to keep it. If they ask for "
        "changes, answer with the whole new version, rewritten from your last proposal: keep "
        "what they did not criticise.",
    ]
    if title.strip():
        parts.append(f"The page is titled “{title.strip()}”.")
    return "\n\n".join(parts)


def _attr(text: str) -> str:
    return text.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")


def fit_turns(request: str, turns: Sequence[tuple[str, str]], context_tokens: int) -> list[Message]:
    """The messages of a proposal refined by conversation: the first request, then the
    proposals and the remarks on them. The last proposal and the last remark are always
    kept; earlier ones while they fit, the latest first."""
    messages = [Message("user", request)]
    if not turns:
        return messages
    *earlier, latest = turns
    budget = int(context_tokens * HISTORY_SHARE)
    kept: list[tuple[str, str]] = []
    for proposal, remark in reversed(earlier):
        cost = estimate_tokens(proposal) + estimate_tokens(remark)
        if cost > budget:
            break
        kept.append((proposal, remark))
        budget -= cost
    kept.reverse()
    for proposal, remark in [*kept, latest]:
        messages += [Message("assistant", proposal), Message("user", remark)]
    return messages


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
