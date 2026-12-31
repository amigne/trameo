/**
 * Changes of the tree. Each fits in a Yjs transaction: a single sync message, and the
 * other devices never see an intermediate state.
 */
import { generateKeyBetween } from "fractional-indexing";
import { uuidv4 } from "lib0/random";
import * as Y from "yjs";
import {
  AI_ACCESS,
  type AiAccess,
  type KnownKind,
  MAX_DESCRIPTION,
  META,
  type PageEntry,
  type PageRecord,
  type PageWidth,
  pagesOf,
  SCHEMA_VERSION,
} from "./schema.ts";
import { cleanAliases, compareSiblings, readTree, type TreeSnapshot } from "./tree.ts";

/** Order key for an insertion at position `index` among `siblings` (already sorted). */
export function orderAt(siblings: readonly PageRecord[], index: number): string {
  const at = Math.max(0, Math.min(index, siblings.length));
  const before = siblings[at - 1]?.order ?? null;
  // Siblings may share a key (simultaneous insertions): target the next one strictly
  // greater.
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
    // Invalid key written by another client: go after the greatest valid one.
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
      // unreadable key, go on
    }
  }
  return null;
}

function entry(doc: Y.Doc, id: string): PageEntry {
  const page = pagesOf(doc).get(id);
  if (!(page instanceof Y.Map)) throw new Error(`unknown page: ${id}`);
  return page;
}

export interface CreatePageOptions {
  /** `page` by default. */
  kind?: KnownKind;
  parent?: string | null;
  /** Position among the visible siblings; at the end by default. */
  index?: number;
  title?: string;
  icon?: string | null;
  /** Width of a page; by default, the one of the workspace (`setWorkspacePageWidth`). */
  width?: PageWidth | undefined;
}

// Width given to the new pages of a root document (#1039): a setting of the workspace,
// kept by the server, that the application gives once it knows it.
const pageWidths = new WeakMap<Y.Doc, PageWidth>();

export function setWorkspacePageWidth(doc: Y.Doc, width: PageWidth): void {
  pageWidths.set(doc, width);
}

export function workspacePageWidth(doc: Y.Doc): PageWidth {
  return pageWidths.get(doc) ?? "narrow";
}

/** `tree`: a snapshot of `doc` read just before, to spare reading it again (#552). */
export function createPage(
  doc: Y.Doc,
  options: CreatePageOptions = {},
  tree: TreeSnapshot = readTree(doc),
): string {
  const parent = options.parent ?? null;
  if (parent !== null && !tree.get(parent)) throw new Error(`unknown parent: ${parent}`);
  const siblings = tree.children(parent);
  return addPage(doc, options, orderAt(siblings, options.index ?? siblings.length));
}

/** Writes a new page at `order`, under a parent known to exist. */
export function addPage(
  doc: Y.Doc,
  options: Omit<CreatePageOptions, "index">,
  order: string,
): string {
  const id = uuidv4();
  doc.transact(() => {
    const meta = doc.getMap(META);
    if (((meta.get("schema") as number | undefined) ?? 0) < SCHEMA_VERSION) {
      meta.set("schema", SCHEMA_VERSION);
    }
    const page: PageEntry = new Y.Map();
    page.set("kind", options.kind ?? "page");
    page.set("parent", options.parent ?? null);
    page.set("order", order);
    page.set("title", new Y.Text(options.title ?? ""));
    page.set("icon", options.icon ?? null);
    page.set("trashedAt", null);
    page.set("createdAt", Date.now());
    // Databases and folders keep their own default.
    if ((options.kind ?? "page") === "page") {
      const width = options.width ?? workspacePageWidth(doc);
      if (width !== "narrow") page.set("width", width);
    }
    pagesOf(doc).set(id, page);
  });
  return id;
}

export function createFolder(doc: Y.Doc, options: Omit<CreatePageOptions, "kind"> = {}): string {
  return createPage(doc, { ...options, kind: "folder" });
}

export interface MoveTarget {
  parent: string | null;
  /** Position among the visible siblings of the destination, the moved page excluded. */
  index: number;
}

/**
 * Moves a page. Refuses (returns false) to put it under itself. `tree`: a snapshot of `doc`
 * read just before, to spare reading it again (#552).
 */
export function movePage(
  doc: Y.Doc,
  id: string,
  target: MoveTarget,
  tree: TreeSnapshot = readTree(doc),
): boolean {
  return placePage(doc, tree, id, target, tree.children(target.parent));
}

/** `movePage` with the visible siblings at the destination given (`id` among them or not). */
function placePage(
  doc: Y.Doc,
  tree: TreeSnapshot,
  id: string,
  target: MoveTarget,
  current: readonly PageRecord[],
): boolean {
  if (!tree.get(id)) return false;
  if (target.parent !== null && (!tree.get(target.parent) || tree.isWithin(target.parent, id))) {
    return false;
  }
  const siblings = current.filter((page) => page.id !== id);
  const order = orderAt(siblings, target.index);
  doc.transact(() => {
    const page = entry(doc, id);
    if (page.get("parent") !== target.parent) page.set("parent", target.parent);
    page.set("order", order);
  });
  return true;
}

/** Sets who may read an item with AI (#112); "all" removes its own setting. */
export function setAiAccess(doc: Y.Doc, id: string, level: AiAccess): void {
  doc.transact(() => {
    const page = entry(doc, id);
    if (level === "all") {
      if (page.has(AI_ACCESS)) page.delete(AI_ACCESS);
    } else page.set(AI_ACCESS, level);
  });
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
  move?: (id: string, to: MoveTarget) => boolean,
): string[] {
  // The tree is read once (#552): the siblings at the destination are kept up to date as
  // the pages arrive. Moves change no other parent, so the snapshot answers the rest.
  const tree = readTree(doc);
  const moving = new Set(ids);
  const visible = (id: string) =>
    (target.parent === null || !tree.isInTrash(target.parent)) &&
    !tree.isInTrash(id) &&
    !tree.get(id)?.isTemplate &&
    !(
      target.parent === null &&
      ((tree.get(id)?.scratchpad ?? null) !== null || (tree.get(id)?.saved ?? null) !== null)
    );
  let siblings: PageRecord[] = [...tree.children(target.parent)];
  const others = siblings.filter((page) => !moving.has(page.id));
  // The page the batch follows (null: first among the siblings).
  let previous: string | null =
    target.index > 0 ? (others[target.index - 1]?.id ?? others.at(-1)?.id ?? null) : null;
  const moved: string[] = [];
  for (const id of ids) {
    const without = siblings.filter((page) => page.id !== id);
    const at = previous === null ? 0 : without.findIndex((page) => page.id === previous) + 1;
    const to = { parent: target.parent, index: at };
    if (!(move ? move(id, to) : placePage(doc, tree, id, to, without))) continue;
    moved.push(id);
    previous = id;
    const record = tree.get(id);
    const order = pagesOf(doc).get(id)?.get("order");
    if (record && typeof order === "string" && visible(id)) {
      siblings = [...without, { ...record, parent: target.parent, order }].sort(compareSiblings);
    } else {
      siblings = without;
    }
  }
  return moved;
}

export function trashPage(doc: Y.Doc, id: string, now = Date.now()): void {
  doc.transact(() => {
    const page = entry(doc, id);
    page.set("trashedAt", now);
    // A mark of an earlier deletion (#460) does not apply to this one.
    if (page.has("eraseAt")) page.delete("eraseAt");
  });
}

/**
 * Takes a page out of the trash, with its subpages. If its parent no longer exists or is
 * itself in the trash, the page comes back to the root, last.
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
    if (page.has("eraseAt")) page.delete("eraseAt");
    if (parentGone || orphan) {
      // Back to the root, it loses the ancestors that restricted its AI access, so keep
      // the access it had by baking the effective level into its own setting (#746).
      const kept = tree.aiAccess(id);
      if (kept !== "all") page.set(AI_ACCESS, kept);
      page.set("parent", null);
      page.set("order", orderAt(tree.children(null), Number.POSITIVE_INFINITY));
    }
  });
}

/** Deletes a page and its subpages from the tree for good. */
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
  const removed = [...new Set(tree.trash.flatMap((page) => tree.subtree(page.id)))];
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

/**
 * Display width of a page or a database. `null`: none chosen, so a template leaves the
 * width of its pages to the settings (#1039). A chosen width is always written: `narrow`
 * on a template is not the same as no choice.
 */
export function setPageWidth(doc: Y.Doc, id: string, width: PageWidth | null): void {
  doc.transact(() => {
    const page = entry(doc, id);
    if (width === null) page.delete("width");
    else page.set("width", width);
  });
}

/** The title's `Y.Text`, to bind to an input field. */
export function titleText(doc: Y.Doc, id: string): Y.Text | null {
  const title = pagesOf(doc).get(id)?.get("title");
  return title instanceof Y.Text ? title : null;
}

function isHighSurrogate(code: number): boolean {
  return code >= 0xd800 && code <= 0xdbff;
}

/**
 * Replaces the content of a `Y.Text` with `next` touching only the changed part: two
 * people editing the same title at different places see their changes merged.
 */
export function replaceText(text: Y.Text, next: string): void {
  const prev = text.toString();
  if (prev === next) return;
  let start = 0;
  const max = Math.min(prev.length, next.length);
  while (start < max && prev[start] === next[start]) start++;
  // Never cut a character encoded on two UTF-16 units (emoji).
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
