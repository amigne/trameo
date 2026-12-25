/**
 * Synced blocks (ADR 0028): the same content shown in several places. The block only
 * names its content (`syncId`), a Yjs document of its own; the application gives the
 * editor a `SyncedHost` that knows the workspace's synced contents and draws an editor of
 * one of them inside the block (`Embed`).
 */
import { type Editor, Extension, type JSONContent } from "@tiptap/core";
import type { Fragment, NodeRange, Schema } from "@tiptap/pm/model";
import type { EditorState } from "@tiptap/pm/state";
import { NodeSelection } from "@tiptap/pm/state";
import type { ComponentType } from "react";

export const SYNCED_BLOCK = "syncedBlock";
export const SYNC_ATTR = "syncId";

export interface SyncedEmbedProps {
  /** The editor the block is in: the editor inside takes its hosts. */
  readonly parent: Editor;
  readonly syncId: string;
  readonly editable: boolean;
  /**
   * Synced contents this block is shown inside (outermost first): an editor inside it
   * receives them, so that a content shown inside itself is not drawn again.
   */
  readonly ancestors: readonly string[];
}

export interface SyncedLocation {
  readonly pageId: string;
  readonly title: string;
  readonly icon: string | null;
  readonly trashed: boolean;
}

export interface SyncedHost {
  /** Draws an editor of a synced content. */
  readonly Embed: ComponentType<SyncedEmbedProps>;
  /** Synced contents of the editors this one is drawn inside (outermost first). */
  readonly ancestors: readonly string[];
  /** Synced contents drawn inside others in this page, counted by the application. */
  readonly nested?: { count: number };
  /** A new synced content of the workspace; its id. Null when it cannot be created. */
  create(): string | null;
  /**
   * A new synced content holding `blocks` (#34); its id once the blocks are written, null
   * when it cannot be created.
   */
  createFrom?(blocks: JSONContent[], schema: Schema): Promise<string | null>;
  /** True if the synced content belongs to the workspace of the page. */
  known(syncId: string): boolean;
  /**
   * True if the synced content belonged to the workspace and was removed, no page having
   * shown it for a long time (#35).
   */
  removed?(syncId: string): boolean;
  /** Pages showing the synced content (the current one included); needs the network. */
  locations(syncId: string): Promise<readonly SyncedLocation[]>;
  /** Opens a page. */
  open(pageId: string): void;
  /** The blocks of the synced content, to turn a copy into ordinary content. */
  read(syncId: string): Promise<JSONContent[] | null>;
}

declare module "@tiptap/core" {
  interface Storage {
    trameoSynced: { host: SyncedHost | null };
  }
}

export const SyncedSupport = Extension.create<{ host: SyncedHost | null }>({
  name: "trameoSynced",
  addOptions() {
    return { host: null };
  },
  addStorage() {
    return { host: this.options.host };
  },
});

export function syncedHostOf(editor: Editor): SyncedHost | null {
  return editor.storage.trameoSynced?.host ?? null;
}

/** Ids of the synced blocks shown by a node, in reading order, without duplicates. */
export function collectSyncedIds(node: JSONContent): string[] {
  const found: string[] = [];
  const walk = (current: JSONContent) => {
    if (current.type === SYNCED_BLOCK) {
      const id = current.attrs?.[SYNC_ATTR];
      if (typeof id === "string" && id !== "" && !found.includes(id)) found.push(id);
      return;
    }
    for (const child of current.content ?? []) walk(child);
  };
  walk(node);
  return found;
}

/**
 * Whole blocks covered by the selection, in a parent that accepts a synced block in their
 * place (#34): list items give their list, cells their table, columns their layout. Null
 * when there is nothing to turn into a synced block (a synced block alone, for example).
 */
export function syncedRange(state: EditorState): { from: number; to: number } | null {
  const type = state.schema.nodes[SYNCED_BLOCK];
  if (!type) return null;
  const { selection, doc } = state;
  let range: NodeRange | null = selection.$from.blockRange(selection.$to);
  while (range) {
    if (range.parent.canReplaceWith(range.startIndex, range.endIndex, type)) {
      const lone =
        range.endIndex - range.startIndex === 1 &&
        range.parent.child(range.startIndex).type === type;
      return lone ? null : { from: range.start, to: range.end };
    }
    if (range.depth === 0) return null;
    range = doc
      .resolve(range.$from.before(range.depth))
      .blockRange(doc.resolve(range.$to.after(range.depth)));
  }
  return null;
}

/** True if the selection can become a synced block in this editor. */
export function canTurnIntoSynced(editor: Editor): boolean {
  const host = syncedHostOf(editor);
  return editor.isEditable && host?.createFrom !== undefined && syncedRange(editor.state) !== null;
}

/**
 * "Turn into synced block" (#34): writes the selected blocks into a new synced content,
 * then replaces them with one synced block showing it, in one step of the page's undo
 * history. If the blocks changed meanwhile (a collaborator), the page is left as it is.
 */
export async function turnIntoSynced(editor: Editor): Promise<boolean> {
  const host = syncedHostOf(editor);
  const at = syncedRange(editor.state);
  if (!host?.createFrom || !editor.isEditable || !at) return false;
  const blocks: Fragment = editor.state.doc.slice(at.from, at.to).content;
  const syncId = await host.createFrom(blocks.toJSON() as JSONContent[], editor.schema);
  if (!syncId || editor.isDestroyed) return false;
  const { state } = editor;
  if (at.to > state.doc.content.size || !state.doc.slice(at.from, at.to).content.eq(blocks)) {
    return false;
  }
  const node = state.schema.nodes[SYNCED_BLOCK]?.create({ [SYNC_ATTR]: syncId });
  if (!node) return false;
  const tr = state.tr.replaceWith(at.from, at.to, node);
  tr.setSelection(NodeSelection.create(tr.doc, at.from)).scrollIntoView();
  editor.view.dispatch(tr);
  editor.commands.focus();
  return true;
}
