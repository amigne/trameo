/**
 * Locales offered by the interface (ADR 0027). A locale is regional: its language picks
 * the messages, its region the default formats.
 */
export const LOCALES = ["en-US", "en-GB", "fr-FR", "fr-CH"] as const;
export type Locale = (typeof LOCALES)[number];

export const LANGUAGES = ["en", "fr"] as const;
export type Language = (typeof LANGUAGES)[number];

/** The source language of every message: what a missing translation shows. */
export const SOURCE_LANGUAGE: Language = "en";

export function isLocale(value: unknown): value is Locale {
  return typeof value === "string" && (LOCALES as readonly string[]).includes(value);
}

export function languageOf(locale: Locale): Language {
  return locale.slice(0, 2) as Language;
}

/** Each locale shown in its own language, whatever the interface language. */
export const LOCALE_NAMES: Record<Locale, string> = {
  "en-US": "English (United States)",
  "en-GB": "English (United Kingdom)",
  "fr-FR": "Français (France)",
  "fr-CH": "Français (Suisse)",
};

/**
 * The offered locale closest to what the browser asks (`navigator.languages`): the exact
 * locale, else the first one of the same language, else `fallback`.
 */
export function bestLocale(wanted: readonly string[], fallback: Locale): Locale {
  for (const tag of wanted) {
    const exact = LOCALES.find((l) => l.toLowerCase() === tag.toLowerCase());
    if (exact) return exact;
    const language = tag.slice(0, 2).toLowerCase();
    if (languageOf(fallback) === language) return fallback;
    const same = LOCALES.find((l) => languageOf(l) === language);
    if (same) return same;
  }
  return fallback;
}
