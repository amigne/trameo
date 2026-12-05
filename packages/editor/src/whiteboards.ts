/**
 * Whiteboards inside a page (ADR 0029): the editor receives a `WhiteboardHost` from the
 * application, which knows the whiteboards of the workspace and draws one. The block only
 * stores which whiteboard it shows, and its height.
 */
import { type Editor, Extension } from "@tiptap/core";
import type { ComponentType } from "react";

export interface WhiteboardRef {
  readonly id: string;
  readonly title: string;
  readonly icon: string | null;
}

export interface WhiteboardEmbedProps {
  readonly whiteboardId: string;
  /** Height of the canvas, in pixels. */
  readonly height: number;
  readonly editable: boolean;
}

export interface WhiteboardHost {
  /** Draws a whiteboard (its title, the canvas and "open full screen"). */
  readonly Embed: ComponentType<WhiteboardEmbedProps>;
  /** A new whiteboard inside the current page; its id. Null when it cannot be created. */
  create(): string | null;
  /** Whiteboards of the workspace whose title matches, best first. */
  search(query: string, limit?: number): readonly WhiteboardRef[];
  get(id: string): WhiteboardRef | null;
}

declare module "@tiptap/core" {
  interface Storage {
    trameoWhiteboards: { host: WhiteboardHost | null };
  }
}

export const WhiteboardSupport = Extension.create<{ host: WhiteboardHost | null }>({
  name: "trameoWhiteboards",
  addOptions() {
    return { host: null };
  },
  addStorage() {
    return { host: this.options.host };
  },
});

export function whiteboardHostOf(editor: Editor): WhiteboardHost | null {
  return editor.storage.trameoWhiteboards?.host ?? null;
}
