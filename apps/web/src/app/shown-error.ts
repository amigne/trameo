/**
 * Errors whose message is written for the reader, in their language (#557). Any other error
 * (network, unreadable answer, a library's internal message) shows a translated fallback.
 */
export class ShownError extends Error {}

/** What to show for a caught error: its message when written for the reader, else `fallback`. */
export function shownMessage(error: unknown, fallback: string): string {
  return error instanceof ShownError && error.message ? error.message : fallback;
}
