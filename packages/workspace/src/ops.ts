/**
 * Modifications de l'arborescence. Chacune tient dans une transaction Yjs : un seul
 * message de synchro, et les autres appareils ne voient jamais d'état intermédiaire.
 */
import { generateKeyBetween } from "fractional-indexing";
import { uuidv4 } from "lib0/random";
import * as Y from "yjs";
import {
  type KnownKind,
  MAX_DESCRIPTION,
  META,
  type PageEntry,
  type PageRecord,
  type PageWidth,
  pagesOf,
  SCHEMA_VERSION,
} from "./schema.ts";
import { cleanAliases, readTree, type TreeSnapshot } from "./tree.ts";

/** Clé d'ordre pour une insertion à la position `index` parmi `siblings` (déjà triées). */
export function orderAt(siblings: readonly PageRecord[], index: number): string {
  const at = Math.max(0, Math.min(index, siblings.length));
  const before = siblings[at - 1]?.order ?? null;
  // Des sœurs peuvent partager une clé (insertions simultanées) : on vise la suivante
  // strictement plus grande.
  let after: string | null = null;
  for (let i = at; i < siblings.length; i++) {
    const key = siblings[i]?.order ?? null;
    if (key !== null && (before === null || key > before)) {
      after = key;
      break;
    }
  }
  try {
    return generateKeyBetween(before, after);
  } catch {
    // Clé invalide écrite par un autre client : on se place après la plus grande valide.
    return generateKeyBetween(lastValidKey(siblings), null);
  }
}

function lastValidKey(siblings: readonly PageRecord[]): string | null {
  for (let i = siblings.length - 1; i >= 0; i--) {
    const key = siblings[i]?.order;
    if (key === undefined) continue;
    try {
      generateKeyBetween(key, null);
      return key;
    } catch {
      // clé illisible, on continue
    }
  }
  return null;
}

function entry(doc: Y.Doc, id: string): PageEntry {
  const page = pagesOf(doc).get(id);
  if (!(page instanceof Y.Map)) throw new Error(`page inconnue : ${id}`);
  return page;
}

export interface CreatePageOptions {
  /** `page` par défaut. */
  kind?: KnownKind;
  parent?: string | null;
  /** Position parmi les sœurs visibles ; à la fin par défaut. */
  index?: number;
  title?: string;
  icon?: string | null;
}

export function createPage(doc: Y.Doc, options: CreatePageOptions = {}): string {
  const tree = readTree(doc);
  const parent = options.parent ?? null;
  if (parent !== null && !tree.get(parent)) throw new Error(`parent inconnu : ${parent}`);
  const siblings = tree.children(parent);
  const id = uuidv4();
  doc.transact(() => {
    const meta = doc.getMap(META);
    if (((meta.get("schema") as number | undefined) ?? 0) < SCHEMA_VERSION) {
      meta.set("schema", SCHEMA_VERSION);
    }
    const page: PageEntry = new Y.Map();
    page.set("kind", options.kind ?? "page");
    page.set("parent", parent);
    page.set("order", orderAt(siblings, options.index ?? siblings.length));
    page.set("title", new Y.Text(options.title ?? ""));
    page.set("icon", options.icon ?? null);
    page.set("trashedAt", null);
    page.set("createdAt", Date.now());
    pagesOf(doc).set(id, page);
  });
  return id;
}

export function createFolder(doc: Y.Doc, options: Omit<CreatePageOptions, "kind"> = {}): string {
  return createPage(doc, { ...options, kind: "folder" });
}

export interface MoveTarget {
  parent: string | null;
  /** Position parmi les sœurs visibles de la destination, la page déplacée exclue. */
  index: number;
}

/** Déplace une page. Refuse (renvoie false) de la placer sous elle-même. */
export function movePage(doc: Y.Doc, id: string, target: MoveTarget): boolean {
  const tree = readTree(doc);
  if (!tree.get(id)) return false;
  if (target.parent !== null && (!tree.get(target.parent) || tree.isWithin(target.parent, id))) {
    return false;
  }
  const siblings = tree.children(target.parent).filter((page) => page.id !== id);
  const order = orderAt(siblings, target.index);
  doc.transact(() => {
    const page = entry(doc, id);
    if (page.get("parent") !== target.parent) page.set("parent", target.parent);
    page.set("order", order);
  });
  return true;
}

/** Locks a page (read-only for everyone) or unlocks it (#4). */
export function setLocked(doc: Y.Doc, id: string, locked: boolean): void {
  doc.transact(() => {
    const page = entry(doc, id);
    if (locked) page.set("locked", true);
    else if (page.has("locked")) page.delete("locked");
  });
}

/** Replaces the aliases of a page (#4): other titles, cleaned; none removes the key. */
export function setAliases(doc: Y.Doc, id: string, aliases: readonly string[]): void {
  const cleaned = cleanAliases(aliases);
  doc.transact(() => {
    const page = entry(doc, id);
    if (cleaned.length > 0) page.set("aliases", cleaned);
    else if (page.has("aliases")) page.delete("aliases");
  });
}

/**
 * Places several pages one after the other at `target`, whose index counts the visible
 * siblings without any of the moved pages. `move` does each move (by default `movePage`;
 * the app carries the values along) and returns false to skip a page. Returns the moved ids.
 */
export function movePages(
  doc: Y.Doc,
  ids: readonly string[],
  target: MoveTarget,
  move: (id: string, to: MoveTarget) => boolean = (id, to) => movePage(doc, id, to),
): string[] {
  const moving = new Set(ids);
  const others = readTree(doc)
    .children(target.parent)
    .filter((page) => !moving.has(page.id));
  // The page the batch follows (null: first among the siblings).
  let previous: string | null =
    target.index > 0 ? (others[target.index - 1]?.id ?? others.at(-1)?.id ?? null) : null;
  const moved: string[] = [];
  for (const id of ids) {
    const siblings = readTree(doc)
      .children(target.parent)
      .filter((page) => page.id !== id);
    const at = previous === null ? 0 : siblings.findIndex((page) => page.id === previous) + 1;
    if (!move(id, { parent: target.parent, index: at })) continue;
    moved.push(id);
    previous = id;
  }
  return moved;
}

export function trashPage(doc: Y.Doc, id: string, now = Date.now()): void {
  doc.transact(() => entry(doc, id).set("trashedAt", now));
}

/**
 * Sort une page de la corbeille, avec ses sous-pages. Si sa parente n'existe plus ou est
 * elle-même à la corbeille, la page revient à la racine, en dernier.
 */
export function restorePage(doc: Y.Doc, id: string): void {
  const tree = readTree(doc);
  const record = tree.get(id);
  if (!record) return;
  const parentGone = record.parent === null ? false : tree.isInTrash(record.parent);
  const rawParent = entry(doc, id).get("parent");
  const orphan = typeof rawParent === "string" && record.parent === null;
  doc.transact(() => {
    const page = entry(doc, id);
    page.set("trashedAt", null);
    if (parentGone || orphan) {
      page.set("parent", null);
      page.set("order", orderAt(tree.children(null), Number.POSITIVE_INFINITY));
    }
  });
}

/** Supprime définitivement une page et ses sous-pages de l'arborescence. */
export function purgePage(doc: Y.Doc, id: string): string[] {
  const removed = readTree(doc).subtree(id);
  doc.transact(() => {
    const pages = pagesOf(doc);
    for (const pageId of removed) pages.delete(pageId);
  });
  return removed;
}

export function emptyTrash(doc: Y.Doc): string[] {
  const tree = readTree(doc);
  const removed = tree.trash.flatMap((page) => tree.subtree(page.id));
  doc.transact(() => {
    const pages = pagesOf(doc);
    for (const pageId of removed) pages.delete(pageId);
  });
  return removed;
}

export function setIcon(doc: Y.Doc, id: string, icon: string | null): void {
  doc.transact(() => entry(doc, id).set("icon", icon));
}

/** Short text under the title (empty removes it). */
export function setDescription(doc: Y.Doc, id: string, text: string): void {
  const cleaned = text.slice(0, MAX_DESCRIPTION);
  doc.transact(() => {
    const page = entry(doc, id);
    if (cleaned.trim() === "") page.delete("description");
    else page.set("description", cleaned);
  });
}

/** Largeur d'affichage. `narrow`, la valeur par défaut, retire la clé. */
export function setPageWidth(doc: Y.Doc, id: string, width: PageWidth): void {
  doc.transact(() => {
    const page = entry(doc, id);
    if (width === "narrow") page.delete("width");
    else page.set("width", width);
  });
}

/** Le `Y.Text` du titre, à lier à un champ de saisie. */
export function titleText(doc: Y.Doc, id: string): Y.Text | null {
  const title = pagesOf(doc).get(id)?.get("title");
  return title instanceof Y.Text ? title : null;
}

function isHighSurrogate(code: number): boolean {
  return code >= 0xd800 && code <= 0xdbff;
}

/**
 * Remplace le contenu d'un `Y.Text` par `next` en ne touchant que la partie modifiée :
 * deux personnes qui éditent le même titre à des endroits différents voient leurs
 * modifications fusionnées.
 */
export function replaceText(text: Y.Text, next: string): void {
  const prev = text.toString();
  if (prev === next) return;
  let start = 0;
  const max = Math.min(prev.length, next.length);
  while (start < max && prev[start] === next[start]) start++;
  // Ne jamais couper un caractère codé sur deux unités UTF-16 (émoji).
  if (start > 0 && isHighSurrogate(prev.charCodeAt(start - 1))) start--;
  let endPrev = prev.length;
  let endNext = next.length;
  while (endPrev > start && endNext > start && prev[endPrev - 1] === next[endNext - 1]) {
    endPrev--;
    endNext--;
  }
  if (endPrev < prev.length && isHighSurrogate(prev.charCodeAt(endPrev - 1))) {
    endPrev++;
    endNext++;
  }
  const apply = () => {
    if (endPrev > start) text.delete(start, endPrev - start);
    if (endNext > start) text.insert(start, next.slice(start, endNext));
  };
  if (text.doc) text.doc.transact(apply);
  else apply();
}

export type { TreeSnapshot };
