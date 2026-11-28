/**
 * Lecture de l'arborescence : un instantané immuable, recalculé à chaque changement.
 */
import * as Y from "yjs";
import { PAGE_ID_PATTERN, type PageRecord, pagesOf } from "./schema.ts";

interface RawPage {
  id: string;
  parent: string | null;
  order: string;
  title: string;
  icon: string | null;
  trashedAt: number | null;
  createdAt: number;
}

function readRaw(doc: Y.Doc): RawPage[] {
  const raw: RawPage[] = [];
  pagesOf(doc).forEach((entry, id) => {
    if (!PAGE_ID_PATTERN.test(id) || !(entry instanceof Y.Map)) return;
    const parent = entry.get("parent");
    const order = entry.get("order");
    const title = entry.get("title");
    const icon = entry.get("icon");
    const trashedAt = entry.get("trashedAt");
    const createdAt = entry.get("createdAt");
    raw.push({
      id,
      parent: typeof parent === "string" && PAGE_ID_PATTERN.test(parent) ? parent : null,
      order: typeof order === "string" ? order : "",
      title: title instanceof Y.Text ? title.toString() : "",
      icon: typeof icon === "string" ? icon : null,
      trashedAt: typeof trashedAt === "number" ? trashedAt : null,
      createdAt: typeof createdAt === "number" ? createdAt : 0,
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

export class TreeSnapshot {
  readonly pages: ReadonlyMap<string, PageRecord>;
  readonly #children = new Map<string | null, PageRecord[]>();
  readonly #inTrash = new Set<string>();
  readonly trash: readonly PageRecord[];

  constructor(records: PageRecord[]) {
    this.pages = new Map(records.map((r) => [r.id, r]));
    for (const record of records) {
      if (this.#trashedOrUnderTrash(record)) this.#inTrash.add(record.id);
    }
    const trash: PageRecord[] = [];
    for (const record of records) {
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

  /** Première page visible, dans l'ordre de l'arbre. */
  first(): PageRecord | undefined {
    return this.children(null)[0];
  }
}

export function readTree(doc: Y.Doc): TreeSnapshot {
  const raw = readRaw(doc);
  const parents = effectiveParents(raw);
  return new TreeSnapshot(raw.map((page) => ({ ...page, parent: parents.get(page.id) ?? null })));
}
