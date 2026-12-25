import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { buildWiki, convertLinks, pageName } from "./user-wiki.mjs";

test("pageName: language prefix, colons as dashes, spaces as hyphens", () => {
  assert.equal(pageName("en", "Getting started"), "EN-Getting-started");
  assert.equal(pageName("fr", "Leçon 1 : une première page"), "FR-Leçon-1-–-une-première-page");
});

test("convertLinks: pages, anchors, images, repository files, code left alone", () => {
  const names = new Map([
    ["en/organize/tags.md", "EN-Tags"],
    ["en/pages.md", "EN-Pages"],
  ]);
  const text = [
    "See [tags](tags.md#colors) and [pages](../pages.md).",
    "![The tree](../images/tree.png)",
    "[README](../../../../README.md) · [web](https://example.com) · [here](#top)",
    "`[not](a-link.md)`",
    "```",
    "[not](either.md)",
    "```",
  ].join("\n");
  assert.equal(
    convertLinks(text, "en/organize/folders.md", names, "v1.2.3"),
    [
      "See [tags](EN-Tags#colors) and [pages](EN-Pages).",
      "![The tree](https://raw.githubusercontent.com/wiki/amigne/trameo/en/images/tree.png)",
      "[README](https://github.com/amigne/trameo/blob/v1.2.3/README.md) · [web](https://example.com) · [here](#top)",
      "`[not](a-link.md)`",
      "```",
      "[not](either.md)",
      "```",
    ].join("\n"),
  );
});

test("convertLinks: a link to a missing page fails", () => {
  assert.throws(
    () => convertLinks("[x](missing.md)", "en/pages.md", new Map(), "v1.2.3"),
    /no page/,
  );
});

test("buildWiki: pages with a language switch, images, home, sidebar, stale pages removed", () => {
  const docs = mkdtempSync(join(tmpdir(), "docs-"));
  for (const [lang, index, page, lesson] of [
    ["en", "Guide", "Pages", "Lesson 1: start"],
    ["fr", "Guide FR", "Pages", "Leçon 1 : début"],
  ]) {
    mkdirSync(join(docs, lang, "tutorial"), { recursive: true });
    mkdirSync(join(docs, lang, "images"));
    writeFileSync(
      join(docs, lang, "README.md"),
      `# ${index}\n\n- [p](pages.md)\n- [t](tutorial/README.md)\n`,
    );
    writeFileSync(join(docs, lang, "pages.md"), `# ${page}\n\n![i](images/a.png)\n`);
    writeFileSync(
      join(docs, lang, "tutorial/README.md"),
      `# Tutorial\n\n- [l](01.md)\n- [p](../pages.md)\n`,
    );
    writeFileSync(join(docs, lang, "tutorial/01.md"), `# ${lesson}\n`);
    writeFileSync(join(docs, lang, "images/a.png"), "png");
  }
  const out = mkdtempSync(join(tmpdir(), "wiki-"));
  writeFileSync(join(out, "Old-page.md"), "stale");
  buildWiki(out, "v1.2.3", docs);
  const read = (name) => readFileSync(join(out, name), "utf8");
  assert.match(read("EN-Pages.md"), /^_\[Français\]\(FR-Pages\)_\n\n# Pages/);
  assert.equal(read("en/images/a.png"), "png");
  assert.match(read("_Footer.md"), /tree\/v1\.2\.3\/docs\/users/);
  assert.match(read("Home.md"), /\(EN-Guide\)/);
  const sidebar = read("_Sidebar.md");
  assert.match(sidebar, /- \[Lesson 1 – start\]\(EN-Lesson-1-–-start\)/);
  assert.equal(sidebar.match(/\(EN-Pages\)/g).length, 1);
  assert.throws(() => read("Old-page.md"));
});
