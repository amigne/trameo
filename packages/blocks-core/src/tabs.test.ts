// @vitest-environment happy-dom
/** Default tab names follow the interface language (#510). */

import { Editor } from "@tiptap/core";
import { BlockRegistry, EMPTY_UNKNOWN, editorExtensions } from "@trameo/editor";
import { i18n } from "@trameo/i18n";
import { afterAll, afterEach, describe, expect, it } from "vitest";
import * as Y from "yjs";
import { coreModule } from "./index.ts";
import { exportedTabTitle, tabTitle } from "./tabs.tsx";

const registry = new BlockRegistry([coreModule]);
const editors: Editor[] = [];

afterEach(() => {
  for (const editor of editors.splice(0)) editor.destroy();
});

afterAll(async () => {
  await i18n.changeLanguage("en");
});

function mount(): Editor {
  const editor = new Editor({
    element: document.createElement("div"),
    extensions: editorExtensions({ registry, doc: new Y.Doc(), unknown: EMPTY_UNKNOWN }),
  });
  editors.push(editor);
  editor.commands.setContent("<p></p>");
  return editor;
}

function titles(editor: Editor): string[] {
  const names: string[] = [];
  editor.state.doc.descendants((node) => {
    if (node.type.name !== "tabs") return true;
    node.forEach((tab) => {
      names.push(String(tab.attrs.title));
    });
    return false;
  });
  return names;
}

describe("default tab names", () => {
  it.each([
    ["en", ["Tab 1", "Tab 2", "Tab 3"]],
    ["fr", ["Onglet 1", "Onglet 2", "Onglet 3"]],
  ])("are in the interface language: %s", async (language, expected) => {
    await i18n.changeLanguage(language);
    const editor = mount();
    expect(editor.commands.insertTabs()).toBe(true);
    expect(editor.commands.addTab()).toBe(true);
    // A new tab goes right after the current one: the order is not the point here.
    expect(titles(editor).sort()).toEqual(expected);
    expect(tabTitle({}, 3)).toBe(language === "fr" ? "Onglet 4" : "Tab 4");
    // Markdown and search text name it the same way in every language, as the server does.
    expect(exportedTabTitle({}, 3)).toBe("Tab 4");
  });
});
