/**
 * The translation instance (ADR 0027): i18next, keys are the English source text. Each
 * package registers its catalogs in its own namespace; a missing translation shows the
 * English key. The current formats live beside it, so a change re-renders what uses them.
 */
import i18next, { type i18n as I18n, type TFunction } from "i18next";
import { useSyncExternalStore } from "react";
import { initReactI18next, useTranslation } from "react-i18next";
import { DEFAULT_FORMATS, type FormatSettings } from "./formats.ts";
import { type Language, type Locale, languageOf, SOURCE_LANGUAGE } from "./locales.ts";

/** Messages of a namespace: English key → translation, per language. */
export type Catalogs = Partial<Record<Language, Readonly<Record<string, string>>>>;

export const i18n: I18n = i18next.createInstance();

i18n.use(initReactI18next).init({
  lng: SOURCE_LANGUAGE,
  fallbackLng: SOURCE_LANGUAGE,
  ns: [],
  defaultNS: false,
  keySeparator: false,
  nsSeparator: false,
  returnEmptyString: false,
  returnNull: false,
  interpolation: { escapeValue: false },
  react: { useSuspense: false },
  initAsync: false,
  resources: {},
});

/** Registers the catalogs of a namespace (a package, or a module by its id). */
export function addMessages(namespace: string, catalogs: Catalogs): void {
  for (const [language, messages] of Object.entries(catalogs)) {
    if (messages) i18n.addResourceBundle(language, namespace, messages, true, true);
  }
}

/**
 * Marks an English text for extraction without translating it: a definition (a slash
 * item's title, say) keeps the English text and is translated where it is shown.
 */
export function msg<T extends string>(text: T): T {
  return text;
}

/** Translates a text of a namespace now (one marked with `msg`). */
export function translate(
  namespace: string,
  text: string,
  params?: Record<string, unknown>,
): string {
  return i18n.t(text, { ...params, ns: namespace }) as string;
}

/** A translation function for code outside React. */
export function translator(namespace: string): TFunction {
  return i18n.getFixedT(null, namespace);
}

/**
 * A translation function that re-renders the component when the language changes, or
 * the formats (a component that translates usually formats too).
 */
export function useT(namespace: string): TFunction {
  useSyncExternalStore(subscribeFormats, currentFormats, currentFormats);
  return useTranslation(namespace).t;
}

let formats: FormatSettings = DEFAULT_FORMATS;
const listeners = new Set<() => void>();

/** Sets the language and formats of the interface (from the account's preferences). */
export function setFormats(next: FormatSettings): void {
  const changed =
    next.locale !== formats.locale ||
    next.timeZone !== formats.timeZone ||
    next.hourCycle !== formats.hourCycle ||
    next.numberStyle !== formats.numberStyle;
  if (!changed) return;
  formats = next;
  if (i18n.language !== languageOf(next.locale)) void i18n.changeLanguage(languageOf(next.locale));
  if (typeof document !== "undefined") document.documentElement.lang = next.locale;
  for (const listener of listeners) listener();
}

export function currentFormats(): FormatSettings {
  return formats;
}

export function currentLocale(): Locale {
  return formats.locale;
}

export function subscribeFormats(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useFormats(): FormatSettings {
  return useSyncExternalStore(subscribeFormats, currentFormats, currentFormats);
}

const collators = new Map<string, Intl.Collator>();

/** Text collator of the reader's locale: sorting follows their language's rules. */
export function collator(options: Intl.CollatorOptions = {}): Intl.Collator {
  const key = `${currentLocale()} ${JSON.stringify(options)}`;
  let found = collators.get(key);
  if (!found) {
    found = new Intl.Collator(currentLocale(), options);
    collators.set(key, found);
  }
  return found;
}
