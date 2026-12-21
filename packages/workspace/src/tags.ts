/**
 * Tags of a workspace: reading and changes.
 *
 * Two offline devices may each create a tag of the same name. Rather than keeping two
 * namesake tags, reading merges them: the tag with the smallest id wins, and the pages
 * carrying the other one are attached to it. Same rule as `read_tags` on the server.
 */
import { collator } from "@trameo/i18n";
import { uuidv4 } from "lib0/random";
import * as Y from "yjs";
import {
  MAX_TAG_NAME,
  META,
  PAGE_ID_PATTERN,
  type PageEntry,
  pagesOf,
  SCHEMA_VERSION,
  TAG_COLORS,
  TAG_PREFIX,
  type TagColor,
  type TagEntry,
  type TagRecord,
  tagsOf,
} from "./schema.ts";
import { timeOf } from "./time.ts";

/** Name as stored: extra spaces removed, truncated. */
export function cleanTagName(name: string): string {
  return name.normalize("NFC").replace(/\s+/g, " ").trim().slice(0, MAX_TAG_NAME);
}

/** Comparison key: two names with the same key refer to the same tag. */
export function tagKey(name: string): string {
  return cleanTagName(name).toLowerCase();
}

function isColor(value: unknown): value is TagColor {
  return typeof value === "string" && (TAG_COLORS as readonly string[]).includes(value);
}

const byName = () => collator({ sensitivity: "base", numeric: true });

export class TagSnapshot {
  /** Shown tags (one per name), sorted by name. */
  readonly tags: readonly TagRecord[];
  readonly #byId = new Map<string, TagRecord>();
  /** Raw id → id of the tag that wins. */
  readonly #canonical = new Map<string, string>();
  readonly #aliases = new Map<string, Set<string>>();

  constructor(raw: TagRecord[]) {
    const byKey = new Map<string, TagRecord>();
    for (const tag of [...raw].sort((a, b) => (a.id < b.id ? -1 : 1))) {
      const key = tagKey(tag.name);
      const kept = byKey.get(key);
      if (kept) {
        this.#canonical.set(tag.id, kept.id);
        this.#aliases.get(kept.id)?.add(tag.id);
        continue;
      }
      byKey.set(key, tag);
      this.#byId.set(tag.id, tag);
      this.#canonical.set(tag.id, tag.id);
      this.#aliases.set(tag.id, new Set([tag.id]));
    }
    this.tags = [...byKey.values()].sort(
      (a, b) => byName().compare(a.name, b.name) || (a.id < b.id ? -1 : 1),
    );
  }

  get(id: string): TagRecord | undefined {
    const canonical = this.#canonical.get(id);
    return canonical === undefined ? undefined : this.#byId.get(canonical);
  }

  byName(name: string): TagRecord | undefined {
    const key = tagKey(name);
    return this.tags.find((tag) => tagKey(tag.name) === key);
  }

  /** Tags of a page, without duplicates or deleted tags, sorted by name. */
  resolve(ids: readonly string[]): TagRecord[] {
    const seen = new Set<string>();
    const found: TagRecord[] = [];
    for (const id of ids) {
      const tag = this.get(id);
      if (tag && !seen.has(tag.id)) {
        seen.add(tag.id);
        found.push(tag);
      }
    }
    return found.sort((a, b) => byName().compare(a.name, b.name));
  }

  /** All the raw ids merged into this tag (itself included). */
  aliases(id: string): ReadonlySet<string> {
    const canonical = this.#canonical.get(id);
    return (canonical === undefined ? undefined : this.#aliases.get(canonical)) ?? new Set();
  }
}

export function readTags(doc: Y.Doc): TagSnapshot {
  const raw: TagRecord[] = [];
  tagsOf(doc).forEach((entry, id) => {
    if (!PAGE_ID_PATTERN.test(id) || !(entry instanceof Y.Map)) return;
    const name = entry.get("name");
    const color = entry.get("color");
    const createdAt = entry.get("createdAt");
    const cleaned = typeof name === "string" ? cleanTagName(name) : "";
    if (!cleaned) return;
    raw.push({
      id,
      name: cleaned,
      color: isColor(color) ? color : "gray",
      createdAt: timeOf(createdAt) ?? 0,
    });
  });
  return new TagSnapshot(raw);
}

function pageEntry(doc: Y.Doc, pageId: string): PageEntry {
  const page = pagesOf(doc).get(pageId);
  if (!(page instanceof Y.Map)) throw new Error(`page inconnue : ${pageId}`);
  return page;
}

/** Color offered for a new tag: the least used, in the palette's order. */
function nextColor(tags: TagSnapshot): TagColor {
  const used = new Map<TagColor, number>();
  for (const tag of tags.tags) used.set(tag.color, (used.get(tag.color) ?? 0) + 1);
  const palette = TAG_COLORS.filter((color) => color !== "gray");
  let best: TagColor = palette[0] ?? "blue";
  for (const color of palette) {
    if ((used.get(color) ?? 0) < (used.get(best) ?? 0)) best = color;
  }
  return best;
}

/**
 * Creates a tag, or returns the one that already has this name. Throws if the name is empty.
 */
export function createTag(doc: Y.Doc, name: string, color?: TagColor): string {
  const cleaned = cleanTagName(name);
  if (!cleaned) throw new Error("empty tag name");
  const tags = readTags(doc);
  const existing = tags.byName(cleaned);
  if (existing) return existing.id;
  const id = uuidv4();
  doc.transact(() => {
    const meta = doc.getMap(META);
    if (((meta.get("schema") as number | undefined) ?? 0) < SCHEMA_VERSION) {
      meta.set("schema", SCHEMA_VERSION);
    }
    const tag: TagEntry = new Y.Map();
    tag.set("name", cleaned);
    tag.set("color", color ?? nextColor(tags));
    tag.set("createdAt", Date.now());
    tagsOf(doc).set(id, tag);
  });
  return id;
}

export type RenameResult = "renamed" | "unchanged" | "empty" | "taken";

/** Renames a tag. Refuses an empty name or one already carried by another tag. */
export function renameTag(doc: Y.Doc, tagId: string, name: string): RenameResult {
  const cleaned = cleanTagName(name);
  if (!cleaned) return "empty";
  const tags = readTags(doc);
  const tag = tags.get(tagId);
  if (!tag) return "unchanged";
  const other = tags.byName(cleaned);
  if (other && other.id !== tag.id) return "taken";
  if (tag.name === cleaned) return "unchanged";
  doc.transact(() => {
    for (const id of tags.aliases(tag.id)) {
      const entry = tagsOf(doc).get(id);
      if (entry instanceof Y.Map) entry.set("name", cleaned);
    }
  });
  return "renamed";
}

export function setTagColor(doc: Y.Doc, tagId: string, color: TagColor): void {
  const tags = readTags(doc);
  doc.transact(() => {
    for (const id of tags.aliases(tagId)) {
      const entry = tagsOf(doc).get(id);
      if (entry instanceof Y.Map) entry.set("color", color);
    }
  });
}

/** Deletes a tag and removes it from all pages. */
export function deleteTag(doc: Y.Doc, tagId: string): void {
  const ids = readTags(doc).aliases(tagId);
  if (ids.size === 0) return;
  doc.transact(() => {
    for (const id of ids) tagsOf(doc).delete(id);
    pagesOf(doc).forEach((entry) => {
      if (!(entry instanceof Y.Map)) return;
      for (const id of ids) {
        if (entry.has(TAG_PREFIX + id)) entry.delete(TAG_PREFIX + id);
      }
    });
  });
}

export function addTag(doc: Y.Doc, pageId: string, tagId: string): void {
  doc.transact(() => pageEntry(doc, pageId).set(TAG_PREFIX + tagId, true));
}

/** Removes a tag from a page, including under its merged ids. */
export function removeTag(doc: Y.Doc, pageId: string, tagId: string): void {
  const ids = readTags(doc).aliases(tagId);
  doc.transact(() => {
    const entry = pageEntry(doc, pageId);
    for (const id of ids.size ? ids : [tagId]) {
      if (entry.has(TAG_PREFIX + id)) entry.delete(TAG_PREFIX + id);
    }
  });
}

/** Adds the tag if the page lacks it, removes it otherwise. */
export function toggleTag(doc: Y.Doc, pageId: string, tagId: string, tagIds: readonly string[]) {
  const aliases = readTags(doc).aliases(tagId);
  if (tagIds.some((id) => aliases.has(id))) removeTag(doc, pageId, tagId);
  else addTag(doc, pageId, tagId);
}
