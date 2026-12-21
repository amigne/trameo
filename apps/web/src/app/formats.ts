/**
 * Language and formats of the interface (ADR 0027), from the account's preferences, the
 * browser's languages and the instance defaults. The last ones used are kept on the
 * device, so the interface starts in the right language, offline too.
 */
import {
  bestLocale,
  DEFAULT_FORMATS,
  type FormatSettings,
  HOUR_CYCLES,
  type HourCycle,
  isLocale,
  isTimeZone,
  type Locale,
  NUMBER_STYLES,
  type NumberStyle,
  setFormats,
} from "@trameo/i18n";
import { useEffect } from "react";
import { FORMATS_KEY } from "./account-keys.ts";
import { useInstance } from "./api.ts";

/** Where 0.3.0 kept the formats, out of reach of the cleanups (#557). */
const LEGACY_KEY = "trameo:formats";

export interface FormatPreferences {
  readonly locale?: string | null;
  readonly time_zone?: string | null;
  readonly hour_cycle?: string | null;
  readonly number_format?: string | null;
}

interface InstanceDefaults {
  readonly locale: Locale;
  readonly timeZone: string;
}

function browserLanguages(): readonly string[] {
  return typeof navigator === "undefined" ? [] : navigator.languages;
}

/** What the preferences give, a missing choice taking the browser's or instance's. */
export function formatsOf(
  prefs: FormatPreferences | null | undefined,
  defaults: InstanceDefaults,
  languages: readonly string[] = browserLanguages(),
): FormatSettings {
  return {
    locale: isLocale(prefs?.locale) ? prefs.locale : bestLocale(languages, defaults.locale),
    timeZone: isTimeZone(prefs?.time_zone) ? prefs.time_zone : defaults.timeZone,
    hourCycle: HOUR_CYCLES.includes(prefs?.hour_cycle as HourCycle)
      ? (prefs?.hour_cycle as HourCycle)
      : null,
    numberStyle: NUMBER_STYLES.includes(prefs?.number_format as NumberStyle)
      ? (prefs?.number_format as NumberStyle)
      : null,
  };
}

function stored(): FormatSettings | null {
  try {
    localStorage.removeItem(LEGACY_KEY);
    const raw = JSON.parse(localStorage.getItem(FORMATS_KEY) ?? "null") as unknown;
    if (typeof raw !== "object" || raw === null) return null;
    const r = raw as Record<string, unknown>;
    return formatsOf(
      {
        locale: r.locale as string,
        time_zone: r.timeZone as string,
        hour_cycle: r.hourCycle as string,
        number_format: r.numberStyle as string,
      },
      { locale: isLocale(r.locale) ? r.locale : DEFAULT_FORMATS.locale, timeZone: "UTC" },
    );
  } catch {
    return null;
  }
}

/** At start-up: the last formats of this device, else the browser's language. */
export function applyStoredFormats(): void {
  setFormats(
    stored() ?? formatsOf(null, { locale: DEFAULT_FORMATS.locale, timeZone: currentZone() }),
  );
}

function currentZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

/** Follows the account's preferences (null before login) and the instance defaults. */
export function useApplyFormats(prefs: FormatPreferences | null): void {
  const instance = useInstance().data;
  const locale = prefs?.locale ?? null;
  const zone = prefs?.time_zone ?? null;
  const cycle = prefs?.hour_cycle ?? null;
  const number = prefs?.number_format ?? null;
  const defaultLocale = instance?.default_locale ?? null;
  const defaultZone = instance?.time_zone ?? null;
  useEffect(() => {
    const previous = stored();
    const defaults: InstanceDefaults = {
      locale: isLocale(defaultLocale)
        ? defaultLocale
        : (previous?.locale ?? DEFAULT_FORMATS.locale),
      timeZone: defaultZone ?? previous?.timeZone ?? currentZone(),
    };
    const next = formatsOf(
      { locale, time_zone: zone, hour_cycle: cycle, number_format: number },
      defaults,
    );
    setFormats(next);
    try {
      localStorage.setItem(FORMATS_KEY, JSON.stringify(next));
    } catch {
      // Private window: the next start uses the browser's language.
    }
  }, [locale, zone, cycle, number, defaultLocale, defaultZone]);
}
