/**
 * Block identifiers (#61), so that a link can target one block of a page
 * (`/p/<page>#<block>`). See ADR 0030.
 *
 * - Every block node may carry a `blockId` attribute; it is only given when someone copies
 *   the link of the block, so most blocks have none.
 * - An identifier is unique within its page only: the link names the page too, so a page
 *   duplicated or created from a template keeps the identifiers of its blocks.
 * - A local change that leaves two blocks of the page with the same identifier (copy and
 *   paste, a template inserted into the page, a split) takes it away from the new block:
 *   the block that had it keeps it, so its links keep working.
 */
import { type Editor, Extension, getExtensionField } from "@tiptap/core";
import type { Node as PMNode, Slice } from "@tiptap/pm/model";
import { Plugin, PluginKey, type Transaction } from "@tiptap/pm/state";
import { ySyncPluginKey } from "@tiptap/y-tiptap";

export const BLOCK_ID_ATTR = "blockId";

const ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789";
const ID_LENGTH = 8;

/** A new random identifier: 8 lowercase letters or digits. */
export function newBlockId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(ID_LENGTH));
  let id = "";
  // The slight bias of the modulo does not matter: identifiers only need to differ.
  for (const byte of bytes) id += ALPHABET[byte % ALPHABET.length];
  return id;
}

function idOf(node: PMNode): string | null {
  const value = node.attrs[BLOCK_ID_ATTR];
  return typeof value === "string" && value !== "" ? value : null;
}

/** The block of the document carrying the identifier, or null. */
export function findBlock(doc: PMNode, id: string): { node: PMNode; pos: number } | null {
  let found: { node: PMNode; pos: number } | null = null;
  doc.descendants((node, pos) => {
    if (found) return false;
    if (idOf(node) === id) found = { node, pos };
    return !found;
  });
  return found;
}

/** True if the node type can carry an identifier. */
export function canHaveBlockId(node: PMNode): boolean {
  return node.type.spec.attrs?.[BLOCK_ID_ATTR] !== undefined;
}

/**
 * Identifier of the block at `pos`, given to it first if it has none (outside the undo
 * history: undoing does not take it away). Null if that node cannot carry one.
 */
export function ensureBlockId(editor: Editor, pos: number): string | null {
  const { state } = editor;
  const node = state.doc.nodeAt(pos);
  if (!node || !canHaveBlockId(node)) return null;
  const existing = idOf(node);
  if (existing) return existing;
  let id = newBlockId();
  while (findBlock(state.doc, id)) id = newBlockId();
  editor.view.dispatch(
    state.tr.setNodeAttribute(pos, BLOCK_ID_ATTR, id).setMeta("addToHistory", false),
  );
  return id;
}

function sliceHasId(slice: Slice): boolean {
  let found = false;
  slice.content.descendants((node) => {
    if (found) return false;
    if (idOf(node)) found = true;
    return !found;
  });
  return found;
}

/** True if a step of the transactions inserts content carrying an identifier. */
function insertsIds(transactions: readonly Transaction[]): boolean {
  return transactions.some((tr) =>
    tr.steps.some((step) => {
      const slice = (step as { slice?: Slice }).slice;
      return slice !== undefined && sliceHasId(slice);
    }),
  );
}

/**
 * Positions of the blocks to clear so that each identifier is carried once: for each
 * identifier carried more than once, every block but the one that carried it before the
 * change (or, without it, the first one).
 */
export function duplicateIds(
  before: PMNode,
  after: PMNode,
  map: (pos: number) => number,
): number[] {
  const seen = new Map<string, number[]>();
  after.descendants((node, pos) => {
    const id = idOf(node);
    if (id) seen.set(id, [...(seen.get(id) ?? []), pos]);
  });
  const clear: number[] = [];
  for (const [id, positions] of seen) {
    if (positions.length < 2) continue;
    const previous = findBlock(before, id);
    const kept = previous ? map(previous.pos) : -1;
    const keeper = positions.includes(kept) ? kept : (positions[0] as number);
    clear.push(...positions.filter((pos) => pos !== keeper));
  }
  return clear;
}

/** A change received from another collaborator: they keep their own document unique. */
function isRemote(tr: Transaction): boolean {
  const meta = tr.getMeta(ySyncPluginKey) as { isChangeOrigin?: boolean } | undefined;
  return meta?.isChangeOrigin === true;
}

export const BlockIds = Extension.create({
  name: "trameoBlockIds",
  addGlobalAttributes() {
    const types = this.extensions
      .filter((extension) => {
        if (extension.type !== "node" || extension.name === "doc" || extension.name === "text")
          return false;
        const context = { name: extension.name, options: extension.options, storage: {} };
        const inline = getExtensionField<boolean | (() => boolean)>(extension, "inline", context);
        const group = getExtensionField<string | (() => string)>(extension, "group", context);
        const isInline = typeof inline === "function" ? inline() : inline;
        const groups = typeof group === "function" ? group() : group;
        return !isInline && !(groups ?? "").split(" ").includes("inline");
      })
      .map((extension) => extension.name);
    return [
      {
        types,
        attributes: {
          [BLOCK_ID_ATTR]: {
            default: null,
            // The new half of a split block is a new block.
            keepOnSplit: false,
            parseHTML: (element) => element.getAttribute("data-block-id"),
            renderHTML: (attributes) => {
              const id = attributes[BLOCK_ID_ATTR];
              return typeof id === "string" && id ? { "data-block-id": id } : {};
            },
          },
        },
      },
    ];
  },
  addProseMirrorPlugins() {
    return [
      new Plugin({
        key: new PluginKey("trameoBlockIds"),
        appendTransaction: (transactions, oldState, newState) => {
          const local = transactions.filter((tr) => tr.docChanged && !isRemote(tr));
          if (local.length === 0 || !insertsIds(local)) return null;
          const map = (pos: number) => transactions.reduce((at, tr) => tr.mapping.map(at, 1), pos);
          const clear = duplicateIds(oldState.doc, newState.doc, map);
          if (clear.length === 0) return null;
          const tr = newState.tr;
          for (const pos of clear) tr.setNodeAttribute(pos, BLOCK_ID_ATTR, null);
          return tr.setMeta("addToHistory", false);
        },
      }),
    ];
  },
});
