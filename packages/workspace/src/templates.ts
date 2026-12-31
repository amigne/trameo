/**
 * Templates (ADR 0017, slice 3; #19). A template is a page entry with `template: true`: it
 * is edited like any page but kept out of the tree. A page created from it gets a copy of
 * its properties (values, or `null` while empty), tags, icon, cover, width and description;
 * its content is copied by the application (`copyContent` there), since it lives in
 * another document. Applying a template to an existing page merges: what the page already
 * has stays.
 *
 * A folder can name the template of the pages created in it (`defaultTemplate`).
 *
 * A template can name a parent template (`templateParent`, #32): it inherits the parent's
 * properties and attributes (its own win), and its `{{PARENT}}` paragraph takes the
 * parent's content (`template-content.ts`). Resolved when a page is made from it.
 */
import * as Y from "yjs";
import { COVER } from "./covers.ts";
import { type CreatePageOptions, createPage, workspacePageWidth } from "./ops.ts";
import { PROP_PREFIX } from "./properties.ts";
import { copyPropertyOrder, hasProperties } from "./property-order.ts";
import { CONTENT_TEMPLATE } from "./row-template.ts";
import {
  DEFAULT_TEMPLATE,
  type PageEntry,
  pagesOf,
  TAG_PREFIX,
  TEMPLATE,
  TEMPLATE_PARENT,
} from "./schema.ts";
import type { TreeSnapshot } from "./tree.ts";
import { readTree } from "./tree.ts";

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
 * description only set when the target has none; its properties stay in their order.
 */
export function copyTemplateAttributes(
  doc: Y.Doc,
  fromId: string,
  toId: string,
  merge = false,
  props = true,
): void {
  const from = entryOf(doc, fromId);
  const to = entryOf(doc, toId);
  doc.transact(() => {
    for (const [key, value] of from.entries()) {
      if (key.startsWith(PROP_PREFIX)) {
        if (!props) continue;
        if (merge && to.has(key)) continue;
        to.set(key, copy(value ?? null));
      } else if (key.startsWith(TAG_PREFIX)) {
        if (value === true) to.set(key, true);
      }
    }
    if (props && !merge) copyPropertyOrder(from, to);
    for (const key of ["icon", COVER, "width", "description"]) {
      const value = from.get(key);
      if (value === undefined || value === null || value === "") continue;
      const current = to.get(key);
      if (merge && current !== undefined && current !== null && current !== "") continue;
      to.set(key, copy(value));
    }
  });
}

/**
 * The template and its ancestors, from the top one down to it. Stops at a trashed or
 * missing parent, or at a cycle.
 */
export function templateChain(tree: TreeSnapshot, templateId: string): string[] {
  const chain: string[] = [];
  const seen = new Set<string>();
  for (
    let id: string | null = templateId;
    id !== null && !seen.has(id) && chain.length < MAX_TEMPLATE_DEPTH;
  ) {
    const record = tree.get(id);
    if (!record?.isTemplate || tree.isInTrash(id)) break;
    seen.add(id);
    chain.unshift(id);
    id = record.templateParent;
  }
  return chain;
}

/**
 * Templates a chain goes through at most, the template included (#525): beyond, its
 * farthest ancestors are left out. Same bound on the server (`TEMPLATE_DEPTH`).
 */
export const MAX_TEMPLATE_DEPTH = 64;

/**
 * Sets (or removes, with null) the parent of a template; refuses a cycle, and a chain
 * deeper than `MAX_TEMPLATE_DEPTH`.
 */
export function setTemplateParent(
  doc: Y.Doc,
  tree: TreeSnapshot,
  templateId: string,
  parentId: string | null,
): boolean {
  if (parentId !== null) {
    const above = templateChain(tree, parentId);
    if (above.includes(templateId) || above.length >= MAX_TEMPLATE_DEPTH) return false;
  }
  const entry = entryOf(doc, templateId);
  doc.transact(() => {
    if (parentId === null) entry.delete(TEMPLATE_PARENT);
    else entry.set(TEMPLATE_PARENT, parentId);
  });
  return true;
}

/**
 * Copies the attributes of a template and of its ancestors onto a page. A new page takes
 * them from the top down (a child's own values win); applied to a page (`merge`), from the
 * template up, filling what is still missing. A width that the page got from the setting
 * of the workspace was not chosen: the template's replaces it (#1039). The order of the properties (#396) goes to
 * a page that had none: applying a template never moves those already there.
 */
export function copyTemplateChain(
  doc: Y.Doc,
  tree: TreeSnapshot,
  templateId: string,
  toId: string,
  merge = false,
): void {
  const chain = templateChain(tree, templateId);
  const order = merge ? [...chain].reverse() : chain;
  const to = entryOf(doc, toId);
  const bare = !hasProperties(to);
  doc.transact(() => {
    const width = to.get("width");
    const given = merge && width !== "narrow" && width === workspacePageWidth(doc);
    if (given) to.delete("width");
    for (const id of order) copyTemplateAttributes(doc, id, toId, merge);
    if (given && !to.has("width")) to.set("width", width);
    if (merge && bare) order.some((id) => copyPropertyOrder(entryOf(doc, id), to));
  });
}

/** A new, empty template. It has no width of its own until one is chosen (#1039). */
export function createTemplate(doc: Y.Doc, title = ""): string {
  const id = createPage(doc, { title, width: "narrow" });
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
  copyTemplateChain(doc, readTree(doc), templateId, id);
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

/** Sets (or removes, with null) the template shown in the rows of a database (#347). */
export function setContentTemplate(doc: Y.Doc, databaseId: string, templateId: string | null) {
  const entry = entryOf(doc, databaseId);
  doc.transact(() => {
    if (templateId === null) entry.delete(CONTENT_TEMPLATE);
    else entry.set(CONTENT_TEMPLATE, templateId);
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
