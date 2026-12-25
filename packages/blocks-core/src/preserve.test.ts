// @vitest-environment happy-dom
/**
 * A device that lacks a module must never erase that module's blocks.
 */
import type { Editor } from "@tiptap/core";
import { EMPTY_UNKNOWN, scanUnknown, watchUnknown } from "@trameo/editor";
import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { mountEditor, registry } from "./test-editor.ts";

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
  return mountEditor({
    doc,
    setup: { unknown },
    options: {
      enableContentCheck: preserve,
      // Like PageEditor: read-only until it is created again with the completed schema.
      onContentError: ({ editor: e }) => {
        e.setEditable(false, false);
        contentErrors.push(e);
      },
    },
  }).editor;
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

  it("opens a page whose names would make the schema invalid, and keeps them", () => {
    const doc = new Y.Doc();
    const fragment = doc.getXmlFragment("content");
    const element = (name: string, ...children: Array<Y.XmlText | Y.XmlElement>) => {
      const e = new Y.XmlElement(name);
      e.insert(0, children);
      return e;
    };
    fragment.insert(0, [
      paragraph(text("Before")),
      // Named like a mark, like a group of the schema, or like each other.
      element("bold"),
      element("block"),
      element("twice"),
      paragraph(text("a", { twice: {} }), text("b", { paragraph: {} })),
      // A block and an inline node inside the same element.
      element("mixed", paragraph(text("c")), new Y.XmlElement("hardBreak")),
      element("inlines", new Y.XmlElement("hardBreak"), new Y.XmlElement("hardBreak")),
      element("names", element("bold"), element("constructor"), element("group-like")),
      paragraph(text("After")),
    ]);
    const before = snapshot(doc);
    const editor = mount(doc);
    expect(editor.getText()).toContain("Before");
    expect(snapshot(doc)).toBe(before);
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
