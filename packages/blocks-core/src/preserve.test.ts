// @vitest-environment happy-dom
/**
 * A device that lacks a module must never erase that module's blocks.
 */
import { Editor } from "@tiptap/core";
import {
  BlockRegistry,
  EMPTY_UNKNOWN,
  editorExtensions,
  scanUnknown,
  watchUnknown,
} from "@trameo/editor";
import { afterEach, describe, expect, it } from "vitest";
import * as Y from "yjs";
import { coreModule } from "./index.ts";

const registry = new BlockRegistry([coreModule]);
const editors: Editor[] = [];

afterEach(() => {
  for (const editor of editors.splice(0)) editor.destroy();
});

function paragraph(...children: Array<Y.XmlText | Y.XmlElement>): Y.XmlElement {
  const p = new Y.XmlElement("paragraph");
  p.insert(0, children);
  return p;
}

function text(value: string, attributes?: Record<string, unknown>): Y.XmlText {
  const t = new Y.XmlText();
  t.insert(0, value, attributes);
  return t;
}

/** A page written by a device that has modules this one lacks. */
function pageWithForeignContent(): Y.Doc {
  const doc = new Y.Doc();
  const fragment = doc.getXmlFragment("content");
  const sensor = new Y.XmlElement("ha-sensor");
  sensor.setAttribute("entity", "sensor.salon");
  sensor.insert(0, [paragraph(text("22 °C"))]);
  const gauge = new Y.XmlElement("haGauge");
  gauge.setAttribute("value", 3 as unknown as string);
  const mention = new Y.XmlElement("mentionX");
  mention.setAttribute("id", "u1");
  fragment.insert(0, [
    paragraph(text("Avant")),
    sensor,
    gauge,
    paragraph(text("Voir "), mention, text(" ici")),
    paragraph(text("fluo", { highlightX: { color: "red" } })),
  ]);
  return doc;
}

const contentErrors: Editor[] = [];

function mount(doc: Y.Doc, preserve = true): Editor {
  const fragment = doc.getXmlFragment("content");
  const unknown = preserve ? scanUnknown(fragment, registry.known) : EMPTY_UNKNOWN;
  const editor = new Editor({
    element: document.createElement("div"),
    extensions: editorExtensions({ registry, doc, unknown }),
    enableContentCheck: preserve,
    // Like PageEditor: read-only until it is created again with the completed schema.
    onContentError: ({ editor: e }) => {
      e.setEditable(false, false);
      contentErrors.push(e);
    },
  });
  editors.push(editor);
  return editor;
}

function snapshot(doc: Y.Doc): string {
  return doc.getXmlFragment("content").toString();
}

describe("content of missing modules", () => {
  it("detects unknown blocks, inline nodes and marks", () => {
    const unknown = scanUnknown(pageWithForeignContent().getXmlFragment("content"), registry.known);
    expect(unknown.nodes).toEqual([
      { name: "ha-sensor", inline: false, content: "(paragraph)*", attrs: ["entity"] },
      { name: "haGauge", inline: false, content: "", attrs: ["value"] },
      { name: "mentionX", inline: true, content: "", attrs: ["id"] },
    ]);
    expect(unknown.marks).toEqual([{ name: "highlightX", attrs: ["color"] }]);
  });

  it("without protection, y-prosemirror erases them (why preserve.ts exists)", () => {
    const doc = pageWithForeignContent();
    mount(doc, false);
    expect(snapshot(doc)).not.toContain("ha-sensor");
  });

  it("keeps them intact when the page around them changes", () => {
    const doc = pageWithForeignContent();
    const before = snapshot(doc).replace("Avant", "Hop Avant");
    const editor = mount(doc);
    editor.commands.insertContentAt(1, "Hop ");
    expect(editor.getText()).toContain("Hop Avant");
    expect(snapshot(doc)).toBe(before);
    expect(doc.getXmlFragment("content").toJSON()).toContain('<highlightX color="red">');
  });

  it("reports an unknown block that arrives while editing, without erasing it", () => {
    const doc = new Y.Doc();
    doc.getXmlFragment("content").insert(0, [paragraph(text("Seul"))]);
    const editor = mount(doc);
    const seen: string[] = [];
    const stop = watchUnknown(
      doc.getXmlFragment("content"),
      registry.known,
      () => EMPTY_UNKNOWN,
      (next) => seen.push(next.signature),
    );

    // Another device adds a block of a module this one lacks.
    const remote = new Y.Doc();
    Y.applyUpdate(remote, Y.encodeStateAsUpdate(doc));
    const sensor = new Y.XmlElement("ha-sensor");
    sensor.setAttribute("entity", "sensor.cuisine");
    remote.getXmlFragment("content").push([sensor]);
    Y.applyUpdate(doc, Y.encodeStateAsUpdate(remote, Y.encodeStateVector(doc)));

    expect(seen).toHaveLength(1);
    expect(seen[0]).toContain("ha-sensor");
    expect(snapshot(doc)).toContain("sensor.cuisine");
    // The current editor turns read-only until it is created again.
    expect(contentErrors).toContain(editor);
    expect(editor.isEditable).toBe(false);
    stop();

    // Created again with the completed schema, the editor shows it and keeps it.
    const next = mount(doc);
    next.commands.insertContentAt(1, "Toujours ");
    expect(snapshot(doc)).toContain("sensor.cuisine");
    expect(next.getText()).toContain("Toujours Seul");
  });
});

describe("leaving callouts and quotes", () => {
  it("Enter on the last empty paragraph leaves the block", () => {
    const doc = new Y.Doc();
    const editor = mount(doc);
    editor.commands.setContent({
      type: "doc",
      content: [
        {
          type: "callout",
          attrs: { tone: "info" },
          content: [{ type: "paragraph", content: [{ type: "text", text: "Note" }] }],
        },
      ],
    });
    editor.commands.setTextSelection(6); // end of "Note"
    editor.commands.keyboardShortcut("Enter"); // new paragraph in the callout
    editor.commands.keyboardShortcut("Enter"); // empty and last: leave
    editor.commands.insertContent("Après");
    const [callout, after] = editor.getJSON().content ?? [];
    expect(callout?.type).toBe("callout");
    expect(callout?.content).toHaveLength(1);
    expect(after?.type).toBe("paragraph");
    expect(after?.content).toEqual([{ type: "text", text: "Après" }]);
  });
});
