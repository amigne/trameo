"""Import from Notion through its API (ADR 0010, 8c-3).

The user creates an internal connection in Notion, shares it with the pages to import,
and gives its token to Trameo. The token only serves this import: it stays in memory for
the time of the import and is never written (neither in the database nor in the log).

What is read:
- all the pages and data sources the connection can access (`POST /search`);
- the content of each page, block by block (`GET /blocks/{id}/children`, recursive);
- databases (`GET /databases/{id}`) and their rows
  (`POST /data_sources/{id}/query`).

What is produced: an import plan (`Plan`), as for an archive. A database becomes a page
holding a table of its rows (until the databases of phase 2), and its rows are its
subpages, with their properties at the top (imported YAML block).

Files hosted by Notion have an address valid for one hour: they are downloaded as soon
as their block is read, into a temporary folder of the import. Files hosted elsewhere
stay links (the server does not fetch arbitrary addresses).

API version: pinned (`NOTION_VERSION`) so that the response does not change under our
feet. Rate limits are respected (waiting for `Retry-After` on 429 and 529).
"""

import asyncio
import contextlib
import logging
import mimetypes
import posixpath
import random
import re
import unicodedata
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any
from urllib.parse import SplitResult, quote, unquote, urljoin, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from trameo.core.disk import Room
from trameo.core.i18n import tr
from trameo.core.network import (
    ACCEPT_ENCODING,
    AddressPolicy,
    BlockedAddress,
    GuardedTransport,
    body_pieces,
)
from trameo.core.planned import Cover, PlannedColumn, PlannedPerson, PlannedValue, is_cover_url
from trameo.core.rollup_types import RollupError, rollup_type, value_type
from trameo.transfer.archive import MAX_ENTRIES, MAX_TOTAL, ArchiveError
from trameo.transfer.common import FileRegistry, OnceWarnings, pretty_json, table_cell
from trameo.transfer.markdown_in import FileTarget, Node, imported, media_block, paragraph
from trameo.transfer.markdown_in import text_node as _text
from trameo.transfer.model import Plan, PlannedItem, PlannedSynced

logger = logging.getLogger(__name__)

API_URL = "https://api.notion.com/v1"
NOTION_VERSION = "2026-03-11"
ORIGIN = "Notion"
MAX_DEPTH = 40
MAX_RETRIES = 6
# Redirects followed for a file download, each hop checked like the first address.
MAX_FILE_REDIRECTS = 5
# Number of columns of a `columns` block (like `MIN_COLUMNS` and `MAX_COLUMNS` on the client).
MIN_COLUMNS = 2
MAX_COLUMNS = 10

MAX_TABS = 20

_COLORS = {"gray", "brown", "orange", "yellow", "green", "blue", "purple", "pink", "red"}
_CALLOUT_TONES = {
    "red": "danger",
    "orange": "warning",
    "yellow": "warning",
    "green": "success",
    "blue": "info",
    "purple": "important",
    "pink": "important",
    "brown": "quote",
}
_LANGUAGES: dict[str, str | None] = {
    "plain text": None,
    "c++": "cpp",
    "c#": "csharp",
    "f#": "fsharp",
    "shell": "bash",
    "docker": "dockerfile",
    "markup": "xml",
    "objective-c": "objectivec",
    "vb.net": "vbnet",
    "visual basic": "vbnet",
    "java/c/c++/c#": "java",
    "webassembly": "wasm",
}
# Notion number formats → Trameo (`NUMBER_FORMATS`); the others are shown as plain numbers.
_NUMBER_FORMATS = {
    "number_with_commas": "thousands",
    "percent": "percent",
    "euro": "EUR",
    "franc": "CHF",
    "dollar": "USD",
    "pound": "GBP",
    "yen": "JPY",
    "canadian_dollar": "CAD",
    "australian_dollar": "AUD",
    "yuan": "CNY",
    "rupee": "INR",
    "won": "KRW",
    "real": "BRL",
    "ruble": "RUB",
    "lira": "TRY",
    "mexican_peso": "MXN",
    "krona": "SEK",
    "norwegian_krone": "NOK",
    "danish_krone": "DKK",
    "zloty": "PLN",
}
# Notion rollup functions with a Trameo equivalent (ADR 0055, #418). A rollup with another
# function keeps its results as values of their own type.
_ROLLUP_FUNCTIONS = {
    "count": "count",
    "not_empty": "countFilled",
    "empty": "countEmpty",
    "unique": "countUnique",
    "percent_checked": "percentChecked",
    "percent_not_checked": "percentUnchecked",
    "sum": "sum",
    "average": "average",
    "min": "min",
    "max": "max",
    "earliest_date": "min",
    "latest_date": "max",
    "date_range": "range",
    "show_original": "list",
}
_TAG_PROPERTIES = {"tags", "tag", "etiquettes", "etiquette", "labels", "mots-cles", "mots cles"}
_ID_IN_URL = re.compile(r"([0-9a-f]{32})(?:[?#]|$)")
_DASHED = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class NotionError(ArchiveError):
    """The import failed, with a message for the person."""

    code = "notion_error"


class NotionDenied(NotionError):
    """Notion refuses the token."""

    code = "notion_denied"


# The values of these properties a page object gives at most (#447).
PAGE_PROPERTY_LIMIT = 25
# The values of one property read at most (#525): beyond, the first ones are imported.
MAX_PROPERTY_VALUES = 10_000
# Characters of a Notion property id (URL-encoded): it goes into a request path (#525).
_PROPERTY_ID = re.compile(r"[A-Za-z0-9%._~-]+")
_LISTED_KINDS = frozenset({"title", "rich_text", "relation", "people"})


def _maybe_cut(prop: dict[str, Any]) -> bool:
    """Whether a property of a page object may hold only part of its values: a relation
    says so (`has_more`); people, title and text do not, and are read again when full."""
    kind = prop.get("type")
    if kind not in _LISTED_KINDS:
        return False
    values = prop.get(kind)
    if not isinstance(values, list):
        return False
    return prop.get("has_more") is True or len(values) >= PAGE_PROPERTY_LIMIT


class _Missing(Exception):
    """Object missing or not shared with the connection (404, 403)."""


def _id(value: Any) -> str | None:
    """Normalized Notion id (with dashes, lowercase)."""
    if not isinstance(value, str):
        return None
    raw = value.replace("-", "").lower()
    if not re.fullmatch(r"[0-9a-f]{32}", raw):
        return None
    return f"{raw[:8]}-{raw[8:12]}-{raw[12:16]}-{raw[16:20]}-{raw[20:]}"


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.strip().lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _plain(rich: Any) -> str:
    if not isinstance(rich, list):
        return ""
    return "".join(str(r.get("plain_text", "")) for r in rich if isinstance(r, dict))


def _split(url: str) -> SplitResult | None:
    """The parts of an address; None when it cannot be read, as `http://[server]/share`."""
    try:
        return urlsplit(url)
    except ValueError:
        return None


def _timestamp(value: Any) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000
    except ValueError:
        return None


# Trameo's set of native icons: the same names as `NATIVE_ICONS` in
# `packages/editor/src/icons.tsx` (a test checks that both lists match).
TRAMEO_ICONS = frozenset(
    """
    activity alarm-clock anchor archive arrow-down arrow-left arrow-right arrow-up at-sign
    award baby banknote bell bike bird book brick-wall book-open bookmark box briefcase brush bug
    building bus calculator calendar calendar-days camera car cat chart-bar chart-line
    chart-pie check circle circle-alert circle-check circle-dashed circle-help circle-minus
    circle-plus circle-user circle-x clipboard clipboard-list clock cloud code coffee coins
    compass credit-card database diamond dog dollar download droplet dumbbell euro eye
    feather file file-text fish flag flame flower folder gamepad gift globe graduation-cap
    hammer hash headphones heart hexagon hourglass house image inbox infinity info kanban
    key landmark laptop layers layout-grid leaf library lightbulb link list list-checks
    list-todo lock mail map map-pin megaphone message mic minus monitor moon mountain music
    newspaper notebook package palette paperclip pencil phone piggy-bank pill pizza plane
    plus printer puzzle quote receipt refresh repeat rocket scale search send server
    settings share shield shopping-cart smartphone smile sparkles square star stethoscope
    sticky-note store sun table tag target tent terminal thumbs-up timer train tree
    trending-up triangle triangle-alert trophy truck tv upload user users utensils video
    wallet waves wrench x zap
    """.split()  # noqa: SIM905 (readable list, one name per word)
)

# Notion icon names that cannot be derived from Trameo's names.
_NOTION_ICONS = {
    "add": "plus",
    "remove": "minus",
    "checkmark": "check",
    "checkmark-line": "check",
    "close": "x",
    "circle-remove": "circle-minus",
    "circle-add": "circle-plus",
    "circle-checkmark": "circle-check",
    "circle-close": "circle-x",
    "currency-coin": "coins",
    "coin": "coins",
    "money": "banknote",
    "currency-dollar": "dollar",
    "currency-euro": "euro",
    "home": "house",
    "document": "file-text",
    "page": "file-text",
    "documents": "file-text",
    "gear": "settings",
    "cog": "settings",
    "people": "users",
    "person": "user",
    "user-circle": "circle-user",
    "light-bulb": "lightbulb",
    "bulb": "lightbulb",
    "chart": "chart-bar",
    "graph": "chart-line",
    "pie-chart": "chart-pie",
    "warning": "triangle-alert",
    "alert": "circle-alert",
    "question": "circle-help",
    "help": "circle-help",
    "information": "info",
    "info-circle": "info",
    "lightning": "zap",
    "bolt": "zap",
    "fire": "flame",
    "water": "droplet",
    "plant": "leaf",
    "sprout": "leaf",
    "trees": "tree",
    "pine": "tree",
    "envelope": "mail",
    "chat": "message",
    "comment": "message",
    "speech-bubble": "message",
    "pin": "map-pin",
    "location": "map-pin",
    "earth": "globe",
    "world": "globe",
    "trophy-cup": "trophy",
    "medal": "award",
    "ribbon": "award",
    "graduation": "graduation-cap",
    "school": "graduation-cap",
    "shopping": "shopping-cart",
    "cart": "shopping-cart",
    "bag": "shopping-cart",
    "card": "credit-card",
    "bank": "landmark",
    "pig": "piggy-bank",
    "savings": "piggy-bank",
    "invoice": "receipt",
    "todo": "list-todo",
    "checklist": "list-checks",
    "to-do": "list-todo",
    "board": "kanban",
    "grid": "layout-grid",
    "stack": "layers",
    "attachment": "paperclip",
    "pen": "pencil",
    "edit": "pencil",
    "paint": "palette",
    "paintbrush": "brush",
    "tool": "wrench",
    "tools": "wrench",
    "padlock": "lock",
    "security": "shield",
    "eye-open": "eye",
    "magnifying-glass": "search",
    "loupe": "search",
    "music-note": "music",
    "film": "video",
    "movie": "video",
    "photo": "image",
    "picture": "image",
    "phone-mobile": "smartphone",
    "mobile": "smartphone",
    "computer": "monitor",
    "desktop": "monitor",
    "notification": "bell",
    "time": "clock",
    "watch": "clock",
    "stopwatch": "timer",
    "alarm": "alarm-clock",
    "date": "calendar",
    "event": "calendar",
    "airplane": "plane",
    "automobile": "car",
    "bicycle": "bike",
    "boat": "anchor",
    "food": "utensils",
    "fork-knife": "utensils",
    "cup": "coffee",
    "tea": "coffee",
    "present": "gift",
    "star-circle": "star",
    "token": "star",
    "heart-outline": "heart",
    "thumb-up": "thumbs-up",
    "like": "thumbs-up",
    "smiley": "smile",
    "emoji": "smile",
    "sparkle": "sparkles",
    "magic": "sparkles",
    "target-arrow": "target",
    "goal": "target",
    "flag-checkered": "flag",
    "megaphone-loud": "megaphone",
    "news": "newspaper",
    "books": "library",
    "book-closed": "book",
    "notes": "notebook",
    "note": "sticky-note",
    "sticky": "sticky-note",
    "box-open": "package",
    "shipping": "truck",
    "delivery": "truck",
    "building-office": "building",
    "office": "building",
    "shop": "store",
    "doctor": "stethoscope",
    "health": "stethoscope",
    "medicine": "pill",
    "sport": "dumbbell",
    "fitness": "dumbbell",
    "game": "gamepad",
    "controller": "gamepad",
    "cloud-upload": "upload",
    "cloud-download": "download",
    "sync": "refresh",
    "loop": "repeat",
    "redirect": "arrow-right",
    "arrow-redirect-heavy": "arrow-right",
    "hashtag": "hash",
    "at": "at-sign",
    "terminal-window": "terminal",
    "code-brackets": "code",
    "server-rack": "server",
    "dashboard": "layout-grid",
    "notion": "file-text",
    "language": "globe",
    "translate": "globe",
    "gym": "dumbbell",
    "verified": "circle-check",
    "badge-check": "circle-check",
    "wall": "brick-wall",
    "bricks": "brick-wall",
}

_NOTION_COLORS = frozenset(
    ("gray", "lightgray", "brown", "orange", "yellow", "green", "blue", "purple", "pink", "red")
)
_ICON_URL = re.compile(r"/icons/([a-z0-9_-]+?)_([a-z]+)\.svg$")


def trameo_icon_name(notion: str) -> str | None:
    """Trameo icon closest to a Notion native icon (None: none)."""
    name = re.sub(r"[\s_]+", "-", notion.strip().lower())
    if name in _NOTION_ICONS:
        return _NOTION_ICONS[name]
    if name in TRAMEO_ICONS:
        return name
    parts = name.split("-")
    candidates = ["-".join(reversed(parts))]
    for part in reversed(parts):
        candidates += [part, f"{part}s", part.removesuffix("s")]
    for candidate in candidates:
        mapped = _NOTION_ICONS.get(candidate, candidate)
        if mapped in TRAMEO_ICONS:
            return mapped
    return None


def _native(name: str, color: str) -> str:
    color = color if color in _NOTION_COLORS else "gray"
    return f"icon:{name}" if color == "gray" else f"icon:{name}:{color}"


# Image icons the browsers show whatever their name (#22).
RASTER_ICONS = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})


def _notion_gallery(url: str) -> bool:
    """A cover of Notion's own gallery (`/images/page-cover/…`), downloaded like a file."""
    parts = _split(url)
    if parts is None:
        return False
    host = parts.netloc.lower()
    in_notion = host in ("", "www.notion.so", "notion.so", "app.notion.com", "www.notion.com")
    return in_notion and parts.path.startswith("/images/")


def notion_icon(icon: Any, unknown: Callable[[str], None] | None = None) -> str | None:
    """Icon of a page, a database or a callout: emoji, or native icon (`icon:…`).

    A native icon without an equivalent gets a neutral icon of the same color; `unknown`
    then receives its name, for the report.
    """
    if not isinstance(icon, dict):
        return None
    kind = icon.get("type")
    if kind == "emoji":
        emoji = icon.get("emoji")
        return emoji if isinstance(emoji, str) and emoji else None
    name: str | None = None
    color = "gray"
    if kind == "icon" and isinstance(icon.get("icon"), dict):
        raw = icon["icon"]
        name = raw.get("name") if isinstance(raw.get("name"), str) else None
        color = raw.get("color") if isinstance(raw.get("color"), str) else "gray"
    elif kind == "external":
        url = (icon.get("external") or {}).get("url")
        match = _ICON_URL.search(url) if isinstance(url, str) and "notion.so" in url else None
        if match:
            name, color = match.group(1), match.group(2)
    if not name:
        return None
    mapped = trameo_icon_name(name)
    if mapped is None:
        if unknown is not None:
            unknown(name)
        mapped = "circle"
    return _native(mapped, color)


# --- HTTP client ---------------------------------------------------------------------------


class NotionClient:
    """Calls to the Notion API, with retries on rate limits.

    `transport` lets tests simulate Notion. File downloads go through a second client,
    without the token: file addresses are signed, and the token has no business at the
    files' host.
    """

    def __init__(
        self,
        token: str,
        *,
        base_url: str = API_URL,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._sleep = sleep
        timeout = httpx.Timeout(60.0, connect=15.0)
        self._api = httpx.AsyncClient(
            base_url=base_url.rstrip("/") + "/",
            headers={
                "Authorization": f"Bearer {token}",
                "Notion-Version": NOTION_VERSION,
                "Accept": "application/json",
            },
            transport=transport,
            timeout=timeout,
        )
        # File addresses come from Notion's answers: they must not reach the server's own
        # network, and redirects are followed hop by hop through the same guard (#147).
        self._files = httpx.AsyncClient(
            transport=transport or GuardedTransport(AddressPolicy.restricted(())),
            timeout=timeout,
            follow_redirects=False,
            trust_env=False,
            headers={"Accept-Encoding": ACCEPT_ENCODING},
        )

    async def close(self) -> None:
        await self._api.aclose()
        await self._files.aclose()

    async def request(
        self, method: str, path: str, *, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        idempotent = method == "GET"
        for attempt in range(MAX_RETRIES + 1):
            try:
                response = await self._api.request(method, path.lstrip("/"), json=body)
            except httpx.TransportError as exc:
                if attempt < MAX_RETRIES and idempotent:
                    await self._sleep(float(min(2**attempt, 30)))
                    continue
                raise NotionError(
                    f"Notion does not answer ({type(exc).__name__}).",
                    code="notion_unreachable",
                    reason=type(exc).__name__,
                ) from exc
            status = response.status_code
            retry = status in (429, 529) or (idempotent and status in (500, 502, 503, 504))
            if retry and _reason(response) != "public_api_request_blocked":
                if attempt < MAX_RETRIES:
                    await self._sleep(_delay(response, attempt))
                    continue
                raise NotionError(
                    "Notion limits requests: try again later.", code="notion_rate_limited"
                )
            if status == 401:
                raise NotionDenied("Notion refused the token: check it, then try again.")
            if status in (403, 404):
                raise _Missing(path)
            if status >= 400:
                raise NotionError(
                    f"Notion answered {status}: {_message(response)}",
                    code="notion_status",
                    status=status,
                    message=_message(response),
                )
            data = response.json()
            if not isinstance(data, dict):
                raise NotionError("Unexpected answer from Notion", code="notion_unexpected")
            return data
        raise NotionError("Notion limits requests: try again later.", code="notion_rate_limited")

    async def paginate(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> AsyncIterator[dict[str, Any]]:
        cursor: str | None = None
        seen: set[str] = set()
        while True:
            if method == "GET":
                query = "page_size=100" + (f"&start_cursor={quote(cursor)}" if cursor else "")
                page = await self.request("GET", f"{path}?{query}")
            else:
                payload = {**(body or {}), "page_size": 100}
                if cursor:
                    payload["start_cursor"] = cursor
                page = await self.request(method, path, body=payload)
            for result in page.get("results") or []:
                if isinstance(result, dict):
                    yield result
            cursor = page.get("next_cursor") if page.get("has_more") else None
            # A cursor given again would read the same page forever (#525).
            if not isinstance(cursor, str) or not cursor or cursor in seen:
                return
            seen.add(cursor)

    async def workspace_name(self) -> str | None:
        """Checks the token; returns the name of the connection's Notion workspace."""
        me = await self.request("GET", "users/me")
        bot = me.get("bot") or {}
        name = bot.get("workspace_name") if isinstance(bot, dict) else None
        return name if isinstance(name, str) and name.strip() else None

    async def download(self, url: str, target: Path, limit: int | None) -> tuple[int, str | None]:
        """Downloads a signed file; returns its size and its announced type."""
        size = 0
        try:
            for _hop in range(MAX_FILE_REDIRECTS + 1):
                if urlsplit(url).scheme != "https":
                    raise _Missing(url)
                async with self._files.stream("GET", url) as response:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            raise _Missing(url)
                        url = urljoin(url, location)
                        continue
                    if response.status_code != 200:
                        raise _Missing(url)
                    room = Room(target.parent)
                    out = await asyncio.to_thread(target.open, "wb")
                    try:
                        async for chunk in body_pieces(response):
                            size += len(chunk)
                            if limit is not None and size > limit:
                                raise _TooBig
                            room.take(len(chunk))
                            await asyncio.to_thread(out.write, chunk)
                    finally:
                        await asyncio.to_thread(out.close)
                    kind = response.headers.get("content-type")
                    return size, kind.split(";")[0].strip() if kind else None
            raise _Missing(url)
        except (httpx.HTTPError, httpx.InvalidURL, BlockedAddress, ValueError) as exc:
            await asyncio.to_thread(target.unlink, missing_ok=True)
            raise _Missing(url) from exc
        except BaseException:
            await asyncio.to_thread(target.unlink, missing_ok=True)
            raise


class _TooBig(Exception):
    pass


def _reason(response: httpx.Response) -> str | None:
    with contextlib.suppress(ValueError, AttributeError):
        data = response.json()
        reason = (data.get("additional_data") or {}).get("rate_limit_reason")
        return reason if isinstance(reason, str) else None
    return None


def _delay(response: httpx.Response, attempt: int) -> float:
    header = response.headers.get("retry-after")
    if header is not None and header.strip().isdigit():
        return min(float(header), 120.0) + _jitter()
    return float(min(2**attempt, 30)) + _jitter()


def _jitter() -> float:
    # Spreads the retries; nothing secret here.
    return random.random() / 4  # noqa: S311


def _message(response: httpx.Response) -> str:
    with contextlib.suppress(ValueError, AttributeError):
        message = response.json().get("message")
        if isinstance(message, str):
            return message[:300]
    return response.reason_phrase


# --- Reading -------------------------------------------------------------------------------


@dataclass(slots=True)
class _Block:
    data: dict[str, Any]
    children: list[_Block] = field(default_factory=list)

    @property
    def type(self) -> str:
        return str(self.data.get("type", ""))

    @property
    def body(self) -> dict[str, Any]:
        body = self.data.get(self.type)
        return body if isinstance(body, dict) else {}


@dataclass(slots=True)
class _Entry:
    """Notion page, database or database row, and the Trameo item that matches it."""

    notion_id: str
    kind: str  # page | database | row
    item: PlannedItem
    data: dict[str, Any]
    parent: str | None = None  # Notion id of the parent, if it is imported
    placed: bool = False  # parent known from the parent's content (inline subpage)
    children: list[str] = field(default_factory=list)


Progress = Callable[[int, int], Awaitable[None]]


class NotionReader:
    """Builds an import plan from everything the connection can read."""

    def __init__(
        self,
        client: NotionClient,
        files_dir: Path,
        *,
        max_file: int | None,
        progress: Progress | None = None,
    ) -> None:
        self.client = client
        self.files_dir = files_dir
        self.max_file = max_file
        self.progress = progress
        self.plan = Plan("notion-api")
        self.entries: dict[str, _Entry] = {}
        self.data_sources: dict[str, list[dict[str, Any]]] = {}
        self.downloaded = 0
        # The size limit is applied while downloading: the registry does not check it again.
        self.registry = FileRegistry(self.plan, None)
        self.files: dict[str, FileTarget] = {}
        # Notion "template" blocks, made Trameo templates (#19).
        self.templates: list[PlannedItem] = []
        # Original Notion synced block → content of the Trameo synced block (ADR 0028).
        self.synced: dict[str, uuid.UUID] = {}
        # Relation, reverse relation and rollup columns kept between the databases of the
        # import (#418): Notion database id → property name → planned column.
        self.links: dict[str, dict[str, PlannedColumn]] = {}
        # The database a kept relation (or reverse relation) links to:
        # (Notion database id, property name) → Notion database id.
        self.link_targets: dict[tuple[str, str], str] = {}
        # Ids chosen for the columns rollups read: (Notion database id, name) → id.
        self.column_ids: dict[tuple[str, str], str] = {}
        self._once = OnceWarnings(self.plan.warn)

    def warn(self, message: str, *, once: str | None = None) -> None:
        self._once.warn(message, once=once)

    def icon(self, value: Any) -> str | None:
        return notion_icon(
            value,
            lambda name: self.warn(
                tr(
                    "Notion icon “{name}” with no equivalent in Trameo: replaced by a circle",
                    name=name,
                ),
                once=f"icon:{name}",
            ),
        )

    async def read(self) -> tuple[Plan, str | None]:
        name = await self.client.workspace_name()
        await self._discover()
        await self._complete_properties()
        if not self.entries:
            raise NotionError(
                "The Notion connection can access no page: in Notion, open the pages to "
                "import, then “⋯ › Connections” and add the connection.",
                code="notion_no_pages",
            )
        self._link()
        total = len(self.entries)
        for done, entry in enumerate(list(self.entries.values()), start=1):
            await self._content(entry)
            if self.progress is not None:
                await self.progress(done, total)
        self._arrange()
        self.plan.items.extend(self.templates)
        return self.plan, name

    # Discovery -------------------------------------------------------------------------

    async def _discover(self) -> None:
        sources: list[dict[str, Any]] = []
        body = {"sort": {"direction": "ascending", "timestamp": "last_edited_time"}}
        async for result in self.client.paginate("POST", "search", body):
            if result.get("in_trash") or result.get("archived"):
                continue
            if result.get("object") == "page":
                self._add_page(result)
            elif result.get("object") == "data_source":
                sources.append(result)
            if len(self.entries) > MAX_ENTRIES:
                raise NotionError(
                    f"More than {MAX_ENTRIES} pages: import refused",
                    code="notion_too_many_pages",
                    max=MAX_ENTRIES,
                )
        databases: dict[str, list[dict[str, Any]]] = {}
        for source in sources:
            parent = source.get("parent") or {}
            database = _id(parent.get("database_id"))
            if database is not None:
                databases.setdefault(database, []).append(source)
        for database_id in databases:
            await self._add_database(database_id)
        # Rows: pages whose parent is a data source. Not all of them necessarily come out
        # of the search; the query of each source gives them all.
        for database_id, entry in list(self.entries.items()):
            if entry.kind != "database":
                continue
            for source in self.data_sources.get(database_id, []):
                source_id = _id(source.get("id"))
                if source_id is None:
                    continue
                try:
                    async for row in self.client.paginate(
                        "POST", f"data_sources/{source_id}/query", {"result_type": "page"}
                    ):
                        if row.get("object") == "page" and not row.get("in_trash"):
                            self._add_page(row)
                except _Missing:
                    self.warn(tr("Unreadable Notion data source: {id}", id=source.get("id")))

    async def _complete_properties(self) -> None:
        """The values a page object gives only in part (#447): Notion returns at most 25
        values of a relation, people, title or text property; the others are read from
        the page property endpoint, following its pages. A value that cannot be read
        whole keeps its first values, and the report says so."""
        for entry in list(self.entries.values()):
            properties = entry.data.get("properties")
            if not isinstance(properties, dict):
                continue
            for name, prop in properties.items():
                if not isinstance(prop, dict) or not _maybe_cut(prop):
                    continue
                kind = str(prop.get("type"))
                prop_id = prop.get("id")
                values: list[Any] = []
                whole = True
                try:
                    # A property id goes into the path as it is: only its own characters.
                    if not isinstance(prop_id, str) or not _PROPERTY_ID.fullmatch(prop_id):
                        raise _Missing(f"{entry.notion_id}/{name}")
                    async for item in self.client.paginate(
                        "GET", f"pages/{entry.notion_id}/properties/{prop_id}"
                    ):
                        value = item.get(kind)
                        if item.get("type") == kind and value is not None:
                            values.append(value)
                        # Bounded, like the rest of an import (#525).
                        if len(values) >= MAX_PROPERTY_VALUES:
                            whole = False
                            break
                except NotionDenied:
                    # The token no longer works: the whole import stops (#525).
                    raise
                except _Missing, NotionError:
                    values = list(prop.get(kind) or [])
                    whole = False
                if not whole:
                    self.warn(
                        tr(
                            "Notion property “{name}” of “{page}” read in part: only its "
                            "first {count} values are imported",
                            name=name,
                            page=entry.item.title,
                            count=len(values),
                        )
                    )
                prop[kind] = values
                prop["has_more"] = False

    def _add_page(self, page: dict[str, Any]) -> None:
        notion_id = _id(page.get("id"))
        if notion_id is None:
            return
        parent = page.get("parent") or {}
        kind = "page"
        parent_id: str | None = None
        if parent.get("type") in ("data_source_id", "database_id"):
            kind = "row"
            parent_id = _id(parent.get("database_id"))
        elif parent.get("type") == "page_id":
            parent_id = _id(parent.get("page_id"))
        title = _page_title(page) or tr("Untitled")
        existing = self.entries.get(notion_id)
        if existing is not None:
            existing.data = page
            return
        item = PlannedItem(
            uuid.uuid4(),
            "page",
            title[:500],
            icon=self.icon(page.get("icon")),
            created_ms=_timestamp(page.get("created_time")),
            edited_ms=_timestamp(page.get("last_edited_time")),
        )
        self.entries[notion_id] = _Entry(notion_id, kind, item, page, parent_id)

    async def _add_database(self, database_id: str) -> None:
        try:
            database = await self.client.request("GET", f"databases/{database_id}")
        except _Missing:
            self.warn(tr("Unreadable Notion database ({id}): its rows stay apart", id=database_id))
            return
        parent = database.get("parent") or {}
        parent_id = _id(parent.get("page_id")) if parent.get("type") == "page_id" else None
        title = _plain(database.get("title")) or tr("Database")
        item = PlannedItem(
            uuid.uuid4(),
            "database",
            title[:500],
            icon=self.icon(database.get("icon")),
            created_ms=_timestamp(database.get("created_time")),
            edited_ms=_timestamp(database.get("last_edited_time")),
        )
        self.entries[database_id] = _Entry(database_id, "database", item, database, parent_id)
        sources: list[dict[str, Any]] = []
        for ref in database.get("data_sources") or []:
            source_id = _id((ref or {}).get("id"))
            if source_id is None:
                continue
            try:
                sources.append(await self.client.request("GET", f"data_sources/{source_id}"))
            except _Missing:
                self.warn(tr("Unreadable Notion data source: {id}", id=source_id))
        self.data_sources[database_id] = sources

    # Links between databases ---------------------------------------------------------

    def _schema(self, database_id: str) -> dict[str, dict[str, Any]]:
        """Properties of a database by name, from its data sources (the first of a name)."""
        out: dict[str, dict[str, Any]] = {}
        for source in self.data_sources.get(database_id, []):
            for name, prop in (source.get("properties") or {}).items():
                if isinstance(prop, dict):
                    out.setdefault(str(name), prop)
        return out

    def _relation_target(self, config: dict[str, Any]) -> str | None:
        """The imported database a Notion relation links to, or None."""
        database = _id(config.get("database_id"))
        if database is not None and database in self.data_sources:
            return database
        source = _id(config.get("data_source_id"))
        if source is None:
            return None
        for database_id, sources in self.data_sources.items():
            if any(_id(s.get("id")) == source for s in sources):
                return database_id
        return None

    def _link(self) -> None:
        """Second pass (#418), once every database and row of the import is known: the
        relations between imported databases become relation columns (a two-way relation:
        the first side met, and a reverse relation column on the other), then the rollups
        that read them become rollup columns when Trameo has their function. The others
        keep their values (titles of the linked pages, results of the rollup)."""
        databases = [e.notion_id for e in self.entries.values() if e.kind == "database"]
        schemas = {d: self._schema(d) for d in databases if d in self.data_sources}
        for database_id, schema in schemas.items():
            links = self.links.setdefault(database_id, {})
            for name, prop in schema.items():
                config = prop.get("relation")
                if prop.get("type") != "relation" or name in links or not isinstance(config, dict):
                    continue
                target = self._relation_target(config)
                if target is None or target not in schemas:
                    continue
                relation_id = str(uuid.uuid4())
                links[name] = PlannedColumn(
                    name,
                    "relation",
                    property_id=relation_id,
                    relation_to=self.entries[target].item.id,
                )
                self.link_targets[(database_id, name)] = target
                dual = config.get("dual_property")
                if config.get("type") != "dual_property" or not isinstance(dual, dict):
                    continue
                synced = _property_named(
                    schemas[target],
                    dual.get("synced_property_id"),
                    dual.get("synced_property_name"),
                )
                other = self.links.setdefault(target, {})
                if (
                    synced is None
                    or synced in other
                    or (target == database_id and synced == name)
                    or schemas[target][synced].get("type") != "relation"
                ):
                    continue
                other[synced] = PlannedColumn(
                    synced,
                    "reverseRelation",
                    property_id=str(uuid.uuid4()),
                    source=self.entries[database_id].item.id,
                    source_property=relation_id,
                )
                self.link_targets[(target, synced)] = database_id
        for database_id, schema in schemas.items():
            for name, prop in schema.items():
                if prop.get("type") == "rollup" and name not in self.links[database_id]:
                    column = self._rollup(database_id, name, prop, schemas)
                    if column is not None:
                        self.links[database_id][name] = column

    def _rollup(
        self,
        database_id: str,
        name: str,
        prop: dict[str, Any],
        schemas: dict[str, dict[str, dict[str, Any]]],
    ) -> PlannedColumn | None:
        """A Notion rollup as a rollup column, or None: its relation is not kept, Trameo has
        no such function, or the function does not apply to the column it reads."""
        config = prop.get("rollup")
        if not isinstance(config, dict):
            return None
        fn = _ROLLUP_FUNCTIONS.get(str(config.get("function")))
        if fn is None:
            return None
        relation_name = _property_named(
            schemas[database_id],
            config.get("relation_property_id"),
            config.get("relation_property_name"),
        )
        relation = self.links[database_id].get(relation_name) if relation_name else None
        if relation is None or relation.type not in ("relation", "reverseRelation"):
            return None
        target = self.link_targets[(database_id, str(relation_name))]
        read_name = _property_named(
            schemas[target], config.get("rollup_property_id"), config.get("rollup_property_name")
        )
        if read_name is None:
            return None
        read = self.links.get(target, {}).get(read_name) or planned_column(
            read_name, schemas[target][read_name]
        )
        # The title is no column; a rollup read by a rollup is refused (ADR 0055).
        if read is None or read.type == "rollup":
            return None
        if isinstance(rollup_type(fn, value_type(read.type)), RollupError):
            return None
        read_id = read.property_id or self.column_ids.setdefault(
            (target, read_name), str(uuid.uuid4())
        )
        return PlannedColumn(
            name,
            "rollup",
            property_id=str(uuid.uuid4()),
            rollup_relation=relation.property_id,
            rollup_column=read_id,
            rollup_function=fn,
        )

    # Contenu ---------------------------------------------------------------------------

    async def _children(self, block_id: str, depth: int) -> list[_Block]:
        if depth > MAX_DEPTH:
            self.warn(tr("Notion blocks nested too deep: the end is cut"), once="depth")
            return []
        out: list[_Block] = []
        try:
            async for data in self.client.paginate("GET", f"blocks/{block_id}/children"):
                if data.get("in_trash"):
                    continue
                block = _Block(data)
                await self._files_of(block)
                kind = block.type
                # Subpages and subdatabases are read for themselves.
                if data.get("has_children") and kind not in ("child_page", "child_database"):
                    child_id = _id(data.get("id"))
                    if child_id is not None:
                        block.children = await self._children(child_id, depth + 1)
                if kind == "synced_block" and not block.children:
                    original = _id((block.body.get("synced_from") or {}).get("block_id"))
                    if original is not None:
                        block.children = await self._children(original, depth + 1)
                out.append(block)
        except _Missing:
            self.warn(
                tr("Unreadable Notion content: {id}", id=block_id), once=f"missing:{block_id}"
            )
        return out

    async def _content(self, entry: _Entry) -> None:
        await self._property_files(entry)
        converter = _Converter(self, entry)
        if entry.kind == "database":
            converter.database()
        else:
            blocks = await self._children(entry.notion_id, 0)
            entry.item.content = converter.page(blocks)
        await self._cover(entry)
        await self._icon_file(entry)
        self.plan.imported_blocks += converter.imported_blocks

    async def _property_files(self, entry: _Entry) -> None:
        """Files properties (#24): Notion-hosted files are downloaded now and noted in the
        item as `trameo_file`; external links stay as they are. Their address, read at
        discovery, is valid for an hour: past it, the page is read again once (#1238)."""
        fresh: dict[str, Any] | None = None

        async def again(prop_name: str, index: int, name: object) -> str | None:
            nonlocal fresh
            if fresh is None:
                try:
                    page = await self.client.request("GET", f"pages/{entry.notion_id}")
                except _Missing:
                    page = {}
                fresh = page.get("properties") or {}
            files = (fresh.get(prop_name) or {}).get("files") or []
            item = files[index] if index < len(files) else None
            if not isinstance(item, dict) or item.get("name") != name:
                return None
            url = (item.get("file") or {}).get("url")
            return url if isinstance(url, str) else None

        for prop_name, prop in (entry.data.get("properties") or {}).items():
            if not isinstance(prop, dict) or prop.get("type") != "files":
                continue
            for index, item in enumerate(prop.get("files") or []):
                if not isinstance(item, dict) or item.get("type") != "file":
                    continue
                url = (item.get("file") or {}).get("url")
                if not isinstance(url, str):
                    continue
                name = item.get("name") if isinstance(item.get("name"), str) else None
                target = await self._download(
                    url, name, again=partial(again, prop_name, index, item.get("name"))
                )
                if target is not None:
                    item["trameo_file"] = {
                        "fileId": str(target.id),
                        "name": target.name,
                        "type": target.media_type,
                    }

    async def _files_of(self, block: _Block) -> None:
        """Downloads a file hosted by Notion at once (address valid for 1 h)."""
        kind = block.type
        if kind not in ("image", "file", "pdf", "video", "audio"):
            return
        body = block.body
        if body.get("type") != "file":
            return
        url = (body.get("file") or {}).get("url")
        block_id = _id(block.data.get("id"))
        if not isinstance(url, str) or block_id is None:
            return
        name = body.get("name") if isinstance(body.get("name"), str) else None
        target = await self._download(url, name)
        if target is not None:
            self.files[block_id] = target

    async def _download(
        self,
        url: str,
        name: str | None,
        *,
        missing_ok: bool = False,
        again: Callable[[], Awaitable[str | None]] | None = None,
    ) -> FileTarget | None:
        """Downloads a file into the plan, or None (warning given) when it cannot be.
        `again` gives a new address for a file no longer at the first one."""
        parts = _split(url)
        name = name or unquote(posixpath.basename(parts.path if parts else "")) or "file"
        if self.downloaded >= MAX_TOTAL:
            self.warn(tr("Notion files beyond the allowed total size: ignored"), once="total")
            return None
        file_id = uuid.uuid4()
        target = self.files_dir / str(file_id)
        remaining = MAX_TOTAL - self.downloaded
        limit = remaining if self.max_file is None else min(self.max_file, remaining)
        try:
            size, announced = await self.client.download(url, target, limit)
        except _TooBig:
            self.warn(tr("File too large, ignored: {name}", name=name))
            return None
        except _Missing:
            if again is not None and (newer := await again()) is not None and newer != url:
                return await self._download(newer, name, missing_ok=missing_ok)
            if not missing_ok:
                self.warn(tr("Notion file not found, ignored: {name}", name=name))
            return None
        self.downloaded += size
        media_type = _media_type(name, announced)
        return self.registry.add(
            None, name[:255], media_type, size, _reader(target), file_id=file_id
        )

    async def _page_file(
        self,
        entry: _Entry,
        field: str,
        url: str,
        kind: str,
        *,
        missing_ok: bool,
        missing_ok_again: bool,
    ) -> FileTarget | None:
        """Downloads the cover or icon (`field`) of a page. The address of a file hosted by
        Notion, read at discovery, may have expired (1 h): the page is read again for a new
        one. Raises `_Missing` when the page itself is gone."""
        target = await self._download(url, None, missing_ok=missing_ok)
        if target is None and kind == "file":
            path = "databases" if entry.kind == "database" else "pages"
            fresh = await self.client.request("GET", f"{path}/{entry.notion_id}")
            again = ((fresh.get(field) or {}).get("file") or {}).get("url")
            if isinstance(again, str):
                target = await self._download(again, None, missing_ok=missing_ok_again)
        return target

    async def _cover(self, entry: _Entry) -> None:
        """Page cover (#15): a Notion-hosted file or a Notion gallery image is downloaded,
        another external image is kept as an address."""
        raw = entry.data.get("cover")
        if not isinstance(raw, dict):
            return
        kind = raw.get("type")
        url = (raw.get(kind) or {}).get("url") if isinstance(kind, str) else None
        if not isinstance(url, str) or not url:
            return
        if kind == "external" and not _notion_gallery(url):
            if is_cover_url(url):
                entry.item.cover = Cover(None, None, url)
            return
        if kind == "external" and url.startswith("/"):
            url = f"https://app.notion.com{url}"
        if kind not in ("file", "external"):
            return
        try:
            target = await self._page_file(
                entry, "cover", url, kind, missing_ok=kind == "file", missing_ok_again=False
            )
        except _Missing:
            return
        if target is None or not target.media_type.startswith("image/"):
            return
        entry.item.cover = Cover(target.id, target.name, None)

    async def _icon_file(self, entry: _Entry) -> None:
        """Custom icon (#22): an image uploaded to Notion, a custom emoji or an external
        image is downloaded and becomes an image icon. Notion's own icons are mapped to
        Trameo's (`notion_icon`)."""
        raw = entry.data.get("icon")
        if not isinstance(raw, dict) or entry.item.icon is not None:
            return
        kind = raw.get("type")
        url = (raw.get(kind) or {}).get("url") if isinstance(kind, str) else None
        if kind not in ("file", "external", "custom_emoji") or not isinstance(url, str):
            return
        if kind == "external" and _ICON_URL.search(url) and "notion.so" in url:
            return
        try:
            target = await self._page_file(
                entry, "icon", url, kind, missing_ok=True, missing_ok_again=True
            )
        except _Missing:
            return
        if target is None:
            self.warn(tr("Notion custom icon not downloaded: page without icon"), once="icon-file")
            return
        if target.media_type not in RASTER_ICONS:
            return
        entry.item.icon = f"file:{target.id}"

    # Arborescence ----------------------------------------------------------------------

    def _arrange(self) -> None:
        """Parents and order: the order of the parent's content, then the title."""
        for entry in self.entries.values():
            if entry.parent is not None and entry.parent not in self.entries:
                entry.parent = None
        kids: dict[str | None, list[_Entry]] = {}
        for entry in self.entries.values():
            kids.setdefault(entry.parent, []).append(entry)
        seen: set[str] = set()

        def visit(parent: str | None) -> None:
            listed = self.entries[parent].children if parent is not None else []
            rank = {notion_id: i for i, notion_id in enumerate(listed)}
            ordered = sorted(
                kids.get(parent, []),
                key=lambda e: (
                    rank.get(e.notion_id, len(rank)),
                    e.kind == "row",
                    _fold(e.item.title),
                ),
            )
            if parent is not None and self.entries[parent].kind == "database":
                # Rows keep the database's order.
                ordered = kids.get(parent, [])
            for entry in ordered:
                if entry.notion_id in seen:
                    continue
                seen.add(entry.notion_id)
                entry.item.parent_id = self.entries[parent].item.id if parent is not None else None
                self.plan.items.append(entry.item)
                visit(entry.notion_id)

        visit(None)
        # Cycles (impossible in Notion, but nothing is lost): at the root.
        for entry in self.entries.values():
            if entry.notion_id not in seen:
                seen.add(entry.notion_id)
                entry.item.parent_id = None
                self.plan.items.append(entry.item)


def _property_named(schema: dict[str, dict[str, Any]], prop_id: Any, name: Any) -> str | None:
    """The name of a property of a data source, named by its id (as Notion writes it, or
    decoded) or else by its name."""
    if isinstance(prop_id, str) and prop_id:
        for key, prop in schema.items():
            found = prop.get("id")
            if isinstance(found, str) and (found == prop_id or unquote(found) == unquote(prop_id)):
                return key
    if isinstance(name, str) and name in schema:
        return name
    return None


def _reader(path: Path) -> Callable[[], bytes]:
    return path.read_bytes


def _media_type(name: str, announced: str | None) -> str:
    guessed, _ = mimetypes.guess_type(name)
    if guessed:
        return guessed
    if announced and announced not in ("application/octet-stream", "binary/octet-stream"):
        return announced
    return "application/octet-stream"


def _page_title(page: dict[str, Any]) -> str:
    for value in (page.get("properties") or {}).values():
        if isinstance(value, dict) and value.get("type") == "title":
            return _plain(value.get("title")).strip()
    return ""


# --- Conversion ----------------------------------------------------------------------------


class _Converter:
    """Notion blocks of a page to Trameo blocks (ProseMirror JSON)."""

    def __init__(self, reader: NotionReader, entry: _Entry) -> None:
        self.r = reader
        self.entry = entry
        self.imported_blocks = 0

    def imported(self, fmt: str, source: str, label: str) -> Node:
        self.imported_blocks += 1
        return imported(fmt, source, ORIGIN, label)

    def synced(self, block: _Block) -> list[Node]:
        """A Notion synced block (ADR 0028): the original and its copies show the same
        Trameo synced content, written once. A copy whose original was not shared with
        the connection still shows its content (read through the original's id)."""
        original = _id((block.body.get("synced_from") or {}).get("block_id")) or _id(
            block.data.get("id")
        )
        if original is None:
            return self.blocks(block.children)
        sync_id = self.r.synced.get(original)
        if sync_id is None:
            sync_id = uuid.uuid4()
            self.r.synced[original] = sync_id
            content = self.blocks(block.children)
            self.r.plan.synced.append(
                PlannedSynced(sync_id, {"type": "doc", "content": content or [paragraph()]})
            )
        return [{"type": "syncedBlock", "attrs": {"syncId": str(sync_id)}}]

    def page(self, blocks: list[_Block]) -> Node:
        prelude: list[Node] = []
        if self.entry.kind == "row":
            prelude = self.row_properties()
        content = [*prelude, *self.blocks(blocks)]
        return {"type": "doc", "content": content or [paragraph()]}

    # Texte -----------------------------------------------------------------------------

    def inline(self, rich: Any, block_color: str | None = None) -> list[Node]:
        out: list[Node] = []
        if not isinstance(rich, list):
            return out
        for run in rich:
            if not isinstance(run, dict):
                continue
            kind = run.get("type")
            annotations = run.get("annotations") or {}
            if kind == "equation":
                latex = (run.get("equation") or {}).get("expression")
                out.append({"type": "mathInline", "attrs": {"latex": str(latex or "")}})
                continue
            marks = self.marks(annotations, block_color)
            text = str(run.get("plain_text", ""))
            if kind == "mention":
                node = self.mention(run.get("mention") or {}, text, marks)
                if node is not None:
                    out.append(node)
                    continue
            link = (run.get("text") or {}).get("link") if kind == "text" else None
            href = link.get("url") if isinstance(link, dict) else None
            if href is None and kind == "mention":
                href = run.get("href")
            if isinstance(href, str) and href:
                target = self.page_of_url(href)
                if target is not None:
                    out.append(self.page_link(target, text))
                    continue
                marks = [{"type": "link", "attrs": {"href": href}}, *marks]
            for i, part in enumerate(text.split("\n")):
                if i > 0:
                    out.append({"type": "hardBreak"})
                if part:
                    out.append(_text(part, marks))
        return out

    @staticmethod
    def marks(annotations: dict[str, Any], block_color: str | None) -> list[Node]:
        marks: list[Node] = []
        for key, mark in (
            ("bold", "bold"),
            ("italic", "italic"),
            ("underline", "underline"),
            ("strikethrough", "strike"),
            ("code", "code"),
        ):
            if annotations.get(key):
                marks.append({"type": mark})
        color = annotations.get("color")
        if not isinstance(color, str) or color == "default":
            color = block_color
        if isinstance(color, str):
            if color.endswith("_background"):
                name = color.removesuffix("_background")
                if name in _COLORS:
                    marks.append({"type": "highlight", "attrs": {"color": name}})
            elif color in _COLORS:
                marks.append({"type": "textColor", "attrs": {"color": color}})
        return marks

    def mention(self, mention: dict[str, Any], text: str, marks: list[Node]) -> Node | None:
        kind = mention.get("type")
        if kind in ("page", "database"):
            target = _id((mention.get(kind) or {}).get("id"))
            if target is not None and target in self.r.entries:
                return self.page_link(target, None)
            return None
        if kind == "user":
            user = mention.get("user") or {}
            name = user.get("name") if isinstance(user.get("name"), str) else None
            label = name or text.lstrip("@").strip() or tr("Person")
            # No known Trameo account for this person: a "flat" mention, reported.
            return {"type": "mention", "attrs": {"label": label, "origin": "Notion"}}
        if kind == "date":
            return date_node(mention.get("date"))
        if kind == "template_mention":
            # A template's "@Today": replaced with the current date when the template is used.
            template = mention.get("template_mention") or {}
            if template.get("template_mention_date") in ("today", "now"):
                return {"type": "date", "attrs": {"start": _today()}}
        return None

    def page_of_url(self, href: str) -> str | None:
        """Link to an imported Notion page (`/abc…`, `notion.so/Title-abc…`)."""
        parts = _split(href)
        if parts is None:
            return None
        host = parts.netloc.lower()
        if host and not f".{host}".endswith((".notion.so", ".notion.com")):
            return None
        match = _ID_IN_URL.search(parts.path.replace("-", "") + "#")
        target = _id(match.group(1)) if match else None
        return target if target is not None and target in self.r.entries else None

    def page_link(self, notion_id: str, label: str | None) -> Node:
        entry = self.r.entries[notion_id]
        attrs: dict[str, Any] = {"pageId": str(entry.item.id), "title": entry.item.title}
        if label and label.strip() and label.strip() != entry.item.title:
            attrs["label"] = label.strip()
        return {"type": "pageLink", "attrs": attrs}

    # Blocs -----------------------------------------------------------------------------

    def blocks(self, blocks: list[_Block]) -> list[Node]:
        out: list[Node] = []
        i = 0
        while i < len(blocks):
            kind = blocks[i].type
            if kind in ("bulleted_list_item", "numbered_list_item", "to_do"):
                run = [blocks[i]]
                while i + len(run) < len(blocks) and blocks[i + len(run)].type == kind:
                    run.append(blocks[i + len(run)])
                out.append(self.list_block(kind, run))
                i += len(run)
                continue
            out.extend(self.block(blocks[i]))
            i += 1
        return out

    def block(self, block: _Block) -> list[Node]:
        kind = block.type
        body = block.body
        color = body.get("color") if isinstance(body.get("color"), str) else None
        if kind == "paragraph":
            content = self.inline(body.get("rich_text"), color)
            return [paragraph(content), *self.blocks(block.children)]
        if kind in ("heading_1", "heading_2", "heading_3", "heading_4"):
            level = int(kind[-1])
            content = self.inline(body.get("rich_text"), color)
            heading: Node = {"type": "heading", "attrs": {"level": level}}
            if content:
                heading["content"] = content
            if body.get("is_toggleable"):
                summary = self.inline(body.get("rich_text"), color)
                return [self.details([{"type": "bold"}], summary, block.children)]
            return [heading]
        if kind == "toggle":
            return [self.details([], self.inline(body.get("rich_text"), color), block.children)]
        if kind == "quote":
            content = [paragraph(self.inline(body.get("rich_text"), color))]
            return [{"type": "blockquote", "content": [*content, *self.blocks(block.children)]}]
        if kind == "callout":
            return [self.callout(block)]
        if kind == "code":
            return self.code(body)
        if kind == "divider":
            return [{"type": "horizontalRule"}]
        if kind == "equation":
            return [{"type": "mathBlock", "attrs": {"latex": str(body.get("expression") or "")}}]
        if kind in ("image", "file", "pdf", "video", "audio"):
            return self.media(block)
        if kind in ("bookmark", "embed", "link_preview"):
            return self.web_link(body)
        if kind == "table":
            return [self.table(block)]
        if kind == "column_list":
            return self.columns(block)
        if kind == "synced_block":
            return self.synced(block)
        if kind == "column":
            return self.blocks(block.children)
        if kind in ("child_page", "child_database"):
            child = _id(block.data.get("id"))
            if child is not None and child in self.r.entries:
                self.adopt(child)
                shown = self.r.entries[child]
                if kind == "child_database" and shown.kind == "database":
                    # The database shown in the page, as in Notion (#17).
                    return [{"type": "databaseView", "attrs": {"databaseId": str(shown.item.id)}}]
                return [paragraph([self.page_link(child, None)])]
            title = body.get("title") if isinstance(body.get("title"), str) else ""
            if kind == "child_database" and child is not None:
                self.r.warn(
                    tr(
                        "Unreadable Notion linked view or database ({name}): not imported",
                        name=title or child,
                    ),
                    once=f"db:{child}",
                )
            return [paragraph([_text(title, [{"type": "italic"}])])] if title else []
        if kind == "link_to_page":
            target = _id(body.get("page_id") or body.get("database_id"))
            if target is not None and target in self.r.entries:
                return [paragraph([self.page_link(target, None)])]
            return []
        if kind == "tab":
            return [self.tabs(block)] if block.children else []
        if kind == "template":
            # A template button: its content becomes a Trameo template (#19), linked here.
            title = _plain(body.get("rich_text")).strip() or tr("Notion template")
            template = PlannedItem(
                uuid.uuid4(),
                "page",
                title[:500],
                template=True,
                content={"type": "doc", "content": self.blocks(block.children) or [paragraph()]},
            )
            self.r.templates.append(template)
            link = {
                "type": "pageLink",
                "attrs": {"pageId": str(template.id), "title": template.title},
            }
            return [paragraph([_text(tr("Template: "), [{"type": "italic"}]), link])]
        if kind == "table_of_contents":
            return [{"type": "tableOfContents"}]
        if kind == "breadcrumb":
            self.r.warn(
                tr("Notion breadcrumbs not kept (Trameo already shows the path of the page)"),
                once="breadcrumb",
            )
            return []
        if kind == "meeting_notes":
            return self.meeting_notes(block)
        if kind == "button" or (kind == "unsupported" and body.get("block_type") == "button"):
            self.r.warn(
                tr(
                    "Notion buttons not kept: the API cannot read their actions "
                    "(automations to come, issue #9)"
                ),
                once="button",
            )
            return []
        if kind == "unsupported":
            what = body.get("block_type") or tr("unknown")
            self.r.warn(
                tr("Notion block the API cannot read ({kind}): flagged", kind=what),
                once=f"u:{what}",
            )
            return [
                self.imported(
                    "json", pretty_json(block.data), tr("Notion block “{kind}”", kind=what)
                )
            ]
        self.r.warn(tr("Unknown Notion block ({kind}): kept as JSON", kind=kind), once=f"k:{kind}")
        return [
            self.imported("json", pretty_json(_tree(block)), tr("Notion block “{kind}”", kind=kind))
        ]

    def adopt(self, child: str) -> None:
        """Subpage placed in the content: it becomes a subpage here."""
        entry = self.r.entries[child]
        if child == self.entry.notion_id or entry.placed:
            return
        entry.parent = self.entry.notion_id
        entry.placed = True
        self.entry.children.append(child)

    def tabs(self, block: _Block) -> Node:
        """Tabs: each child is a paragraph whose text is the panel's title."""
        panes: list[Node] = []
        for pane in block.children[:MAX_TABS]:
            attrs: dict[str, Any] = {}
            title = _plain(pane.body.get("rich_text")).strip()
            if title:
                attrs["title"] = title[:200]
            icon = self.r.icon(pane.body.get("icon"))
            if icon:
                attrs["icon"] = icon
            node: Node = {"type": "tab", "content": self.blocks(pane.children) or [paragraph()]}
            if attrs:
                node["attrs"] = attrs
            panes.append(node)
        extra = block.children[MAX_TABS:]
        if extra:
            # Beyond the limit: the remaining panels join the last one, with their title.
            last = panes[-1]["content"]
            for pane in extra:
                heading: Node = {"type": "heading", "attrs": {"level": 3}}
                runs = self.inline(pane.body.get("rich_text"))
                if runs:
                    heading["content"] = runs
                last.append(heading)
                last.extend(self.blocks(pane.children))
            self.r.warn(
                tr("More than {max} tabs: the last ones are grouped", max=MAX_TABS), once="tabs"
            )
        return {"type": "tabs", "content": panes}

    def details(self, marks: list[Node], summary: list[Node], children: list[_Block]) -> Node:
        if marks:
            summary = [
                {**n, "marks": [*n.get("marks", []), *marks]} if n.get("type") == "text" else n
                for n in summary
            ]
        head: Node = {"type": "detailsSummary"}
        if summary:
            head["content"] = summary
        body = self.blocks(children) or [paragraph()]
        return {"type": "details", "content": [head, {"type": "detailsContent", "content": body}]}

    def list_block(self, kind: str, items: list[_Block]) -> Node:
        def body(item: _Block) -> list[Node]:
            color = item.body.get("color") if isinstance(item.body.get("color"), str) else None
            return [
                paragraph(self.inline(item.body.get("rich_text"), color)),
                *self.blocks(item.children),
            ]

        if kind == "to_do":
            return {
                "type": "taskList",
                "content": [
                    {
                        "type": "taskItem",
                        "attrs": {"checked": item.body.get("checked") is True},
                        "content": body(item),
                    }
                    for item in items
                ],
            }
        content = [{"type": "listItem", "content": body(item)} for item in items]
        if kind == "numbered_list_item":
            start = items[0].body.get("list_start_index")
            first = start if isinstance(start, int) and start > 0 else 1
            return {"type": "orderedList", "attrs": {"start": first}, "content": content}
        return {"type": "bulletList", "content": content}

    def meeting_notes(self, block: _Block) -> list[Node]:
        """Notion AI meeting notes (issue #10).

        Without a summary, transcript, recording or calendar event, they are only notes: a
        titled callout that holds them, editable. Otherwise, the block is kept as is, to be
        converted when Trameo has an equivalent block.
        """
        body = block.body
        refs = body.get("children")
        notes_id = refs.get("notes_block_id") if isinstance(refs, dict) else None
        notes: list[_Block] = []
        extra = False
        for child in block.children:
            if child.data.get("id") == notes_id:
                notes.append(child)
            elif _has_content(child):
                # Summary, transcript, or unknown section of a newer version.
                extra = True
        if extra or body.get("recording") or body.get("calendar_event"):
            self.r.warn(
                tr(
                    "Notion meeting notes with a summary, transcript, recording or event: "
                    "kept as they are (block to come, issue #10)"
                ),
                once="meeting",
            )
            return [self.imported("json", pretty_json(_tree(block)), tr("Notion meeting notes"))]
        title = "".join(
            r.get("plain_text", "")
            for r in body.get("title") or []
            if isinstance(r, dict) and isinstance(r.get("plain_text"), str)
        ).strip()
        content: list[Node] = []
        for section in notes:
            own = self.inline(section.body.get("rich_text"))
            if own:
                content.append(paragraph(own))
            content.extend(self.blocks(section.children))
        while content and content[-1] == paragraph():
            content.pop()
        return [
            {
                "type": "callout",
                "attrs": {
                    "tone": "info",
                    "icon": "icon:calendar",
                    "title": title or tr("Meeting notes"),
                },
                "content": content or [paragraph()],
            }
        ]

    def columns(self, block: _Block) -> list[Node]:
        """Notion columns: from 2 to 10 columns kept, with their width; otherwise flat."""
        columns = [c for c in block.children if c.type == "column"]
        if not MIN_COLUMNS <= len(columns) <= MAX_COLUMNS:
            if len(columns) > MAX_COLUMNS:
                self.r.warn(
                    tr("More than {max} columns: content put one after the other", max=MAX_COLUMNS),
                    once="columns",
                )
            return self.blocks(block.children)
        nodes: list[Node] = []
        for column in columns:
            ratio = column.body.get("width_ratio")
            content = self.blocks(column.children) or [paragraph()]
            node: Node = {"type": "column", "content": content}
            if isinstance(ratio, int | float) and not isinstance(ratio, bool) and ratio > 0:
                # Notion gives fractions that add up to 1; Trameo, shares relative to
                # the average width (1 by default, not written).
                width = round(ratio * len(columns), 3)
                if abs(width - 1) > 0.01:
                    node["attrs"] = {"width": width}
            nodes.append(node)
        return [{"type": "columns", "content": nodes}]

    def callout(self, block: _Block) -> Node:
        body = block.body
        color = body.get("color")
        name = color.removesuffix("_background") if isinstance(color, str) else "default"
        attrs: dict[str, Any] = {"tone": _CALLOUT_TONES.get(name, "info")}
        icon = self.r.icon(body.get("icon"))
        if icon:
            attrs["icon"] = icon
        own = self.inline(body.get("rich_text"))
        content = [paragraph(own)] if own else []
        content.extend(self.blocks(block.children))
        return {"type": "callout", "attrs": attrs, "content": content or [paragraph()]}

    def code(self, body: dict[str, Any]) -> list[Node]:
        language = body.get("language")
        lang = _LANGUAGES.get(language, language) if isinstance(language, str) else None
        node: Node = {"type": "codeBlock", "attrs": {"language": lang}}
        text = _plain(body.get("rich_text"))
        if text:
            node["content"] = [{"type": "text", "text": text}]
        out = [node]
        caption = self.inline(body.get("caption"))
        if caption:
            out.append(paragraph(caption))
        return out

    def media(self, block: _Block) -> list[Node]:
        body = block.body
        block_id = _id(block.data.get("id"))
        file = self.r.files.get(block_id) if block_id is not None else None
        caption = self.inline(body.get("caption"))
        if file is not None:
            node = media_block(file, _plain(body.get("caption")))
            if node["type"] == "image" and caption:
                node["content"] = [n for n in caption if n.get("type") == "text"]
                return [node]
            return [node, paragraph(caption)] if caption else [node]
        external = (body.get("external") or {}).get("url")
        if isinstance(external, str) and external:
            label = _plain(body.get("caption")) or body.get("name") or external
            self.r.warn(
                tr("Files hosted outside Notion kept as links (not downloaded)"),
                once="external",
            )
            return [paragraph([_text(str(label), [{"type": "link", "attrs": {"href": external}}])])]
        return []

    def web_link(self, body: dict[str, Any]) -> list[Node]:
        url = body.get("url")
        if not isinstance(url, str) or not url:
            return []
        target = self.page_of_url(url)
        if target is not None:
            return [paragraph([self.page_link(target, None)])]
        label = _plain(body.get("caption")) or url
        return [paragraph([_text(label, [{"type": "link", "attrs": {"href": url}}])])]

    def table(self, block: _Block) -> Node:
        body = block.body
        column_header = body.get("has_column_header") is True
        row_header = body.get("has_row_header") is True
        declared = body.get("table_width")
        width = declared if isinstance(declared, int) else 0
        rows: list[Node] = []
        for n, row in enumerate(block.children):
            if row.type != "table_row":
                continue
            cells = row.body.get("cells") or []
            count = max(width, len(cells), 1)
            content = []
            for c in range(count):
                value = cells[c] if c < len(cells) else []
                header = (column_header and n == 0) or (row_header and c == 0)
                content.append(table_cell(self.inline(value), header))
            rows.append({"type": "tableRow", "content": content})
        return {
            "type": "table",
            "content": rows or [{"type": "tableRow", "content": [table_cell([])]}],
        }

    # Databases ---------------------------------------------------------------------------

    def database(self) -> None:
        """A Notion database → a Trameo database (ADR 0016): its columns from the schema
        of its data sources, its rows as child pages, in the order of the database."""
        database_id = self.entry.notion_id
        rows = [e for e in self.r.entries.values() if e.parent == database_id]
        links = self.r.links.get(database_id, {})
        columns: dict[tuple[str, str], PlannedColumn] = {}
        for source in self.r.data_sources.get(database_id, []):
            for name, prop in (source.get("properties") or {}).items():
                # Kept between imported databases (#418), else the column of its type.
                column = links.get(str(name)) or planned_column(str(name), prop)
                chosen = self.r.column_ids.get((database_id, str(name)))
                if column is not None and column.property_id is None and chosen is not None:
                    column = replace(column, property_id=chosen)
                if column is not None and (column.name, column.type) not in columns:
                    columns[(column.name, column.type)] = column
        self.entry.item.columns = list(columns.values())
        self.entry.item.description = _plain(self.entry.data.get("description")).strip()
        for row in rows:
            self.entry.children.append(row.notion_id)

    def row_properties(self) -> list[Node]:
        """Properties of a database row (ADR 0014): tag-like multi-selects become tags,
        the others page properties. Nothing is left in the content."""
        links = self.r.links.get(self.entry.parent or "", {})
        for name, prop in (self.entry.data.get("properties") or {}).items():
            if not isinstance(prop, dict) or prop.get("type") == "title":
                continue
            linked = links.get(str(name))
            if linked is not None:
                # Reverse relations and rollups store no value (#418).
                if linked.type == "relation":
                    value = self.linked_rows(prop, str(name))
                    if value is not None:
                        self.entry.item.properties.append(value)
                continue
            if prop.get("type") == "multi_select" and _fold(str(name)) in _TAG_PROPERTIES:
                for option in prop.get("multi_select") or []:
                    tag = str((option or {}).get("name", "")).strip()
                    if tag and tag not in self.entry.item.tags:
                        self.entry.item.tags.append(tag)
                continue
            planned = planned_property(str(name), prop, self.relation_title)
            if planned is not None:
                self.entry.item.properties.append(planned)
        return []

    def linked_rows(self, prop: dict[str, Any], name: str) -> PlannedValue | None:
        """Value of a kept relation (#418): the imported rows of its database it links
        to; the pages not imported are left out."""
        target = self.r.link_targets.get((self.entry.parent or "", name))
        ids: list[str] = []
        for ref in prop.get("relation") or []:
            linked = self.r.entries.get(_id((ref or {}).get("id")) or "")
            if linked is not None and linked.kind == "row" and linked.parent == target:
                ids.append(str(linked.item.id))
        return PlannedValue(name, "relation", ids) if ids else None

    def relation_title(self, notion_id: str) -> str | None:
        entry = self.r.entries.get(notion_id)
        return entry.item.title if entry is not None else None


def property_value(prop: dict[str, Any]) -> Any:
    """Value of a Notion page property, as a simple type (text, number, list…)."""
    kind = prop.get("type")
    value = prop.get(kind) if isinstance(kind, str) else None
    if kind in ("title", "rich_text"):
        return _plain(value)
    if kind in ("number", "checkbox", "url", "email", "phone_number"):
        return value
    if kind in ("select", "status"):
        return value.get("name") if isinstance(value, dict) else None
    if kind == "multi_select":
        return [str(o.get("name")) for o in value or [] if isinstance(o, dict)]
    if kind == "date":
        return _date(value)
    if kind in ("people", "created_by", "last_edited_by"):
        people = value if isinstance(value, list) else [value]
        names = [str(p.get("name")) for p in people if isinstance(p, dict) and p.get("name")]
        return names if kind == "people" else (names[0] if names else None)
    if kind == "files":
        return [str(f.get("name")) for f in value or [] if isinstance(f, dict)]
    if kind in ("created_time", "last_edited_time"):
        return value
    if kind == "relation":
        return len(value or []) or None
    if kind == "formula" and isinstance(value, dict):
        inner = value.get("type")
        result = value.get(inner) if isinstance(inner, str) else None
        return _date(result) if inner == "date" else result
    if kind == "rollup" and isinstance(value, dict):
        inner = value.get("type")
        if inner == "array":
            return [property_value(v) for v in value.get("array") or [] if isinstance(v, dict)]
        result = value.get(inner) if isinstance(inner, str) else None
        return _date(result) if inner == "date" else result
    if kind == "unique_id" and isinstance(value, dict):
        number = value.get("number")
        prefix = value.get("prefix")
        return f"{prefix}-{number}" if prefix else number
    if kind == "verification" and isinstance(value, dict):
        return value.get("state")
    return None


# Notion colors → Trameo colors (`TAG_COLORS`).
_OPTION_COLORS = {"default": "gray", "brown": "orange"}


def _option_colors(options: list[Any]) -> dict[str, str]:
    colors: dict[str, str] = {}
    for option in options:
        if isinstance(option, dict) and option.get("name"):
            color = str(option.get("color") or "default")
            colors[str(option["name"])] = _OPTION_COLORS.get(color, color)
    return colors


def planned_column(name: str, prop: Any) -> PlannedColumn | None:
    """A property of a Notion data source → a database column (#17), or None: the title,
    built-in dates and authors, tag-like multi-selects (workspace tags), and formulas or
    rollups, whose type comes from their values (unless a rollup is kept, #418)."""
    if not isinstance(prop, dict):
        return None
    kind = prop.get("type")
    config = prop.get(kind) if isinstance(kind, str) else None
    if kind in ("title", "created_by", "button", "formula", "rollup"):
        return None
    if kind == "multi_select" and _fold(name) in _TAG_PROPERTIES:
        return None
    if kind in ("select", "status", "multi_select"):
        options = (config or {}).get("options") if isinstance(config, dict) else None
        colors = _option_colors(list(options or []))
        target = "multiSelect" if kind == "multi_select" else "select"
        return PlannedColumn(name, target, tuple(colors.items()))
    if kind == "number":
        notion_format = str((config or {}).get("format") if isinstance(config, dict) else "")
        return PlannedColumn(
            name, "number", number_format=_NUMBER_FORMATS.get(notion_format, "plain")
        )
    simple = {
        "rich_text": "text",
        "number": "number",
        "checkbox": "checkbox",
        "url": "url",
        "email": "email",
        "date": "date",
        # Read from the rows (ADR 0022): their Notion times are kept as theirs.
        "created_time": "createdTime",
        "last_edited_time": "editedTime",
        "phone_number": "text",
        "people": "person",
        "files": "files",
        # A relation between imported databases is a relation column (`NotionReader._link`).
        "relation": "text",
        "last_edited_by": "person",
        "unique_id": "text",
    }
    plain = simple.get(str(kind))
    return PlannedColumn(name, plain) if plain else None


def planned_property(
    name: str, prop: dict[str, Any], relation_title: Callable[[str], str | None]
) -> PlannedValue | None:
    """A Notion page property → a Trameo property value (ADR 0014), or None if empty.

    Types without an equivalent keep their value as text (files, relations…); people are
    matched to workspace members by the import (#23)."""
    kind = prop.get("type")
    value = prop.get(kind) if isinstance(kind, str) else None
    if kind in ("created_time", "last_edited_time", "created_by", "button"):
        return None  # the page times are kept as its own (computed columns, ADR 0022)
    if kind == "rich_text":
        text = _plain(value).strip()
        return PlannedValue(name, "text", text) if text else None
    if kind == "number":
        return PlannedValue(name, "number", value) if isinstance(value, int | float) else None
    if kind == "checkbox":
        return PlannedValue(name, "checkbox", bool(value))
    if kind in ("url", "email"):
        return PlannedValue(name, kind, value) if isinstance(value, str) and value else None
    if kind == "phone_number":
        return PlannedValue(name, "text", value) if isinstance(value, str) and value else None
    if kind in ("select", "status"):
        if not isinstance(value, dict) or not value.get("name"):
            return None
        return PlannedValue(name, "select", str(value["name"]), _option_colors([value]))
    if kind == "multi_select":
        options = [o for o in value or [] if isinstance(o, dict) and o.get("name")]
        names = [str(o["name"]) for o in options]
        return PlannedValue(name, "multiSelect", names, _option_colors(options)) if names else None
    if kind == "date":
        node = date_node(value)
        return PlannedValue(name, "date", node["attrs"]) if node else None
    if kind == "files":
        items = []
        for item in value or []:
            if not isinstance(item, dict):
                continue
            label = str(item.get("name") or "").strip()
            if isinstance(item.get("trameo_file"), dict):
                items.append(item["trameo_file"])
            elif item.get("type") == "external":
                url = (item.get("external") or {}).get("url")
                if isinstance(url, str) and url:
                    items.append({"url": url, "name": label or url})
        return PlannedValue(name, "files", items) if items else None
    if kind in ("people", "last_edited_by"):
        people = [notion_person(p) for p in (value if isinstance(value, list) else [value])]
        found = [p for p in people if p is not None]
        return PlannedValue(name, "person", found) if found else None
    if kind == "relation":
        titles = [relation_title(_id((ref or {}).get("id")) or "") for ref in value or []]
        text = ", ".join(t for t in titles if t)
        return PlannedValue(name, "text", text) if text else None
    if kind in ("formula", "rollup") and isinstance(value, dict):
        inner = value.get("type")
        result = value.get(inner) if isinstance(inner, str) else None
        if inner == "string" and isinstance(result, str) and result.strip():
            return PlannedValue(name, "text", result)
        if inner == "number" and isinstance(result, int | float):
            return PlannedValue(name, "number", result)
        if inner == "boolean" and isinstance(result, bool):
            return PlannedValue(name, "checkbox", result)
        if inner == "date":
            node = date_node(result)
            return PlannedValue(name, "date", node["attrs"]) if node else None
    if kind == "unique_id" and isinstance(value, dict):
        number = value.get("number")
        prefix = value.get("prefix")
        if number is None:
            return None
        return PlannedValue(name, "text", f"{prefix}-{number}" if prefix else str(number))
    simple = property_value(prop)
    if simple in (None, "", [], {}):
        return None
    if isinstance(simple, list):
        simple = ", ".join(str(v) for v in simple if v not in (None, ""))
    elif isinstance(simple, bool):
        return PlannedValue(name, "checkbox", simple)
    elif isinstance(simple, int | float):
        return PlannedValue(name, "number", simple)
    return PlannedValue(name, "text", str(simple)) if str(simple).strip() else None


def notion_person(user: Any) -> PlannedPerson | None:
    """A Notion user (#23): its name and e-mail when the connection may read them; a bot
    has no e-mail and is matched by name only."""
    if not isinstance(user, dict):
        return None
    name = user.get("name")
    email = (
        (user.get("person") or {}).get("email") if isinstance(user.get("person"), dict) else None
    )
    person = PlannedPerson(
        name=str(name) if isinstance(name, str) and name.strip() else None,
        email=str(email) if isinstance(email, str) and email.strip() else None,
        source_id=str(user["id"]) if isinstance(user.get("id"), str) else None,
    )
    return person if person.name or person.email or person.source_id else None


def _today() -> str:
    return datetime.now(UTC).date().isoformat()


def notion_date(value: object, time_zone: object = None) -> str | None:
    """Notion date → Trameo value: `YYYY-MM-DD`, or an instant `YYYY-MM-DDTHH:MMZ`.

    Notion writes a time with its offset (`2026-09-03T14:00:00.000+02:00`), or without
    an offset with a separate time zone (`time_zone`)."""
    if not isinstance(value, str) or not value:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        try:
            datetime.fromisoformat(value)
        except ValueError:
            return None
        return value
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        zone: Any = UTC
        if isinstance(time_zone, str):
            with contextlib.suppress(ZoneInfoNotFoundError, ValueError):
                zone = ZoneInfo(time_zone)
        moment = moment.replace(tzinfo=zone)
    try:
        return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%MZ")
    except OverflowError:  # the first or the last day of the calendar
        return None


def date_node(value: object) -> Node | None:
    """Notion date mention (reminders included) → `date` node; None if unreadable."""
    if not isinstance(value, dict):
        return None
    zone = value.get("time_zone")
    start = notion_date(value.get("start"), zone)
    if start is None:
        return None
    attrs: dict[str, Any] = {"start": start}
    end = notion_date(value.get("end"), zone)
    if end is not None:
        # An end is read like the start: day with day, instant with instant.
        if ("T" in end) != ("T" in start):
            end = end[:10] if "T" not in start else None
        if end is not None:
            attrs["end"] = end
    return {"type": "date", "attrs": attrs}


def _date(value: Any) -> str | None:
    if not isinstance(value, dict) or not value.get("start"):
        return None
    start, end = value.get("start"), value.get("end")
    return f"{start} → {end}" if end else str(start)


def _has_content(block: _Block) -> bool:
    """True if the block or its descendants hold something other than empty paragraphs."""
    if block.type != "paragraph":
        return True
    if any(isinstance(r, dict) and r.get("plain_text") for r in block.body.get("rich_text") or []):
        return True
    return any(_has_content(child) for child in block.children)


def _tree(block: _Block) -> dict[str, Any]:
    return {**block.data, "children": [_tree(c) for c in block.children]}


__all__ = [
    "API_URL",
    "NOTION_VERSION",
    "NotionClient",
    "NotionDenied",
    "NotionError",
    "NotionReader",
    "property_value",
]
