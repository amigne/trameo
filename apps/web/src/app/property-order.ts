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

/**
 * Pixels to scroll the list by in one frame while a property is dragged (#405): toward
 * the edge of the scrolling area the pointer is near, faster closer to it, 0 elsewhere.
 */
export function autoScrollStep(
  y: number,
  top: number,
  bottom: number,
  edge = 56,
  fastest = 20,
): number {
  const zone = Math.min(edge, (bottom - top) / 3);
  if (zone <= 0) return 0;
  const speed = (depth: number) => Math.ceil(fastest * Math.min(1, depth / zone));
  if (y < top + zone) return -speed(top + zone - y);
  if (y > bottom - zone) return speed(y - (bottom - zone));
  return 0;
}

/** The row under `y` in a list of properties, and whether `y` is in its lower half. */
export function rowAt(list: HTMLElement, y: number): { target: string; after: boolean } | null {
  for (const row of list.querySelectorAll<HTMLElement>(":scope > [data-property-id]")) {
    const box = row.getBoundingClientRect();
    if (y < box.top || y > box.bottom) continue;
    const target = row.dataset.propertyId;
    return target ? { target, after: y > box.top + box.height / 2 } : null;
  }
  return null;
}

/**
 * How many times in a row `id` was dropped right back where it was, given the previous
 * count: a drop that moves a property, or another property, starts again.
 */
export function restingStreak(
  previous: { id: string; count: number } | null,
  id: string,
  moved: boolean,
): { id: string; count: number } | null {
  if (moved) return null;
  return { id, count: previous?.id === id ? previous.count + 1 : 1 };
}
