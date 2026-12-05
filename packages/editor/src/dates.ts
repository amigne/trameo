/**
 * Dates in the text (issue #6). A date is stored in a neutral format, and each reader sees
 * it in the format they chose: the editor receives a `DateHost` that gives the account's
 * preferences, like the `PeopleHost` of mentions.
 *
 * Stored values:
 * - date only: `YYYY-MM-DD`, without a time zone (September 3 is September 3 everywhere);
 * - date and time: `YYYY-MM-DDTHH:MMZ`, an instant in UTC, shown in the reader's time zone.
 */
import { type Editor, Extension } from "@tiptap/core";
import {
  currentFormats,
  dateTimeFormat,
  type FormatSettings,
  LANGUAGES,
  relativeTimeFormat,
  subscribeFormats,
  zonedDay,
} from "@trameo/i18n";
import { useSyncExternalStore } from "react";
import { t } from "./i18n.ts";

export type DateFormat = "medium" | "numeric" | "iso" | "long";

export const DATE_FORMATS: readonly DateFormat[] = ["medium", "numeric", "iso", "long"];

export interface DateSettings {
  readonly format: DateFormat;
  /** "today", "tomorrow", "in 3 days" for nearby dates. */
  readonly relative: boolean;
}

export const DEFAULT_DATE_SETTINGS: DateSettings = { format: "medium", relative: false };

export interface DateHost {
  settings(): DateSettings;
  /** Notifies when the preferences change. */
  subscribe(listener: () => void): () => void;
}

/** Value read: a calendar day, or an instant. */
export type DateValue =
  | { readonly kind: "date"; readonly year: number; readonly month: number; readonly day: number }
  | { readonly kind: "datetime"; readonly time: number };

const DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;
const DATETIME_RE = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})Z$/;

function validDay(year: number, month: number, day: number): boolean {
  const d = new Date(Date.UTC(year, month - 1, day));
  return d.getUTCFullYear() === year && d.getUTCMonth() === month - 1 && d.getUTCDate() === day;
}

/** Reads a stored value; null if it is not in the expected format. */
export function parseDateValue(value: unknown): DateValue | null {
  if (typeof value !== "string") return null;
  let m = DATE_RE.exec(value);
  if (m) {
    const [year, month, day] = [Number(m[1]), Number(m[2]), Number(m[3])];
    return validDay(year, month, day) ? { kind: "date", year, month, day } : null;
  }
  m = DATETIME_RE.exec(value);
  if (m) {
    const [year, month, day, hour, minute] = m.slice(1).map(Number) as [
      number,
      number,
      number,
      number,
      number,
    ];
    if (!validDay(year, month, day) || hour > 23 || minute > 59) return null;
    return { kind: "datetime", time: Date.UTC(year, month - 1, day, hour, minute) };
  }
  return null;
}

const pad = (n: number, width = 2) => String(n).padStart(width, "0");

/** Calendar day → stored value (`YYYY-MM-DD`). */
export function dateValue(year: number, month: number, day: number): string {
  return `${pad(year, 4)}-${pad(month)}-${pad(day)}`;
}

/** Instant → stored value (`YYYY-MM-DDTHH:MMZ`, to the minute). */
export function dateTimeValue(time: Date | number): string {
  const d = new Date(time);
  return `${dateValue(d.getUTCFullYear(), d.getUTCMonth() + 1, d.getUTCDate())}T${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}Z`;
}

/** The reader's calendar day (in their time zone, ADR 0027). */
export function todayValue(
  now: Date = new Date(),
  formats: FormatSettings = currentFormats(),
): string {
  const { year, month, day } = zonedDay(now, formats.timeZone);
  return dateValue(year, month, day);
}

/** Calendar days between today and a value, in the reader's zone. */
function daysFrom(now: Date, value: DateValue, formats: FormatSettings): number {
  const today = zonedDay(now, formats.timeZone);
  const day = value.kind === "date" ? value : zonedDay(value.time, formats.timeZone);
  const a = Date.UTC(today.year, today.month - 1, today.day);
  const b = Date.UTC(day.year, day.month - 1, day.day);
  return Math.round((b - a) / 86_400_000);
}

const DAY_OPTIONS: Record<Exclude<DateFormat, "iso">, Intl.DateTimeFormatOptions> = {
  medium: { day: "numeric", month: "short", year: "numeric" },
  numeric: { day: "2-digit", month: "2-digit", year: "numeric" },
  long: { weekday: "long", day: "numeric", month: "long", year: "numeric" },
};

function dayText(value: DateValue, format: DateFormat, formats: FormatSettings): string {
  // A calendar day has no zone: it is drawn as written, in UTC.
  const day =
    value.kind === "date"
      ? { ...value, time: Date.UTC(value.year, value.month - 1, value.day) }
      : { ...zonedDay(value.time, formats.timeZone), time: 0 };
  const time = Date.UTC(day.year, day.month - 1, day.day);
  if (format === "iso") return dateValue(day.year, day.month, day.day);
  return dateTimeFormat({ ...formats, timeZone: "UTC" }, DAY_OPTIONS[format]).format(time);
}

/** A date in the reader's format, language and zone. */
export function formatDateValue(
  value: DateValue,
  settings: DateSettings = DEFAULT_DATE_SETTINGS,
  now: Date = new Date(),
  formats: FormatSettings = currentFormats(),
): string {
  const days = daysFrom(now, value, formats);
  const day =
    settings.relative && Math.abs(days) < 7
      ? relativeTimeFormat(formats).format(days, "day")
      : dayText(value, settings.format, formats);
  if (value.kind === "date") return day;
  const time = dateTimeFormat(formats, { hour: "2-digit", minute: "2-digit" }).format(value.time);
  return settings.format === "numeric" || settings.format === "iso"
    ? `${day} ${time}`
    : t("{{day}} at {{time}}", { day, time });
}

/** A date or a range ("Sep 3, 2026 → Sep 5, 2026"); null if `start` is unreadable. */
export function formatDateRange(
  start: unknown,
  end: unknown,
  settings: DateSettings = DEFAULT_DATE_SETTINGS,
  now: Date = new Date(),
  formats: FormatSettings = currentFormats(),
): string | null {
  const from = parseDateValue(start);
  if (!from) return null;
  const to = parseDateValue(end);
  const first = formatDateValue(from, settings, now, formats);
  return to ? `${first} → ${formatDateValue(to, settings, now, formats)}` : first;
}

/** Neutral text of a value, for export and search: `2026-09-03`, `2026-09-03 12:00 UTC`. */
export function neutralDate(value: unknown): string | null {
  const parsed = parseDateValue(value);
  if (!parsed || typeof value !== "string") return null;
  return parsed.kind === "date" ? value : `${value.slice(0, 10)} ${value.slice(11, 16)} UTC`;
}

/** Neutral text of a date or a range (`2026-09-03 → 2026-09-05`). */
export function neutralRange(start: unknown, end: unknown): string {
  const from = neutralDate(start);
  if (!from) return "Date";
  const to = neutralDate(end);
  return to ? `${from} → ${to}` : from;
}

// --- Saisie ---------------------------------------------------------------------

/** Month names of every interface language, folded: "3 sept", "3 Sep" both read. */
const MONTHS: readonly (readonly string[])[] = LANGUAGES.map((language) => {
  const names = new Intl.DateTimeFormat(language, { month: "long", timeZone: "UTC" });
  return Array.from({ length: 12 }, (_, i) => foldText(names.format(Date.UTC(2026, i, 15))));
});

export function foldText(text: string): string {
  return text
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase()
    .trim();
}

function monthOf(word: string): number | null {
  const w = foldText(word).replace(/\.$/, "");
  if (w.length < 3) return null;
  // "juin" and "juillet" share "jui": they need 4 letters. A prefix must name one month
  // only, in any language.
  const months = new Set(
    MONTHS.flatMap((names) => names.flatMap((name, i) => (name.startsWith(w) ? [i + 1] : []))),
  );
  return months.size === 1 ? ([...months][0] ?? null) : null;
}

/**
 * Date typed by someone: `2026-09-03`, `3/9/2026`, `03.09.26`, `3/9`, `3 sept`,
 * `3 septembre 2026`. Without a year, the next occurrence (today included).
 */
export function parseTypedDate(
  text: string,
  now: Date = new Date(),
  formats: FormatSettings = currentFormats(),
): string | null {
  const typed = foldText(text);
  const today = todayValue(now, formats);
  let m = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(typed);
  if (m) return checked(Number(m[1]), Number(m[2]), Number(m[3]));
  m = /^(\d{1,2})[/.](\d{1,2})(?:[/.](\d{2}|\d{4}))?$/.exec(typed);
  if (m) {
    // The locale's order: month first in en-US ("9/3"), day first elsewhere.
    const [a, b] = [Number(m[1]), Number(m[2])];
    const [day, month] = monthFirst(formats) ? [b, a] : [a, b];
    return withYear(day, month, m[3], today);
  }
  m = /^(\d{1,2})(?:er|st|nd|rd|th)? ([a-z.]+)(?: (\d{4}))?$/.exec(typed);
  if (m?.[2]) {
    const month = monthOf(m[2]);
    return month === null ? null : withYear(Number(m[1]), month, m[3], today);
  }
  m = /^([a-z.]+) (\d{1,2})(?:st|nd|rd|th)?(?:,? (\d{4}))?$/.exec(typed);
  if (m?.[1]) {
    const month = monthOf(m[1]);
    return month === null ? null : withYear(Number(m[2]), month, m[3], today);
  }
  return null;
}

function monthFirst(formats: FormatSettings): boolean {
  const parts = dateTimeFormat(
    { ...formats, timeZone: "UTC" },
    { day: "numeric", month: "numeric" },
  ).formatToParts(0);
  return parts.findIndex((p) => p.type === "month") < parts.findIndex((p) => p.type === "day");
}

function checked(year: number, month: number, day: number): string | null {
  return validDay(year, month, day) ? dateValue(year, month, day) : null;
}

function withYear(day: number, month: number, year: string | undefined, today: string) {
  if (year !== undefined) {
    const y = year.length === 2 ? 2000 + Number(year) : Number(year);
    return checked(y, month, day);
  }
  const current = Number(today.slice(0, 4));
  const candidate = checked(current, month, day);
  if (candidate && candidate >= today) return candidate;
  return checked(current + 1, month, day);
}

// --- Editor --------------------------------------------------------------------

declare module "@tiptap/core" {
  interface Storage {
    trameoDates: { host: DateHost | null };
  }
}

export const DateSupport = Extension.create<{ host: DateHost | null }>({
  name: "trameoDates",
  addOptions() {
    return { host: null };
  },
  addStorage() {
    return { host: this.options.host };
  },
});

export function dateHostOf(editor: Editor): DateHost | null {
  return editor.storage.trameoDates?.host ?? null;
}

const noop = () => {};

/** The reader's preferences, updated when they change them (language and zone too). */
export function useDateSettings(editor: Editor): DateSettings {
  const host = dateHostOf(editor);
  useSyncExternalStore(subscribeFormats, currentFormats);
  return useSyncExternalStore(
    (listener) => host?.subscribe(listener) ?? noop,
    () => host?.settings() ?? DEFAULT_DATE_SETTINGS,
  );
}
