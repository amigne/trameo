// @vitest-environment happy-dom
/**
 * Un appareil qui n'a pas un module ne doit jamais effacer les blocs de ce module.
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

/** Une page écrite par un appareil qui a des modules que celui-ci n'a pas. */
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
    // Comme PageEditor : lecture seule en attendant d'être recréé avec le schéma complété.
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

describe("contenu de modules absents", () => {
  it("détecte blocs, nœuds en ligne et marques inconnus", () => {
    const unknown = scanUnknown(pageWithForeignContent().getXmlFragment("content"), registry.known);
    expect(unknown.nodes).toEqual([
      { name: "ha-sensor", inline: false, content: "(paragraph)*", attrs: ["entity"] },
      { name: "haGauge", inline: false, content: "", attrs: ["value"] },
      { name: "mentionX", inline: true, content: "", attrs: ["id"] },
    ]);
    expect(unknown.marks).toEqual([{ name: "highlightX", attrs: ["color"] }]);
  });

  it("sans protection, y-prosemirror les efface (raison d'être de preserve.ts)", () => {
    const doc = pageWithForeignContent();
    mount(doc, false);
    expect(snapshot(doc)).not.toContain("ha-sensor");
  });

  it("les conserve intacts quand on modifie la page autour d'eux", () => {
    const doc = pageWithForeignContent();
    const before = snapshot(doc).replace("Avant", "Hop Avant");
    const editor = mount(doc);
    editor.commands.insertContentAt(1, "Hop ");
    expect(editor.getText()).toContain("Hop Avant");
    expect(snapshot(doc)).toBe(before);
    expect(doc.getXmlFragment("content").toJSON()).toContain('<highlightX color="red">');
  });

  it("signale un bloc inconnu arrivé pendant l'édition, sans l'effacer", () => {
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

    // Un autre appareil ajoute un bloc d'un module que celui-ci n'a pas.
    const remote = new Y.Doc();
    Y.applyUpdate(remote, Y.encodeStateAsUpdate(doc));
    const sensor = new Y.XmlElement("ha-sensor");
    sensor.setAttribute("entity", "sensor.cuisine");
    remote.getXmlFragment("content").push([sensor]);
    Y.applyUpdate(doc, Y.encodeStateAsUpdate(remote, Y.encodeStateVector(doc)));

    expect(seen).toHaveLength(1);
    expect(seen[0]).toContain("ha-sensor");
    expect(snapshot(doc)).toContain("sensor.cuisine");
    // L'éditeur actuel passe en lecture seule en attendant d'être recréé.
    expect(contentErrors).toContain(editor);
    expect(editor.isEditable).toBe(false);
    stop();

    // Recréé avec le schéma complété, l'éditeur l'affiche et le garde.
    const next = mount(doc);
    next.commands.insertContentAt(1, "Toujours ");
    expect(snapshot(doc)).toContain("sensor.cuisine");
    expect(next.getText()).toContain("Toujours Seul");
  });
});

describe("sortie des encadrés et citations", () => {
  it("Entrée sur le dernier paragraphe vide sort du bloc", () => {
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
    editor.commands.setTextSelection(6); // fin de « Note »
    editor.commands.keyboardShortcut("Enter"); // nouveau paragraphe dans l'encadré
    editor.commands.keyboardShortcut("Enter"); // vide et dernier : on sort
    editor.commands.insertContent("Après");
    const [callout, after] = editor.getJSON().content ?? [];
    expect(callout?.type).toBe("callout");
    expect(callout?.content).toHaveLength(1);
    expect(after?.type).toBe("paragraph");
    expect(after?.content).toEqual([{ type: "text", text: "Après" }]);
  });
});
