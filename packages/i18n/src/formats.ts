/**
 * Formats of dates, times and numbers (ADR 0027): a regional locale gives the defaults, a
 * person may override each one. Every rendering takes a `FormatSettings`; no code names a
 * locale. Exports stay locale-neutral (ISO dates, `.` decimals) and do not come here.
 */
import { type Locale, languageOf } from "./locales.ts";

export const HOUR_CYCLES = ["h23", "h12"] as const;
export type HourCycle = (typeof HOUR_CYCLES)[number];

/** Separators of numbers: thousands, then decimals. */
export const NUMBER_STYLES = ["1,234.5", "1.234,5", "1 234,5", "1'234.5"] as const;
export type NumberStyle = (typeof NUMBER_STYLES)[number];

export interface FormatSettings {
  readonly locale: Locale;
  /** IANA zone the times are shown in. */
  readonly timeZone: string;
  /** null: the locale's. */
  readonly hourCycle: HourCycle | null;
  /** null: the locale's. */
  readonly numberStyle: NumberStyle | null;
}

export const DEFAULT_FORMATS: FormatSettings = {
  locale: "en-US",
  timeZone: "UTC",
  hourCycle: null,
  numberStyle: null,
};

export function isTimeZone(value: unknown): value is string {
  if (typeof value !== "string" || value === "") return false;
  try {
    new Intl.DateTimeFormat("en", { timeZone: value });
    return true;
  } catch {
    return false;
  }
}

const dateCache = new Map<string, Intl.DateTimeFormat>();

/**
 * A date formatter in the person's locale, zone and hour cycle. `timeZone: "UTC"` in the
 * options keeps a calendar day as written (a day has no zone).
 */
export function dateTimeFormat(
  settings: FormatSettings,
  options: Intl.DateTimeFormatOptions,
): Intl.DateTimeFormat {
  const full: Intl.DateTimeFormatOptions = {
    timeZone: settings.timeZone,
    ...(settings.hourCycle ? { hourCycle: settings.hourCycle } : {}),
    ...options,
  };
  if (settings.hourCycle && (full.timeStyle || full.hour)) {
    // `hour12` from the locale would win over `hourCycle` otherwise.
    full.hour12 = settings.hourCycle === "h12";
    delete full.hourCycle;
  }
  const key = `${settings.locale}|${JSON.stringify(full)}`;
  let found = dateCache.get(key);
  if (!found) {
    found = new Intl.DateTimeFormat(settings.locale, full);
    dateCache.set(key, found);
  }
  return found;
}

const relativeCache = new Map<string, Intl.RelativeTimeFormat>();

export function relativeTimeFormat(settings: FormatSettings): Intl.RelativeTimeFormat {
  const language = languageOf(settings.locale);
  let found = relativeCache.get(language);
  if (!found) {
    found = new Intl.RelativeTimeFormat(language, { numeric: "auto" });
    relativeCache.set(language, found);
  }
  return found;
}

/** The calendar day of an instant in a zone. */
export function zonedDay(
  time: Date | number,
  timeZone: string,
): { year: number; month: number; day: number } {
  const parts = dateTimeFormat(
    { ...DEFAULT_FORMATS, locale: "en-US", timeZone },
    { year: "numeric", month: "numeric", day: "numeric" },
  ).formatToParts(time);
  const get = (type: string) => Number(parts.find((p) => p.type === type)?.value);
  return { year: get("year"), month: get("month"), day: get("day") };
}

const numberCache = new Map<string, Intl.NumberFormat>();

const SEPARATORS: Record<NumberStyle, { group: string; decimal: string }> = {
  "1,234.5": { group: ",", decimal: "." },
  "1.234,5": { group: ".", decimal: "," },
  "1 234,5": { group: " ", decimal: "," },
  "1'234.5": { group: "’", decimal: "." },
};

/** Formats a number in the person's locale, with their separators when chosen. */
export function formatNumber(
  value: number,
  settings: FormatSettings,
  options: Intl.NumberFormatOptions = {},
): string {
  const key = `${settings.locale}|${JSON.stringify(options)}`;
  let found = numberCache.get(key);
  if (!found) {
    found = new Intl.NumberFormat(settings.locale, options);
    numberCache.set(key, found);
  }
  if (!settings.numberStyle) return found.format(value);
  const { group, decimal } = SEPARATORS[settings.numberStyle];
  return found
    .formatToParts(value)
    .map((p) => (p.type === "group" ? group : p.type === "decimal" ? decimal : p.value))
    .join("");
}

/** Reads a number typed with the person's separators (or a plain `.`); null if not one. */
export function parseNumber(text: string, settings: FormatSettings): number | null {
  const sample = formatNumber(1234.5, settings, { useGrouping: true });
  const decimal = sample.includes(",") && sample.indexOf(",") > sample.length - 4 ? "," : ".";
  let cleaned = text.trim().replace(/[\s  '’]/g, "");
  // With a "," decimal, a lone "." with no "," is still read as decimals ("12.5").
  const loneDot = !cleaned.includes(",") && cleaned.split(".").length === 2;
  if (decimal === "," && !loneDot) cleaned = cleaned.replace(/\./g, "").replace(",", ".");
  else cleaned = cleaned.replace(/,/g, "");
  if (cleaned === "" || !/^[-+]?(\d+(\.\d*)?|\.\d+)(e[-+]?\d+)?$/i.test(cleaned)) return null;
  const n = Number(cleaned);
  return Number.isFinite(n) ? n : null;
}
