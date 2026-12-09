/** Start and end (excluded) of a journal day (`2026-12-08`) on this device, as instants. */
export function dayPeriod(day: string): { start: string; end: string } {
  const [year = 0, month = 1, date = 1] = day.split("-").map(Number);
  return {
    start: new Date(year, month - 1, date).toISOString(),
    end: new Date(year, month - 1, date + 1).toISOString(),
  };
}

/** First day of the week for a locale: 0 Sunday … 6 Saturday (Monday when unknown). */
export function weekStart(locale: string): number {
  try {
    const info = new Intl.Locale(locale) as Intl.Locale & {
      getWeekInfo?: () => { firstDay: number };
      weekInfo?: { firstDay: number };
    };
    const first = info.getWeekInfo?.().firstDay ?? info.weekInfo?.firstDay;
    // Intl counts 1 Monday … 7 Sunday.
    return first === undefined ? 1 : first % 7;
  } catch {
    return 1;
  }
}

const pad = (n: number) => String(n).padStart(2, "0");

/** `2026-12-08` for a year, a month (0-11) and a day of the month. */
export function dayOf(year: number, month: number, date: number): string {
  return `${year}-${pad(month + 1)}-${pad(date)}`;
}

/**
 * The weeks of a month (0-11) as rows of seven days, `null` outside the month, starting on
 * `firstDay` (0 Sunday … 6 Saturday).
 */
export function monthWeeks(year: number, month: number, firstDay: number): (string | null)[][] {
  const lead = (new Date(year, month, 1).getDay() - firstDay + 7) % 7;
  const length = new Date(year, month + 1, 0).getDate();
  const cells: (string | null)[] = [
    ...Array.from({ length: lead }, () => null),
    ...Array.from({ length }, (_, i) => dayOf(year, month, i + 1)),
  ];
  while (cells.length % 7 !== 0) cells.push(null);
  const weeks: (string | null)[][] = [];
  for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7));
  return weeks;
}
