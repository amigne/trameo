/**
 * Templates (ADR 0017, slice 3; #19). A template is a page entry with `template: true`: it
 * is edited like any page but kept out of the tree. A page created from it gets a copy of
 * its properties (values, or `null` while empty), tags, icon, cover, width and description;
 * its content is copied by the application (`copyContent` there), since it lives in
 * another document. Applying a template to an existing page merges: what the page already
 * has stays.
 *
 * A folder can name the template of the pages created in it (`defaultTemplate`).
 */
import * as Y from "yjs";
import { COVER } from "./covers.ts";
import { type CreatePageOptions, createPage } from "./ops.ts";
import { PROP_PREFIX } from "./properties.ts";
import { DEFAULT_TEMPLATE, type PageEntry, pagesOf, TAG_PREFIX, TEMPLATE } from "./schema.ts";

function entryOf(doc: Y.Doc, id: string): PageEntry {
  const entry = pagesOf(doc).get(id);
  if (!(entry instanceof Y.Map)) throw new Error(`unknown page: ${id}`);
  return entry;
}

/** A plain copy of a JSON value (arrays and objects are stored as one atomic value). */
function copy(value: unknown): unknown {
  return value !== null && typeof value === "object" ? structuredClone(value) : value;
}

/**
 * Copies the attributes of `fromId` onto `toId`. With `merge`, nothing the target already
 * has is replaced: missing properties are added, tags joined, icon, cover, width and
 * description only set when the target has none.
 */
export function copyTemplateAttributes(
  doc: Y.Doc,
  fromId: string,
  toId: string,
  merge = false,
): void {
  const from = entryOf(doc, fromId);
  const to = entryOf(doc, toId);
  doc.transact(() => {
    for (const [key, value] of from.entries()) {
      if (key.startsWith(PROP_PREFIX)) {
        if (merge && to.has(key)) continue;
        to.set(key, copy(value ?? null));
      } else if (key.startsWith(TAG_PREFIX)) {
        if (value === true) to.set(key, true);
      }
    }
    for (const key of ["icon", COVER, "width", "description"]) {
      const value = from.get(key);
      if (value === undefined || value === null || value === "") continue;
      const current = to.get(key);
      if (merge && current !== undefined && current !== null && current !== "") continue;
      to.set(key, copy(value));
    }
  });
}

/** A new, empty template. */
export function createTemplate(doc: Y.Doc, title = ""): string {
  const id = createPage(doc, { title });
  doc.transact(() => entryOf(doc, id).set(TEMPLATE, true));
  return id;
}

/**
 * A template made from a page: its title and attributes (the application copies the
 * content).
 */
export function templateFromPage(doc: Y.Doc, pageId: string, title: string): string {
  const id = createTemplate(doc, title);
  copyTemplateAttributes(doc, pageId, id);
  return id;
}

/** A page created from a template, attributes copied (the content is copied apart). */
export function createFromTemplate(
  doc: Y.Doc,
  templateId: string,
  options: Omit<CreatePageOptions, "kind"> = {},
): string {
  const id = createPage(doc, options);
  copyTemplateAttributes(doc, templateId, id);
  return id;
}

/** Sets (or removes, with null) the template of the pages created in a folder. */
export function setDefaultTemplate(doc: Y.Doc, folderId: string, templateId: string | null) {
  const entry = entryOf(doc, folderId);
  doc.transact(() => {
    if (templateId === null) entry.delete(DEFAULT_TEMPLATE);
    else entry.set(DEFAULT_TEMPLATE, templateId);
  });
}

/** True when a content document has nothing in it (a new page). */
export function isContentEmpty(content: Y.Doc, field = "content"): boolean {
  const fragment = content.getXmlFragment(field);
  if (fragment.length === 0) return true;
  if (fragment.length > 1) return false;
  const only = fragment.get(0);
  return only instanceof Y.XmlElement && only.length === 0;
}
