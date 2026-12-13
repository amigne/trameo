// @vitest-environment happy-dom
/**
 * Block migrations (#227): JSON, Yjs content, blocks arriving later, blocks newer than
 * their module.
 */
import { Editor, type JSONContent, Node } from "@tiptap/core";
import Document from "@tiptap/extension-document";
import Text from "@tiptap/extension-text";
import { afterEach, describe, expect, it } from "vitest";
import * as Y from "yjs";
import type { BlockDefinition, BlockNode } from "./contract.ts";
import {
  blockVersions,
  elementJSON,
  migrateFragment,
  migrateTree,
  migrationProblem,
  storedVersion,
  type Versioned,
  watchMigrations,
} from "./migrations.ts";
import { BlockRegistry } from "./registry.ts";

const gauge: Versioned = {
  version: 3,
  migrations: {
    // 1 → 2: "level" (0 to 10) becomes "percent".
    1: (node) => {
      const { level, ...rest } = node.attrs ?? {};
      return { ...rest, percent: Number(level ?? 0) * 10 };
    },
    // 2 → 3 needs no step (a new optional attribute).
  },
};
const versions = new Map([["gauge", gauge]]);

describe("JSON", () => {
  it("brings old blocks to the current version, nested ones included", () => {
    const doc: BlockNode = {
      type: "doc",
      content: [
        { type: "gauge", attrs: { level: 4 } },
        { type: "box", content: [{ type: "gauge", attrs: { level: 1, blockVersion: 1 } }] },
        { type: "paragraph" },
      ],
    };
    expect(migrateTree(doc, versions)).toEqual({
      type: "doc",
      content: [
        { type: "gauge", attrs: { percent: 40, blockVersion: 3 } },
        { type: "box", content: [{ type: "gauge", attrs: { percent: 10, blockVersion: 3 } }] },
        { type: "paragraph" },
      ],
    });
  });

  it("leaves current, step-less and newer blocks untouched", () => {
    const doc: BlockNode = {
      type: "doc",
      content: [
        { type: "gauge", attrs: { percent: 5, blockVersion: 2 } },
        { type: "gauge", attrs: { percent: 5, blockVersion: 4 } },
      ],
    };
    expect(migrateTree(doc, versions)).toBe(doc);
  });

  it("reads the stored version", () => {
    expect(storedVersion(undefined)).toBe(1);
    expect(storedVersion({ blockVersion: 2 })).toBe(2);
    expect(storedVersion({ blockVersion: "2" })).toBe(1);
    expect(storedVersion({ blockVersion: 0 })).toBe(1);
  });

  it("refuses steps outside the versions", () => {
    const block = (version: number, migrations?: BlockDefinition["migrations"]) =>
      ({
        type: "x",
        version,
        extensions: [],
        ...(migrations ? { migrations } : {}),
      }) as BlockDefinition;
    expect(migrationProblem(block(2, { 1: (n) => n.attrs ?? {} }))).toBeNull();
    expect(migrationProblem(block(1))).toBeNull();
    expect(migrationProblem(block(2, { 2: (n) => n.attrs ?? {} }))).toMatch(/version 2/);
    expect(migrationProblem(block(0))).toMatch(/no valid version/);
  });
});

function gaugeElement(attrs: Record<string, unknown>): Y.XmlElement {
  const element = new Y.XmlElement("gauge");
  for (const [k, v] of Object.entries(attrs)) element.setAttribute(k, v as string);
  return element;
}

describe("Yjs content", () => {
  it("writes the migration once, in place", () => {
    const doc = new Y.Doc();
    const fragment = doc.getXmlFragment("content");
    const old = gaugeElement({ level: 7 as unknown as string });
    fragment.insert(0, [old]);
    let transactions = 0;
    doc.on("afterTransaction", () => transactions++);
    expect(migrateFragment(fragment, versions)).toBe(1);
    expect(transactions).toBe(1);
    expect(fragment.get(0)).toBe(old);
    expect(old.getAttributes()).toEqual({ percent: 70, blockVersion: 3 });
    expect(migrateFragment(fragment, versions)).toBe(0);
  });

  it("converges when two devices migrate the same block at once", () => {
    const a = new Y.Doc();
    a.getXmlFragment("content").insert(0, [gaugeElement({ level: 2 as unknown as string })]);
    const b = new Y.Doc();
    Y.applyUpdate(b, Y.encodeStateAsUpdate(a));
    migrateFragment(a.getXmlFragment("content"), versions);
    migrateFragment(b.getXmlFragment("content"), versions);
    Y.applyUpdate(a, Y.encodeStateAsUpdate(b));
    Y.applyUpdate(b, Y.encodeStateAsUpdate(a));
    for (const doc of [a, b]) {
      const fragment = doc.getXmlFragment("content");
      expect(fragment.length).toBe(1);
      expect((fragment.get(0) as Y.XmlElement).getAttributes()).toEqual({
        percent: 20,
        blockVersion: 3,
      });
    }
  });

  it("migrates a block that an older device inserts later", () => {
    const doc = new Y.Doc();
    const fragment = doc.getXmlFragment("content");
    const stop = watchMigrations(fragment, versions);
    const older = new Y.Doc();
    older.getXmlFragment("content").insert(0, [gaugeElement({ level: 3 as unknown as string })]);
    Y.applyUpdate(doc, Y.encodeStateAsUpdate(older));
    expect((fragment.get(0) as Y.XmlElement).getAttributes()).toEqual({
      percent: 30,
      blockVersion: 3,
    });
    stop();
  });

  it("reads elements as the editor would", () => {
    const element = new Y.XmlElement("box");
    const text = new Y.XmlText();
    element.insert(0, [text]);
    new Y.Doc().getXmlFragment("content").insert(0, [element]);
    text.insert(0, "Hi ", {});
    text.insert(3, "there", { bold: {}, "comment--a1": { id: "c" } });
    expect(elementJSON(element)).toEqual({
      type: "box",
      attrs: {},
      content: [
        { type: "text", text: "Hi " },
        {
          type: "text",
          text: "there",
          marks: [{ type: "bold" }, { type: "comment", attrs: { id: "c" } }],
        },
      ],
    });
  });
});

const Gauge = Node.create({
  name: "gauge",
  group: "block",
  atom: true,
  addAttributes: () => ({ percent: { default: 0 } }),
  parseHTML: () => [{ tag: "div[data-gauge]" }],
  renderHTML: () => ["div", { "data-gauge": "" }],
});
const Paragraph = Node.create({
  name: "paragraph",
  group: "block",
  content: "inline*",
  addAttributes: () => ({ percent: { default: null } }),
  renderHTML: () => ["p", 0],
});
const editors: Editor[] = [];
afterEach(() => {
  for (const editor of editors.splice(0)) editor.destroy();
});

function mount(content: BlockNode): Editor {
  const editor = new Editor({
    extensions: [
      Document,
      Text,
      Paragraph,
      Gauge,
      blockVersions(
        new Map([
          ["gauge", 3],
          ["paragraph", 1],
        ]),
        new Set(["gauge"]),
      ),
    ],
    content: content as JSONContent,
  });
  editors.push(editor);
  return editor;
}

describe("in the editor", () => {
  it("stamps new blocks with the current version", () => {
    const editor = mount({ type: "doc", content: [{ type: "paragraph" }] });
    editor.commands.insertContent({ type: "gauge" });
    const json = editor.getJSON().content?.find((n) => n.type === "gauge");
    expect(json?.attrs?.blockVersion).toBe(3);
  });

  it("keeps the version of blocks without migrations, and stamps none on new ones", () => {
    const editor = mount({
      type: "doc",
      content: [{ type: "paragraph", attrs: { blockVersion: 1 } }, { type: "paragraph" }],
    });
    const [kept, plain] = editor.getJSON().content ?? [];
    expect(kept?.attrs?.blockVersion).toBe(1);
    expect(plain?.attrs?.blockVersion).toBeNull();
  });

  it("keeps a newer block of a type without migrations unchanged", () => {
    const editor = mount({
      type: "doc",
      content: [
        { type: "paragraph", attrs: { blockVersion: 2 }, content: [{ type: "text", text: "a" }] },
      ],
    });
    const before = editor.state.doc.toJSON();
    editor.commands.insertContentAt(1, "b");
    expect(editor.state.doc.toJSON()).toEqual(before);
  });

  it("keeps a newer block unchanged and shows a notice", () => {
    const editor = mount({
      type: "doc",
      content: [
        { type: "gauge", attrs: { percent: 1, blockVersion: 9 } },
        { type: "paragraph", content: [{ type: "text", text: "x" }] },
      ],
    });
    const before = editor.state.doc.toJSON();
    editor.commands.command(({ tr }) => {
      tr.setNodeMarkup(0, undefined, { percent: 50, blockVersion: 9 });
      return true;
    });
    expect(editor.state.doc.toJSON()).toEqual(before);
    expect(editor.view.dom.querySelector(".trameo-newer-notice")?.textContent).toMatch(/gauge/);
    // It can still be deleted as a whole.
    editor.commands.command(({ tr }) => {
      tr.delete(0, editor.state.doc.firstChild?.nodeSize ?? 0);
      return true;
    });
    expect(editor.state.doc.firstChild?.type.name).toBe("paragraph");
  });
});

describe("registry", () => {
  const module = (migrations: BlockDefinition["migrations"]) => ({
    id: "gauges",
    name: "Gauges",
    blocks: [{ type: "gauge", version: 3, extensions: [Gauge], migrations }],
  });

  const text = {
    id: "text",
    name: "Text",
    blocks: [{ type: "paragraph", version: 1, extensions: [Paragraph] }],
  };

  it("refuses a module whose steps are outside its versions", () => {
    const registry = new BlockRegistry([text, module({ 5: (n) => n.attrs ?? {} })]);
    expect(registry.modules.map((m) => m.id)).toEqual(["text"]);
    expect(registry.refused[0]).toMatch(/gauge.*version 5/);
  });

  it("converts old blocks as migrated, newer ones as unknown", () => {
    const registry = new BlockRegistry([text, module(gauge.migrations)]);
    expect(registry.versions.get("gauge")?.version).toBe(3);
    const doc: BlockNode = {
      type: "doc",
      content: [
        { type: "gauge", attrs: { level: 2 } },
        { type: "gauge", attrs: { percent: 1, blockVersion: 9 } },
      ],
    };
    expect(registry.toMarkdown(doc)).toBe(
      '<!-- trameo:gauge {"blockVersion":3,"percent":20} -->\n\n<!-- trameo:gauge {"blockVersion":9,"percent":1} -->\n',
    );
  });
});
