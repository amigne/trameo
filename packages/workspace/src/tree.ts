/**
 * Reading the tree: an immutable snapshot, computed again on every change.
 */
import { collator } from "@trameo/i18n";
import * as Y from "yjs";
import { COVER, type PageCover, readCover } from "./covers.ts";
import { isDay } from "./day.ts";
import { LIST_VIEW, type ListView, readListView } from "./listview.ts";
import { type RowsOffered, readRowsOffered } from "./offered-rows.ts";
import { rawValues } from "./properties.ts";
import { readPropertyOrder } from "./property-order.ts";
import { type Review, readReview } from "./review.ts";
import { CONTENT_TEMPLATE } from "./row-template.ts";
import {
  AI_ACCESS,
  AI_ACCESS_LEVELS,
  type AiAccess,
  DEFAULT_TEMPLATE,
  defaultWidth,
  type ItemKind,
  isPageWidth,
  MAX_DESCRIPTION,
  MAX_KIND,
  PAGE_ID_PATTERN,
  type PageRecord,
  type PageWidth,
  PROPERTY_ORDER,
  pagesOf,
  TAG_PREFIX,
  TEMPLATE,
  TEMPLATE_PARENT,
} from "./schema.ts";
import { timeOf } from "./time.ts";

interface RawPage {
  id: string;
  kind: ItemKind;
  tags: string[];
  props: Record<string, unknown>;
  parent: string | null;
  order: string;
  title: string;
  icon: string | null;
  cover: PageCover | null;
  description: string;
  width: PageWidth;
  /** A width was chosen: a template without one leaves it to the settings (#1039). */
  hasWidth: boolean;
  trashedAt: number | null;
  erasing: boolean;
  createdAt: number;
  createdBy: string | null;
  editedAt: number | null;
  editedBy: string | null;
  locked: boolean;
  review: Review | null;
  aliases: string[];
  isTemplate: boolean;
  listView: ListView;
  journal: string | null;
  journalHome: boolean;
  defaultTemplate: string | null;
  contentTemplate: string | null;
  rowsOffered: RowsOffered;
  templateParent: string | null;
  propertyOrder: readonly string[];
  /** Reminder day of a scratchpad note (#413), null for any other page. */
  scratchpad: string | null;
  /** An item of the reading list (ADR 0060), null for any other page. */
  saved: Saved | null;
  aiAccess: AiAccess;
}

/** Root entry key of a scratchpad note (#413): its reminder day, `YYYY-MM-DD`. */
export const SCRATCHPAD = "scratchpad";

/** The reminder day of an entry, or null if it is not a scratchpad note. */
export function readScratchpad(entry: Y.Map<unknown>): string | null {
  const day = entry.get(SCRATCHPAD);
  return isDay(day) ? day : null;
}

/** Root entry keys of an item of the reading list (ADR 0060, `reading.ts`). */
export const SAVED_URL = "savedUrl";
export const SAVED_AT = "savedAt";
export const READ_AT = "readAt";

export interface Saved {
  /** Address of the web page: http or https. */
  readonly url: string;
  readonly at: number;
  /** When it was marked as read; null: to read. */
  readonly readAt: number | null;
}

/** What an entry says of the web page it was saved from, or null for any other page. */
export function readSaved(entry: Y.Map<unknown>): Saved | null {
  const url = entry.get(SAVED_URL);
  const at = entry.get(SAVED_AT);
  const readAt = entry.get(READ_AT);
  if (typeof url !== "string" || !/^https?:\/\//.test(url)) return null;
  if (url.length > MAX_SAVED_URL || typeof at !== "number") return null;
  return { url, at: instant(at), readAt: typeof readAt === "number" ? instant(readAt) : null };
}

/** Longest address of a saved page; the same as on the server. */
const MAX_SAVED_URL = 4000;
/** The end of 9999. */
const MAX_INSTANT = 253_402_300_799_000;

/** An instant brought back into those a date can hold, as `_instant` of the server does. */
function instant(value: number): number {
  return Number.isNaN(value) ? 0 : Math.min(Math.max(value, 0), MAX_INSTANT);
}

export const MAX_ALIASES = 20;
export const MAX_ALIAS = 200;

/** Cleaned aliases: trimmed, spaces folded, empty and repeated ones dropped. */
export function cleanAliases(values: readonly unknown[]): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  for (const value of values) {
    if (typeof value !== "string") continue;
    const alias = value.normalize("NFC").replace(/\s+/g, " ").trim().slice(0, MAX_ALIAS);
    const key = alias.toLowerCase();
    if (alias === "" || seen.has(key)) continue;
    seen.add(key);
    out.push(alias);
    if (out.length >= MAX_ALIASES) break;
  }
  return out;
}

function readAliases(raw: unknown): string[] {
  return Array.isArray(raw) ? cleanAliases(raw) : [];
}

function readRaw(doc: Y.Doc): RawPage[] {
  const raw: RawPage[] = [];
  pagesOf(doc).forEach((entry, id) => {
    if (!PAGE_ID_PATTERN.test(id) || !(entry instanceof Y.Map)) return;
    const parent = entry.get("parent");
    const order = entry.get("order");
    const title = entry.get("title");
    const icon = entry.get("icon");
    const width = entry.get("width");
    const trashedAt = entry.get("trashedAt");
    const createdAt = entry.get("createdAt");
    const createdBy = entry.get("createdBy");
    const editedAt = entry.get("editedAt");
    const editedBy = entry.get("editedBy");
    const kind = entry.get("kind");
    const tags: string[] = [];
    for (const [key, value] of entry.entries()) {
      if (value !== true || !key.startsWith(TAG_PREFIX)) continue;
      const tagId = key.slice(TAG_PREFIX.length);
      if (PAGE_ID_PATTERN.test(tagId)) tags.push(tagId);
    }
    const itemKind = typeof kind === "string" && kind !== "" ? kind.slice(0, MAX_KIND) : "page";
    raw.push({
      id,
      kind: itemKind,
      tags: tags.sort(),
      props: rawValues(entry),
      propertyOrder: readPropertyOrder(entry.get(PROPERTY_ORDER)),
      parent: typeof parent === "string" && PAGE_ID_PATTERN.test(parent) ? parent : null,
      order: typeof order === "string" ? order : "",
      title: title instanceof Y.Text ? title.toString() : "",
      icon: typeof icon === "string" ? icon : null,
      cover: readCover(entry.get(COVER)),
      description:
        typeof entry.get("description") === "string"
          ? (entry.get("description") as string).slice(0, MAX_DESCRIPTION)
          : "",
      width: isPageWidth(width) ? width : defaultWidth(itemKind),
      hasWidth: isPageWidth(width),
      trashedAt: timeOf(trashedAt),
      erasing: timeOf(trashedAt) !== null && typeof entry.get("eraseAt") === "number",
      createdAt: timeOf(createdAt) ?? 0,
      createdBy:
        typeof createdBy === "string" && PAGE_ID_PATTERN.test(createdBy) ? createdBy : null,
      editedAt: timeOf(editedAt),
      editedBy: typeof editedBy === "string" && PAGE_ID_PATTERN.test(editedBy) ? editedBy : null,
      locked: entry.get("locked") === true,
      review: readReview(entry as Y.Map<unknown>),
      aliases: readAliases(entry.get("aliases")),
      isTemplate: entry.get(TEMPLATE) === true,
      listView: readListView(entry.get(LIST_VIEW)),
      journal: isDay(entry.get("journal")) ? (entry.get("journal") as string) : null,
      journalHome: entry.get("journalHome") === true,
      defaultTemplate:
        typeof entry.get(DEFAULT_TEMPLATE) === "string" &&
        PAGE_ID_PATTERN.test(entry.get(DEFAULT_TEMPLATE) as string)
          ? (entry.get(DEFAULT_TEMPLATE) as string)
          : null,
      rowsOffered: readRowsOffered(entry as Y.Map<unknown>),
      contentTemplate:
        typeof entry.get(CONTENT_TEMPLATE) === "string" &&
        PAGE_ID_PATTERN.test(entry.get(CONTENT_TEMPLATE) as string)
          ? (entry.get(CONTENT_TEMPLATE) as string)
          : null,
      templateParent:
        typeof entry.get(TEMPLATE_PARENT) === "string" &&
        PAGE_ID_PATTERN.test(entry.get(TEMPLATE_PARENT) as string)
          ? (entry.get(TEMPLATE_PARENT) as string)
          : null,
      scratchpad: readScratchpad(entry as Y.Map<unknown>),
      saved: readSaved(entry as Y.Map<unknown>),
      aiAccess:
        entry.get(AI_ACCESS) === "local" || entry.get(AI_ACCESS) === "off"
          ? (entry.get(AI_ACCESS) as AiAccess)
          : "all",
    });
  });
  return raw;
}

/**
 * Parent kept for each page, without cycles or missing parents.
 *
 * Two simultaneous moves may form a cycle (A under B while B goes under A). It is broken
 * deterministically: the page of the cycle with the smallest id goes up to the root. Same
 * rule as `effective_parents` on the server.
 */
export function effectiveParents(
  pages: ReadonlyArray<{ id: string; parent: string | null }>,
): Map<string, string | null> {
  const parents = new Map<string, string | null>();
  const known = new Set(pages.map((p) => p.id));
  for (const page of pages) {
    parents.set(page.id, page.parent !== null && known.has(page.parent) ? page.parent : null);
  }
  const state = new Map<string, 1 | 2>(); // 1 = being visited, 2 = done
  for (const start of [...parents.keys()].sort()) {
    const path: string[] = [];
    let current: string | null = start;
    while (current !== null && !state.has(current)) {
      state.set(current, 1);
      path.push(current);
      current = parents.get(current) ?? null;
    }
    if (current !== null && state.get(current) === 1) {
      const cycle = path.slice(path.indexOf(current));
      const [smallest] = [...cycle].sort();
      if (smallest !== undefined) parents.set(smallest, null);
    }
    for (const visited of path) state.set(visited, 2);
  }
  return parents;
}

export function compareSiblings(a: PageRecord, b: PageRecord): number {
  if (a.order !== b.order) return a.order < b.order ? -1 : 1;
  // Two simultaneous insertions at the same place get the same key.
  return a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
}

const byName = () => collator({ sensitivity: "base", numeric: true });

export class TreeSnapshot {
  readonly pages: ReadonlyMap<string, PageRecord>;
  readonly #children = new Map<string | null, PageRecord[]>();
  /** Every item under each page, trash and templates included (#552). */
  readonly #below = new Map<string, string[]>();
  readonly #inTrash = new Set<string>();
  readonly trash: readonly PageRecord[];
  /** Templates outside the trash, by title: never in the tree itself. Row templates of a
   * database are left out (`rowTemplates`). */
  readonly templates: readonly PageRecord[];
  readonly #rowTemplates = new Map<string, PageRecord[]>();
  /** Scratchpad notes outside the trash (#413), the most recent first: never in the tree. */
  readonly scratchpad: readonly PageRecord[];
  /** Items of the reading list outside the trash (ADR 0060), the last saved first: never in
   * the tree. */
  readonly reading: readonly PageRecord[];

  constructor(records: PageRecord[]) {
    this.pages = new Map(records.map((r) => [r.id, r]));
    for (const record of records) {
      if (record.parent === null) continue;
      const below = this.#below.get(record.parent);
      if (below) below.push(record.id);
      else this.#below.set(record.parent, [record.id]);
    }
    // From the trashed items down: each item is reached once (the parents have no cycles).
    const pending = records.filter((r) => r.trashedAt !== null).map((r) => r.id);
    for (let id = pending.pop(); id !== undefined; id = pending.pop()) {
      if (this.#inTrash.has(id)) continue;
      this.#inTrash.add(id);
      for (const child of this.#below.get(id) ?? []) pending.push(child);
    }
    const trash: PageRecord[] = [];
    const templates: PageRecord[] = [];
    const notes: PageRecord[] = [];
    const reading: PageRecord[] = [];
    for (const record of records) {
      if (record.isTemplate && !this.#inTrash.has(record.id)) {
        const parent = record.parent === null ? undefined : this.pages.get(record.parent);
        if (parent?.kind === "database") {
          const known = this.#rowTemplates.get(parent.id);
          if (known) known.push(record);
          else this.#rowTemplates.set(parent.id, [record]);
        } else {
          templates.push(record);
        }
        continue;
      }
      if (this.#inTrash.has(record.id)) {
        // The trash only shows the top of each deleted branch.
        if (record.trashedAt !== null && !this.#parentInTrash(record)) trash.push(record);
        continue;
      }
      if (record.scratchpad !== null && record.parent === null) {
        notes.push(record);
        continue;
      }
      if (record.saved !== null && record.parent === null) {
        reading.push(record);
        continue;
      }
      const siblings = this.#children.get(record.parent) ?? [];
      siblings.push(record);
      this.#children.set(record.parent, siblings);
    }
    for (const siblings of this.#children.values()) siblings.sort(compareSiblings);
    this.trash = trash.sort((a, b) => (b.trashedAt ?? 0) - (a.trashedAt ?? 0));
    this.scratchpad = notes.sort((a, b) => b.createdAt - a.createdAt || (a.id < b.id ? -1 : 1));
    this.reading = reading.sort(
      (a, b) => (b.saved?.at ?? 0) - (a.saved?.at ?? 0) || (a.id < b.id ? -1 : 1),
    );
    this.templates = templates.sort(
      (a, b) => byName().compare(a.title, b.title) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0),
    );
  }

  #parentInTrash(record: PageRecord): boolean {
    return record.parent !== null && this.#inTrash.has(record.parent);
  }

  /** Row templates of a database (#19), by title. */
  rowTemplates(databaseId: string): readonly PageRecord[] {
    return [...(this.#rowTemplates.get(databaseId) ?? [])].sort(
      (a, b) => byName().compare(a.title, b.title) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0),
    );
  }

  /** Visible pages under `parent` (null = root), in order. */
  children(parent: string | null): readonly PageRecord[] {
    return this.#children.get(parent) ?? [];
  }

  get(id: string): PageRecord | undefined {
    return this.pages.get(id);
  }

  /** The AI setting that applies to an item (#112): the most restrictive of its own and
   * its ancestors'. */
  aiAccess(id: string): AiAccess {
    return mostRestrictive([this.pages.get(id), ...this.ancestors(id)]);
  }

  /** The AI setting its ancestors impose on an item: it can only restrict it further. */
  inheritedAiAccess(id: string): AiAccess {
    return mostRestrictive(this.ancestors(id));
  }

  /** True if the page, or one of its parents, is in the trash. */
  isInTrash(id: string): boolean {
    return this.#inTrash.has(id);
  }

  /** Parents of the page, from the root to the page (excluded). */
  ancestors(id: string): PageRecord[] {
    const chain: PageRecord[] = [];
    let parent = this.pages.get(id)?.parent ?? null;
    while (parent !== null) {
      const page = this.pages.get(parent);
      if (!page) break;
      chain.unshift(page);
      parent = page.parent;
    }
    return chain;
  }

  /** True if `id` is `ancestor` or one of its descendants. */
  isWithin(id: string, ancestor: string): boolean {
    for (let cur: string | null = id; cur !== null; cur = this.pages.get(cur)?.parent ?? null) {
      if (cur === ancestor) return true;
    }
    return false;
  }

  /** The page and all its descendants, trash included. */
  subtree(id: string): string[] {
    if (!this.pages.has(id)) return [];
    const ids = new Set<string>();
    const pending = [id];
    for (let cur = pending.pop(); cur !== undefined; cur = pending.pop()) {
      if (ids.has(cur)) continue;
      ids.add(cur);
      for (const child of this.#below.get(cur) ?? []) pending.push(child);
    }
    return [...ids];
  }

  /** Visible items (outside the trash) carrying one of these tags, sorted by title. */
  tagged(tagIds: ReadonlySet<string>): PageRecord[] {
    const found: PageRecord[] = [];
    for (const page of this.pages.values()) {
      if (this.#inTrash.has(page.id) || page.isTemplate) continue;
      if (page.tags.some((tag) => tagIds.has(tag))) found.push(page);
    }
    return found.sort(
      (a, b) => byName().compare(a.title, b.title) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0),
    );
  }

  /** First visible item, in the tree's order. */
  first(): PageRecord | undefined {
    return this.children(null)[0];
  }
}

export function readTree(doc: Y.Doc): TreeSnapshot {
  const raw = readRaw(doc);
  const parents = effectiveParents(raw);
  return new TreeSnapshot(raw.map((page) => ({ ...page, parent: parents.get(page.id) ?? null })));
}

function mostRestrictive(records: ReadonlyArray<PageRecord | undefined>): AiAccess {
  let level = 0;
  for (const record of records) {
    level = Math.max(level, AI_ACCESS_LEVELS.indexOf(record?.aiAccess ?? "all"));
  }
  return AI_ACCESS_LEVELS[level] ?? "all";
}
