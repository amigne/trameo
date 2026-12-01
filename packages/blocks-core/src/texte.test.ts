// @vitest-environment happy-dom
/**
 * Blocs de texte de l'étape 8b (ADR 0009) : commandes de l'éditeur, écriture dans Yjs et
 * export Markdown du document obtenu.
 */
import { Editor } from "@tiptap/core";
import { type BlockNode, BlockRegistry, EMPTY_UNKNOWN, editorExtensions } from "@trameo/editor";
import { afterEach, describe, expect, it } from "vitest";
import * as Y from "yjs";
import { languageOf } from "./code.tsx";
import { coreModule } from "./index.ts";
import { taskMarker, taskSuffix } from "./tasks.tsx";

const registry = new BlockRegistry([coreModule]);
const editors: Editor[] = [];

afterEach(() => {
  for (const editor of editors.splice(0)) editor.destroy();
});

function mount(): { editor: Editor; doc: Y.Doc } {
  const doc = new Y.Doc();
  const editor = new Editor({
    element: document.createElement("div"),
    extensions: editorExtensions({ registry, doc, unknown: EMPTY_UNKNOWN }),
  });
  editors.push(editor);
  return { editor, doc };
}

function markdown(editor: Editor): string {
  return registry.toMarkdown(editor.getJSON() as BlockNode);
}

describe("blocs de texte enrichis", () => {
  it("accepte les titres 4 à 6", () => {
    const { editor } = mount();
    editor.commands.setContent("<h4>Quatre</h4><h6>Six</h6>");
    expect(markdown(editor)).toBe("#### Quatre\n\n###### Six\n");
  });

  it("aligne paragraphes et titres, à gauche par défaut", () => {
    const { editor, doc } = mount();
    editor.commands.setContent("<h2>Titre</h2><p>Texte</p>");
    editor.chain().setTextSelection(1).setTextAlign("center").run();
    editor.chain().setTextSelection(8).setTextAlign("justify").run();
    const [heading, para] = editor.getJSON().content ?? [];
    expect(heading?.attrs?.textAlign).toBe("center");
    expect(para?.attrs?.textAlign).toBe("justify");
    expect(doc.getXmlFragment("content").toString()).toContain('textAlign="center"');
    editor.chain().setTextSelection(1).unsetTextAlign().run();
    expect(editor.getJSON().content?.[0]?.attrs?.textAlign ?? null).toBeNull();
    // Rien n'est écrit pour un bloc revenu à gauche : seul le paragraphe justifié garde l'attribut.
    expect(doc.getXmlFragment("content").toString()).toMatch(
      /^<heading level="2">Titre<\/heading><paragraph textAlign="justify">/,
    );
    expect(markdown(editor)).toBe("## Titre\n\nTexte\n");
  });

  it("surligne, colore, met en exposant", () => {
    const { editor } = mount();
    editor.commands.setContent("<p>abc</p>");
    editor.chain().setTextSelection({ from: 1, to: 2 }).setHighlight("green").run();
    editor.chain().setTextSelection({ from: 2, to: 3 }).setTextColor("red").run();
    editor.chain().setTextSelection({ from: 3, to: 4 }).toggleSuperscript().run();
    const [para] = editor.getJSON().content ?? [];
    expect(para?.content?.map((t) => t.marks)).toEqual([
      [{ type: "highlight", attrs: { color: "green" } }],
      [{ type: "textColor", attrs: { color: "red" } }],
      [{ type: "superscript" }],
    ]);
    expect(markdown(editor)).toBe("<mark>a</mark>b<sup>c</sup>\n");
  });

  it("insère un tableau avec en-tête, puis une ligne et une couleur de cellule", () => {
    const { editor } = mount();
    editor.commands.insertTable({ rows: 2, cols: 2, withHeaderRow: true });
    editor.commands.addRowAfter();
    editor.commands.setCellAttribute("background", "blue");
    expect(markdown(editor)).toBe("|  |  |\n| --- | --- |\n|  |  |\n|  |  |\n");
    expect(JSON.stringify(editor.getJSON())).toContain('"background":"blue"');
  });

  it("range la sélection dans un bloc repliable", () => {
    const { editor } = mount();
    editor.commands.setContent("<p>Contenu</p>");
    editor.commands.setDetails();
    expect(markdown(editor)).toBe("<details>\n<summary></summary>\n\nContenu\n\n</details>\n");
  });

  it("garde formules, notes et liens de page dans le document partagé", () => {
    const { editor, doc } = mount();
    editor.commands.setContent({
      type: "doc",
      content: [
        {
          type: "paragraph",
          content: [
            { type: "mathInline", attrs: { latex: "x^2" } },
            { type: "text", text: " et " },
            { type: "pageLink", attrs: { pageId: "p1", title: "Guide", anchor: "fin" } },
            { type: "footnote", attrs: { note: "Voir aussi" } },
          ],
        },
        { type: "mathBlock", attrs: { latex: "a+b" } },
      ],
    });
    // Yjs écrit les noms des nœuds en minuscules dans `toString` seulement.
    const xml = doc.getXmlFragment("content").toString();
    expect(xml).toContain('<mathinline latex="x^2">');
    expect(xml).toContain('pageId="p1"');
    expect(xml).toContain('note="Voir aussi"');
    expect(markdown(editor)).toBe(
      "$x^2$ et [Guide](/p/p1#fin)[^1]\n\n$$\na+b\n$$\n\n[^1]: Voir aussi\n",
    );
  });

  it("enrichit encadrés, tâches et code sans perdre les anciens attributs", () => {
    const { editor } = mount();
    editor.commands.setContent({
      type: "doc",
      content: [
        {
          type: "callout",
          attrs: { tone: "bug", title: "Bogue connu", fold: "closed" },
          content: [{ type: "paragraph", content: [{ type: "text", text: "Contourner" }] }],
        },
        {
          type: "taskList",
          content: [
            {
              type: "taskItem",
              attrs: { checked: false, status: "doing", assignee: "Léa" },
              content: [{ type: "paragraph", content: [{ type: "text", text: "Tâche" }] }],
            },
          ],
        },
        {
          type: "codeBlock",
          attrs: { language: "ts", title: "a.ts", lineNumbers: true },
          content: [{ type: "text", text: "let a = 1;" }],
        },
      ],
    });
    expect(markdown(editor)).toBe(
      '> [!BUG]- Bogue connu\n> Contourner\n\n- [/] Tâche @Léa\n\n```ts title="a.ts"\nlet a = 1;\n```\n',
    );
  });
});

describe("aides", () => {
  it("reconnaît les langages par leur nom ou un alias", () => {
    expect(languageOf("py")?.id).toBe("python");
    expect(languageOf(" TypeScript ")?.id).toBe("typescript");
    expect(languageOf("html")?.id).toBe("xml");
    expect(languageOf("cobol")).toBeNull();
  });

  it("code le statut des tâches comme Obsidian", () => {
    expect(taskMarker({ checked: true, status: "cancelled" })).toBe("x");
    expect(taskMarker({ status: "doing" })).toBe("/");
    expect(taskMarker({ status: "cancelled" })).toBe("-");
    expect(taskMarker({ status: "?" })).toBe("?");
    expect(taskMarker({ status: "x" })).toBe(" ");
    expect(taskSuffix({ assignee: " Jean  Dupont ", due: "2026-02-30" })).toBe(
      "@Jean Dupont 📅 2026-02-30",
    );
  });
});
