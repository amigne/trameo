/** Search in the icon picker (#16). */

/** Lowercase, without accents: « Café » and « cafe » match. */
export function fold(text: string): string {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

/** True when every word of the query appears in the text (already folded). */
export function matches(search: string, query: string): boolean {
  const words = fold(query).split(/\s+/).filter(Boolean);
  return words.every((word) => search.includes(word));
}

/**
 * Order of a match (lower first): the name itself, a name starting with the query, a
 * word of the name starting with it, the name containing it, then keywords only.
 */
export function rank(label: string, query: string): number {
  const q = fold(query).trim();
  if (label === q) return 0;
  if (label.startsWith(q)) return 1;
  if (label.split(/[\s:’'-]+/).some((word) => word.startsWith(q))) return 2;
  return label.includes(q) ? 3 : 4;
}
