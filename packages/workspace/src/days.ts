/** Days and minutes as text, in local time or in UTC (#569). */

/** Two digits: `7` → `"07"`. */
export const pad2 = (n: number): string => String(n).padStart(2, "0");

/** The local day of a date, `YYYY-MM-DD`. */
export function localDay(date = new Date()): string {
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`;
}

/** The local day and minute of a date, `YYYY-MM-DDTHH:MM`. */
export function localMinute(date: Date): string {
  return `${localDay(date)}T${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
}

/** The day of a date in UTC, `YYYY-MM-DD`. */
export function utcDay(date: Date): string {
  return `${date.getUTCFullYear()}-${pad2(date.getUTCMonth() + 1)}-${pad2(date.getUTCDate())}`;
}

/** The minute of a date in UTC, as stored in a date value: `YYYY-MM-DDTHH:MMZ`. */
export function utcMinute(date: Date): string {
  return `${utcDay(date)}T${pad2(date.getUTCHours())}:${pad2(date.getUTCMinutes())}Z`;
}
