"""Display preferences of an account: they change the rendering for this reader only,
never the content of pages (issue #6: each person sees dates in their own format).

Stored as JSON in `users.preferences`. An unknown or missing value takes its default:
a preference added later needs no migration.
"""

from dataclasses import dataclass, replace
from functools import cache
from typing import Any, Literal, get_args
from zoneinfo import available_timezones

from trameo.core.page_width import PAGE_WIDTHS, PageWidth

DateFormat = Literal["medium", "numeric", "iso", "long"]
""""Sep 3, 2026", "03/09/2026", "2026-09-03", "Thursday, September 3, 2026"."""

DATE_FORMATS: tuple[str, ...] = get_args(DateFormat)
MAX_SKIN_TONE = 5

Locale = Literal["en-US", "en-GB", "fr-FR", "fr-CH"]
"""Regional locales of the interface (ADR 0027): the language, and the default formats."""
LOCALES: tuple[str, ...] = get_args(Locale)

HourCycle = Literal["h23", "h12"]
HOUR_CYCLES: tuple[str, ...] = get_args(HourCycle)

NumberFormat = Literal["1,234.5", "1.234,5", "1 234,5", "1'234.5"]
"""Thousands and decimal separators chosen by the person (ADR 0027)."""
NUMBER_FORMATS: tuple[str, ...] = get_args(NumberFormat)


@cache
def _zones() -> frozenset[str]:
    return frozenset(available_timezones())


def is_time_zone(value: object) -> bool:
    return isinstance(value, str) and (value == "UTC" or value in _zones())


MIN_SIDEBAR_WIDTH = 200
MAX_SIDEBAR_WIDTH = 480
DEFAULT_SIDEBAR_WIDTH = 256
# Lifetime of a new scratchpad note, in days (#413).
DEFAULT_SCRATCHPAD_DAYS = 7
MAX_SCRATCHPAD_DAYS = 31


@dataclass(frozen=True, slots=True)
class Preferences:
    date_format: DateFormat = "medium"
    relative_dates: bool = False
    """"today", "tomorrow", "in 3 days" for nearby dates."""
    emoji_skin_tone: int = 0
    """Skin tone of the emoji picker: 0 default (yellow), 1 light … 5 dark (#16)."""
    locale: Locale | None = None
    """None: the browser's best match, else the instance default (ADR 0027)."""
    time_zone: str | None = None
    """IANA zone; None: the instance zone."""
    hour_cycle: HourCycle | None = None
    """None: the locale's."""
    number_format: NumberFormat | None = None
    """None: the locale's."""
    ai_confirm: bool = False
    """Confirm each AI request and the pages it sends, instead of a discreet indicator
    (ADR 0032)."""
    show_properties: bool = False
    """Show the properties at the top of pages; hidden behind a button by default (#157)."""
    sidebar_width: int = DEFAULT_SIDEBAR_WIDTH
    """Width of the sidebar in CSS pixels, chosen by dragging its edge (#325)."""
    scratchpad_days: int = DEFAULT_SCRATCHPAD_DAYS
    """Lifetime of a new scratchpad note, in days (#413): 1 to 31."""
    journal_width: PageWidth | None = None
    """Width of a new journal page (#1039). None: the personal workspace's."""
    scratchpad_width: PageWidth | None = None
    """Width of a new scratchpad note. None: the personal workspace's."""
    reading_list_width: PageWidth | None = None
    """Width of a page saved to the reading list. None: the personal workspace's."""

    @classmethod
    def of(cls, raw: object) -> Preferences:
        prefs = cls()
        if not isinstance(raw, dict):
            return prefs
        fmt = raw.get("date_format")
        if isinstance(fmt, str) and fmt in DATE_FORMATS:
            prefs = replace(prefs, date_format=fmt)  # type: ignore[arg-type]
        relative = raw.get("relative_dates")
        if isinstance(relative, bool):
            prefs = replace(prefs, relative_dates=relative)
        tone = raw.get("emoji_skin_tone")
        if isinstance(tone, int) and not isinstance(tone, bool) and 0 <= tone <= MAX_SKIN_TONE:
            prefs = replace(prefs, emoji_skin_tone=tone)
        locale = raw.get("locale")
        if isinstance(locale, str) and locale in LOCALES:
            prefs = replace(prefs, locale=locale)  # type: ignore[arg-type]
        zone = raw.get("time_zone")
        if is_time_zone(zone):
            prefs = replace(prefs, time_zone=zone)
        cycle = raw.get("hour_cycle")
        if isinstance(cycle, str) and cycle in HOUR_CYCLES:
            prefs = replace(prefs, hour_cycle=cycle)  # type: ignore[arg-type]
        number = raw.get("number_format")
        if isinstance(number, str) and number in NUMBER_FORMATS:
            prefs = replace(prefs, number_format=number)  # type: ignore[arg-type]
        confirm = raw.get("ai_confirm")
        if isinstance(confirm, bool):
            prefs = replace(prefs, ai_confirm=confirm)
        shown = raw.get("show_properties")
        if isinstance(shown, bool):
            prefs = replace(prefs, show_properties=shown)
        width = raw.get("sidebar_width")
        if (
            isinstance(width, int)
            and not isinstance(width, bool)
            and MIN_SIDEBAR_WIDTH <= width <= MAX_SIDEBAR_WIDTH
        ):
            prefs = replace(prefs, sidebar_width=width)
        days = raw.get("scratchpad_days")
        if isinstance(days, int) and not isinstance(days, bool) and days >= 1:
            prefs = replace(prefs, scratchpad_days=min(days, MAX_SCRATCHPAD_DAYS))
        for key in ("journal_width", "scratchpad_width", "reading_list_width"):
            chosen = raw.get(key)
            if isinstance(chosen, str) and chosen in PAGE_WIDTHS:
                prefs = replace(prefs, **{key: chosen})  # type: ignore[arg-type]
        return prefs

    def as_json(self) -> dict[str, Any]:
        return {
            "date_format": self.date_format,
            "relative_dates": self.relative_dates,
            "emoji_skin_tone": self.emoji_skin_tone,
            "locale": self.locale,
            "time_zone": self.time_zone,
            "hour_cycle": self.hour_cycle,
            "number_format": self.number_format,
            "ai_confirm": self.ai_confirm,
            "show_properties": self.show_properties,
            "sidebar_width": self.sidebar_width,
            "scratchpad_days": self.scratchpad_days,
            "journal_width": self.journal_width,
            "scratchpad_width": self.scratchpad_width,
            "reading_list_width": self.reading_list_width,
        }


DEFAULT_PREFERENCES = Preferences()
