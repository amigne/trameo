/** Start and end (excluded) of a journal day (`2026-12-08`) on this device, as instants. */
export function dayPeriod(day: string): { start: string; end: string } {
  const [year = 0, month = 1, date = 1] = day.split("-").map(Number);
  return {
    start: new Date(year, month - 1, date).toISOString(),
    end: new Date(year, month - 1, date + 1).toISOString(),
  };
}
