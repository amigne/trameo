/** Days of date values, for the calendar view of databases (#17). */
import type { DateRange, PropertyValue } from "@trameo/workspace";

const pad = (n: number) => String(n).padStart(2, "0");
export const dayKey = (d: Date) =>
  `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const MAX_SPAN = 62;

/** Days a date value covers (its start, through its end for a period). */
export function daysOf(value: PropertyValue | undefined): string[] {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return [];
  const range = value as DateRange;
  const local = (text: string) =>
    text.includes("T") ? dayKey(new Date(text.replace("Z", ":00Z"))) : text.slice(0, 10);
  const start = local(range.start);
  const end = range.end ? local(range.end) : start;
  const days = [start];
  const cursor = new Date(`${start}T12:00`);
  while (days.length < MAX_SPAN) {
    cursor.setDate(cursor.getDate() + 1);
    const key = dayKey(cursor);
    if (key > end) break;
    days.push(key);
  }
  return days;
}

/** The value moved to another day (the time and the length of a period are kept). */
export function moveToDay(value: DateRange | undefined, day: string): DateRange {
  if (!value) return { start: day };
  const startDay = daysOf(value)[0] ?? day;
  const delta = Math.round(
    (new Date(`${day}T12:00`).getTime() - new Date(`${startDay}T12:00`).getTime()) / 86_400_000,
  );
  const shift = (text: string) => {
    if (!text.includes("T")) {
      const d = new Date(`${text}T12:00`);
      d.setDate(d.getDate() + delta);
      return dayKey(d);
    }
    const d = new Date(text.replace("Z", ":00Z"));
    d.setDate(d.getDate() + delta);
    return d.toISOString().slice(0, 16).concat("Z");
  };
  return value.end
    ? { start: shift(value.start), end: shift(value.end) }
    : { start: shift(value.start) };
}
