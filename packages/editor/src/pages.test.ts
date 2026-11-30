import { describe, expect, it } from "vitest";
import { MarkdownSerializer } from "./markdown.ts";
import { anchorOf, headingsOf } from "./pages.ts";

describe("ancres", () => {
  it("suivent la règle de GitHub, accents compris", () => {
    expect(anchorOf("Installer Trameo")).toBe("installer-trameo");
    expect(anchorOf("  Étape 2 : l'import ! ")).toBe("étape-2--limport-");
    expect(anchorOf("snake_case et tirets-courts")).toBe("snake_case-et-tirets-courts");
  });

  it("relèvent les titres d'un document, même imbriqués", () => {
    const doc = {
      content: [
        {
          type: "heading",
          attrs: { level: 2 },
          content: [
            { type: "text", text: "Un " },
            { type: "text", text: "titre" },
          ],
        },
        {
          type: "callout",
          content: [
            { type: "heading", attrs: { level: 4 }, content: [{ type: "text", text: "Dedans" }] },
          ],
        },
        { type: "heading", attrs: { level: 1 } },
      ],
    };
    expect(headingsOf(doc)).toEqual([
      { text: "Un titre", level: 2, anchor: "un-titre" },
      { text: "Dedans", level: 4, anchor: "dedans" },
    ]);
  });
});

describe("conversion d'une page", () => {
  const serializer = new MarkdownSerializer(
    new Map([
      [
        "paragraph",
        {
          type: "paragraph",
          version: 1,
          extensions: [],
          toMarkdown: (node, ctx) => ctx.inline(node),
        },
      ],
      [
        "note",
        {
          type: "note",
          version: 1,
          extensions: [],
          toMarkdown: (node, ctx) => ctx.footnote(String(node.attrs?.text ?? "")),
        },
      ],
      [
        "lien",
        {
          type: "lien",
          version: 1,
          extensions: [],
          toMarkdown: (node, ctx) => ctx.pageTitle(String(node.attrs?.id)) ?? "?",
        },
      ],
    ]),
    new Map(),
  );
  const doc = {
    type: "doc",
    content: [
      {
        type: "paragraph",
        content: [
          { type: "lien", attrs: { id: "p1" } },
          { type: "note", attrs: { text: "a" } },
        ],
      },
    ],
  };

  it("numérote les notes à partir de 1 à chaque conversion", () => {
    const options = { pageTitle: (id: string) => (id === "p1" ? "Titre" : null) };
    expect(serializer.document(doc, options)).toBe("Titre[^1]\n\n[^1]: a\n");
    expect(serializer.document(doc)).toBe("?[^1]\n\n[^1]: a\n");
  });
});
