import { describe, expect, it } from "vitest";
import { MarkdownSerializer } from "./markdown.ts";
import { anchorOf, headingsOf, instancePageTarget, linkText } from "./pages.ts";

describe("ancres", () => {
  it("follow GitHub's rule, accents included", () => {
    expect(anchorOf("Installer Trameo")).toBe("installer-trameo");
    expect(anchorOf("  Étape 2 : l'import ! ")).toBe("étape-2--limport-");
    expect(anchorOf("snake_case et tirets-courts")).toBe("snake_case-et-tirets-courts");
  });

  it("find the headings of a document, even nested", () => {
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

describe("conversion of a page", () => {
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

  it("numbers the footnotes from 1 on each conversion", () => {
    const options = { pageTitle: (id: string) => (id === "p1" ? "Titre" : null) };
    expect(serializer.document(doc, options)).toBe("Titre[^1]\n\n[^1]: a\n");
    expect(serializer.document(doc)).toBe("?[^1]\n\n[^1]: a\n");
  });
});

describe("instancePageTarget (#782)", () => {
  const base = "https://notes.example/p/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
  const id = "11111111-1111-1111-1111-111111111111";

  it("recognizes relative and same-origin page addresses, with the anchor", () => {
    expect(instancePageTarget(`/p/${id}`, base)).toEqual({ id, anchor: null });
    expect(instancePageTarget(`https://notes.example/p/${id}#intro`, base)).toEqual({
      id,
      anchor: "intro",
    });
    expect(instancePageTarget(`/p/${id.toUpperCase()}`, base)).toEqual({ id, anchor: null });
  });

  it("leaves another site, other paths and same-page anchors alone", () => {
    expect(instancePageTarget(`https://other.example/p/${id}`, base)).toBeNull();
    expect(instancePageTarget("https://notes.example/help", base)).toBeNull();
    expect(instancePageTarget("/p/not-a-uuid", base)).toBeNull();
    expect(instancePageTarget("#heading", base)).toBeNull();
    expect(instancePageTarget("mailto:a@b.c", base)).toBeNull();
  });
});

describe("linkText (#4)", () => {
  const attrs = { label: null, alias: "Alias1", title: "Ancien" };
  it("shows the alias while the page keeps it", () => {
    expect(linkText(attrs, { title: "Test1", aliases: ["ALIAS1"] })).toBe("Alias1");
  });
  it("falls back to the current title once the alias is gone", () => {
    expect(linkText(attrs, { title: "Test1", aliases: [] })).toBe("Test1");
    expect(linkText(attrs, { title: null, aliases: [] })).toBe("Ancien");
  });
  it("keeps the alias when the aliases are not known, and a label always", () => {
    expect(linkText(attrs, { title: "Test1", aliases: null })).toBe("Alias1");
    expect(linkText({ ...attrs, label: "Texte" }, { title: "Test1", aliases: [] })).toBe("Texte");
  });
});
