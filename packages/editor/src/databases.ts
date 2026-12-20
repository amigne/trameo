/**
 * Databases inside a page (#17, slice 5): the editor receives a `DatabaseHost` from the
 * application, which knows the databases of the workspace and draws one of their views.
 * The block stores which database (and which view) it shows, and may hold views of its
 * own (#439).
 */
import { type Editor, Extension } from "@tiptap/core";
import { ySyncPluginKey } from "@tiptap/y-tiptap";
import type { ComponentType } from "react";
import type * as Y from "yjs";

export interface DatabaseRef {
  readonly id: string;
  readonly title: string;
  readonly icon: string | null;
}

export interface DatabaseEmbedProps {
  readonly databaseId: string;
  /** View shown (null: the first one). */
  readonly viewId: string | null;
  readonly editable: boolean;
  /** Another view was chosen in the block. */
  onViewChange(viewId: string): void;
  /** The block shows views of its own (#439), not those of the database. */
  readonly ownViews: boolean;
  /**
   * The block's own views as last copied into the block (JSON, `exportViews`); null until
   * it gets some. Their reference is in the page (`blockViewsOf`, #451): this copy follows
   * the block when it is copied elsewhere, and seeds the page when it has none.
   */
  readonly views: Readonly<Record<string, unknown>> | null;
  /** The document of the page holding the block (null: not collaborative). */
  readonly pageDoc: Y.Doc | null;
  /** Identifier of the block in its page, under which its own views are kept. */
  readonly blockId: string | null;
  /** Changes the mode or the own views of the block (when it is editable). */
  onBlockChange(change: BlockViewsChange): void;
}

export interface BlockViewsChange {
  readonly ownViews?: boolean;
  readonly views?: Readonly<Record<string, unknown>> | null;
}

export interface DatabaseHost {
  /** Draws a view of a database (title, view tabs and the view). */
  readonly Embed: ComponentType<DatabaseEmbedProps>;
  /** A new database inside the current page; its id. Null when it cannot be created. */
  create(): string | null;
  /** Databases of the workspace whose title matches, best first. */
  search(query: string, limit?: number): readonly DatabaseRef[];
  get(id: string): DatabaseRef | null;
}

declare module "@tiptap/core" {
  interface Storage {
    trameoDatabases: { host: DatabaseHost | null };
  }
}

/** The Yjs document of the page an editor edits. */
export function pageDocOf(editor: Editor): Y.Doc | null {
  return ySyncPluginKey.getState(editor.state)?.doc ?? null;
}

export const DatabaseSupport = Extension.create<{ host: DatabaseHost | null }>({
  name: "trameoDatabases",
  addOptions() {
    return { host: null };
  },
  addStorage() {
    return { host: this.options.host };
  },
});

export function databaseHostOf(editor: Editor): DatabaseHost | null {
  return editor.storage.trameoDatabases?.host ?? null;
}
