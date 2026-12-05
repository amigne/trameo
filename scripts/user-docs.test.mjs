import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { afterEach, describe, test } from "node:test";
import { checkUserDocs, headingAnchors, labelMatcher, parseMarkdown } from "./user-docs.mjs";

describe("parseMarkdown", () => {
  test("reads headings, links, images and bold labels", () => {
    const doc = parseMarkdown(
      [
        "# Pages",
        "",
        "Click **New page**, then see [folders](organize/folders.md#tree).",
        "![The sidebar](images/sidebar.png)",
        '<img src="images/menu.png" alt="">',
        "## Trash ##",
      ].join("\n"),
    );
    assert.deepEqual(
      doc.headings.map((h) => [h.level, h.text, h.line]),
      [
        [1, "Pages", 1],
        [2, "Trash", 6],
      ],
    );
    assert.deepEqual(
      doc.links.map((l) => [l.target, l.line]),
      [["organize/folders.md#tree", 3]],
    );
    assert.deepEqual(
      doc.images.map((i) => i.target),
      ["images/sidebar.png", "images/menu.png"],
    );
    assert.deepEqual(
      doc.labels.map((l) => [l.text, l.line]),
      [["New page", 3]],
    );
  });

  test("ignores code, inline code and HTML comments, keeping line numbers", () => {
    const doc = parseMarkdown(
      [
        "```md",
        "# Not a heading",
        "**not a label** [no](link.md)",
        "```",
        "Use `**raw**` here. <!-- **hidden** -->",
        "~~~",
        "## Still code",
        "~~~",
        "Then **Save**.",
      ].join("\n"),
    );
    assert.deepEqual(doc.headings, []);
    assert.deepEqual(doc.links, []);
    assert.deepEqual(
      doc.labels.map((l) => [l.text, l.line]),
      [["Save", 9]],
    );
  });
});

describe("labelMatcher", () => {
  const matches = labelMatcher(["New page", "Move “{{name}}”", "  ", "Import notes…"]);

  test("matches exact texts", () => {
    assert.equal(matches("New page"), true);
    assert.equal(matches("Import notes…"), true);
    assert.equal(matches("New Page"), false);
    assert.equal(matches("Import notes"), false);
  });

  test("lets placeholders take any value", () => {
    assert.equal(matches("Move “Notes”"), true);
    assert.equal(matches("Move Notes"), false);
  });
});

describe("headingAnchors", () => {
  test("makes GitHub's anchors", () => {
    const anchors = headingAnchors(
      ["The “/” menu", "Le menu « / »", "Médias et fichiers", "Code `x`", "Notes", "Notes"].map(
        (text) => ({ text }),
      ),
    );
    assert.deepEqual(
      [...anchors],
      ["the--menu", "le-menu---", "médias-et-fichiers", "code-x", "notes", "notes-1"],
    );
  });
});

describe("checkUserDocs", () => {
  let dir;
  const write = (files) => {
    dir = mkdtempSync(join(tmpdir(), "user-docs-"));
    for (const [path, content] of Object.entries(files)) {
      mkdirSync(dirname(join(dir, path)), { recursive: true });
      writeFileSync(join(dir, path), content);
    }
    return dir;
  };
  const catalogs = new Map([
    ["en", ["New page", "Trash"]],
    ["fr", ["Nouvelle page", "Corbeille"]],
  ]);
  afterEach(() => rmSync(dir, { recursive: true, force: true }));

  test("accepts aligned languages", () => {
    const docsDir = write({
      "README.md": "Not a language: ignored.",
      "en/README.md": "# Trameo\n\nClick **New page**. See [pages](pages.md#create).\n",
      "en/pages.md": "# Pages\n\n## Create\n\n![Tree](images/tree.png)\n",
      "en/images/tree.png": "",
      "fr/README.md": "# Trameo\n\nCliquez **Nouvelle page**. Voir [les pages](pages.md#créer).\n",
      "fr/pages.md": "# Pages\n\n## Créer\n\n![Arbre](images/tree.png)\n",
      "fr/images/tree.png": "",
    });
    assert.deepEqual(checkUserDocs({ docsDir, catalogs }), []);
  });

  test("reports missing and extra files", () => {
    const docsDir = write({
      "en/README.md": "# A\n",
      "en/pages.md": "# B\n",
      "fr/README.md": "# A\n",
      "fr/extra.md": "# C\n",
    });
    assert.deepEqual(checkUserDocs({ docsDir, catalogs }), [
      "fr/pages.md: missing (exists in en/)",
      "fr/extra.md: not in en/ (every language has the same files)",
    ]);
  });

  test("reports the first heading that differs", () => {
    const docsDir = write({
      "en/README.md": "# A\n\n## B\n\n## C\n",
      "fr/README.md": "# A\n\n## B\n\n### C\n",
    });
    assert.deepEqual(checkUserDocs({ docsDir, catalogs }), [
      "fr/README.md: heading 3 should match “## C” (en/README.md:5), found “### C” (line 5)",
    ]);
  });

  test("reports differing links and images, and broken ones", () => {
    const docsDir = write({
      "en/README.md": "# A\n\n[x](pages.md) ![i](a.png)\n",
      "en/pages.md": "# P\n",
      "en/a.png": "",
      "fr/README.md": "# A\n\n[x](https://example.org) ![i](b.png)\n",
      "fr/pages.md": "# P\n",
      "fr/a.png": "",
    });
    assert.deepEqual(checkUserDocs({ docsDir, catalogs }), [
      "fr/README.md:3: broken link to b.png",
      "fr/README.md: relative links differ from en/: pages.md (1 vs 0)",
      "fr/README.md: images differ from en/: a.png (1 vs 0), b.png (0 vs 1)",
    ]);
  });

  test("reports anchors with no heading", () => {
    const docsDir = write({
      "en/README.md": "# A\n\n## Two words\n\n[ok](#two-words) [x](pages.md#none) [y](#nope)\n",
      "en/pages.md": "# P\n",
      "fr/README.md": "# A\n\n## Deux mots\n\n[ok](#deux-mots) [x](pages.md#none) [y](#non)\n",
      "fr/pages.md": "# P\n",
    });
    assert.deepEqual(checkUserDocs({ docsDir, catalogs }), [
      "en/README.md:5: no heading for the anchor of pages.md#none",
      "en/README.md:5: no heading for the anchor of #nope",
      "fr/README.md:5: no heading for the anchor of pages.md#none",
      "fr/README.md:5: no heading for the anchor of #non",
    ]);
  });

  test("reports labels missing from the catalog of their language", () => {
    const docsDir = write({
      "en/README.md": "# A\n\nOpen the **Trash**, then **Nouvelle page**.\n",
      "fr/README.md": "# A\n\nOuvrez la **Corbeille**, puis **Trash**.\n",
    });
    assert.deepEqual(checkUserDocs({ docsDir, catalogs }), [
      "en/README.md:3: “Nouvelle page” is not a text of the interface (en)",
      "fr/README.md:3: “Trash” is not a text of the interface (fr)",
    ]);
  });

  test("requires the reference language and a catalog per language", () => {
    assert.deepEqual(checkUserDocs({ docsDir: write({ "fr/README.md": "# A\n" }), catalogs }), [
      "en/: reference language directory missing",
    ]);
    rmSync(dir, { recursive: true, force: true });
    const docsDir = write({ "en/README.md": "# A\n", "de/README.md": "# A\n" });
    assert.deepEqual(checkUserDocs({ docsDir, catalogs }), [
      "de/: no message catalog for this language",
    ]);
  });
});
