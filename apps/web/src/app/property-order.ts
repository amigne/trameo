/**
 * The order in which pages show their properties (#395), changed from the Properties page.
 * Kept apart from the component so it can be tested without a DOM.
 */

/**
 * Index to give `moveProperty` (a place among the other properties) so that `id` lands
 * right before `target`, or right after it; null when it would not move.
 */
export function dropIndex(
  order: readonly string[],
  id: string,
  target: string,
  after: boolean,
): number | null {
  if (id === target || !order.includes(id)) return null;
  const others = order.filter((other) => other !== id);
  const at = others.indexOf(target);
  if (at < 0) return null;
  const index = after ? at + 1 : at;
  return index === order.indexOf(id) ? null : index;
}

/** Index to give `moveProperty` to move `id` one place up or down; null at either end. */
export function stepIndex(order: readonly string[], id: string, step: -1 | 1): number | null {
  const at = order.indexOf(id);
  const index = at + step;
  return at < 0 || index < 0 || index >= order.length ? null : index;
}
