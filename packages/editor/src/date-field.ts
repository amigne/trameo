/**
 * The date field of Trameo (#476): dates shown, typed and picked in Trameo's language and
 * **Date format**, whatever the browser's language. Native `<input type="date">` fields
 * follow the browser instead.
 *
 * Values are the ones of the native fields: `YYYY-MM-DD`, or `YYYY-MM-DDTHH:mm` (a wall
 * clock time, without zone).
 */
import { dateTimeFormat, type FormatSettings, type Locale } from "@trameo/i18n";
import { type DateFormat, dateValue, parseTypedDate } from "./dates.ts";

export interface Day {
  readonly year: number;
  readonly month: number;
  readonly day: number;
}

const DAY_RE = /^(\d{4})-(\d{2})-(\d{2})/;
const TIME_RE = /T(\d{2}):(\d{2})/;

export function dayOf(value: string): Day | null {
  const m = DAY_RE.exec(value);
  return m ? { year: Number(m[1]), month: Number(m[2]), day: Number(m[3]) } : null;
}

function timeOf(value: string): { hour: number; minute: number } | null {
  const m = TIME_RE.exec(value);
  return m ? { hour: Number(m[1]), minute: Number(m[2]) } : null;
}

const utc = (day: Day) => Date.UTC(day.year, day.month - 1, day.day);
const UTC_FORMATS = (formats: FormatSettings) => ({ ...formats, timeZone: "UTC" });

/** Options of the field's text: medium and long dates are both shown medium in a field. */
function dayOptions(format: DateFormat): Intl.DateTimeFormatOptions {
  return format === "numeric"
    ? { day: "2-digit", month: "2-digit", year: "numeric" }
    : { day: "numeric", month: "short", year: "numeric" };
}

/** The text of a value in the field: `26/12/2026`, `26 déc. 2026`, `Dec 26, 2026 2:30 PM`. */
export function fieldText(value: string, format: DateFormat, formats: FormatSettings): string {
  const day = dayOf(value);
  if (!day) return "";
  const date =
    format === "iso"
      ? dateValue(day.year, day.month, day.day)
      : dateTimeFormat(UTC_FORMATS(formats), dayOptions(format)).format(utc(day));
  const time = timeOf(value);
  if (!time) return date;
  const instant = utc(day) + (time.hour * 60 + time.minute) * 60_000;
  const clock = dateTimeFormat(UTC_FORMATS(formats), { hour: "2-digit", minute: "2-digit" });
  return `${date} ${clock.format(instant)}`;
}

/**
 * The hint of an empty field: `dd/mm/yyyy`, `mm/dd/yyyy`, `yyyy-mm-dd`, in the order of the
 * locale. `letters` gives the letters of each part in Trameo's language.
 */
export function fieldPattern(
  format: DateFormat,
  formats: FormatSettings,
  letters: { day: string; month: string; year: string },
  withTime: boolean,
): string {
  const date =
    format === "iso"
      ? `${letters.year}-${letters.month}-${letters.day}`
      : dateTimeFormat(UTC_FORMATS(formats), dayOptions("numeric"))
          .formatToParts(0)
          .map((part) =>
            part.type === "day" || part.type === "month" || part.type === "year"
              ? letters[part.type]
              : part.value,
          )
          .join("");
  return withTime ? `${date} ${hourCycle12(formats) ? "hh:mm AM" : "hh:mm"}` : date;
}

function hourCycle12(formats: FormatSettings): boolean {
  const cycle = dateTimeFormat(UTC_FORMATS(formats), { hour: "numeric" }).resolvedOptions()
    .hourCycle;
  return cycle === "h11" || cycle === "h12";
}

/** A time at the end of the text: `14:30`, `14h30`, `2:30 PM`, `2.30 p.m.` */
const TYPED_TIME_RE = /(?:^|\s|,)(\d{1,2})(?:[:h.](\d{2}))?\s*(a\.?\s?m\.?|p\.?\s?m\.?)?\s*$/i;

/**
 * Reads what was typed in a field. A date is read in the locale's order, or with a month
 * name (`26 déc. 2026`, `Dec 26`), or as `2026-12-26`; without a year, the next occurrence.
 * With `withTime`, a time may follow (midnight without one). Null if nothing can be read.
 */
export function parseFieldText(
  text: string,
  withTime: boolean,
  now: Date,
  formats: FormatSettings,
): string | null {
  const typed = text.trim();
  if (withTime) {
    const split = splitTime(typed);
    const day = split && parseTypedDate(trimJoint(split.date), now, formats);
    if (split && day) return `${day}T${split.time}`;
  }
  // Without a readable time ("26.12" is a day, not 26:12): the date alone, at midnight.
  const day = parseTypedDate(trimJoint(typed), now, formats);
  if (!day) return null;
  return withTime ? `${day}T00:00` : day;
}

/** The time at the end of the text, if any: a time has minutes or AM/PM. */
function splitTime(text: string): { date: string; time: string } | null {
  const m = TYPED_TIME_RE.exec(text);
  if (!m || (m[2] === undefined && m[3] === undefined)) return null;
  let hour = Number(m[1]);
  const minute = Number(m[2] ?? 0);
  const period = m[3]?.toLowerCase().replace(/[.\s]/g, "");
  if (period) {
    if (hour < 1 || hour > 12) return null;
    hour = (hour % 12) + (period === "pm" ? 12 : 0);
  }
  if (hour > 23 || minute > 59) return null;
  return { date: text.slice(0, m.index), time: `${pad(hour)}:${pad(minute)}` };
}

/** "Dec 26, 2026," or "26 déc. 2026 à" before a time. */
function trimJoint(text: string): string {
  return text.replace(/\s+(?:at|à)\s*$/i, "").replace(/[\s,]+$/, "");
}

const pad = (n: number) => String(n).padStart(2, "0");

/** `value` within `min` and `max` (same format, either may be empty), compared by day. */
export function inRange(
  value: string,
  min?: string | undefined,
  max?: string | undefined,
): boolean {
  const day = value.slice(0, 10);
  return !((min && day < min.slice(0, 10)) || (max && day > max.slice(0, 10)));
}

// --- Calendar --------------------------------------------------------------------

/** Day the week starts on: 1 = Monday … 7 = Sunday. */
export function firstDayOfWeek(locale: Locale): number {
  const info = new Intl.Locale(locale) as Intl.Locale & {
    getWeekInfo?: () => { firstDay: number };
    weekInfo?: { firstDay: number };
  };
  const firstDay = info.getWeekInfo?.().firstDay ?? info.weekInfo?.firstDay;
  if (firstDay !== undefined) return firstDay;
  // Without week data in the browser: the regions Trameo offers.
  return locale === "en-US" ? 7 : 1;
}

export function addDays(day: Day, count: number): Day {
  const d = new Date(utc(day) + count * 86_400_000);
  return { year: d.getUTCFullYear(), month: d.getUTCMonth() + 1, day: d.getUTCDate() };
}

/** The same day `count` months later, kept within the month (31 Jan + 1 → 28/29 Feb). */
export function addMonths(day: Day, count: number): Day {
  const index = day.year * 12 + (day.month - 1) + count;
  const year = Math.floor(index / 12);
  const month = (index % 12) + 1;
  const last = new Date(Date.UTC(year, month, 0)).getUTCDate();
  return { year, month, day: Math.min(day.day, last) };
}

/** Day of the week, 1 = Monday … 7 = Sunday. */
function weekday(day: Day): number {
  return ((new Date(utc(day)).getUTCDay() + 6) % 7) + 1;
}

/** Place of a day in a week starting on `firstDay`: 0 to 6. */
export function weekIndex(day: Day, firstDay: number): number {
  return (weekday(day) - firstDay + 7) % 7;
}

/** The six weeks shown for a month: from the start of the week of the 1st. */
export function monthGrid(year: number, month: number, firstDay: number): Day[][] {
  const first = { year, month, day: 1 };
  const start = addDays(first, -weekIndex(first, firstDay));
  return Array.from({ length: 6 }, (_, week) =>
    Array.from({ length: 7 }, (_, i) => addDays(start, week * 7 + i)),
  );
}

/** Short names of the days of the week, from `firstDay`. */
export function weekdayNames(formats: FormatSettings, firstDay: number): string[] {
  const names = dateTimeFormat(UTC_FORMATS(formats), { weekday: "short" });
  // 2026-01-05 is a Monday.
  return Array.from({ length: 7 }, (_, i) =>
    names.format(Date.UTC(2026, 0, 5 + ((firstDay - 1 + i) % 7))),
  );
}

export function monthTitle(year: number, month: number, formats: FormatSettings): string {
  return dateTimeFormat(UTC_FORMATS(formats), { month: "long", year: "numeric" }).format(
    Date.UTC(year, month - 1, 1),
  );
}

/** The full name of a day, for screen readers: "samedi 26 décembre 2026". */
export function dayLabel(day: Day, formats: FormatSettings): string {
  return dateTimeFormat(UTC_FORMATS(formats), {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
  }).format(utc(day));
}

export function dayString(day: Day): string {
  return dateValue(day.year, day.month, day.day);
}
