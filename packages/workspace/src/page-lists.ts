/**
 * Lists of pages computed when a page is shown (#93): the child pages of a page, the pages
 * with a tag or a property value, the pages changed last. Same rules as the server
 * (`server/src/trameo/documents/page_lists.py`), which writes the list into exports; the
 * open tasks are asked to the server.
 */
import type { PropertySnapshot } from "./properties.ts";
import type { PageRecord } from "./schema.ts";
import type { TagSnapshot } from "./tags.ts";
import type { TreeSnapshot } from "./tree.ts";

export const PAGE_LIST_KINDS = ["children", "tagged", "recent", "tasks"] as const;
export type PageListKind = (typeof PAGE_LIST_KINDS)[number];
/** `property` of a list by tag. */
export const TAGS_FILTER = "tags";
export const DEFAULT_LIST_LIMIT = 10;
export const MAX_LIST_LIMIT = 100;

export interface PageListSpec {
  readonly kind: PageListKind;
  /** Children: the parent (null: the page itself). Tasks: only below it (null: everywhere). */
  readonly pageId: string | null;
  /** By tag or property: `tags` or a property id, and the tag, option, person or box value. */
  readonly property: string | null;
  readonly value: string | null;
  /** Recent changes and tasks: how many. */
  readonly limit: number;
}

export function isPageListKind(value: unknown): value is PageListKind {
  return (PAGE_LIST_KINDS as readonly unknown[]).includes(value);
}

export function clampListLimit(value: unknown): number {
  if (typeof value !== "number" || !Number.isFinite(value)) return DEFAULT_LIST_LIMIT;
  return Math.max(1, Math.min(MAX_LIST_LIMIT, Math.trunc(value)));
}

/** Properties a list by property can match: one value chosen among options, people or a box. */
export const LIST_PROPERTY_TYPES = ["select", "multiSelect", "person", "checkbox"] as const;

function editedAt(page: PageRecord): number {
  return page.editedAt ?? page.createdAt;
}

function matches(
  page: PageRecord,
  property: string,
  value: string,
  properties: PropertySnapshot,
  tags: TagSnapshot,
): boolean {
  if (property === TAGS_FILTER) {
    const wanted = tags.get(value)?.id ?? value;
    return tags.resolve(page.tags).some((tag) => tag.id === wanted);
  }
  const found = properties.values(page.props, page).get(property);
  if (typeof found === "boolean") return value === String(found);
  if (Array.isArray(found)) return found.map(String).includes(value);
  if (found === undefined || found === null) {
    return value === "false" && properties.get(property)?.type === "checkbox";
  }
  return String(found) === value;
}

/**
 * Pages of a list (not the tasks): those in the trash, templates and folders left out.
 * Children: under `pageId` (default `here`), in tree order; by tag or property: in tree
 * order; recent changes: the `limit` changed last, `here` left out. At most
 * `MAX_LIST_LIMIT`.
 */
export function listedPages(
  spec: PageListSpec,
  here: string,
  tree: TreeSnapshot,
  properties: PropertySnapshot,
  tags: TagSnapshot,
): PageRecord[] {
  const shown = (page: PageRecord) =>
    (page.kind === "page" || page.kind === "database") &&
    !page.isTemplate &&
    !tree.isInTrash(page.id);
  if (spec.kind === "children") {
    return tree
      .children(spec.pageId ?? here)
      .filter(shown)
      .slice(0, MAX_LIST_LIMIT);
  }
  if (spec.kind === "tagged") {
    const { property, value } = spec;
    if (!property || !value) return [];
    const out: PageRecord[] = [];
    // In the order of the tree, however deep it goes.
    const waiting = [...tree.children(null)].reverse();
    while (waiting.length > 0 && out.length < MAX_LIST_LIMIT) {
      const page = waiting.pop() as PageRecord;
      if (shown(page) && matches(page, property, value, properties, tags)) out.push(page);
      for (const child of [...tree.children(page.id)].reverse()) waiting.push(child);
    }
    return out;
  }
  if (spec.kind === "recent") {
    return [...tree.pages.values()]
      .filter((page) => page.id !== here && shown(page))
      .sort((a, b) => editedAt(b) - editedAt(a))
      .slice(0, clampListLimit(spec.limit));
  }
  return [];
}
