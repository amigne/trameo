/**
 * Select / multi-select option picker: what Enter does and what picking an option
 * does to the value and to the search field (#388). Kept apart from the component so
 * it can be tested without a DOM.
 */

import { cleanPropertyName, type OptionRecord, type PropertyValue } from "@trameo/workspace";

export function foldName(text: string): string {
  return text
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase();
}

/** Options whose name contains the query (case and accents ignored). */
export function matchingOptions(
  options: readonly OptionRecord[],
  query: string,
): readonly OptionRecord[] {
  const wanted = foldName(query.trim());
  return options.filter((o) => foldName(o.name).includes(wanted));
}

/** The name of the option the query would create, or null when it names an existing one. */
export function creatableName(options: readonly OptionRecord[], query: string): string | null {
  const name = cleanPropertyName(query);
  if (name === "" || options.some((o) => foldName(o.name) === foldName(name))) return null;
  return name;
}

export type EnterChoice = { kind: "pick"; id: string } | { kind: "create"; name: string } | null;

/** What Enter in the search field does: create the typed option, or pick the first match. */
export function enterChoice(options: readonly OptionRecord[], query: string): EnterChoice {
  const name = creatableName(options, query);
  if (name !== null) return { kind: "create", name };
  const first = matchingOptions(options, query)[0];
  return first ? { kind: "pick", id: first.id } : null;
}

/**
 * Picking an existing option toggles it in the value; the search field is then cleared,
 * as after creating one, so the next option can be typed straight away.
 */
export function pickOption(
  selected: readonly string[],
  id: string,
  multi: boolean,
): { value: PropertyValue | undefined; query: string } {
  if (!multi) return { value: selected.includes(id) ? undefined : id, query: "" };
  const next = selected.includes(id) ? selected.filter((s) => s !== id) : [...selected, id];
  return { value: next.length ? next : undefined, query: "" };
}
