/**
 * Moves in and out of databases (#4, #17 slice 6). The custom property values of a page live
 * in one place: the database document for a row, the root entry for every other page. When
 * a move changes that place, the values follow:
 *
 * - a property with the same id in the destination is transferred without question;
 * - one with the same name and type is suggested as a match;
 * - any other would be lost: the user chooses to create it in the destination (same id) or
 *   to drop it;
 * - a required column of the destination with no value is asked before the move.
 *
 * The two documents share no transaction, so the writes go in this order: values in the
 * destination, then the parent change, then the source cleared. A device that received only
 * part of them still reads one source (the effective parent decides), at worst missing a
 * value for a moment; what stays at the old source is ignored.
 */
import { generateKeyBetween } from "fractional-indexing";
import * as Y from "yjs";
import {
  normalizeValue,
  PROP_PREFIX,
  type PropertyRecord,
  type PropertySnapshot,
  type PropertyValue,
  propertiesOf,
  rawValues,
  readProperties,
} from "./properties.ts";
import { type PageEntry, pagesOf } from "./schema.ts";
import type { TreeSnapshot } from "./tree.ts";

export interface Transfer {
  readonly from: PropertyRecord;
  readonly to: PropertyRecord;
  readonly value: PropertyValue;
}

export interface Loss {
  readonly property: PropertyRecord;
  readonly value: PropertyValue;
}

export interface MovePlan {
  /** Same id and type: transferred without question. */
  readonly transfers: readonly Transfer[];
  /** Same name and type: suggested matches, accepted unless the user refuses. */
  readonly matches: readonly Transfer[];
  /** No equivalent: lost unless created in the destination. */
  readonly losses: readonly Loss[];
  /** Required columns of the destination with no value once transfers and matches apply. */
  readonly missing: readonly PropertyRecord[];
}

export interface MoveDecisions {
  /** Property ids (source side) whose suggested match is refused: the value is lost. */
  readonly refused?: ReadonlySet<string>;
  /** Property ids (source side) created in the destination, with the same id. */
  readonly created?: ReadonlySet<string>;
  /** Values asked for the required columns, by destination property id. */
  readonly values?: ReadonlyMap<string, PropertyValue>;
}

function entryOf(doc: Y.Doc, pageId: string): PageEntry | null {
  const entry = pagesOf(doc).get(pageId);
  return entry instanceof Y.Map ? entry : null;
}

/** Valid values of a page in a document (root entry or database row). */
export function valuesIn(doc: Y.Doc, pageId: string): Map<string, PropertyValue> {
  const entry = entryOf(doc, pageId);
  return entry ? readProperties(doc).values(rawValues(entry)) : new Map();
}

function optionName(property: PropertyRecord, id: string): string | undefined {
  return property.options.find((o) => o.id === id)?.name;
}

function hasOptions(property: PropertyRecord): boolean {
  return property.type === "select" || property.type === "multiSelect";
}

/** Plans a move of a page from one property source to another. */
export function planMove(
  source: PropertySnapshot,
  values: ReadonlyMap<string, PropertyValue>,
  destination: PropertySnapshot,
): MovePlan {
  const transfers: Transfer[] = [];
  const matches: Transfer[] = [];
  const losses: Loss[] = [];
  for (const from of source.properties) {
    const value = values.get(from.id);
    if (value === undefined) continue;
    const same = destination.get(from.id);
    if (same && same.type === from.type) {
      transfers.push({ from, to: same, value });
      continue;
    }
    const named = destination.byName(from.name);
    if (named && named.type === from.type && !source.get(named.id)) {
      matches.push({ from, to: named, value });
    } else {
      losses.push({ property: from, value });
    }
  }
  const filled = new Set([...transfers, ...matches].map((t) => t.to.id));
  const missing = destination.properties.filter((p) => p.required && !filled.has(p.id));
  return { transfers, matches, losses, missing };
}

/** Required columns still missing once the user's decisions apply. */
export function missingAfter(
  plan: MovePlan,
  destination: PropertySnapshot,
  decisions: MoveDecisions,
) {
  const filled = new Set<string>(plan.transfers.map((t) => t.to.id));
  for (const m of plan.matches) if (!decisions.refused?.has(m.from.id)) filled.add(m.to.id);
  for (const l of plan.losses) if (decisions.created?.has(l.property.id)) filled.add(l.property.id);
  for (const id of decisions.values?.keys() ?? []) filled.add(id);
  return destination.properties.filter((p) => p.required && !filled.has(p.id));
}

/** True when the move needs no question: nothing lost, nothing to match, nothing missing. */
export function isSilent(plan: MovePlan): boolean {
  return plan.matches.length === 0 && plan.losses.length === 0 && plan.missing.length === 0;
}

function lastOrder(snapshot: PropertySnapshot): string | null {
  const keys = snapshot.properties.map((p) => p.order).filter((k) => k !== "");
  return keys.length > 0 ? (keys.sort().at(-1) ?? null) : null;
}

/**
 * Copies a property definition into another document with the same id (a workspace
 * property taken as a column, or a column kept as a workspace property). A name already
 * used there gets a number. Returns false when it already exists.
 */
export function copyDefinition(
  from: Y.Doc,
  to: Y.Doc,
  id: string,
  display?: "always" | "filled",
): boolean {
  const property = readProperties(from).get(id);
  if (!property) throw new Error(`unknown property: ${id}`);
  const target = readProperties(to);
  if (propertiesOf(to).has(id)) return false;
  let name = property.name;
  for (let n = 2; target.byName(name); n++) name = `${property.name} (${n})`;
  let order: string;
  try {
    order = generateKeyBetween(lastOrder(target), null);
  } catch {
    order = generateKeyBetween(null, null);
  }
  to.transact(() => {
    const entry = new Y.Map<unknown>();
    entry.set("name", name);
    entry.set("type", property.type);
    entry.set("order", order);
    entry.set("createdAt", Date.now());
    const shown = display ?? property.display;
    if (shown !== "filled") entry.set("display", shown);
    if (property.numberFormat !== "plain") entry.set("numberFormat", property.numberFormat);
    if (hasOptions(property)) {
      const options = new Y.Map<unknown>();
      for (const o of property.options) {
        const option = new Y.Map<unknown>();
        option.set("name", o.name);
        option.set("color", o.color);
        option.set("order", o.order);
        options.set(o.id, option);
      }
      entry.set("options", options);
    }
    propertiesOf(to).set(id, entry);
  });
  return true;
}

/**
 * The value of `from` written for `to`: choices are matched by id, then by name, and the
 * missing ones are added to the destination property (same id, name and colour).
 */
function convert(to: Y.Doc, from: PropertyRecord, target: PropertyRecord, value: PropertyValue) {
  if (!hasOptions(from)) return value;
  const ids = Array.isArray(value) ? (value as readonly string[]) : [value as string];
  const options = propertiesOf(to).get(target.id)?.get("options");
  const out: string[] = [];
  for (const id of ids) {
    if (target.options.some((o) => o.id === id)) {
      out.push(id);
      continue;
    }
    const name = optionName(from, id);
    if (name === undefined) continue;
    const known = target.options.find((o) => o.name.toLowerCase() === name.toLowerCase());
    if (known) {
      out.push(known.id);
    } else if (options instanceof Y.Map) {
      const source = from.options.find((o) => o.id === id);
      const option = new Y.Map<unknown>();
      option.set("name", name);
      option.set("color", source?.color ?? "gray");
      option.set("order", source?.order ?? "");
      options.set(id, option);
      out.push(id);
    }
  }
  if (out.length === 0) return undefined;
  return target.type === "select" ? out[0] : out;
}

/**
 * Step 1 of a move: writes the values in the destination document (root entry or database
 * row, created when missing) following the plan and the user's decisions.
 */
export function writeDestination(
  source: Y.Doc,
  destination: Y.Doc,
  pageId: string,
  plan: MovePlan,
  decisions: MoveDecisions = {},
  display?: "always" | "filled",
): void {
  for (const loss of plan.losses) {
    if (decisions.created?.has(loss.property.id)) {
      copyDefinition(source, destination, loss.property.id, display);
    }
  }
  const after = readProperties(destination);
  const writes: [PropertyRecord, PropertyRecord, PropertyValue][] = [];
  for (const t of plan.transfers) writes.push([t.from, t.to, t.value]);
  for (const m of plan.matches) {
    if (!decisions.refused?.has(m.from.id)) writes.push([m.from, m.to, m.value]);
  }
  for (const l of plan.losses) {
    const created = after.get(l.property.id);
    if (decisions.created?.has(l.property.id) && created)
      writes.push([l.property, created, l.value]);
  }
  destination.transact(() => {
    const rows = pagesOf(destination);
    let entry = rows.get(pageId);
    if (!(entry instanceof Y.Map)) {
      entry = new Y.Map();
      rows.set(pageId, entry);
    }
    for (const [from, to, value] of writes) {
      const converted = convert(destination, from, to, value);
      const fresh = readProperties(destination).get(to.id) ?? to;
      const normalized = converted === undefined ? undefined : normalizeValue(fresh, converted);
      if (normalized !== undefined) {
        entry.set(PROP_PREFIX + to.id, Array.isArray(normalized) ? [...normalized] : normalized);
      }
    }
    for (const [id, value] of decisions.values ?? []) {
      const property = after.get(id);
      const normalized = property ? normalizeValue(property, value) : undefined;
      if (normalized !== undefined) {
        entry.set(PROP_PREFIX + id, Array.isArray(normalized) ? [...normalized] : normalized);
      }
    }
  });
}

/** Step 3 of a move: clears the custom values of the page at its old source. */
export function clearSource(source: Y.Doc, pageId: string): void {
  const entry = entryOf(source, pageId);
  if (!entry) return;
  const keys = [...entry.keys()].filter((k) => k.startsWith(PROP_PREFIX));
  if (keys.length === 0) return;
  source.transact(() => {
    for (const key of keys) entry.delete(key);
  });
}

// --- Several pages at once (#17) -------------------------------------------------------

/** A move plan for several pages: one question for all, with how many pages each line concerns. */
export interface BatchPlan extends MovePlan {
  /** Pages concerned by each match or loss, by source property id. */
  readonly counts: ReadonlyMap<string, number>;
  /** Pages lacking each required column, by destination property id. */
  readonly missingCounts: ReadonlyMap<string, number>;
}

/**
 * Plans of several pages merged by property: one match or loss line per source property
 * (with the value of the first page), one line per required column missing for any page.
 */
export function mergePlans(plans: readonly MovePlan[]): BatchPlan {
  const transfers = new Map<string, Transfer>();
  const matches = new Map<string, Transfer>();
  const losses = new Map<string, Loss>();
  const missing = new Map<string, PropertyRecord>();
  const counts = new Map<string, number>();
  const missingCounts = new Map<string, number>();
  const count = (map: Map<string, number>, id: string) => map.set(id, (map.get(id) ?? 0) + 1);
  for (const plan of plans) {
    for (const t of plan.transfers) if (!transfers.has(t.from.id)) transfers.set(t.from.id, t);
    for (const m of plan.matches) {
      if (!matches.has(m.from.id)) matches.set(m.from.id, m);
      count(counts, m.from.id);
    }
    for (const l of plan.losses) {
      if (!losses.has(l.property.id)) losses.set(l.property.id, l);
      count(counts, l.property.id);
    }
    for (const p of plan.missing) {
      if (!missing.has(p.id)) missing.set(p.id, p);
      count(missingCounts, p.id);
    }
  }
  return {
    transfers: [...transfers.values()],
    matches: [...matches.values()],
    losses: [...losses.values()],
    missing: [...missing.values()],
    counts,
    missingCounts,
  };
}

/**
 * The decisions taken for a batch, applied to one page: the same refusals and creations,
 * and the values asked only for the required columns this page still lacks (a page that
 * brings its own value keeps it).
 */
export function decisionsFor(
  plan: MovePlan,
  destination: PropertySnapshot,
  decisions: MoveDecisions,
): MoveDecisions {
  const lacking = new Set(
    missingAfter(plan, destination, { ...decisions, values: new Map() }).map((p) => p.id),
  );
  const values = new Map([...(decisions.values ?? [])].filter(([id]) => lacking.has(id)));
  return { ...decisions, values };
}

/**
 * The pages of a selection that move: those whose parent is not selected too (a page moves
 * with its parent), in tree order (depth first), unknown ids dropped.
 */
export function selectionRoots(tree: TreeSnapshot, ids: Iterable<string>): string[] {
  const selected = new Set([...ids].filter((id) => tree.get(id)));
  const roots = [...selected].filter(
    (id) => !tree.ancestors(id).some((ancestor) => selected.has(ancestor.id)),
  );
  const order = new Map<string, number>();
  const walk = (parent: string | null) => {
    for (const child of tree.children(parent)) {
      order.set(child.id, order.size);
      walk(child.id);
    }
  };
  walk(null);
  return roots.sort((a, b) => (order.get(a) ?? Infinity) - (order.get(b) ?? Infinity));
}
