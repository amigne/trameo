"""Préférences d'affichage d'un compte : elles changent le rendu pour ce lecteur seulement,
jamais le contenu des pages (issue #6 : chaque personne voit les dates dans son format).

Stockées en JSON dans `users.preferences`. Une valeur inconnue ou absente prend sa valeur
par défaut : une préférence ajoutée plus tard ne demande pas de migration.
"""

from dataclasses import dataclass, replace
from typing import Any, Literal, get_args

DateFormat = Literal["medium", "numeric", "iso", "long"]
"""« 3 sept. 2026 », « 03/09/2026 », « 2026-09-03 », « jeudi 3 septembre 2026 »."""

DATE_FORMATS: tuple[str, ...] = get_args(DateFormat)
MAX_SKIN_TONE = 5


@dataclass(frozen=True, slots=True)
class Preferences:
    date_format: DateFormat = "medium"
    relative_dates: bool = False
    """« aujourd'hui », « demain », « dans 3 jours » pour les dates proches."""
    emoji_skin_tone: int = 0
    """Skin tone of the emoji picker: 0 default (yellow), 1 light … 5 dark (#16)."""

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
        return prefs

    def as_json(self) -> dict[str, Any]:
        return {
            "date_format": self.date_format,
            "relative_dates": self.relative_dates,
            "emoji_skin_tone": self.emoji_skin_tone,
        }


DEFAULT_PREFERENCES = Preferences()
