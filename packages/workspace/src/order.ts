/** Fractional order keys (#569). */
import { generateKeyBetween } from "fractional-indexing";

/**
 * An order key after every one of `orders`. A key another client wrote and
 * `fractional-indexing` cannot read is passed over (#557): the new key goes after the
 * last readable one.
 */
export function appendKey(orders: Iterable<string>): string {
  const keys = [...orders].filter((k) => k !== "").sort();
  for (let i = keys.length - 1; i >= 0; i--) {
    try {
      return generateKeyBetween(keys[i] ?? null, null);
    } catch {
      // unreadable: try the one before
    }
  }
  return generateKeyBetween(null, null);
}
