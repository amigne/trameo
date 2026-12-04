/**
 * Lecture de l'arborescence : un instantané immuable, recalculé à chaque changement.
 */
import * as Y from "yjs";
import { COVER, type PageCover, readCover } from "./covers.ts";
import { isDay } from "./day.ts";
import { LIST_VIEW, type ListView, readListView } from "./listview.ts";
import { rawValues } from "./properties.ts";
import {
  DEFAULT_TEMPLATE,
  type ItemKind,
  isPageWidth,
  MAX_DESCRIPTION,
  MAX_KIND,
  PAGE_ID_PATTERN,
  type PageRecord,
  type PageWidth,
  pagesOf,
  TAG_PREFIX,
  TEMPLATE,
  TEMPLATE_PARENT,
} from "./schema.ts";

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
  trashedAt: number | null;
  createdAt: number;
  createdBy: string | null;
  editedAt: number | null;
  editedBy: string | null;
  locked: boolean;
  aliases: string[];
  isTemplate: boolean;
  listView: ListView;
  journal: string | null;
  journalHome: boolean;
  defaultTemplate: string | null;
  templateParent: string | null;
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
    const key = alias.toLocaleLowerCase("fr");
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
    raw.push({
      id,
      kind: typeof kind === "string" && kind !== "" ? kind.slice(0, MAX_KIND) : "page",
      tags: tags.sort(),
      props: rawValues(entry),
      parent: typeof parent === "string" && PAGE_ID_PATTERN.test(parent) ? parent : null,
      order: typeof order === "string" ? order : "",
      title: title instanceof Y.Text ? title.toString() : "",
      icon: typeof icon === "string" ? icon : null,
      cover: readCover(entry.get(COVER)),
      description:
        typeof entry.get("description") === "string"
          ? (entry.get("description") as string).slice(0, MAX_DESCRIPTION)
          : "",
      width: isPageWidth(width) ? width : "narrow",
      trashedAt: typeof trashedAt === "number" ? trashedAt : null,
      createdAt: typeof createdAt === "number" ? createdAt : 0,
      createdBy:
        typeof createdBy === "string" && PAGE_ID_PATTERN.test(createdBy) ? createdBy : null,
      editedAt: typeof editedAt === "number" && Number.isFinite(editedAt) ? editedAt : null,
      editedBy: typeof editedBy === "string" && PAGE_ID_PATTERN.test(editedBy) ? editedBy : null,
      locked: entry.get("locked") === true,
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
      templateParent:
        typeof entry.get(TEMPLATE_PARENT) === "string" &&
        PAGE_ID_PATTERN.test(entry.get(TEMPLATE_PARENT) as string)
          ? (entry.get(TEMPLATE_PARENT) as string)
          : null,
    });
  });
  return raw;
}

/**
 * Parent retenu pour chaque page, sans cycle ni parent absent.
 *
 * Deux déplacements simultanés peuvent former un cycle (A sous B pendant que B passe sous
 * A). On le casse de façon déterministe : la page du cycle au plus petit identifiant
 * remonte à la racine. Même règle que `effective_parents` côté serveur.
 */
export function effectiveParents(
  pages: ReadonlyArray<{ id: string; parent: string | null }>,
): Map<string, string | null> {
  const parents = new Map<string, string | null>();
  const known = new Set(pages.map((p) => p.id));
  for (const page of pages) {
    parents.set(page.id, page.parent !== null && known.has(page.parent) ? page.parent : null);
  }
  const state = new Map<string, 1 | 2>(); // 1 = en cours de visite, 2 = terminé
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
  // Deux insertions simultanées au même endroit obtiennent la même clé.
  return a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
}

const collator = new Intl.Collator("fr", { sensitivity: "base", numeric: true });

export class TreeSnapshot {
  readonly pages: ReadonlyMap<string, PageRecord>;
  readonly #children = new Map<string | null, PageRecord[]>();
  readonly #inTrash = new Set<string>();
  readonly trash: readonly PageRecord[];
  /** Templates outside the trash, by title: never in the tree itself. Row templates of a
   * database are left out (`rowTemplates`). */
  readonly templates: readonly PageRecord[];
  readonly #rowTemplates = new Map<string, PageRecord[]>();

  constructor(records: PageRecord[]) {
    this.pages = new Map(records.map((r) => [r.id, r]));
    for (const record of records) {
      if (this.#trashedOrUnderTrash(record)) this.#inTrash.add(record.id);
    }
    const trash: PageRecord[] = [];
    const templates: PageRecord[] = [];
    for (const record of records) {
      if (record.isTemplate && !this.#inTrash.has(record.id)) {
        const parent = record.parent === null ? undefined : this.pages.get(record.parent);
        if (parent?.kind === "database") {
          this.#rowTemplates.set(parent.id, [...(this.#rowTemplates.get(parent.id) ?? []), record]);
        } else {
          templates.push(record);
        }
        continue;
      }
      if (this.#inTrash.has(record.id)) {
        // La corbeille ne montre que le haut de chaque branche supprimée.
        if (record.trashedAt !== null && !this.#parentInTrash(record)) trash.push(record);
        continue;
      }
      const siblings = this.#children.get(record.parent) ?? [];
      siblings.push(record);
      this.#children.set(record.parent, siblings);
    }
    for (const siblings of this.#children.values()) siblings.sort(compareSiblings);
    this.trash = trash.sort((a, b) => (b.trashedAt ?? 0) - (a.trashedAt ?? 0));
    this.templates = templates.sort(
      (a, b) => collator.compare(a.title, b.title) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0),
    );
  }

  #trashedOrUnderTrash(record: PageRecord): boolean {
    for (let cur: PageRecord | undefined = record; cur; ) {
      if (cur.trashedAt !== null) return true;
      cur = cur.parent === null ? undefined : this.pages.get(cur.parent);
    }
    return false;
  }

  #parentInTrash(record: PageRecord): boolean {
    return record.parent !== null && this.#inTrash.has(record.parent);
  }

  /** Row templates of a database (#19), by title. */
  rowTemplates(databaseId: string): readonly PageRecord[] {
    return [...(this.#rowTemplates.get(databaseId) ?? [])].sort(
      (a, b) => collator.compare(a.title, b.title) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0),
    );
  }

  /** Pages visibles sous `parent` (null = racine), dans l'ordre. */
  children(parent: string | null): readonly PageRecord[] {
    return this.#children.get(parent) ?? [];
  }

  get(id: string): PageRecord | undefined {
    return this.pages.get(id);
  }

  /** Vrai si la page, ou l'une de ses parentes, est à la corbeille. */
  isInTrash(id: string): boolean {
    return this.#inTrash.has(id);
  }

  /** Parentes de la page, de la racine vers la page (exclue). */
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

  /** Vrai si `id` est `ancestor` ou l'une de ses descendantes. */
  isWithin(id: string, ancestor: string): boolean {
    for (let cur: string | null = id; cur !== null; cur = this.pages.get(cur)?.parent ?? null) {
      if (cur === ancestor) return true;
    }
    return false;
  }

  /** La page et toutes ses descendantes, corbeille comprise. */
  subtree(id: string): string[] {
    const ids = new Set<string>();
    for (const page of this.pages.values()) {
      if (this.isWithin(page.id, id)) ids.add(page.id);
    }
    return [...ids];
  }

  /** Éléments visibles (hors corbeille) qui portent l'un de ces tags, triés par titre. */
  tagged(tagIds: ReadonlySet<string>): PageRecord[] {
    const found: PageRecord[] = [];
    for (const page of this.pages.values()) {
      if (this.#inTrash.has(page.id) || page.isTemplate) continue;
      if (page.tags.some((tag) => tagIds.has(tag))) found.push(page);
    }
    return found.sort(
      (a, b) => collator.compare(a.title, b.title) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0),
    );
  }

  /** Premier élément visible, dans l'ordre de l'arbre. */
  first(): PageRecord | undefined {
    return this.children(null)[0];
  }
}

export function readTree(doc: Y.Doc): TreeSnapshot {
  const raw = readRaw(doc);
  const parents = effectiveParents(raw);
  return new TreeSnapshot(raw.map((page) => ({ ...page, parent: parents.get(page.id) ?? null })));
}
