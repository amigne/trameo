// Plural forms of the English catalogs (#120): a `_one` value identical to its `_other`
// value usually means the singular was never written ("1 pages").

/** Base keys whose singular is meant to read like the plural. */
export const SAME_SINGULAR = new Set([
  " · {{count}} shown",
  "{{count}} selected",
  "{{count}} unread",
  "Resolved ({{count}})",
]);

/**
 * Returns the base keys of `catalog` whose `_one` value equals their `_other` value,
 * leaving out those listed in `allowed`.
 */
export function sameSingularKeys(catalog, allowed = SAME_SINGULAR) {
  const keys = [];
  for (const [key, value] of Object.entries(catalog)) {
    if (!key.endsWith("_one")) continue;
    const base = key.slice(0, -"_one".length);
    if (catalog[`${base}_other`] === value && !allowed.has(base)) keys.push(base);
  }
  return keys;
}
