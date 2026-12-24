// @vitest-environment happy-dom
/** The database picker (#774): the cursor lands in the search field and the keyboard picks. */
import type { Editor } from "@tiptap/core";
import type { DatabaseHost, DatabaseRef } from "@trameo/editor";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DatabasePicker } from "./database.tsx";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let host: HTMLElement | null = null;

afterEach(() => {
  act(() => root?.unmount());
  host?.remove();
  root = null;
  host = null;
  vi.restoreAllMocks();
});

const DATABASES: DatabaseRef[] = [
  { id: "db-1", title: "Tasks", icon: null },
  { id: "db-2", title: "People", icon: null },
  { id: "db-3", title: "Notes", icon: null },
];

const NoEmbed: DatabaseHost["Embed"] = () => null;

function fakeEditor(): { editor: Editor; focus: ReturnType<typeof vi.fn> } {
  const focus = vi.fn();
  const databaseHost: DatabaseHost = {
    Embed: NoEmbed,
    create: () => null,
    search: () => DATABASES,
    get: (id) => DATABASES.find((db) => db.id === id) ?? null,
  };
  const editor = {
    isFocused: true,
    storage: { trameoDatabases: { host: databaseHost } },
    commands: { focus },
  } as unknown as Editor;
  return { editor, focus };
}

function mount(element: React.ReactNode): HTMLElement {
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  act(() => root?.render(element));
  return host;
}

function press(key: string): void {
  const input = host?.querySelector("input");
  act(() => {
    input?.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true }));
  });
}

describe("DatabasePicker (#774)", () => {
  it("puts the cursor in the search field only when the block was just inserted", () => {
    const { editor } = fakeEditor();
    const dom = mount(<DatabasePicker editor={editor} autoFocus onPick={() => {}} />);
    expect(dom.querySelector("input")).toBe(document.activeElement);
  });

  it("does not take the focus on a page load", () => {
    const { editor } = fakeEditor();
    const dom = mount(<DatabasePicker editor={editor} autoFocus={false} onPick={() => {}} />);
    expect(dom.querySelector("input")).not.toBe(document.activeElement);
  });

  it("highlights the first result and moves with the arrows", () => {
    const { editor } = fakeEditor();
    const dom = mount(<DatabasePicker editor={editor} autoFocus onPick={() => {}} />);
    const options = () => [...dom.querySelectorAll('[role="option"]')];
    expect(options()[0]?.getAttribute("aria-selected")).toBe("true");
    press("ArrowDown");
    expect(options()[0]?.getAttribute("aria-selected")).toBe("false");
    expect(options()[1]?.getAttribute("aria-selected")).toBe("true");
    press("ArrowUp");
    expect(options()[0]?.getAttribute("aria-selected")).toBe("true");
    // The highlight is announced through the combobox.
    const input = dom.querySelector("input");
    expect(input?.getAttribute("aria-activedescendant")).toBe(options()[0]?.id);
  });

  it("picks the highlighted result with Enter and gives the focus back to the editor", () => {
    const { editor, focus } = fakeEditor();
    const picked: string[] = [];
    mount(<DatabasePicker editor={editor} autoFocus onPick={(id) => picked.push(id)} />);
    press("ArrowDown");
    press("Enter");
    expect(picked).toEqual(["db-2"]);
    expect(focus).toHaveBeenCalled();
  });

  it("Escape leaves the block as it is and returns to the editor", () => {
    const { editor, focus } = fakeEditor();
    const picked: string[] = [];
    mount(<DatabasePicker editor={editor} autoFocus onPick={(id) => picked.push(id)} />);
    press("Escape");
    expect(picked).toEqual([]);
    expect(focus).toHaveBeenCalled();
  });
});
