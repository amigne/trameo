/**
 * Template content of database rows (#347): the editor receives a `RowTemplateHost` from
 * the application, which knows the row the page is, its database's template and its values,
 * and draws the rendered template inside the "Template content" block. The block itself
 * stores nothing but its place.
 */
import { type Editor, Extension } from "@tiptap/core";
import type { ComponentType } from "react";

export const TEMPLATE_CONTENT = "templateContent";

export interface RowTemplateEmbedProps {
  /** The editor the block is in: the editor inside takes its hosts. */
  readonly parent: Editor;
  /** The row page the block is in. */
  readonly pageId: string;
}

export interface RowTemplateHost {
  /** Draws the template of the row's database, filled with its values, read-only. */
  readonly Embed: ComponentType<RowTemplateEmbedProps>;
  /** The row page the editor shows. */
  readonly pageId: string;
}

declare module "@tiptap/core" {
  interface Storage {
    trameoRowTemplate: { host: RowTemplateHost | null };
  }
}

export const RowTemplateSupport = Extension.create<{ host: RowTemplateHost | null }>({
  name: "trameoRowTemplate",
  addOptions() {
    return { host: null };
  },
  addStorage() {
    return { host: this.options.host };
  },
});

export function rowTemplateHostOf(editor: Editor): RowTemplateHost | null {
  return editor.storage.trameoRowTemplate?.host ?? null;
}
