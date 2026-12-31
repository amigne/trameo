// @vitest-environment happy-dom
import { type Editor, hidesContent, PageEditor, restoreContent } from "@trameo/editor";
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import * as Y from "yjs";
import { mountEditor, registry } from "./test-editor.ts";

function sync(a: Y.Doc, b: Y.Doc): void {
  const toB = Y.encodeStateAsUpdate(a, Y.encodeStateVector(b));
  const toA = Y.encodeStateAsUpdate(b, Y.encodeStateVector(a));
  Y.applyUpdate(b, toB);
  Y.applyUpdate(a, toA);
}

const copy = (doc: Y.Doc): Y.Doc => {
  const made = new Y.Doc();
  Y.applyUpdate(made, Y.encodeStateAsUpdate(doc));
  return made;
};

/** Deletes the nth block of a type. */
function remove(editor: Editor, type: string, index: number): void {
  const found: [number, number][] = [];
  editor.state.doc.descendants((node, pos) => {
    if (node.type.name === type) found.push([pos, pos + node.nodeSize]);
  });
  const [from, to] = found[index] as [number, number];
  editor.view.dispatch(editor.state.tr.delete(from, to));
}

const options = { enableContentCheck: true, onContentError: () => {} };
const column = (text: string) => `<div data-type="column"><p>${text}</p></div>`;
const columns = (n: number) =>
  `<div data-type="columns">${Array.from({ length: n }, (_, i) => column(`c${i}`)).join("")}</div>`;
const task = (text: string) => `<li data-type="taskItem"><p>${text}</p></li>`;

/** Two devices change the same page, then receive the changes of each other. */
function merged(html: string, onA: (e: Editor) => void, onB: (e: Editor) => void) {
  const { doc } = mountEditor({ html: `<p>before</p>${html}<p>after</p>` });
  const a = mountEditor({ doc: copy(doc), options });
  const b = mountEditor({ doc: copy(a.doc), options });
  onA(a.editor);
  onB(b.editor);
  sync(a.doc, b.doc);
  // What the repair of each one wrote.
  sync(a.doc, b.doc);
  return { a, b };
}

it.each([
  ["bulletList", "listItem", "<ul><li><p>1</p></li><li><p>2</p></li></ul>"],
  ["orderedList", "listItem", "<ol><li><p>1</p></li><li><p>2</p></li></ol>"],
  ["taskList", "taskItem", `<ul data-type="taskList">${task("1")}${task("2")}</ul>`],
  ["table", "tableRow", "<table><tr><td><p>1</p></td></tr><tr><td><p>2</p></td></tr></table>"],
])("keeps the page when a %s loses its last two %s at once", (type, item, html) => {
  const { a, b } = merged(
    html,
    (e) => remove(e, item, 0),
    (e) => remove(e, item, 1),
  );
  for (const { editor } of [a, b]) {
    expect(hidesContent(editor)).toBe(false);
    expect(() => editor.state.doc.check()).not.toThrow();
    expect(editor.state.doc.toString()).toContain(type);
    expect(editor.state.doc.textContent).toBe("beforeafter");
  }
  expect(a.editor.getJSON()).toEqual(b.editor.getJSON());
  // Still editable, on both sides.
  a.editor.commands.insertContentAt(1, "x");
  sync(a.doc, b.doc);
  expect(b.editor.state.doc.textContent).toBe("xbeforeafter");
});

it.each([
  ["listItem", "<ul><li><p>1</p></li><li><p>2</p></li></ul>"],
  ["tableCell", "<table><tr><td><p>1</p></td></tr><tr><td><p>2</p></td></tr></table>"],
])("adds one empty %s, however many editors are open", (item, html) => {
  const { doc } = mountEditor({ html: `<p>before</p>${html}` });
  const removed = item === "listItem" ? item : "tableRow";
  const open = () => mountEditor({ doc: copy(doc), options });
  const [a, b, c, d] = [open(), open(), open(), open()];
  remove(a.editor, removed, 0);
  remove(b.editor, removed, 1);
  const [first, second] = [a, b].map((e) => Y.encodeStateAsUpdate(e.doc)) as [
    Uint8Array,
    Uint8Array,
  ];
  // Each one repairs the page before it hears of the others, in its own order of arrival.
  Y.applyUpdate(a.doc, second);
  Y.applyUpdate(b.doc, first);
  for (const update of [first, second]) Y.applyUpdate(c.doc, update);
  for (const update of [second, first]) Y.applyUpdate(d.doc, update);
  // One goes on writing in it meanwhile.
  let at = 0;
  c.editor.state.doc.descendants((node, pos) => {
    if (node.type.name === item) at = pos + 2;
  });
  c.editor.commands.insertContentAt(at, "typed");

  const all = [a, b, c, d];
  for (const one of all) for (const other of all) if (one !== other) sync(one.doc, other.doc);
  for (const { editor } of all) {
    let count = 0;
    editor.state.doc.descendants((node) => {
      if (node.type.name === item) count += 1;
    });
    expect(count).toBe(1);
    expect(editor.state.doc.textContent).toBe("beforetyped");
    expect(editor.getJSON()).toEqual(a.editor.getJSON());
  }
});

it("keeps the page when a quote loses its last two paragraphs at once", () => {
  const { a } = merged(
    "<blockquote><p>1</p><p>2</p></blockquote>",
    (e) => remove(e, "paragraph", 1),
    (e) => remove(e, "paragraph", 2),
  );
  expect(hidesContent(a.editor)).toBe(false);
  expect(a.editor.state.doc.textContent).toBe("beforeafter");
});

it("shows the columns that remain, one or more than ten", () => {
  const one = merged(
    columns(3),
    (e) => remove(e, "column", 0),
    (e) => remove(e, "column", 1),
  ).b.editor;
  expect(hidesContent(one)).toBe(false);
  expect(one.state.doc.textContent).toBe("beforec2after");

  const add = (text: string) => (e: Editor) => {
    let end = 0;
    e.state.doc.descendants((node, pos) => {
      if (node.type.name === "columns") end = pos + node.nodeSize - 1;
    });
    const { column: type, paragraph } = e.schema.nodes;
    const made = type?.create(null, paragraph?.create(null, e.schema.text(text)));
    if (made) e.view.dispatch(e.state.tr.insert(end, made).insert(end, made));
  };
  const many = merged(columns(9), add("a"), add("b")).b.editor;
  expect(hidesContent(many)).toBe(false);
  expect(many.state.doc.child(1).childCount).toBe(13);
});

/** A page left with an empty list, as an earlier version did. */
function locked(): Y.Doc {
  const doc = new Y.Doc();
  const line = new Y.XmlElement("paragraph");
  line.insert(0, [new Y.XmlText("before")]);
  doc.getXmlFragment("content").insert(0, [line, new Y.XmlElement("bulletList")]);
  return doc;
}

it("opens a page already locked, and an item added elsewhere stays", () => {
  const doc = locked();
  const other = copy(doc);
  const { editor } = mountEditor({ doc, options });
  expect(hidesContent(editor)).toBe(false);
  expect(editor.isEditable).toBe(true);
  const item = new Y.XmlElement("listItem");
  const text = new Y.XmlElement("paragraph");
  text.insert(0, [new Y.XmlText("offline")]);
  item.insert(0, [text]);
  (other.getXmlFragment("content").get(1) as Y.XmlElement).insert(0, [item]);
  sync(doc, other);
  expect(editor.state.doc.textContent).toBe("beforeoffline");
});

it("changes nothing for who only reads, nor in a page that is right", () => {
  const doc = locked();
  const before = Y.encodeStateAsUpdate(doc);
  mountEditor({ doc, options: { ...options, editable: false } });
  expect(Y.encodeStateAsUpdate(doc)).toEqual(before);

  const right = mountEditor({ html: "<p>a</p><ul><li><p>1</p></li></ul>", options }).doc;
  const again = copy(right);
  const state = Y.encodeStateVector(again);
  mountEditor({ doc: again, options });
  expect(Y.encodeStateVector(again)).toEqual(state);
});

it("restores a version over content that cannot be shown", () => {
  const doc = locked();
  const { editor } = mountEditor({ doc, options: { ...options, editable: false } });
  expect(hidesContent(editor)).toBe(true);
  const content = {
    type: "doc",
    content: [{ type: "paragraph", content: [{ type: "text", text: "restored" }] }],
  };
  restoreContent(editor, content);
  expect(hidesContent(editor)).toBe(false);
  expect(editor.state.doc.textContent).toBe("restored");
  const { editor: elsewhere } = mountEditor({ doc: copy(doc), options });
  expect(elsewhere.state.doc.textContent).toBe("restored");
});

it("keeps a restored version, even one saved with an empty list", () => {
  const { editor } = mountEditor({ html: "<p>now</p>", options });
  const line = { type: "paragraph", content: [{ type: "text", text: "then" }] };
  restoreContent(editor, { type: "doc", content: [line, { type: "bulletList" }] });
  expect(hidesContent(editor)).toBe(false);
  expect(editor.state.doc.textContent).toBe("then");
  expect(() => editor.state.doc.check()).not.toThrow();
});

it("refuses a version with an unknown block without touching the page", () => {
  const doc = locked();
  const { editor } = mountEditor({ doc, options: { ...options, editable: false } });
  const before = Y.encodeStateVector(doc);
  expect(() => restoreContent(editor, { type: "doc", content: [{ type: "nowhere" }] })).toThrow();
  expect(Y.encodeStateVector(doc)).toEqual(before);
});

it("keeps a table whose rows lost all their cells", () => {
  const { doc } = mountEditor({
    html: "<p>a</p><table><tr><td><p>1</p></td></tr><tr><td><p>2</p></td></tr></table><p>z</p>",
  });
  const table = doc.getXmlFragment("content").get(1) as Y.XmlElement;
  for (const row of table.toArray() as Y.XmlElement[]) row.delete(0, row.length);
  const { editor } = mountEditor({ doc: copy(doc), options });
  editor.commands.insertContentAt(1, "x");
  expect(editor.state.doc.child(1).type.name).toBe("table");
  expect(editor.state.doc.child(1).childCount).toBe(2);
});

it("leaves a row covered by the merged cells above as it is", () => {
  const cell = '<td colspan="2" rowspan="2"><p>all</p></td>';
  const { doc } = mountEditor({ html: `<p>a</p><table><tr>${cell}</tr><tr></tr></table>` });
  const table = doc.getXmlFragment("content").get(1) as Y.XmlElement;
  expect(table.toArray().map((row) => (row as Y.XmlElement).length)).toEqual([1, 0]);
  const again = copy(doc);
  const before = Y.encodeStateVector(again);
  mountEditor({ doc: again, options });
  expect(Y.encodeStateVector(again)).toEqual(before);
  // Changed on another device while this one has the page open.
  const other = copy(again);
  const row = (other.getXmlFragment("content").get(1) as Y.XmlElement).get(1) as Y.XmlElement;
  row.insert(0, [new Y.XmlElement("tableCell")]);
  sync(again, other);
  row.delete(0, 1);
  sync(again, other);
  expect((again.getXmlFragment("content").get(1) as Y.XmlElement).toString()).not.toMatch(
    /<\/tablecell><\/tablerow><tablerow><tablecell/i,
  );
});

it("reads a long table once when the page opens (#1004)", () => {
  const { doc } = mountEditor({
    html: `<p>a</p><table>${"<tr><td><p>1</p></td></tr>".repeat(50)}</table>`,
  });
  const opened = copy(doc);
  const table = opened.getXmlFragment("content").get(1) as Y.XmlElement;
  const read = vi.spyOn(table, "toArray");
  mountEditor({ doc: opened, options });
  expect(read.mock.calls.length).toBeLessThan(10);
});

it("deletes the only column left", () => {
  const { b } = merged(
    columns(3),
    (e) => remove(e, "column", 0),
    (e) => remove(e, "column", 1),
  );
  const { editor } = b;
  let pos = 0;
  editor.state.doc.descendants((node, at) => {
    if (node.type.name === "column") pos = at;
  });
  editor.commands.setTextSelection(pos + 2);
  expect(editor.commands.deleteColumnBlock()).toBe(true);
  expect(editor.state.doc.toString()).not.toContain("column");
  expect(editor.state.doc.textContent).toBe("beforeafter");
});

/** A page whose first word was made bold on one device, and code on another. */
function boldAndCode(): Y.Doc {
  const { doc } = mountEditor({ html: "<p>hello world</p><p>z</p>" });
  const a = mountEditor({ doc: copy(doc) });
  const b = mountEditor({ doc: copy(doc) });
  const word = { from: 1, to: 6 };
  a.editor.chain().setTextSelection(word).setMark("bold").run();
  b.editor.chain().setTextSelection(word).setMark("code").run();
  sync(a.doc, b.doc);
  return copy(a.doc);
}

it("stays up to date with a text both bold and code (#996)", async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const doc = boldAndCode();
  expect(doc.getXmlFragment("content").toString()).toMatch(/<bold><code>|<code><bold>/);
  const element = document.createElement("div");
  const root = createRoot(element);
  const wait = () => act(() => new Promise((resolve) => setTimeout(resolve, 20)));
  let editor: Editor | null = null;
  const onEditor = (next: Editor | null) => {
    editor = next;
  };
  await act(async () => root.render(createElement(PageEditor, { doc, registry, onEditor })));
  await wait();
  const shown = () => editor as unknown as Editor;
  expect(element.querySelector("[role=alert]")).toBeNull();
  expect(shown().isEditable).toBe(true);

  // Someone else writes, then this person moves the caret and writes too.
  const other = copy(doc);
  const line = other.getXmlFragment("content").get(1) as Y.XmlElement;
  line.insert(0, [new Y.XmlText("remote ")]);
  await act(async () => sync(doc, other));
  await wait();
  expect(shown().state.doc.textContent).toBe("hello worldremote z");
  act(() => {
    shown().commands.setTextSelection(3);
  });
  act(() => {
    shown().view.dispatch(shown().state.tr.insertText("X", 1));
  });
  await wait();
  sync(doc, other);
  const text = other.getXmlFragment("content").toString();
  expect(text).toContain("remote");
  expect(text).toContain("X");
  // The word keeps its two marks, for the devices that have not been updated too.
  expect(text).toMatch(/<bold>.*<code>|<code>.*<bold>/);
  await act(async () => root.unmount());
  vi.unstubAllGlobals();
});

it("warns who only reads, then repairs the page once it can be edited", async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const doc = locked();
  const element = document.createElement("div");
  const root = createRoot(element);
  const render = (editable: boolean) =>
    act(async () => {
      root.render(createElement(PageEditor, { doc, registry, editable }));
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
  await render(false);
  expect(element.querySelector("[role=alert]")).not.toBeNull();
  await render(true);
  expect(element.querySelector("[role=alert]")).toBeNull();
  expect(doc.getXmlFragment("content").toString()).toContain("<listitem>");
  await act(async () => root.unmount());
  vi.unstubAllGlobals();
});
