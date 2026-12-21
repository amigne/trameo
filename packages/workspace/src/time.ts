/**
 * Instants read from synced documents (#541): a number of milliseconds that a `Date` can
 * hold. Anything else (a string, Infinity, 1e300) is not an instant: formatting it would
 * throw and break the view.
 */

// The range of a `Date`: 100,000,000 days on each side of 1970.
const MAX_TIME = 8.64e15;

export function timeOf(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) && Math.abs(value) <= MAX_TIME
    ? value
    : null;
}
