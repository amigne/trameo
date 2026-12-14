/**
 * Block migrations between module versions (#227, ADR 0049).
 *
 * A block whose module declares migrations carries the version of its shape in the
 * `blockVersion` attribute; a block without it is version 1. `migrations[n]` turns the
 * attributes of a version n block into those of version n+1; a version without a step
 * changed nothing stored. Steps only change attributes, so that two devices migrating the
 * same block at once write the same values. The server applies the same steps
 * (`trameo.blocks.migrations`) to exports and search, on the shared cases of
 * `fixtures/blocks`.
 *
 * In the editor, blocks are migrated in the Yjs document: when the page opens, then when a
 * block written by an older device arrives. A block newer than the installed module stays
 * as it is, behind a notice, and cannot be edited here.
 */
import { Extension } from "@tiptap/core";
import type { Node as PMNode } from "@tiptap/pm/model";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";
import { ySyncPluginKey } from "@tiptap/y-tiptap";
import * as Y from "yjs";
import type { BlockDefinition, BlockNode, MarkNode } from "./contract.ts";
import { t } from "./i18n.ts";

export const VERSION_ATTR = "blockVersion";

type Attrs = Readonly<Record<string, unknown>>;

/** A block type's current version and its steps. */
export interface Versioned {
  readonly version: number;
  readonly migrations: Readonly<Record<number, (node: BlockNode) => Attrs>>;
}

/** The version a block was written with (1 when it says none). */
export function storedVersion(attrs: Attrs | undefined): number {
  const value = attrs?.[VERSION_ATTR];
  return typeof value === "number" && Number.isInteger(value) && value >= 1 ? value : 1;
}

/** Why a block's version and steps do not hold together. */
export function migrationProblem(block: BlockDefinition): string | null {
  if (!Number.isInteger(block.version) || block.version < 1) return "has no valid version";
  const wrong = Object.keys(block.migrations ?? {})
    .map(Number)
    .filter((n) => !(Number.isInteger(n) && n >= 1 && n < block.version))
    .sort((a, b) => a - b);
  if (wrong.length) {
    return `has a migration from version ${wrong[0]}, outside 1 to ${block.version - 1}`;
  }
  return null;
}

/** The attributes at the current version, or null when nothing changes. */
export function migratedAttrs(node: BlockNode, versioned: Versioned): Attrs | null {
  const current = storedVersion(node.attrs);
  let attrs: Attrs = { ...node.attrs };
  let changed = false;
  for (let n = current; n < versioned.version; n++) {
    const step = versioned.migrations[n];
    if (!step) continue;
    attrs = { ...step({ ...node, attrs }) };
    changed = true;
  }
  return changed ? { ...attrs, [VERSION_ATTR]: versioned.version } : null;
}

/** A document or block with every block brought to its module's version. */
export function migrateTree(node: BlockNode, versions: ReadonlyMap<string, Versioned>): BlockNode {
  const versioned = versions.get(node.type);
  const attrs = versioned ? migratedAttrs(node, versioned) : null;
  const content = node.content?.map((child) => migrateTree(child, versions));
  const same = !content || content.every((child, i) => child === node.content?.[i]);
  if (!attrs && same) return node;
  return { ...node, ...(attrs ? { attrs } : {}), ...(content ? { content } : {}) };
}

/** y-prosemirror sometimes suffixes a mark's name (`comment--a1b2`) for overlaps. */
function markName(attribute: string): string {
  return attribute.split("--")[0] as string;
}

/** The JSON of a Yjs element, as the editor would read it. */
export function elementJSON(element: Y.XmlElement): BlockNode {
  const content: BlockNode[] = [];
  for (const child of element.toArray()) {
    if (child instanceof Y.XmlElement) content.push(elementJSON(child));
    else if (child instanceof Y.XmlText) {
      for (const op of child.toDelta() as {
        insert: unknown;
        attributes?: Record<string, Attrs>;
      }[]) {
        if (typeof op.insert !== "string") continue;
        const marks: MarkNode[] = Object.entries(op.attributes ?? {}).map(([name, attrs]) => ({
          type: markName(name),
          ...(attrs && Object.keys(attrs).length ? { attrs } : {}),
        }));
        content.push({ type: "text", text: op.insert, ...(marks.length ? { marks } : {}) });
      }
    }
  }
  return {
    type: element.nodeName,
    attrs: element.getAttributes() as Attrs,
    ...(content.length ? { content } : {}),
  };
}

function sameValue(a: unknown, b: unknown): boolean {
  return a === b || JSON.stringify(a) === JSON.stringify(b);
}

/**
 * Brings the blocks of a page's Yjs content to the installed modules' versions, in one
 * transaction. Returns the number of blocks migrated.
 */
export function migrateFragment(
  fragment: Y.XmlFragment,
  versions: ReadonlyMap<string, Versioned>,
): number {
  if (versions.size === 0) return 0;
  const pending: [Y.XmlElement, Attrs][] = [];
  const walk = (type: Y.XmlFragment | Y.XmlElement) => {
    for (const child of type.toArray()) {
      if (!(child instanceof Y.XmlElement)) continue;
      const versioned = versions.get(child.nodeName);
      if (versioned && storedVersion(child.getAttributes() as Attrs) < versioned.version) {
        const attrs = migratedAttrs(elementJSON(child), versioned);
        if (attrs) pending.push([child, attrs]);
      }
      walk(child);
    }
  };
  walk(fragment);
  if (pending.length === 0) return 0;
  const apply = () => {
    for (const [element, attrs] of pending) {
      const before = element.getAttributes() as Record<string, unknown>;
      for (const name of Object.keys(before)) {
        if (!(name in attrs) || attrs[name] === undefined || attrs[name] === null) {
          element.removeAttribute(name);
        }
      }
      for (const [name, value] of Object.entries(attrs)) {
        if (value === undefined || value === null || sameValue(before[name], value)) continue;
        // biome-ignore lint/suspicious/noExplicitAny: Yjs stores any JSON value as attribute.
        element.setAttribute(name, value as any);
      }
    }
  };
  if (fragment.doc) fragment.doc.transact(apply, MIGRATION_ORIGIN);
  else apply();
  return pending.length;
}

/** Origin of the migration transactions (not a user's change). */
export const MIGRATION_ORIGIN = "trameo-block-migration";

/** Migrates again when blocks arrive from another device (an older one, perhaps). */
export function watchMigrations(
  fragment: Y.XmlFragment,
  versions: ReadonlyMap<string, Versioned>,
): () => void {
  if (versions.size === 0) return () => {};
  const observer = (events: Y.YEvent<Y.XmlElement | Y.XmlText>[], tr: Y.Transaction) => {
    if (tr.origin === MIGRATION_ORIGIN) return;
    const touched = events.some(
      (event) =>
        event.changes.keys.has(VERSION_ATTR) ||
        [...event.changes.added].some((item) => item.content instanceof Y.ContentType),
    );
    if (touched) migrateFragment(fragment, versions);
  };
  fragment.observeDeep(observer);
  return () => fragment.unobserveDeep(observer);
}

const guardKey = new PluginKey<DecorationSet>("trameoNewerBlocks");

function newerBlocks(doc: PMNode, versions: ReadonlyMap<string, number>): [number, PMNode][] {
  const found: [number, PMNode][] = [];
  doc.descendants((node, pos) => {
    const version = versions.get(node.type.name);
    if (version !== undefined && storedVersion(node.attrs) > version) {
      found.push([pos, node]);
      return false;
    }
    return true;
  });
  return found;
}

function notice(type: string): HTMLElement {
  const dom = document.createElement("div");
  dom.className = "trameo-unknown trameo-newer-notice";
  dom.setAttribute("contenteditable", "false");
  const title = document.createElement("span");
  title.className = "trameo-unknown-title";
  title.textContent = t("Block “{{name}}” from a newer version of its module", { name: type });
  dom.append(title);
  dom.title = t("Update the module on this device to edit it. It is kept as is.");
  return dom;
}

/**
 * Declares `blockVersion` on every module block, so that editing a block never drops it;
 * new blocks of a type with migrations get the current version. Keeps blocks written by a
 * newer module unchanged: hidden behind a notice, not editable, though they can still be
 * deleted or moved as a whole.
 *
 * `current` gives each block type's installed version, `stamped` the types with migrations.
 */
export function blockVersions(
  current: ReadonlyMap<string, number>,
  stamped: ReadonlySet<string>,
): Extension {
  return Extension.create({
    name: "trameoBlockVersions",
    addGlobalAttributes() {
      return [...current].map(([type, version]) => ({
        types: [type],
        attributes: {
          [VERSION_ATTR]: {
            default: stamped.has(type) ? version : null,
            keepOnSplit: false,
            parseHTML: (element: HTMLElement) => {
              const value = Number(element.getAttribute("data-block-version"));
              return Number.isInteger(value) && value >= 1 ? value : null;
            },
            renderHTML: (attributes: Attrs) =>
              attributes[VERSION_ATTR] == null
                ? {}
                : { "data-block-version": attributes[VERSION_ATTR] },
          },
        },
      }));
    },
    addProseMirrorPlugins() {
      if (current.size === 0) return [];
      const decorate = (doc: PMNode) =>
        DecorationSet.create(
          doc,
          newerBlocks(doc, current).flatMap(([pos, node]) => [
            Decoration.widget(pos, () => notice(node.type.name), {
              side: -1,
              ignoreSelection: true,
            }),
            Decoration.node(pos, pos + node.nodeSize, { class: "trameo-newer" }),
          ]),
        );
      return [
        new Plugin({
          key: guardKey,
          state: {
            init: (_, state) => decorate(state.doc),
            apply: (tr, old) => (tr.docChanged ? decorate(tr.doc) : old),
          },
          props: { decorations: (state) => guardKey.getState(state) },
          // Every newer block after the change must be one of before, unchanged: they
          // can be deleted or moved, not edited (unless the change comes from another device).
          filterTransaction: (tr, state) => {
            if (!tr.docChanged) return true;
            const meta = tr.getMeta(ySyncPluginKey) as { isChangeOrigin?: boolean } | undefined;
            if (meta?.isChangeOrigin) return true;
            const before = newerBlocks(state.doc, current).map(([, node]) => node);
            return newerBlocks(tr.doc, current).every(([, node]) =>
              before.some((old) => old.eq(node)),
            );
          },
        }),
      ];
    },
  });
}
