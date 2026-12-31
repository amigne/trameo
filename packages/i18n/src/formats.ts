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

/** The day and minute of an instant on the clocks of a zone, `YYYY-MM-DDTHH:MM`. */
export function zonedMinute(time: Date | number, timeZone: string): string {
  const parts = dateTimeFormat(
    { ...DEFAULT_FORMATS, locale: "en-US", timeZone },
    { hour: "2-digit", minute: "2-digit", hourCycle: "h23" },
  ).formatToParts(time);
  const { year, month, day } = zonedDay(time, timeZone);
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? "00";
  const two = (n: number) => String(n).padStart(2, "0");
  return `${String(year).padStart(4, "0")}-${two(month)}-${two(day)}T${get("hour")}:${get("minute")}`;
}

const DAY = 86_400_000;

/**
 * The instant at which the clocks of a zone show a day and a minute (`YYYY-MM-DDTHH:MM`);
 * null when unreadable. A time skipped in spring gives the one an hour later, as `Date` does.
 */
export function zonedInstant(text: string, timeZone: string): number | null {
  const wanted = Date.parse(`${text}Z`);
  if (!/^\d{4}-\d\d-\d\dT\d\d:\d\d$/.test(text) || Number.isNaN(wanted)) return null;
  // The offsets of the zone on each side of a change of its clocks nearby.
  const [before, after] = [wanted - DAY, wanted + DAY].map(
    (time) => Date.parse(`${zonedMinute(time, timeZone)}Z`) - Math.floor(time / 60_000) * 60_000,
  ) as [number, number];
  const shown = [before, after].find((o) => zonedMinute(wanted - o, timeZone) === text);
  return wanted - (shown ?? before);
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

/**
 * Reads a number found in a text that was not typed as a number (#986): with the person's
 * separators, as `parseNumber`, but only where they belong. Null for a text that another
 * format reads as another number: `3,5` when `,` separates thousands, or `1.234` when `.`
 * does (it is also how a plain number writes its decimals).
 */
export function readNumber(text: string, settings: FormatSettings): number | null {
  const plain = text
    .trim()
    .replace(/[\u00a0\u202f\u2009]/g, " ")
    .replace(/’/g, "'");
  const sample = formatNumber(1234567.5, settings, { useGrouping: true });
  const comma = sample.at(-2) === ",";
  const thousands = sample.includes(comma ? "." : ",") ? (comma ? "." : ",") : "";
  if (thousands === "." && /^[-+]?[1-9]\d{0,2}\.\d{3}$/.test(plain)) return null;
  // Spaces and apostrophes only separate thousands; a plain "." is always read as decimals.
  const written = new RegExp(
    `^([-+]?)([1-9]\\d{0,2}([ '${thousands}])\\d{3}(?:\\3\\d{3})*|\\d*)(?:([.${comma ? "," : ""}])(\\d*))?(e[-+]?\\d+)?$`,
    "i",
  ).exec(plain);
  if (!written) return null;
  const [, sign = "", whole = "", group, decimal, decimals = "", exponent = ""] = written;
  if ((whole === "" && decimals === "") || (group && group === decimal)) return null;
  const n = Number(`${sign}${whole.replace(/\D/g, "") || "0"}.${decimals || "0"}${exponent}`);
  return Number.isFinite(n) ? n : null;
}
