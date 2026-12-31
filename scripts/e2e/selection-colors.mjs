/**
 * Selected text is easy to read (#1044): the contrast is measured on what the browser draws,
 * in the light and dark themes, for plain text, links, code, colored and highlighted text,
 * a table and a text field.
 *
 * Runs against a disposable Trameo whose administrator account exists:
 *   TRAMEO_URL=http://localhost:8080 TRAMEO_ADMIN_EMAIL=… TRAMEO_ADMIN_PASSWORD=… \
 *     node scripts/e2e/selection-colors.mjs
 */
import { chromium, firefox, webkit } from "playwright-core";
import { zip } from "../docs-screenshots/content.mjs";
import { BASE, check, log, ok, shareCookies, signIn } from "./harness.mjs";

const TITLE = `Selection${Date.now()}`;
const PAGE = `# ${TITLE}

Plainword here.

A [linkedword](https://example.org) here.

Some \`inlineword\` here.

\`\`\`python
import blockword
\`\`\`

> [!NOTE]
> Calloutword here.

| Columnword | Other |
| --- | --- |
| Cellword | Text |

Redword here.

Markedword here.
`;
const WORDS = [
  "Plainword",
  "linkedword",
  "inlineword",
  "import",
  "blockword",
  "Calloutword",
  "Cellword",
  "Redword",
  "Markedword",
];

const admin = await signIn();
await ok(
  await admin.patch("/api/v1/me", { data: { preferences: { locale: "en-US" } } }),
  "language",
);
const space = (await ok(await admin.get("/api/v1/workspaces"), "workspaces")).find(
  (w) => w.personal,
);
const job = await ok(
  await admin.post(`/api/v1/workspaces/${space.id}/imports?source=markdown&name=s.zip`, {
    headers: { "content-type": "application/zip" },
    data: zip({ [`Selection/${TITLE}.md`]: PAGE }),
  }),
  "import",
);
for (let i = 0; ; i++) {
  const state = await ok(await admin.get(`/api/v1/imports/${job.id}`), "import status");
  if (state.status === "done") break;
  if (state.status === "failed" || i > 120) throw new Error(`import: ${state.status}`);
  await new Promise((resolve) => setTimeout(resolve, 500));
}
const page = (await ok(await admin.get(`/api/v1/workspaces/${space.id}/pages`), "pages")).find(
  (p) => p.title === TITLE,
);

/** Where a word of the page is, scrolled to the middle and selected (a click opens a link). */
const find = (tab, word) =>
  tab.evaluate((wanted) => {
    const texts = document.createTreeWalker(
      document.querySelector(".ProseMirror"),
      NodeFilter.SHOW_TEXT,
    );
    while (texts.nextNode()) {
      const node = texts.currentNode;
      const at = node.data.indexOf(wanted);
      if (at < 0) continue;
      node.parentElement.scrollIntoView({ block: "center", behavior: "instant" });
      const range = document.createRange();
      range.setStart(node, at);
      range.setEnd(node, at + wanted.length);
      getSelection().removeAllRanges();
      getSelection().addRange(range);
      const { x, y, width, height } = range.getBoundingClientRect();
      return { x, y, width, height };
    }
    throw new Error(`not found: ${wanted}`);
  }, word);

const middle = (box) => [box.x + box.width / 2, box.y + box.height / 2];

/** Contrast between the color that fills `box` and the color farthest from it: its text. */
async function drawn(tab, box) {
  const clip = { x: box.x + 1, y: box.y + 2, width: box.width - 2, height: box.height - 4 };
  const image = (await tab.screenshot({ clip })).toString("base64");
  return tab.evaluate(async (data) => {
    const bytes = Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
    const picture = await createImageBitmap(new Blob([bytes], { type: "image/png" }));
    const canvas = new OffscreenCanvas(picture.width, picture.height);
    const context = canvas.getContext("2d");
    context.drawImage(picture, 0, 0);
    const pixels = context.getImageData(0, 0, picture.width, picture.height).data;
    const counts = new Map();
    for (let i = 0; i < pixels.length; i += 4) {
      const color = `${pixels[i]},${pixels[i + 1]},${pixels[i + 2]}`;
      counts.set(color, (counts.get(color) ?? 0) + 1);
    }
    const luminance = (color) => {
      const [r, g, b] = color.split(",").map((v) => {
        const c = Number(v) / 255;
        return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
      });
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const contrast = (a, b) => {
      const [dark, light] = [luminance(a), luminance(b)].sort((x, y) => x - y);
      return (light + 0.05) / (dark + 0.05);
    };
    const [background] = [...counts].sort((a, b) => b[1] - a[1])[0];
    const text = Math.max(...[...counts.keys()].map((color) => contrast(color, background)));
    return { background, text };
  }, image);
}

/** Selects a word and gives it a color of the panel. */
async function paint(tab, word, group) {
  await tab.mouse.dblclick(...middle(await find(tab, word)));
  await tab.getByRole("button", { name: "Color and highlight", exact: true }).click();
  await tab.getByRole("button", { name: `${group}: Red`, exact: true }).click();
  await tab.keyboard.press("ArrowRight");
}

let painted = false;
for (const [name, engine] of [
  ["chromium", chromium],
  ["firefox", firefox],
  ["webkit", webkit],
]) {
  const browser = await engine.launch();
  try {
    for (const colorScheme of ["light", "dark"]) {
      const context = await browser.newContext({
        baseURL: BASE,
        viewport: { width: 1280, height: 900 },
        deviceScaleFactor: 2,
        colorScheme,
      });
      await shareCookies(admin, context);
      const tab = await context.newPage();
      await tab.goto(`/p/${page.id}`);
      await tab.getByText("Plainword").waitFor();
      await tab.waitForTimeout(1000);
      if (!painted) {
        await paint(tab, "Redword", "Text color");
        await paint(tab, "Markedword", "Highlight");
        await tab.waitForTimeout(1000);
        painted = true;
      }
      const fills = new Set();
      const plain = await tab.evaluate(() => getComputedStyle(document.body).backgroundColor);
      const rgb = (color) => color.match(/\d+/g).slice(0, 3).map(Number);
      const near = (a, b) => rgb(a).every((value, i) => Math.abs(value - rgb(b)[i]) <= 2);
      /** The selection is drawn a moment after it is made: like the ones before, or, for the
       * first one, unlike the page. */
      const isDrawn = (color) =>
        fills.size === 0 ? !near(color, plain) : [...fills].some((fill) => near(color, fill));
      const measure = async (what, box) => {
        const end = Date.now() + 5000;
        let { background, text } = await drawn(tab, box);
        while (!isDrawn(background) && Date.now() < end) {
          await tab.waitForTimeout(100);
          ({ background, text } = await drawn(tab, box));
        }
        fills.add(background);
        check(text >= 4.5, `${name}, ${colorScheme}: ${what} at ${text.toFixed(1)}:1`);
      };
      await tab.locator(".ProseMirror").first().focus();
      await tab.waitForTimeout(100);
      for (const word of WORDS) {
        const box = await find(tab, word);
        await tab.waitForTimeout(100);
        const selected = await tab.evaluate(() => getSelection().toString().trim());
        if (selected !== word) throw new Error(`selected “${selected}” instead of “${word}”`);
        await measure(word, box);
      }
      const title = tab.getByLabel("Page title");
      await title.scrollIntoViewIfNeeded();
      await title.focus();
      await title.selectText();
      await tab.waitForTimeout(100);
      const field = await title.boundingBox();
      await measure("the title", { ...field, x: field.x + 4, width: 120 });
      // The color of Trameo, not the one of the system, and the same under every text.
      check(fills.size <= 2, `${name}, ${colorScheme}: one background (${[...fills].join(" ")})`);
      await context.close();
    }
  } finally {
    await browser.close();
  }
}
await admin.dispose();
log("selection colors: all checks passed");
