/** Editors of the tests (#569), each destroyed after its test. */
import { Editor, type EditorOptions } from "@tiptap/core";
import { BlockRegistry, EMPTY_UNKNOWN, editorExtensions } from "@trameo/editor";
import { afterEach } from "vitest";
import * as Y from "yjs";
import { coreModule } from "./index.ts";

export const registry = new BlockRegistry([coreModule]);

const editors: Editor[] = [];

afterEach(() => {
  for (const editor of editors.splice(0)) editor.destroy();
});

type Setup = Parameters<typeof editorExtensions>[0];

/** An editor of the core blocks over `doc` (a new one by default), filled with `html`. */
export function mountEditor({
  doc = new Y.Doc(),
  html,
  setup,
  options,
}: {
  doc?: Y.Doc;
  html?: string;
  setup?: Partial<Omit<Setup, "registry" | "doc">>;
  options?: Partial<EditorOptions>;
} = {}): { editor: Editor; doc: Y.Doc } {
  const editor = new Editor({
    element: document.createElement("div"),
    extensions: editorExtensions({ registry, doc, unknown: EMPTY_UNKNOWN, ...setup }),
    ...options,
  });
  editors.push(editor);
  if (html !== undefined) editor.commands.setContent(html);
  return { editor, doc };
}
