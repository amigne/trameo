/**
 * Synced blocks (ADR 0028): the same content shown in several places. The block only
 * names its content (`syncId`), a Yjs document of its own; the application gives the
 * editor a `SyncedHost` that knows the workspace's synced contents and draws an editor of
 * one of them inside the block (`Embed`).
 */
import { type Editor, Extension, type JSONContent } from "@tiptap/core";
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
  /** A new synced content of the workspace; its id. Null when it cannot be created. */
  create(): string | null;
  /** True if the synced content belongs to the workspace of the page. */
  known(syncId: string): boolean;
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
