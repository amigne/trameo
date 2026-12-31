/**
 * Screenshots of the user guide (#46), in each language of docs/users.
 *
 * Runs against a disposable Trameo started by run.sh, never against a real instance:
 * it sets the instance up and fills it with demo content.
 *   TRAMEO_URL=http://127.0.0.1:18090 TRAMEO_SETUP_CODE=XXXX-… node shoot.mjs
 */
import {
  cpSync,
  mkdirSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { contentOf, zip } from "./content.mjs";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const BASE = process.env.TRAMEO_URL ?? "http://127.0.0.1:18090";
const SETUP_CODE = process.env.TRAMEO_SETUP_CODE;
const LANGUAGES = (process.env.DOCS_LANGUAGES ?? "en,fr").split(",");
const LOCALES = { en: "en-US", fr: "fr-FR" };
const VIEWPORT = { width: 1280, height: 800 };
// Browsers of the "Devices" screenshot (#148).
const DESKTOP_AGENT =
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36";
const PHONE_AGENT =
  "Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/19.0 Mobile/15E148 Safari/604.1";
const LAPTOP_AGENT = "Mozilla/5.0 (X11; Linux x86_64; rv:150.0) Gecko/20100101 Firefox/150.0";

// --- Labels of the interface, in the language of the screenshots ------------------

function catalogOf(lang) {
  const catalog = new Map();
  for (const parent of ["apps", "packages", "extensions"]) {
    for (const name of readdirSync(join(ROOT, parent))) {
      try {
        const entries = JSON.parse(
          readFileSync(join(ROOT, parent, name, "locales", `${lang}.json`), "utf8"),
        );
        for (const [key, value] of Object.entries(entries)) catalog.set(key, value);
      } catch {
        // no catalog in this package
      }
    }
  }
  return catalog;
}

function translator(lang) {
  const catalog = lang === "en" ? new Map() : catalogOf(lang);
  return (key, vars = {}) => {
    const text = catalog.get(key) || key;
    return text.replace(/\{\{(\w+)\}\}/g, (_, name) => vars[name] ?? "");
  };
}

// Pages of the reading list (#889), the last one saved first in the list.
const READING = {
  en: {
    client: "Save to Trameo (Firefox)",
    pages: [
      {
        url: "https://food.example.org/pasteis-de-nata",
        title: "Pastéis de nata: the recipe, step by step",
        markdown: "A crisp crust, a cream just set.",
      },
      {
        url: "https://www.example.com/trams/line-28",
        title: "Line 28, the tram that climbs the hills",
        markdown: "It crosses the oldest districts of the city.",
      },
      {
        url: "https://travel.example.net/lisbon/viewpoints",
        title: "Five viewpoints to watch the sunset over Lisbon",
        markdown:
          "The city is built on hills, and each has its *miradouro*. Come an hour before sunset: the light changes quickly.\n\n## Senhora do Monte\n\nThe highest of all, above the Graça district. The view takes in the castle, the river and the bridge.",
        picture: true,
      },
    ],
  },
  fr: {
    client: "Enregistrer dans Trameo (Firefox)",
    pages: [
      {
        url: "https://food.example.org/fr/pasteis-de-nata",
        title: "Pastéis de nata : la recette pas à pas",
        markdown: "Une pâte croustillante, une crème à peine prise.",
      },
      {
        url: "https://www.example.com/fr/trams/ligne-28",
        title: "La ligne 28, le tram qui grimpe les collines",
        markdown: "Elle traverse les plus vieux quartiers de la ville.",
      },
      {
        url: "https://travel.example.net/fr/lisbonne/belvederes",
        title: "Cinq belvédères pour le coucher de soleil à Lisbonne",
        markdown:
          "La ville est bâtie sur des collines, et chacune a son *miradouro*. Venez une heure avant le coucher du soleil : la lumière change vite.\n\n## Senhora do Monte\n\nLe plus haut de tous, au-dessus du quartier de Graça. La vue embrasse le château, le fleuve et le pont.",
        picture: true,
      },
    ],
  },
};

// --- Helpers ----------------------------------------------------------------------

async function ok(response, what) {
  if (!response.ok()) throw new Error(`${what}: ${response.status()} ${await response.text()}`);
  return response.status() === 204 ? null : response.json();
}

async function until(what, check, timeout = 60_000) {
  const end = Date.now() + timeout;
  for (;;) {
    const value = await check();
    if (value) return value;
    if (Date.now() > end) throw new Error(`timeout: ${what}`);
    await new Promise((r) => setTimeout(r, 500));
  }
}

const settle = (page) => page.waitForTimeout(800);

// --- Content of one language ------------------------------------------------------

async function prepare(api, lang, t, page) {
  const content = contentOf(lang);
  await ok(
    // Properties shown on pages (#157), as in most screenshots.
    await api.patch("/api/v1/me", {
      data: { preferences: { locale: LOCALES[lang], show_properties: true } },
    }),
    "locale",
  );
  const workspace = await ok(
    await api.post("/api/v1/workspaces", {
      data: { name: lang === "fr" ? "Lisbonne 2027" : "Lisbon 2027" },
    }),
    "workspace",
  );
  const job = await ok(
    await api.post(`/api/v1/workspaces/${workspace.id}/imports?source=markdown&name=demo.zip`, {
      headers: { "content-type": "application/zip" },
      data: zip(content.files),
    }),
    "import",
  );
  const done = await until("import", async () => {
    const state = await ok(await api.get(`/api/v1/imports/${job.id}`), "import status");
    if (state.status === "failed") throw new Error(`import failed: ${state.error}`);
    return state.status === "done" || state.status === "succeeded" ? state : null;
  });
  const pages = async () => ok(await api.get(`/api/v1/workspaces/${workspace.id}/pages`), "pages");

  // The application opens on this workspace.
  const session = await ok(await api.get("/api/v1/auth/session"), "session");
  const userId = session.user?.id ?? session.id;
  await page.goto(`${BASE}/`);
  await page.evaluate(
    ([key, id]) => localStorage.setItem(key, JSON.stringify(id)),
    [`trameo.workspace.${userId}`, workspace.id],
  );

  // The imported folder gets the name of the tutorial.
  await page.goto(`${BASE}/p/${done.folder_id}`);
  const folderTitle = page.getByLabel(t("Folder title"));
  await folderTitle.fill(content.folder);
  await folderTitle.press("Enter");
  await settle(page);

  // The database: created in the interface, its rows through the API.
  const sidebarFolder = page.getByRole("treeitem", { name: content.folder }).first();
  await sidebarFolder.hover();
  await page
    .getByRole("button", { name: t("Actions on {{name}}", { name: content.folder }) })
    .click();
  await page.getByRole("menuitem", { name: t("Add a database") }).click();
  const dbTitle = page.getByLabel(t("Database title"));
  await dbTitle.waitFor();
  await dbTitle.fill(content.database);
  await dbTitle.press("Enter");
  const databaseId = page.url().split("/p/")[1];
  const columns = [
    [content.columns.status, t("Select")],
    [content.columns.day, t("Date")],
    [content.columns.cost, t("Number")],
  ];
  for (const [name, type] of columns) {
    await page.getByRole("button", { name: t("Add a column") }).click();
    await page.getByLabel(t("Property name")).fill(name);
    await page.getByRole("radio", { name: type, exact: true }).click();
    await page.getByRole("button", { name: t("Create"), exact: true }).click();
    await settle(page);
  }
  for (const row of content.rows) {
    await ok(
      await api.post(`/api/v1/databases/${databaseId}/rows`, {
        data: {
          title: row.title,
          values: {
            [content.columns.status]: row.status,
            [content.columns.day]: { start: row.day },
            [content.columns.cost]: row.cost,
          },
        },
      }),
      "row",
    );
  }
  const byTitle = async (title) => (await pages()).find((p) => p.title === title)?.id;
  return { content, workspace, databaseId, byTitle, api, userId };
}

// --- Screenshots ------------------------------------------------------------------

async function shoot(page, lang, t, data) {
  const out = join(ROOT, "docs/users", lang, "images");
  mkdirSync(out, { recursive: true });
  const save = async (name, target = page) => {
    await page.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
    await settle(page);
    await target.screenshot({ path: join(out, `${name}.png`) });
    console.log(`  ${lang}/images/${name}.png`);
  };
  const { content } = data;
  const tripTitle = lang === "fr" ? "Voyage à Lisbonne" : "Trip to Lisbon";
  const cityTitle = lang === "fr" ? "Lisbonne" : "Lisbon";

  // The interface: sidebar and an open page. Opening a subpage first unfolds the tree.
  const trip = await data.byTitle(tripTitle);
  const city = await data.byTitle(cityTitle);
  await page.goto(`${BASE}/p/${city}`);
  await page.locator(".ProseMirror").first().waitFor();
  await page
    .getByRole("treeitem", { name: tripTitle })
    .getByText(tripTitle, { exact: true })
    .first()
    .click();
  await page.waitForURL(`**/p/${trip}`);
  await page.locator(".ProseMirror").first().waitFor();
  await save("interface");

  // Tabs (#186): two pages of the tree opened in new tabs with the middle button, then
  // closed again.
  for (const title of ["Budget", cityTitle]) {
    await page
      .getByRole("treeitem", { name: title })
      .getByText(title, { exact: true })
      .first()
      .click({ button: "middle" });
    await page.getByRole("tab", { name: title, selected: true }).waitFor();
  }
  await page.locator(".ProseMirror").first().waitFor();
  await save("tabs");
  // More tabs than the bar can show (#1018): the bar in the middle of them, an arrow at each end.
  const others = [content.database, "Budget", tripTitle, cityTitle, content.folder];
  for (const title of [...others, ...others, ...others]) {
    await page
      .getByRole("treeitem", { name: title })
      .getByText(title, { exact: true })
      .first()
      .click({ button: "middle" });
    await page.getByRole("tab", { name: title, selected: true }).waitFor();
  }
  await page.getByRole("button", { name: t("Show the tabs on the left") }).click();
  await page.getByRole("button", { name: t("Show the tabs on the right") }).waitFor();
  await page.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
  await settle(page);
  await page.screenshot({
    path: join(out, "tabs-arrows.png"),
    clip: { x: 256, y: 0, width: VIEWPORT.width - 256, height: 72 },
  });
  console.log(`  ${lang}/images/tabs-arrows.png`);
  for (let i = 0; i < 3 * others.length; i++) await page.keyboard.press("Alt+KeyW");
  for (let i = 0; i < 2; i++) await page.keyboard.press("Alt+KeyW");
  await page.getByRole("tab", { name: tripTitle, selected: true }).waitFor();
  await page.waitForURL(`**/p/${trip}`);

  // The slash menu, on a new empty line above the first heading.
  const editor = page.locator(".ProseMirror").first();
  await editor.locator("h2").first().click();
  await page.keyboard.press("Home");
  await page.keyboard.press("Enter");
  await page.keyboard.press("ArrowUp");
  // Room under the line, so that the menu opens below it.
  await page.mouse.move(VIEWPORT.width / 2, VIEWPORT.height / 2);
  await page.mouse.wheel(0, 260);
  await page.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
  await settle(page);
  await page.keyboard.type("/");
  await save("slash-menu");
  await page.keyboard.press("Escape");
  await page.keyboard.press("Backspace");
  // The "[[" menu on the same line: the closest pages first, with where they are (#180).
  await page.keyboard.type("[[");
  await page.locator(".trameo-slash-footer").waitFor();
  await save("page-link-menu");
  await page.keyboard.press("Escape");
  await page.keyboard.press("Backspace");
  await page.keyboard.press("Backspace");
  await page.keyboard.press("Backspace");
  await page.mouse.move(VIEWPORT.width / 2, VIEWPORT.height / 2);
  await page.mouse.wheel(0, -2000);

  // The formatting toolbar, over a selected word.
  const firstParagraph = editor.locator("p").first();
  await firstParagraph.dblclick();
  await save("formatting-toolbar");
  await page.keyboard.press("Escape");

  // "Turn into synced block" on the "Ideas" heading and its list, then undone.
  const ideas = editor.locator("h2").first();
  const ideasTitle = (await ideas.textContent()) ?? "";
  await ideas.click();
  await page.keyboard.press("Home");
  for (let i = 0; i < 3; i++) await page.keyboard.press("Shift+ArrowDown");
  await page.keyboard.press("Shift+End");
  const turn = page.getByRole("button", { name: t("Turn into synced block") });
  await turn.waitFor();
  await turn.hover();
  await settle(page);
  await page.screenshot({ path: join(out, "turn-into-synced.png") });
  console.log(`  ${lang}/images/turn-into-synced.png`);
  await turn.click();
  const synced = editor.locator(".trameo-synced").first();
  await synced.locator(".ProseMirror h2", { hasText: ideasTitle }).waitFor();
  if (
    (await synced.locator(".ProseMirror li").count()) !== 3 ||
    (await synced.locator(".ProseMirror h2").count()) !== 1
  ) {
    throw new Error("the synced block does not hold the heading and its list");
  }
  // Its toolbar shows on hover.
  await synced.hover();
  await settle(page);
  // The bar sits above the block: the picture takes it too.
  const box = await synced.boundingBox();
  if (!box) throw new Error("synced block not shown");
  await page.screenshot({
    path: join(out, "synced-block.png"),
    clip: { x: box.x - 16, y: box.y - 44, width: box.width + 32, height: box.height + 60 },
  });
  console.log(`  ${lang}/images/synced-block.png`);
  await page.keyboard.press("Control+z");
  await until("undo", async () => (await editor.locator(".trameo-synced").count()) === 0);
  await editor.locator(":scope > h2", { hasText: ideasTitle }).waitFor();
  // A block selected with its handle offers it too.
  await editor.locator(":scope > h2", { hasText: ideasTitle }).hover();
  await page.getByRole("button", { name: t("Drag to move the block, click to select it") }).click();
  await turn.waitFor();
  // "Copy link to block" in the same bar (#61).
  const blockLink = page.getByRole("button", { name: t("Copy link to block") });
  await blockLink.hover();
  await settle(page);
  {
    const block = await editor.locator(":scope > h2", { hasText: ideasTitle }).boundingBox();
    if (!block) throw new Error("heading not shown");
    await page.screenshot({
      path: join(out, "copy-block-link.png"),
      clip: {
        x: block.x - 60,
        y: block.y - 80,
        width: block.width + 120,
        height: block.height + 120,
      },
    });
    console.log(`  ${lang}/images/copy-block-link.png`);
  }
  // The block gets an identifier, and its link scrolls to it and highlights it.
  await blockLink.click();
  const ideasBlock = editor.locator(":scope > h2", { hasText: ideasTitle });
  await until("block id", async () => (await ideasBlock.getAttribute("data-block-id")) !== null);
  const blockId = await ideasBlock.getAttribute("data-block-id");
  await page.goto(`${BASE}${new URL(page.url()).pathname}#${blockId}`);
  await page.locator(`.trameo-anchor-target[data-block-id="${blockId}"]`).waitFor();
  await page.keyboard.press("Escape");

  // Properties of a page.
  await page.goto(`${BASE}/p/${city}`);
  await page.getByRole("region", { name: t("Properties") }).waitFor();
  await save("properties");
  // Hidden behind their button (#157), then shown again for the next screenshots.
  await page.getByRole("button", { name: t("Hide properties") }).click();
  const showProperties = page.locator("button[data-properties-toggle][aria-expanded=false]");
  await showProperties.waitFor();
  await save("properties-hidden");
  await showProperties.click();
  await page.getByRole("region", { name: t("Properties") }).waitFor();
  await pagePropertyOrderScene(lang, t, out, page);
  // Width of the sidebar (#325): the arrows on its edge change it, kept in the account.
  {
    const nav = page.getByRole("navigation", { name: t("Main navigation") });
    const edge = page.getByRole("separator", { name: t("Width of the sidebar") });
    const before = (await nav.boundingBox())?.width ?? 0;
    await edge.focus();
    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("ArrowRight");
    await until(
      "wider sidebar",
      async () => ((await nav.boundingBox())?.width ?? 0) >= before + 30,
    );
    await page.waitForTimeout(1000);
    await page.reload();
    await nav.waitFor();
    const kept = (await nav.boundingBox())?.width ?? 0;
    if (kept < before + 30) throw new Error(`sidebar width not kept: ${before} → ${kept}`);
    await edge.dblclick();
    await until(
      "default sidebar",
      async () => Math.abs(((await nav.boundingBox())?.width ?? 0) - before) < 2,
    );
    console.log("  sidebar width: ok");
    await page.getByRole("region", { name: t("Properties") }).waitFor();
  }
  // Keyboard (#317): Tab out of an open value picker goes to the next field, Shift+Tab to
  // the previous one, the picker closed.
  {
    const region = page.getByRole("region", { name: t("Properties") });
    const pickers = region.locator('button[aria-haspopup="dialog"]');
    if ((await pickers.count()) >= 2) {
      const first = pickers.nth(0);
      const label = await first.getAttribute("aria-label");
      await first.click();
      await page.locator("[data-radix-popper-content-wrapper]").waitFor();
      await until("focus in the picker", () =>
        page.evaluate(
          () => !!document.activeElement?.closest("[data-radix-popper-content-wrapper]"),
        ),
      );
      await page.keyboard.press("Tab");
      await page.locator("[data-radix-popper-content-wrapper]").waitFor({ state: "detached" });
      const after = await region.evaluate((el) => ({
        inRegion: el.contains(document.activeElement),
        label: document.activeElement?.getAttribute("aria-label") ?? "",
        html: document.activeElement?.outerHTML.slice(0, 160) ?? "",
      }));
      if (!after.inRegion || after.label === label) {
        throw new Error(`Tab out of a property picker went to ${JSON.stringify(after)}`);
      }
      await page.keyboard.press("Shift+Tab");
      const back = await page.evaluate(() => document.activeElement?.getAttribute("aria-label"));
      if (back !== label) throw new Error(`Shift+Tab went to ${back}, not ${label}`);
      console.log("  keyboard between property fields: ok");
      await page.evaluate(() => document.activeElement?.blur());
    }
  }

  // Locked with the padlock of the header (#182), then unlocked again.
  await page.getByRole("button", { name: t("Page unlocked — lock it") }).click();
  const unlock = page.getByRole("button", { name: t("Page locked — unlock it") });
  await unlock.waitFor();
  await save("locked-page");
  await unlock.click();
  await page.getByRole("button", { name: t("Page unlocked — lock it") }).waitFor();

  // The database, as a table, as a kanban board and one record at a time.
  await page.goto(`${BASE}/p/${data.databaseId}`);
  await page
    .getByRole("button", { name: t("New row") })
    .first()
    .waitFor();
  await save("database-table");
  // The Columns list of the view, with the arrows that move a column (#199).
  await page.getByRole("button", { name: t("Columns") }).click();
  const columnsList = page.getByRole("dialog");
  await columnsList.getByText(t("Shown columns")).waitFor();
  await columnsList.locator("label").nth(1).hover();
  await settle(page);
  await page.screenshot({ path: join(out, "database-columns.png") });
  console.log(`  ${lang}/images/database-columns.png`);
  await page.keyboard.press("Escape");
  await columnsList.waitFor({ state: "detached" });
  // A header dragged onto another moves its column, "Move right" brings it back.
  {
    const headers = page.locator("thead th[data-column]");
    const order = async () => headers.evaluateAll((ths) => ths.map((th) => th.dataset.column));
    const before = await order();
    if (before.length < 3) throw new Error("not enough columns to move");
    const [first, , last] = before;
    await headers.nth(2).dragTo(headers.nth(0), { targetPosition: { x: 8, y: 10 } });
    await until("column dragged", async () => (await order())[0] === last);
    for (let i = 0; i < 2; i++) {
      await headers.filter({ hasText: last }).getByRole("button").first().click();
      await page.getByRole("menuitem", { name: t("Move right") }).click();
    }
    await until("column moved back", async () => (await order()).join() === before.join());
    if ((await order())[0] !== first) throw new Error("column order not restored");
  }
  await page.getByRole("button", { name: t("Add a view") }).click();
  await page.getByRole("menuitem", { name: t("Kanban") }).click();
  await page.getByRole("region", { name: t("Kanban") }).waitFor();
  await page.evaluate(() => document.activeElement?.blur());
  await save("database-kanban");
  await page.getByRole("button", { name: t("Add a view") }).click();
  await page.getByRole("menuitem", { name: t("Record") }).click();
  await page.getByRole("navigation", { name: t("Records") }).waitFor();
  await page.getByRole("button", { name: t("Next record") }).click();
  // The row gets some content, shown under its record.
  await page.getByRole("button", { name: t("Open as page") }).click();
  const rowEditor = page.locator(".ProseMirror").first();
  await rowEditor.waitFor();
  await rowEditor.click();
  await page.keyboard.type(data.content.recordNotes.join("\n"));
  await settle(page);
  await page.goBack();
  await page.getByRole("region", { name: t("Page preview") }).waitFor();
  await page.evaluate(() => document.activeElement?.blur());
  await save("database-record");

  // The search palette.
  await page.goto(`${BASE}/p/${trip}`);
  await page.locator(".ProseMirror").first().waitFor();
  await page.keyboard.press("Control+k");
  await page
    .getByPlaceholder(t("Search pages, their content, their properties…"))
    .fill(content.search);
  await page.waitForTimeout(1500);
  await save("search");
  await page.keyboard.press("Escape");

  // The menu of a page in the tree, on "Copy link".
  const tripRow = page.getByRole("treeitem", { name: tripTitle }).first();
  await tripRow.getByText(tripTitle, { exact: true }).first().hover();
  await tripRow
    .getByRole("button", { name: t("Actions on {{name}}", { name: tripTitle }) })
    .first()
    .click();
  const copyLink = page.getByRole("menuitem", { name: t("Copy link") });
  await copyLink.hover();
  await settle(page);
  await page.screenshot({ path: join(out, "copy-link.png") });
  console.log(`  ${lang}/images/copy-link.png`);
  await page.keyboard.press("Escape");

  // "Duplicate with subpages" in the same menu; the copy is then deleted for good.
  await tripRow.getByText(tripTitle, { exact: true }).first().hover();
  await tripRow
    .getByRole("button", { name: t("Actions on {{name}}", { name: tripTitle }) })
    .first()
    .click();
  const duplicate = page.getByRole("menuitem", { name: t("Duplicate with subpages") });
  await duplicate.hover();
  await settle(page);
  await page.screenshot({ path: join(out, "duplicate.png") });
  console.log(`  ${lang}/images/duplicate.png`);
  await duplicate.click();
  const copyTitle = t("{{name}} (copy)", { name: tripTitle });
  await page.waitForURL((url) => !url.pathname.endsWith(trip));
  await until(
    "copy title",
    async () => (await page.getByLabel(t("Page title")).inputValue()) === copyTitle,
  );
  await page.getByText(t("Duplicated."), { exact: true }).waitFor();
  await page.getByRole("button", { name: t("Page actions") }).click();
  await page.getByRole("menuitem", { name: t("Move to the trash") }).click();
  await page.getByRole("button", { name: t("Delete for good") }).click();
  await page.getByRole("button", { name: t("Yes, delete") }).click();
  await settle(page);
  await page.goto(`${BASE}/p/${trip}`);
  await page.locator(".ProseMirror").first().waitFor();

  // "Move to…" another workspace (#414): the confirmation, then back (nothing moves).
  await page.getByRole("button", { name: t("Page actions") }).click();
  await page.getByRole("menuitem", { name: t("Move to…") }).click();
  const moving = page.getByRole("dialog");
  await moving.getByRole("combobox", { name: t("Workspace") }).selectOption({ index: 1 });
  await moving.getByRole("button", { name: t("Root of the workspace") }).click();
  await moving.getByRole("button", { name: t("Copy"), exact: true }).waitFor();
  await settle(page);
  await save("move-to-workspace");
  await moving.getByRole("button", { name: t("Back") }).click();
  await page.keyboard.press("Escape");

  // The scratchpad (#413), in the personal workspace: two notes, the list, then one open.
  const notes =
    lang === "fr"
      ? ["Idée : un carnet de fado", "Appeler l'agence pour le tram 28"]
      : ["Idea: a fado notebook", "Call the agency about tram 28"];
  for (const note of notes) {
    await page
      .getByRole("navigation", { name: t("Main navigation") })
      .getByRole("button", { name: t("Scratchpad"), exact: true })
      .click();
    await page.getByRole("button", { name: t("New note"), exact: true }).click();
    await page.waitForURL("**/p/**");
    await page.locator(".ProseMirror").first().waitFor();
    await settle(page);
    const noteTitle = page.getByLabel(t("Page title"));
    await noteTitle.fill(note);
    await noteTitle.press("Enter");
    // The title is kept: the tab shows it.
    await page.getByRole("tab", { name: note, selected: true }).waitFor();
    await settle(page);
  }
  await page
    .getByRole("navigation", { name: t("Main navigation") })
    .getByRole("button", { name: t("Scratchpad"), exact: true })
    .click();
  await page.getByRole("list", { name: t("Scratchpad notes") }).waitFor();
  await save("scratchpad");
  await page.getByRole("button", { name: notes[1], exact: true }).click();
  await page
    .getByRole("note")
    .filter({ hasText: t("Scratchpad note") })
    .waitFor();
  await save("scratchpad-note");
  await readingListScene(lang, t, data, page, save);
  await addonScene(lang, t);
  await page.goto(`${BASE}/p/${trip}`);
  await page.locator(".ProseMirror").first().waitFor();
  await page.getByRole("tab", { name: tripTitle, selected: true }).waitFor();

  // Deleting a shared workspace: the confirmation, name typed (then cancelled).
  const workspaceName = data.workspace.name;
  await page
    .getByRole("button", {
      name: t("Workspace: {{name}}. Switch workspace", { name: workspaceName }),
    })
    .click();
  await page.getByRole("menuitem", { name: t("Members and settings") }).click();
  const settings = page.getByRole("dialog", { name: t("Workspace settings") });
  await settings.getByRole("tab", { name: t("General") }).click();
  // The home page of the workspace (#99), chosen then cleared.
  const home = settings.getByLabel(t("Home page"));
  await home.selectOption(trip);
  await until("home page chosen", async () => (await home.inputValue()) === trip);
  await page.evaluate(() => document.activeElement?.blur());
  await save("workspace-home");
  await home.selectOption("");
  await until("home page cleared", async () => (await home.inputValue()) === "");
  // The width of its new pages (#1039), chosen then set back.
  const defaultWidth = settings.getByLabel(t("Default page width"));
  for (const width of ["wide", "narrow"]) {
    await defaultWidth.selectOption(width);
    await until("default width kept", async () => (await defaultWidth.inputValue()) === width);
  }
  await settings.getByRole("button", { name: t("Delete the workspace…") }).click();
  await settings.getByLabel(t("Type the name of the workspace to confirm")).fill(workspaceName);
  await settings
    .getByRole("button", { name: t("Delete the workspace"), exact: true })
    .scrollIntoViewIfNeeded();
  await page.evaluate(() => document.activeElement?.blur());
  await save("delete-workspace");
  await settings.getByRole("button", { name: t("Cancel") }).click();
  await page.keyboard.press("Escape");

  // The gallery of covers (#29), on a page without a cover (nothing picked).
  await page.goto(`${BASE}/p/${city}`);
  await page.getByLabel(t("Page title")).hover();
  await page.getByRole("button", { name: t("Add a cover") }).click();
  const covers = page.getByRole("dialog", { name: t("Page cover") });
  await covers.getByRole("button", { name: t("The Great Wave") }).waitFor();
  await until("gallery images", () =>
    covers.evaluate((element) =>
      [...element.querySelectorAll("img")].every((img) => img.complete && img.naturalWidth > 0),
    ),
  );
  await page.evaluate(() => document.activeElement?.blur());
  await save("cover-gallery");
  await page.keyboard.press("Escape");

  // A workspace deleted by its owner, for the administration screenshot.
  const old = await ok(
    await data.api.post("/api/v1/workspaces", {
      data: { name: "Porto 2025" },
    }),
    "old workspace",
  );
  const deleted = await data.api.delete(`/api/v1/workspaces/${old.id}`);
  if (!deleted.ok()) throw new Error(`delete workspace: ${deleted.status()}`);

  // Administration: the accounts of the instance and the actions on one of them.
  await page.getByRole("button", { name: t("Account: {{name}}", { name: "Ana" }) }).click();
  await page.getByRole("menuitem", { name: t("Administration") }).click();
  const dialog = page.getByRole("dialog", { name: t("Administration") });
  await dialog.getByRole("tab", { name: t("Accounts") }).click();
  const carla = t("Actions on {{name}}", { name: "Carla Mendes" });
  await dialog.getByRole("button", { name: carla }).scrollIntoViewIfNeeded();
  await dialog.getByRole("button", { name: carla }).click();
  await page.getByRole("menuitem", { name: t("Delete the account") }).click();
  await dialog.getByRole("button", { name: t("Delete the account") }).waitFor();
  await dialog.getByRole("button", { name: t("Delete the account") }).scrollIntoViewIfNeeded();
  await page.evaluate(() => document.activeElement?.blur());
  await save("admin-accounts");
  await dialog.getByRole("button", { name: t("Cancel") }).click();

  // Deleted workspaces, restorable from the administration.
  await dialog.getByRole("tab", { name: t("Deleted workspaces") }).click();
  const restore = dialog.getByRole("button", { name: t("Restore {{name}}", { name: old.name }) });
  await restore.scrollIntoViewIfNeeded();
  await save("admin-deleted-workspaces");
  await restore.click();

  // On a phone (#172): a selector instead of the side tabs, and nothing scrolls sideways.
  await page.setViewportSize({ width: 390, height: 800 });
  await dialog
    .getByRole("combobox", { name: t("Settings section") })
    .selectOption({ label: t("Accounts") });
  await dialog.getByRole("tabpanel", { name: t("Accounts") }).waitFor();
  const sideways = await page.evaluate(
    () =>
      [document.documentElement, ...document.querySelectorAll("[role=dialog] *")].some(
        (node) =>
          node.scrollWidth > node.clientWidth + 1 &&
          getComputedStyle(node).overflowX !== "hidden" &&
          getComputedStyle(node).overflowX !== "visible",
      ) || document.documentElement.scrollWidth > window.innerWidth,
  );
  if (sideways) throw new Error("the settings window scrolls sideways on a phone");
  await page.setViewportSize(VIEWPORT);
  await page.keyboard.press("Escape");

  await journalScene(lang, t, data, out);
  await commentsScene(lang, t, data, out, page);
  await watchScene(lang, t, data, out, page);
  await reviewScene(lang, t, data, out, page);
  await notificationSettingsScene(lang, t, out, page);
  await assistantScene(lang, t, data, out, page);
  await mcpToolsScene(lang, t, data, out, page);
  await semanticScene(lang, t, data, out, page);
  await trameoArchiveScene(lang, t, data, out, page);
  await historyScene(lang, t, data, out, page);
  await presenceScene(lang, t, data, out, page);
  await activityScene(lang, t, data, out, page);
  await automationsScene(lang, t, data, out, page);
  await rowsOfferedScene(lang, t, data, out, page);
  await relationFilterScene(lang, t, data, out, page);
  await formulaScene(lang, t, data, out, page);
  await selectOptionsScene(lang, t, data, out, page);
  await relationScene(lang, t, data, out, page);
  await propertyOrderScene(lang, t, data, out, page);
  await modulesScene(lang, t, data, out, page);
  await rowTemplateScene(lang, t, data, out, page);
  await desktopConnectScene(lang, t, data, out);
  await phoneConnectScene(lang, t, data, out);
  await desktopBrowserOnlyScene(lang, t, data, out);
  await versionWarningScene(lang, data, out, "windows");
  await versionWarningScene(lang, data, out, "android");
  await modulesChangedScene(lang, t, data, out);
  await phoneScene(lang, t, data, out);

  // Deleting one's own account: a member of the workspace, password typed (not confirmed).
  const email = `diana.${lang}@example.com`;
  const password = "docs-screenshots-43";
  const invitation = await ok(
    await data.api.post("/api/v1/invitations", {
      data: { email, workspace_id: data.workspace.id, role: "editor" },
    }),
    "invitation",
  );
  const guest = await data.browser.newContext({
    baseURL: BASE,
    viewport: VIEWPORT,
    deviceScaleFactor: 1,
    colorScheme: "light",
    reducedMotion: "reduce",
    timezoneId: "Europe/Lisbon",
    userAgent: DESKTOP_AGENT,
  });
  try {
    await ok(
      await guest.request.post(`/api/v1/invitations/token/${invitation.token}/accept`, {
        data: { name: "Diana Rocha", password },
      }),
      "accept",
    );
    await ok(
      await guest.request.patch("/api/v1/me", {
        data: { preferences: { locale: LOCALES[lang] } },
      }),
      "locale",
    );
    const own = await guest.newPage();
    await own.goto(`${BASE}/`);
    await own
      .getByRole("button", { name: t("Account: {{name}}", { name: "Diana Rocha" }) })
      .click();
    await own.getByRole("menuitem", { name: t("My account") }).click();
    const account = own.getByRole("dialog", { name: t("My account") });

    // Width of the new pages of the journal and of the lists (#1039).
    await account.getByRole("tab", { name: t("Display") }).click();
    const widths = account.getByRole("group", { name: t("Width of new pages") });
    await widths.getByLabel(t("Journal")).selectOption("wide");
    await until(
      "journal width kept",
      async () => (await widths.getByLabel(t("Journal")).inputValue()) === "wide",
    );
    await widths.scrollIntoViewIfNeeded();
    await widths.getByLabel(t("Reading list")).scrollIntoViewIfNeeded();
    await own.evaluate(() => document.activeElement?.blur());
    await own.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
    await settle(own);
    await own.screenshot({ path: join(out, "account-page-width.png") });
    console.log(`  ${lang}/images/account-page-width.png`);

    // The devices where the account is signed in (#148): a phone and a laptop besides.
    for (const userAgent of [PHONE_AGENT, LAPTOP_AGENT]) {
      const device = await data.browser.newContext({ baseURL: BASE, userAgent });
      await ok(
        await device.request.post("/api/v1/auth/login", { data: { email, password } }),
        "login",
      );
      await device.close();
    }
    await account.getByRole("tab", { name: t("Devices") }).click();
    await account.getByRole("button", { name: t("Sign out all other devices") }).waitFor();
    await own.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
    await settle(own);
    await own.screenshot({ path: join(out, "account-devices.png") });
    console.log(`  ${lang}/images/account-devices.png`);

    // Personal access tokens (#212): a backup script that reads, a sync tool that writes.
    const tokens = [
      { name: t("Nightly backup script"), access: "read", days: 90 },
      { name: t("Calendar sync"), access: "write", days: 365 },
    ];
    for (const { name, access, days } of tokens) {
      const created = await ok(
        await guest.request.post("/api/v1/me/tokens", {
          data: {
            name,
            access,
            expires_at: new Date(Date.now() + days * 24 * 3600 * 1000).toISOString(),
          },
        }),
        "token",
      );
      if (access === "read") {
        const script = await data.browser.newContext({
          baseURL: BASE,
          extraHTTPHeaders: { Authorization: `Bearer ${created.token}` },
        });
        await ok(await script.request.get("/api/v1/workspaces"), "token use");
        await script.close();
      }
    }
    await account.getByRole("tab", { name: t("API tokens") }).click();
    await account.getByText(t("Calendar sync")).waitFor();
    await own.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
    await settle(own);
    await own.screenshot({ path: join(out, "account-tokens.png") });
    console.log(`  ${lang}/images/account-tokens.png`);

    await account.getByRole("tab", { name: t("Delete my account") }).click();
    await account.getByRole("button", { name: t("Delete my account…") }).click();
    const confirm = account.getByRole("button", { name: t("Delete my account"), exact: true });
    await confirm.waitFor();
    await account.getByLabel(t("Password"), { exact: true }).fill(password);
    await confirm.scrollIntoViewIfNeeded();
    await own.evaluate(() => document.activeElement?.blur());
    await own.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
    await settle(own);
    await own.screenshot({ path: join(out, "delete-account.png") });
    console.log(`  ${lang}/images/delete-account.png`);
  } finally {
    await guest.close();
  }

  // Cleaning up the workspace (#114): a second "Budget" at the root, a duplicate and an
  // orphan. No later screenshot shows this workspace.
  await ok(
    await data.api.post(`/api/v1/workspaces/${data.workspace.id}/pages`, {
      data: { title: "Budget", markdown: lang === "fr" ? "Billets : 120 €" : "Tickets: €120" },
    }),
    "duplicate",
  );
  await page.goto(`${BASE}/p/${trip}`);
  await page.locator(".ProseMirror").first().waitFor();
  await page
    .getByRole("button", {
      name: t("Workspace: {{name}}. Switch workspace", { name: data.workspace.name }),
    })
    .click();
  await page.getByRole("menuitem", { name: t("Clean up the workspace…") }).click();
  const cleanup = page.getByRole("dialog", { name: t("Clean up the workspace") });
  await cleanup
    .getByRole("button", { name: t("Merge into the page kept") })
    .first()
    .waitFor();
  await page.evaluate(() => document.activeElement?.blur());
  await save("cleanup");
  await page.keyboard.press("Escape");

  // The tutorial's steps, in a workspace as the tutorial leaves it: made again, since the
  // other scenes changed this one.
  const tutorial = await prepare(data.api, lang, t, page);
  await tutorialScene(lang, t, tutorial, out, page);
  await passwordChangeScene(lang, t, data, out);

  // The scratchpad notes leave the personal workspace, shared by every language: moved
  // into this language's workspace, which no later screenshot shows.
  const workspaces = await ok(await data.api.get("/api/v1/workspaces"), "workspaces");
  const personal = workspaces.find((w) => w.personal);
  const personalPages = await ok(
    await data.api.get(`/api/v1/workspaces/${personal.id}/pages`),
    "personal pages",
  );
  const noteIds = personalPages.filter((p) => notes.includes(p.title)).map((p) => p.id);
  if (noteIds.length > 0) {
    await ok(
      await data.api.post(`/api/v1/workspaces/${personal.id}/transfers`, {
        data: { page_ids: noteIds, destination_workspace_id: data.workspace.id, mode: "move" },
      }),
      "scratchpad notes",
    );
  }
}

/** The reading list (#889): the consent of a client, the list, then an open item. */
async function readingListScene(lang, t, data, page, save) {
  const text = READING[lang];
  const asked = await ok(
    await data.api.post("/api/v1/reading-list/connections", { data: { name: text.client } }),
    "request to connect",
  );
  await page.goto(asked.path);
  // The code changes every time: always the same one in the screenshot.
  await page.getByText(asked.code, { exact: true }).evaluate((element) => {
    element.textContent = "KTRB-4MXQ";
  });
  await save("reading-list-connect");
  for (const { url, title, markdown, picture } of text.pages) {
    let content = markdown;
    if (picture) {
      const image = await ok(
        await data.api.post("/api/v1/reading-list/images", {
          headers: { "Content-Type": "image/png" },
          data: await pictureOf(page),
        }),
        "image",
      );
      content = `![${title}](images/${image.id})\n\n${markdown}`;
    }
    await ok(
      await data.api.post("/api/v1/reading-list", { data: { url, title, markdown: content } }),
      "saved page",
    );
  }
  await page.goto("/reading-list");
  const first = text.pages.at(-1).title;
  await page
    .getByRole("list", { name: t("Saved pages") })
    .getByText(first)
    .waitFor();
  await settle(page);
  await save("reading-list");
  await page
    .getByRole("list", { name: t("Saved pages") })
    .getByText(first)
    .click();
  await page.locator(".ProseMirror img").first().waitFor();
  await settle(page);
  await save("reading-list-item");
  // The list of the personal workspace is shared by every language.
  await page.goto("/reading-list");
  const list = page.getByRole("list", { name: t("Saved pages") });
  for (const { title } of text.pages) {
    await list.getByRole("button", { name: `${t("Delete")} ${title}` }).click();
    await list.getByText(title).waitFor({ state: "detached" });
  }
}

/** A picture drawn in the browser: a sunset over the sea. */
async function pictureOf(page) {
  const data = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 1000;
    canvas.height = 360;
    const draw = canvas.getContext("2d");
    const sky = draw.createLinearGradient(0, 0, 0, 240);
    sky.addColorStop(0, "#3d5a80");
    sky.addColorStop(1, "#f4a261");
    draw.fillStyle = sky;
    draw.fillRect(0, 0, 1000, 240);
    draw.fillStyle = "#ffe8b6";
    draw.beginPath();
    draw.arc(680, 225, 44, 0, 2 * Math.PI);
    draw.fill();
    draw.fillStyle = "#1d3557";
    draw.fillRect(0, 240, 1000, 120);
    return canvas.toDataURL("image/png").split(",")[1];
  });
  return Buffer.from(data, "base64");
}

/** The browser add-on (#890), alone: it talks to no server, its answers are made up. */
async function addonScene(lang, t) {
  await addonShots(lang, t, "addon", {
    viewport: { width: 620, height: 330 },
    deviceScaleFactor: 2,
  });
  await addonShots(lang, t, "addon-phone", {
    viewport: { width: 360, height: 420 },
    deviceScaleFactor: 2,
    hasTouch: true,
    isMobile: true,
  });
}

async function addonShots(lang, t, prefix, screen) {
  const folder = mkdtempSync(join(tmpdir(), "trameo-addon-"));
  cpSync(join(ROOT, "apps/addon/dist/chromium"), folder, { recursive: true });
  const path = join(folder, "manifest.json");
  const manifest = JSON.parse(readFileSync(path, "utf8"));
  writeFileSync(path, JSON.stringify({ ...manifest, host_permissions: ["*://*/*"] }));
  const context = await chromium.launchPersistentContext("", {
    channel: "chromium",
    locale: LOCALES[lang],
    // The language of the browser itself, which an add-on follows.
    env: { ...process.env, LANGUAGE: lang },
    ...screen,
    args: [
      `--lang=${LOCALES[lang]}`,
      `--disable-extensions-except=${folder}`,
      `--load-extension=${folder}`,
    ],
  });
  try {
    const worker = context.serviceWorkers()[0] ?? (await context.waitForEvent("serviceworker"));
    const { url, title, markdown } = READING[lang].pages.at(-1);
    const out = (name) => join(ROOT, "docs/users", lang, "images", `${prefix}-${name}.png`);
    const page = await context.newPage();
    await page.goto(`chrome-extension://${new URL(worker.url()).host}/settings.html`);
    await page.getByLabel(t("Address of your Trameo server")).fill("https://notes.example.org");
    await page.evaluate(() => document.activeElement?.blur());
    if (!screen.isMobile) await page.screenshot({ path: out("connect") });
    await worker.evaluate(() => {
      globalThis.fetch = async () => new Response(JSON.stringify({ id: "x", created: true }));
      return chrome.storage.local.set({
        connection: { server: "https://notes.example.org", token: "x" },
      });
    });
    await page.reload();
    await page.getByRole("button", { name: t("Disconnect") }).waitFor();
    await page.screenshot({ path: out("settings") });
    await context.route(url, (route) =>
      route.fulfill({
        contentType: "text/html; charset=utf-8",
        body: `<title>${title}</title><article><h1>${title}</h1><p>${markdown.repeat(3)}</p></article>`,
      }),
    );
    await page.goto(url);
    await page.bringToFront();
    const opened = context.waitForEvent("page");
    await worker.evaluate(() => chrome.tabs.create({ url: "popup.html", active: false }));
    const popup = await opened;
    if (!screen.isMobile) await popup.setViewportSize({ width: 340, height: 300 });
    await popup.getByText(t("Saved to your reading list.")).waitFor();
    await popup.locator("main").screenshot({ path: out("saved") });
  } finally {
    await context.close();
    rmSync(folder, { recursive: true, force: true });
  }
}

/** Signing in with a temporary password: a new password first (#127). */
async function passwordChangeScene(lang, t, data, out) {
  const email = `eva.${lang}@example.com`;
  const invitation = await ok(
    await data.api.post("/api/v1/invitations", { data: { email } }),
    "invitation",
  );
  const guest = await data.browser.newContext({
    baseURL: BASE,
    viewport: VIEWPORT,
    deviceScaleFactor: 1,
    colorScheme: "light",
    reducedMotion: "reduce",
    timezoneId: "Europe/Lisbon",
  });
  try {
    const user = await ok(
      await guest.request.post(`/api/v1/invitations/token/${invitation.token}/accept`, {
        data: { name: "Eva Lopes", password: "docs-screenshots-47" },
      }),
      "accept",
    );
    await ok(
      await guest.request.patch("/api/v1/me", {
        data: { preferences: { locale: LOCALES[lang] } },
      }),
      "locale",
    );
    const { password } = await ok(
      await data.api.post(`/api/v1/users/${user.id}/password`),
      "temporary password",
    );
    await ok(
      await guest.request.post("/api/v1/auth/login", { data: { email, password } }),
      "login",
    );
    const own = await guest.newPage();
    await own.goto(`${BASE}/`);
    await own.getByRole("heading", { name: t("Choose a new password") }).waitFor();
    await own.getByLabel(t("Temporary password"), { exact: true }).fill(password);
    // A typo in the confirmation (#175): the message shows and the form is not sent.
    await own.getByLabel(t("New password"), { exact: true }).fill("lisbon-in-may-27");
    await own.getByLabel(t("Confirm password"), { exact: true }).fill("lisbon-in-may-72");
    await own.getByRole("button", { name: t("Change password") }).click();
    await own.getByText(t("The two passwords are different.")).waitFor();
    await own.getByRole("heading", { name: t("Choose a new password") }).waitFor();
    await own.evaluate(() => document.activeElement?.blur());
    await saveShot(own, out, lang, "password-change");
    // Not in the screenshots of the next language (accounts of the instance).
    await ok(await data.api.delete(`/api/v1/users/${user.id}`), "delete account");
  } finally {
    await guest.close();
  }
}

/**
 * The journal (#70): a template set on the Journal folder gives each new day its content.
 * In a context of its own, its clock on the first day of the trip.
 */
async function journalScene(lang, t, data, out) {
  const { content } = data;
  const context = await data.browser.newContext({
    baseURL: BASE,
    viewport: VIEWPORT,
    deviceScaleFactor: 1,
    colorScheme: "light",
    reducedMotion: "reduce",
    timezoneId: "Europe/Lisbon",
  });
  try {
    await context.clock.setFixedTime(new Date("2027-05-10T09:00:00+01:00"));
    await ok(
      await context.request.post("/api/v1/auth/login", {
        data: { email: "ana@example.com", password: "docs-screenshots-46" },
      }),
      "login",
    );
    const page = await context.newPage();
    await page.goto(`${BASE}/`);
    // The workspace the next page load opens.
    const select = (id) =>
      page.evaluate(
        ([key, value]) => localStorage.setItem(key, JSON.stringify(value)),
        [`trameo.workspace.${data.userId}`, id],
      );
    const workspaces = await ok(await context.request.get("/api/v1/workspaces"), "workspaces");
    const personal = workspaces.find((w) => w.personal);

    // The template: headings, and a list under the first one.
    const makeTemplate = async () => {
      await page.goto(`${BASE}/templates`);
      await page.getByRole("button", { name: t("New template") }).click();
      const title = page.getByLabel(t("Page title"));
      await title.waitFor();
      await title.fill(content.daily.title);
      await title.press("Enter");
      const editor = page.locator(".ProseMirror").first();
      await editor.waitFor();
      await editor.click();
      for (const [heading, items] of content.daily.sections) {
        await page.keyboard.type(`## ${heading}`);
        await page.keyboard.press("Enter");
        if (items.length > 0) {
          await page.keyboard.type("- ");
          for (const item of items) {
            await page.keyboard.type(item);
            await page.keyboard.press("Enter");
          }
          await page.keyboard.press("Enter");
        }
      }
      await settle(page);
    };
    // The template of the Journal folder.
    const setTemplate = async () => {
      await page
        .getByRole("treeitem", { name: t("Journal") })
        .getByText(t("Journal"), { exact: true })
        .first()
        .click();
      await page.getByRole("button", { name: t("Folder actions") }).click();
      // Whatever template is set already (the personal workspace is shared by the languages).
      const prefix = t("Template of new pages: {{template}}", { template: "" });
      await page
        .getByRole("menuitem", {
          name: new RegExp(`^${prefix.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`),
        })
        .press("ArrowRight");
      // From the keyboard: a pointer moving to the submenu may close it.
      const choice = page.getByRole("menuitemradio", { name: content.daily.title });
      await choice.waitFor();
      await choice.press("Enter");
      await until("template set", async () => (await page.getByRole("menu").count()) === 0);
      await settle(page);
    };

    // In the shared workspace, a folder of the same kind, for the assistant's scene.
    await select(data.workspace.id);
    await makeTemplate();
    await page
      .getByRole("button", { name: t("New folder") })
      .first()
      .click();
    const folderTitle = page.getByLabel(t("Folder title"));
    await folderTitle.waitFor();
    await folderTitle.fill(t("Journal"));
    await folderTitle.press("Enter");
    await settle(page);
    await setTemplate();

    // The journal itself, in the personal workspace.
    await select(personal.id);
    await makeTemplate();
    // A first journal page makes the Journal folder; it goes to the trash.
    const todays = page.getByRole("button", { name: t("Today's journal") });
    await todays.click();
    await page.getByRole("region", { name: t("Journal") }).waitFor();
    await page.getByRole("button", { name: t("Page actions") }).click();
    await page.getByRole("menuitem", { name: t("Move to the trash") }).click();
    await settle(page);
    // Back in the personal workspace: the trash may lead to a page of the other one,
    // which switches to it.
    await until("personal workspace", async () => {
      await select(personal.id);
      await page.goto(`${BASE}/`);
      await settle(page);
      await page
        .getByRole("treeitem", { name: t("Journal") })
        .first()
        .waitFor();
      return (await page.getByRole("treeitem", { name: content.folder }).count()) === 0;
    });
    await page
      .getByRole("treeitem", { name: t("Journal") })
      .first()
      .waitFor();
    await setTemplate();

    // Today's page, made from it.
    await todays.click();
    await page.getByRole("region", { name: t("Journal") }).waitFor();
    const heading = content.daily.sections[0][0];
    await page.locator(".ProseMirror h2", { hasText: heading }).first().waitFor();
    await page.evaluate(() => document.activeElement?.blur());
    await page.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
    await settle(page);
    await page.screenshot({ path: join(out, "journal-template.png") });
    console.log(`  ${lang}/images/journal-template.png`);

    // The Journal folder: a calendar of the month, the day with a page marked.
    await page
      .getByRole("treeitem", { name: t("Journal") })
      .getByText(t("Journal"), { exact: true })
      .first()
      .click();
    await page.getByRole("region", { name: /2027/ }).waitFor();
    await page.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
    await settle(page);
    await page.screenshot({ path: join(out, "journal-calendar.png") });
    console.log(`  ${lang}/images/journal-calendar.png`);
  } finally {
    await context.close();
  }
}

/** Selects `text` in the page's content, like a reader dragging over it. */
async function selectText(page, text) {
  await page.evaluate((wanted) => {
    const root = document.querySelector(".ProseMirror");
    // The names on the cursors of other people are not part of the text (#452).
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, (node) =>
      node.parentElement?.closest(".trameo-remote-cursor")
        ? NodeFilter.FILTER_REJECT
        : NodeFilter.FILTER_ACCEPT,
    );
    while (walker.nextNode()) {
      const node = walker.currentNode;
      const index = node.data.indexOf(wanted);
      if (index < 0) continue;
      const range = document.createRange();
      range.setStart(node, index);
      range.setEnd(node, index + wanted.length);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      return;
    }
    throw new Error(`text not found: ${wanted}`);
  }, text);
}

/**
 * Comments (#57): Bruno, a commenter, comments a passage and mentions Ana; Ana gets the
 * notification, opens the thread and replies.
 */
async function commentsScene(lang, t, data, out, page) {
  const { content } = data;
  const tripTitle = lang === "fr" ? "Voyage à Lisbonne" : "Trip to Lisbon";
  const trip = await data.byTitle(tripTitle);
  await ok(
    await data.api.post(`/api/v1/workspaces/${data.workspace.id}/members`, {
      data: { email: "bruno@example.com", role: "commenter" },
    }),
    "commenter",
  );
  const context = await data.browser.newContext({
    baseURL: BASE,
    viewport: VIEWPORT,
    deviceScaleFactor: 1,
    colorScheme: "light",
    reducedMotion: "reduce",
    timezoneId: "Europe/Lisbon",
  });
  try {
    await ok(
      await context.request.post("/api/v1/auth/login", {
        data: { email: "bruno@example.com", password: "docs-screenshots-46" },
      }),
      "login",
    );
    await ok(
      await context.request.patch("/api/v1/me", {
        data: { preferences: { locale: LOCALES[lang] } },
      }),
      "locale",
    );
    const bruno = await context.newPage();
    await bruno.goto(`${BASE}/`);
    const session = await ok(await context.request.get("/api/v1/auth/session"), "session");
    await bruno.evaluate(
      ([key, id]) => localStorage.setItem(key, JSON.stringify(id)),
      [`trameo.workspace.${session.user.id}`, data.workspace.id],
    );
    await bruno.goto(`${BASE}/p/${trip}`);
    await bruno.locator(".ProseMirror").first().waitFor();
    await bruno.getByText(content.comment.passage).first().waitFor();
    await selectText(bruno, content.comment.passage);
    const comment = bruno.getByRole("button", { name: t("Comment"), exact: true });
    await comment.waitFor();
    await comment.hover();
    await settle(bruno);
    await bruno.screenshot({ path: join(out, "comment-selection.png") });
    console.log(`  ${lang}/images/comment-selection.png`);
    await comment.click();
    const panel = bruno.getByRole("complementary", { name: t("Comments") });
    const input = panel.getByLabel(t("Comment on this passage…"));
    await input.waitFor();
    await input.click();
    await bruno.keyboard.type(content.comment.text);
    await bruno.keyboard.type("@An");
    await bruno.getByRole("option", { name: "Ana" }).click();
    await bruno.keyboard.press("Control+Enter");
    await panel.getByText(content.comment.text.trim()).waitFor();
    await bruno.locator(".trameo-comment").first().waitFor();
    // Bruno's browser stays open until the server has his comment: closed earlier, it
    // would reach the server only the next time he opens Trameo (#400).
    await until("mention on the server", async () => {
      const list = await ok(await data.api.get("/api/v1/notifications"), "notifications");
      return list.items.some((n) => n.event_type === "comments.mention" && !n.read);
    });
  } finally {
    await context.close();
  }

  // Ana is told, opens the thread from the notification and replies.
  await page.goto(`${BASE}/p/${trip}`);
  await page.locator(".ProseMirror").first().waitFor();
  const bell = page.getByRole("button", { name: t("Notifications") });
  await until("notification", async () => {
    await page.reload();
    // The count shows once the bell has loaded the notifications, after the page (#400).
    return bell
      .getByText("1", { exact: true })
      .waitFor({ timeout: 10_000 })
      .then(
        () => true,
        () => false,
      );
  });
  await bell.click();
  // The bell shows the server's words, in the account's language.
  const sentence =
    lang === "fr"
      ? `Bruno Costa vous a mentionné dans « ${tripTitle} »`
      : `Bruno Costa mentioned you in “${tripTitle}”`;
  const item = page.getByRole("button", { name: sentence });
  await item.waitFor();
  await page.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
  await settle(page);
  await page.screenshot({ path: join(out, "notifications.png") });
  console.log(`  ${lang}/images/notifications.png`);
  await item.click();
  const panel = page.getByRole("complementary", { name: t("Comments") });
  const reply = panel.getByLabel(t("Reply…"));
  await reply.waitFor();
  await reply.click();
  await page.keyboard.type(content.comment.reply);
  await page.keyboard.press("Control+Enter");
  await panel.getByText(content.comment.reply).waitFor();
  await page.evaluate(() => document.activeElement?.blur());
  await saveShot(page, out, lang, "comments");
  // The panel stays closed for the other scenes.
  await panel.getByRole("button", { name: t("Close the comments") }).click();
}

/**
 * The assistant (#77, #78): an instance key on the stand-in model of `run.sh`, a question on
 * the trip and its answer, a subpage written by the assistant and accepted, then the AI
 * section of My account with the form to add a key.
 */
/** A review date (#113): the window, then the page once due (the date is removed
 * afterwards, so that the other scenes are unchanged). */
async function reviewScene(lang, t, data, out, page) {
  const tripTitle = lang === "fr" ? "Voyage à Lisbonne" : "Trip to Lisbon";
  const trip = await data.byTitle(tripTitle);
  await page.goto(`${BASE}/p/${trip}`);
  await page.locator(".ProseMirror").first().waitFor();
  await page.getByRole("button", { name: t("Page actions") }).click();
  await page.getByRole("menuitem", { name: t("Set a review date…") }).click();
  const dialog = page.getByRole("dialog", { name: t("Review date") });
  const past = new Date(Date.now() - 3 * 86_400_000);
  const pad = (n) => String(n).padStart(2, "0");
  const day = `${past.getFullYear()}-${pad(past.getMonth() + 1)}-${pad(past.getDate())}`;
  await dialog.getByLabel(t("Review on")).fill(day);
  await dialog.getByLabel(t("Then")).selectOption({ label: t("Every 6 months") });
  await dialog.getByLabel(t("Reviewer")).selectOption({ label: "Ana" });
  await page.evaluate(() => document.activeElement?.blur());
  await settle(page);
  await dialog.screenshot({ path: join(out, "review-date.png") });
  console.log(`  ${lang}/images/review-date.png`);
  // A date field with its calendar (#476), in the language of the guide.
  await dialog.getByRole("button", { name: t("Choose in a calendar") }).click();
  const calendar = page.getByRole("dialog", { name: t("Calendar") });
  await calendar.waitFor();
  await settle(page);
  const frame = await dialog.boundingBox();
  const shown = await calendar.boundingBox();
  if (!frame || !shown) throw new Error("calendar not shown");
  const left = Math.min(frame.x, shown.x);
  const top = Math.min(frame.y, shown.y);
  await page.screenshot({
    path: join(out, "date-calendar.png"),
    clip: {
      x: left,
      y: top,
      width: Math.max(frame.x + frame.width, shown.x + shown.width) - left,
      height: Math.max(frame.y + frame.height, shown.y + shown.height) + 8 - top,
    },
  });
  console.log(`  ${lang}/images/date-calendar.png`);
  await page.keyboard.press("Escape");
  await calendar.waitFor({ state: "detached" });
  await dialog.getByRole("button", { name: t("Save") }).click();
  const banner = page.getByRole("status").filter({ hasText: t("Mark as reviewed") });
  await banner.waitFor();
  await page.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
  await settle(page);
  const title = await page.getByLabel(t("Page title")).boundingBox();
  const box = await banner.boundingBox();
  if (!title || !box) throw new Error("review banner not shown");
  await page.screenshot({
    path: join(out, "review-due.png"),
    clip: {
      x: box.x - 24,
      y: title.y - 16,
      width: box.width + 48,
      height: box.y + box.height - title.y + 32,
    },
  });
  console.log(`  ${lang}/images/review-due.png`);
  await banner.getByRole("button", { name: t("Mark as reviewed") }).click();
  await banner.waitFor({ state: "detached" });
  await page.getByRole("button", { name: t("Page actions") }).click();
  await page.getByRole("menuitem", { name: /…$/ }).filter({ hasText: ":" }).first().click();
  await dialog.getByRole("button", { name: t("Remove the review date") }).click();
  await dialog.waitFor({ state: "detached" });
}

/** Watching a folder with its subpages (#89): the page menu, then the list in My account
 * (the watch is removed afterwards, so that the other scenes are unchanged). */
async function watchScene(lang, t, data, out, page) {
  const folder = await data.byTitle(data.content.folder);
  await page.goto(`${BASE}/p/${folder}`);
  await page.getByLabel(t("Folder title")).waitFor();
  await page.getByRole("button", { name: t("Folder actions") }).click();
  const watch = page.getByRole("menuitem", { name: t("Watch with its subpages") });
  await watch.waitFor();
  await watch.hover();
  await settle(page);
  const menu = page.getByRole("menu");
  const box = await menu.boundingBox();
  if (!box) throw new Error("page menu not shown");
  await page.screenshot({
    path: join(out, "watch-page.png"),
    clip: { x: box.x - 16, y: box.y - 56, width: box.width + 32, height: box.height + 72 },
  });
  console.log(`  ${lang}/images/watch-page.png`);
  await watch.click();
  await page.getByRole("button", { name: t("Folder actions") }).click();
  await page.getByRole("menuitem", { name: t("Stop watching (with its subpages)") }).waitFor();
  await page.keyboard.press("Escape");

  await page.getByRole("button", { name: t("Account: {{name}}", { name: "Ana" }) }).click();
  await page.getByRole("menuitem", { name: t("My account") }).click();
  const account = page.getByRole("dialog", { name: t("My account") });
  await account.getByRole("tab", { name: t("Notifications") }).click();
  const section = account.locator("section").filter({
    has: page.getByRole("heading", { name: t("Watched pages") }),
  });
  await section.getByText(data.content.folder, { exact: false }).waitFor();
  await section.scrollIntoViewIfNeeded();
  await page.evaluate(() => document.activeElement?.blur());
  await page.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
  await settle(page);
  await section.screenshot({ path: join(out, "watched-pages.png") });
  console.log(`  ${lang}/images/watched-pages.png`);
  await section.getByRole("button", { name: t("Stop watching") }).click();
  await section.getByText(t("You watch no page.")).waitFor();
  await page.keyboard.press("Escape");
}

/** The Notifications tab of My account: channels, the grid, the quiet hours (#220), and
 * the form that adds a ntfy channel (#221). */
async function notificationSettingsScene(lang, t, out, page) {
  await page.getByRole("button", { name: t("Account: {{name}}", { name: "Ana" }) }).click();
  await page.getByRole("menuitem", { name: t("My account") }).click();
  const account = page.getByRole("dialog", { name: t("My account") });
  await account.getByRole("tab", { name: t("Notifications") }).click();
  await account.getByText(t("What you receive")).waitFor();
  await page.evaluate(() => document.activeElement?.blur());
  await page.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
  await settle(page);
  await account.screenshot({ path: join(out, "notification-settings.png") });
  console.log(`  ${lang}/images/notification-settings.png`);
  // Adding a ntfy channel (#221), not saved.
  await account.getByRole("button", { name: t("Add a channel") }).click();
  const form = account.locator("form").filter({ has: page.getByLabel(t("Topic")) });
  await form.getByLabel(t("Name")).fill(t("My phone"));
  await form.getByLabel(t("Topic")).fill("trameo-ana-x7k2p9");
  await form.scrollIntoViewIfNeeded();
  await page.evaluate(() => document.activeElement?.blur());
  await settle(page);
  await form.screenshot({ path: join(out, "notification-channel-add.png") });
  console.log(`  ${lang}/images/notification-channel-add.png`);
  await form.getByRole("button", { name: t("Cancel") }).click();
  // Adding a webhook (#223), not saved.
  await account.getByRole("button", { name: t("Add a channel") }).click();
  const hook = account
    .locator("form")
    .filter({ has: page.getByLabel(t("Service"), { exact: true }) })
    .last();
  await hook.getByLabel(t("Service")).selectOption("webhook");
  await hook.getByLabel(t("Name"), { exact: true }).fill(t("My automation tool"));
  await hook.getByLabel(t("Address (URL)")).fill("https://hooks.example.org/trameo");
  await hook
    .getByLabel(t("Headers (optional), one “Name: value” per line"))
    .fill("X-Api-Key: 3f9c…");
  await hook.getByRole("button", { name: t("Generate") }).click();
  await hook.scrollIntoViewIfNeeded();
  await page.evaluate(() => document.activeElement?.blur());
  await settle(page);
  await hook.screenshot({ path: join(out, "notification-webhook.png") });
  console.log(`  ${lang}/images/notification-webhook.png`);
  await hook.getByRole("button", { name: t("Cancel") }).click();
  await page.keyboard.press("Escape");
}

/** The page of the trip translated (#1017): the window, then the translation in its place. */
async function translationScene(lang, t, out, page) {
  await page.getByRole("button", { name: t("Page actions") }).click();
  await page.getByRole("menuitem", { name: t("Translate the page…") }).click();
  const dialog = page.getByRole("dialog", { name: t("Translate the page") });
  await dialog.getByLabel(t("Language"), { exact: true }).selectOption(lang === "fr" ? "en" : "fr");
  await dialog.getByRole("button", { name: t("Translate"), exact: true }).click();
  await dialog.waitFor({ state: "detached" });
  const title = lang === "fr" ? "Trip to Lisbon" : "Voyage à Lisbonne";
  await page.getByRole("heading", { name: title, level: 1 }).waitFor();
  await page.evaluate(() => document.activeElement?.blur());
  await saveShot(page, out, lang, "ai-translation");
  await page.getByRole("button", { name: t("Show the original") }).click();
}

async function assistantScene(lang, t, data, out, page) {
  const url = process.env.FAKE_LLM_URL;
  if (!url) {
    console.log("  no FAKE_LLM_URL: the assistant screenshots are skipped");
    return;
  }
  const keys = await ok(await data.api.get("/api/v1/ai/keys?level=global"), "AI keys");
  if (!keys.length) {
    await ok(
      await data.api.post("/api/v1/ai/keys", {
        data: {
          level: "global",
          provider: "custom",
          label: "Qwen",
          base_url: url,
          roles: ["owner", "editor", "commenter", "viewer"],
        },
      }),
      "AI key",
    );
  }
  const tripTitle = lang === "fr" ? "Voyage à Lisbonne" : "Trip to Lisbon";
  const trip = await data.byTitle(tripTitle);
  await page.goto(`${BASE}/p/${trip}`);
  await page.locator(".ProseMirror").first().waitFor();
  await page.getByRole("button", { name: t("Assistant"), exact: true }).click();
  const panel = page.getByRole("complementary", { name: t("Assistant") });
  const input = panel.getByLabel(t("Question for the assistant"));
  await input.waitFor();
  await input.fill(lang === "fr" ? "Où en est le voyage ?" : "Where does the trip stand?");
  await panel.getByRole("button", { name: t("Send"), exact: true }).click();
  await panel.getByText(lang === "fr" ? "passeports" : "passports", { exact: false }).waitFor();
  await page.evaluate(() => document.activeElement?.blur());
  await saveShot(page, out, lang, "assistant");
  // The answer inserted into the page as a proposal (#132), then rejected.
  await panel
    .getByRole("button", { name: t("Insert into the page") })
    .last()
    .click();
  const inserted = page.getByRole("region", { name: t("Proposal of the assistant") });
  await inserted.getByRole("button", { name: t("Accept") }).waitFor();
  await inserted.scrollIntoViewIfNeeded();
  await page.evaluate(() => document.activeElement?.blur());
  await saveShot(page, out, lang, "ai-insert");
  await inserted.getByRole("button", { name: t("Reject") }).click();
  await inserted.waitFor({ state: "detached" });
  await panel.getByRole("button", { name: t("Close the assistant") }).click();
  await translationScene(lang, t, out, page);

  // A subpage written by the assistant: the proposal, then accepted into the page.
  const tripRow = page.getByRole("treeitem", { name: tripTitle }).first();
  await tripRow.getByText(tripTitle, { exact: true }).first().hover();
  await tripRow
    .getByRole("button", { name: t("Actions on {{name}}", { name: tripTitle }) })
    .first()
    .click();
  await page.getByRole("menuitem", { name: t("Write a subpage with the assistant…") }).click();
  const writeDialog = page.getByRole("dialog", { name: t("Write this page with the assistant") });
  const prompt = writeDialog.getByLabel(t("What the page should contain"));
  await prompt.waitFor();
  await prompt.fill(
    lang === "fr" ? "Une liste d'affaires pour Lisbonne" : "A packing list for Lisbon",
  );
  await writeDialog.getByRole("button", { name: t("Write"), exact: true }).click();
  const proposal = page.getByRole("region", { name: t("Proposal of the assistant") });
  const accept = proposal.getByRole("button", { name: t("Accept") });
  await accept.waitFor();
  const title = page.getByRole("textbox", { name: t("Page title") });
  await title.fill(lang === "fr" ? "Liste d'affaires" : "Packing list");
  await page.evaluate(() => document.activeElement?.blur());
  await saveShot(page, out, lang, "ai-write");
  // The proposal refined by conversation: a second version, which can be browsed.
  await proposal
    .getByLabel(t("Change to ask for"))
    .fill(lang === "fr" ? "Ajoute une journée à la plage" : "Add a day at the beach");
  await proposal.getByRole("button", { name: t("Ask for this change") }).click();
  await proposal.getByText("Cascais", { exact: false }).first().waitFor();
  await accept.waitFor();
  await page.evaluate(() => document.activeElement?.blur());
  await saveShot(page, out, lang, "ai-refine");
  await accept.click();
  await proposal.waitFor({ state: "detached" });
  const sunscreen = lang === "fr" ? "Crème solaire" : "Sunscreen";
  await page.locator(".ProseMirror").first().getByText(sunscreen).waitFor();
  const tasks = await page.locator(".ProseMirror li[data-type='taskItem']").count();
  if (tasks < 7) throw new Error(`accepted proposal: ${tasks} tasks in the page`);

  // A database proposed by the assistant (#278): previewed, then created in a new subpage.
  await tripRow.getByText(tripTitle, { exact: true }).first().hover();
  await tripRow
    .getByRole("button", { name: t("Actions on {{name}}", { name: tripTitle }) })
    .first()
    .click();
  await page.getByRole("menuitem", { name: t("Write a subpage with the assistant…") }).click();
  await prompt.waitFor();
  await prompt.fill(
    lang === "fr" ? "Une base de données des lieux à visiter" : "A database of the places to visit",
  );
  await writeDialog.getByRole("button", { name: t("Write"), exact: true }).click();
  const create = proposal.getByRole("button", { name: t("Create the database") });
  await create.waitFor();
  await title.fill(lang === "fr" ? "À visiter" : "To visit");
  await page.evaluate(() => document.activeElement?.blur());
  await saveShot(page, out, lang, "ai-database");
  await create.click();
  await proposal.waitFor({ state: "detached" });
  await page
    .locator(".ProseMirror .trameo-database-view")
    .getByText("Castelo de São Jorge")
    .first()
    .waitFor();
  await page.evaluate(() => document.activeElement?.blur());
  await saveShot(page, out, lang, "ai-database-created");

  // A passage of the trip edited by the assistant: struck through, the proposal after it.
  await page.goto(`${BASE}/p/${trip}`);
  const intro = lang === "fr" ? "Cinq jours à Lisbonne" : "Five days in Lisbon";
  const paragraph = page.locator(".ProseMirror p", { hasText: intro }).first();
  await paragraph.waitFor();
  await paragraph.click({ clickCount: 3 });
  await page.getByRole("button", { name: t("Edit with the assistant") }).click();
  const editDialog = page.getByRole("dialog", { name: t("Edit the selection with the assistant") });
  await editDialog.getByRole("button", { name: t("More formal") }).click();
  const edit = page.getByRole("region", { name: t("Proposal of the assistant") });
  const acceptEdit = edit.getByRole("button", { name: t("Accept") });
  await acceptEdit.waitFor();
  await page.evaluate(() => document.activeElement?.blur());
  await page
    .locator("main")
    .first()
    .evaluate((main) => main.scrollTo(0, 0));
  await saveShot(page, out, lang, "ai-edit");
  await acceptEdit.click();
  await edit.waitFor({ state: "detached" });
  const formal = lang === "fr" ? "Un séjour de cinq jours" : "A five-day stay";
  await page.locator(".ProseMirror p", { hasText: formal }).first().waitFor();
  // hasText ignores case, and the French proposal contains "cinq jours à Lisbonne".
  const former = new RegExp(`^${intro}`);
  if ((await page.locator(".ProseMirror p", { hasText: former }).count()) > 0) {
    throw new Error("accepted edit: the former paragraph is still in the page");
  }

  // An image generated by the assistant, below the paragraph: proposed, then accepted.
  await page.locator(".ProseMirror p", { hasText: formal }).first().click();
  await page.keyboard.press("End");
  await page.keyboard.press("Enter");
  await page.keyboard.type("/ai-image");
  await page
    .getByRole("option", { name: t("Generate an image with the assistant") })
    .first()
    .click();
  const imageDialog = page.getByRole("dialog", { name: t("Generate an image with the assistant") });
  await imageDialog
    .getByLabel(t("Description of the image"))
    .fill(
      lang === "fr"
        ? "Un tram jaune dans une rue de Lisbonne, maisons colorées, coucher de soleil"
        : "A yellow tram in a street of Lisbon, colourful houses, sunset",
    );
  await imageDialog.getByRole("button", { name: t("Landscape") }).click();
  await imageDialog.getByRole("button", { name: t("Generate"), exact: true }).click();
  const drawn = page.getByRole("region", { name: t("Proposal of the assistant") });
  const acceptImage = drawn.getByRole("button", { name: t("Accept") });
  await acceptImage.waitFor();
  await drawn.locator("img").evaluate(
    (img) =>
      new Promise((resolve) => {
        if (img.complete) resolve(null);
        else img.addEventListener("load", () => resolve(null), { once: true });
      }),
  );
  await page.evaluate(() => document.activeElement?.blur());
  await drawn.evaluate((box) => box.scrollIntoView({ block: "center" }));
  await saveShot(page, out, lang, "ai-image");
  await acceptImage.click();
  await drawn.waitFor({ state: "detached" });
  await page.locator(".ProseMirror figure.trameo-image img").first().waitFor();

  // A cover drawn by the assistant (#650), on a page of its own: shown, then accepted.
  const notebook = await ok(
    await data.api.post(`/api/v1/workspaces/${data.workspace.id}/pages`, {
      data: {
        title: lang === "fr" ? "Carnet de voyage" : "Travel notebook",
        markdown: lang === "fr" ? "Nos souvenirs de Lisbonne." : "Our memories of Lisbon.",
      },
    }),
    "notebook",
  );
  await page.goto(`${BASE}/p/${notebook.id}`);
  await page.getByLabel(t("Page title")).hover();
  await page.getByRole("button", { name: t("Add a cover") }).click();
  const chooser = page.getByRole("dialog", { name: t("Page cover") });
  await chooser.getByRole("tab", { name: t("Generate with AI") }).click();
  await chooser
    .getByLabel(t("Description of the image"))
    .fill(
      lang === "fr"
        ? "Les toits de Lisbonne au coucher du soleil, le Tage au loin"
        : "The roofs of Lisbon at sunset, the Tagus in the distance",
    );
  await chooser.getByRole("button", { name: t("Generate"), exact: true }).click();
  const useCover = chooser.getByRole("button", { name: t("Use as cover") });
  await useCover.waitFor();
  await chooser.locator("img").evaluate(
    (img) =>
      new Promise((resolve) => {
        if (img.complete) resolve(null);
        else img.addEventListener("load", () => resolve(null), { once: true });
      }),
  );
  await page.evaluate(() => document.activeElement?.blur());
  await saveShot(page, out, lang, "cover-ai");
  await useCover.click();
  await chooser.waitFor({ state: "detached" });
  await until("generated cover", () =>
    page
      .locator(".group\\/cover img")
      .first()
      .evaluate((img) => img.complete && img.naturalWidth > 0)
      .catch(() => false),
  );

  await page.getByRole("button", { name: t("Account: {{name}}", { name: "Ana" }) }).click();
  await page.getByRole("menuitem", { name: t("My account") }).click();
  const account = page.getByRole("dialog", { name: t("My account") });
  await account.getByRole("tab", { name: t("AI assistant") }).click();
  await account.getByRole("button", { name: t("Add a key") }).click();
  const form = account.getByRole("button", { name: t("Add the key") });
  await form.waitFor();
  await page.evaluate(() => document.activeElement?.blur());
  await page.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
  await settle(page);
  await account.screenshot({ path: join(out, "ai-keys.png") });
  console.log(`  ${lang}/images/ai-keys.png`);
  await page.keyboard.press("Escape");

  // A quota on the instance key, in the administration.
  const [qwen] = await ok(await data.api.get("/api/v1/ai/keys?level=global"), "AI keys");
  await ok(
    await data.api.patch(`/api/v1/ai/keys/${qwen.id}`, {
      data: { quota: { tokens: 200000, amount: 5, period: "month" } },
    }),
    "AI quota",
  );
  await page.getByRole("button", { name: t("Account: {{name}}", { name: "Ana" }) }).click();
  await page.getByRole("menuitem", { name: t("Administration") }).click();
  const admin = page.getByRole("dialog", { name: t("Administration") });
  await admin.getByRole("tab", { name: t("AI assistant") }).click();
  const quota = admin.getByLabel(t("Tokens per person"));
  await quota.scrollIntoViewIfNeeded();
  const row = admin.locator("li", { has: page.getByLabel(t("Tokens per person")) });
  await row.evaluate((item) => item.scrollIntoView({ block: "center" }));
  await page.evaluate(() => document.activeElement?.blur());
  await page.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
  await settle(page);
  await row.screenshot({ path: join(out, "ai-quota.png") });
  console.log(`  ${lang}/images/ai-quota.png`);

  // The prices of the models (#76): the list shipped with Trameo.
  const prices = admin.locator("section", {
    has: page.getByRole("button", { name: t("Add a price") }),
  });
  await prices.evaluate((item) => item.scrollIntoView({ block: "start" }));
  await page.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
  await settle(page);
  await prices.screenshot({ path: join(out, "ai-prices.png") });
  console.log(`  ${lang}/images/ai-prices.png`);

  // PDF made by the server (#2): the rendering service runs in the screenshots' stack.
  await admin.getByRole("tab", { name: t("PDF export") }).click();
  await admin.getByText(t("The rendering service answers.")).waitFor({ timeout: 60_000 });
  await page.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
  await settle(page);
  await admin.screenshot({ path: join(out, "admin-pdf.png") });
  console.log(`  ${lang}/images/admin-pdf.png`);
  await page.keyboard.press("Escape");
}

/**
 * Tools of an MCP server in the assistant (#217): the stand-in calendar declared in the
 * administration, chosen for the workspace, then a tool that waits for confirmation. Removed
 * at the end, so that the other screenshots stay without it.
 */
async function mcpToolsScene(lang, t, data, out, page) {
  const url = process.env.FAKE_LLM_URL;
  if (!url) return;
  const added = await ok(
    await data.api.post("/api/v1/admin/ai/mcp-servers", {
      data: {
        name: lang === "fr" ? "Agenda" : "Calendar",
        url: url.replace(/\/v1$/, "/mcp"),
        header: "Authorization",
        secret: "Bearer calendar-token-1234",
      },
    }),
    "MCP server",
  );
  const server = added.server.id;
  await page.goto(`${BASE}/`);
  await page.getByRole("button", { name: t("Account: {{name}}", { name: "Ana" }) }).click();
  await page.getByRole("menuitem", { name: t("Administration") }).click();
  const admin = page.getByRole("dialog", { name: t("Administration") });
  await admin.getByRole("tab", { name: t("AI assistant") }).click();
  const section = admin.getByText(t("MCP servers"), { exact: true });
  await section.waitFor();
  await admin
    .getByRole("button", { name: t("Tools of {{name}}", { name: added.server.name }) })
    .click();
  await admin.getByText(t("Asks for confirmation")).first().waitFor();
  await admin.getByRole("button", { name: t("Add an MCP server") }).scrollIntoViewIfNeeded();
  await page.evaluate(() => document.activeElement?.blur());
  await page.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
  await settle(page);
  await admin.screenshot({ path: join(out, "ai-mcp-servers.png") });
  console.log(`  ${lang}/images/ai-mcp-servers.png`);
  await page.keyboard.press("Escape");

  const choices = `/api/v1/ai/workspaces/${data.workspace.id}/mcp-servers`;
  await ok(await data.api.put(choices, { data: { servers: [server] } }), "MCP choice");

  // The AI guidelines of the workspace (#499): a page, chosen in its AI settings.
  const fr = lang === "fr";
  const rules = await ok(
    await data.api.post(`/api/v1/workspaces/${data.workspace.id}/pages`, {
      data: {
        title: fr ? "Consignes pour l'IA" : "AI guidelines",
        markdown: fr
          ? "## Structure\n\n- Les comptes rendus de réunion vont sous **Réunions**.\n\n## Format\n\n- Écrire les décisions sous le titre **Décisions**."
          : "## Structure\n\n- Meeting notes go under **Meetings**.\n\n## Format\n\n- Write decisions under the heading **Decisions**.",
      },
    }),
    "guidelines page",
  );
  await ok(
    await data.api.put(`/api/v1/workspaces/${data.workspace.id}/ai-guidelines`, {
      data: { page_id: rules.id },
    }),
    "guidelines",
  );
  await page.goto(`${BASE}/`);
  await page
    .getByRole("button", {
      name: t("Workspace: {{name}}. Switch workspace", { name: data.workspace.name }),
    })
    .click();
  await page.getByRole("menuitem", { name: t("Members and settings") }).click();
  const workspaceSettings = page.getByRole("dialog", { name: t("Workspace settings") });
  await workspaceSettings.getByRole("tab", { name: t("AI assistant") }).click();
  const guidelines = workspaceSettings.getByLabel(t("AI guidelines page"));
  await guidelines.scrollIntoViewIfNeeded();
  await page.waitForFunction(
    (id) => document.querySelector("#ai-guidelines-title + p + select")?.value === id,
    rules.id,
  );
  await page.evaluate(() => document.activeElement?.blur());
  await settle(page);
  await workspaceSettings.screenshot({ path: join(out, "ai-guidelines.png") });
  console.log(`  ${lang}/images/ai-guidelines.png`);
  await page.keyboard.press("Escape");

  // A connector asks for access through OAuth (#498): the consent page.
  await ok(
    await data.api.put("/api/v1/admin/oauth", { data: { policy: "open", hosts: [] } }),
    "OAuth policy",
  );
  const connector = await ok(
    await data.api.post("/api/oauth/register", {
      data: {
        client_name: fr ? "Assistant IA" : "AI assistant",
        redirect_uris: ["https://assistant.example/oauth/callback"],
        token_endpoint_auth_method: "none",
      },
    }),
    "OAuth client",
  );
  const consent = new URLSearchParams({
    client_id: connector.client_id,
    redirect_uri: "https://assistant.example/oauth/callback",
    response_type: "code",
    code_challenge: "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
    code_challenge_method: "S256",
    scope: "read write",
    state: "docs",
  });
  await page.goto(`${BASE}/oauth/authorize?${consent}`);
  await page.getByRole("button", { name: t("Allow") }).waitFor();
  await page.evaluate(() => document.activeElement?.blur());
  await settle(page);
  await saveShot(page, out, lang, "oauth-consent");
  await ok(
    await data.api.put("/api/v1/admin/oauth", { data: { policy: "off", hosts: [] } }),
    "OAuth policy",
  );
  // Which models may read a folder (#112): its actions menu, with the AI submenu open.
  await page.goto(`${BASE}/p/${await data.byTitle(data.content.folder)}`);
  await page.getByLabel(t("Folder title")).waitFor();
  await page.getByRole("button", { name: t("Folder actions") }).click();
  const aiAccess = page.getByRole("menuitem", {
    name: t("AI: {{level}}", { level: t("All models") }),
  });
  // From the keyboard: a pointer crossing the menu would close the submenu.
  await aiAccess.focus();
  await page.keyboard.press("ArrowRight");
  await page.getByRole("menuitemradio", { name: t("Local models only") }).waitFor();
  await settle(page);
  if ((await page.getByRole("menuitemradio").count()) === 0) throw new Error("AI submenu closed");
  const boxes = [];
  for (const menu of await page.getByRole("menu").all()) {
    const box = await menu.boundingBox();
    if (box) boxes.push(box);
  }
  if (boxes.length === 0) throw new Error("folder menu not shown");
  const left = Math.min(...boxes.map((b) => b.x)) - 16;
  const top = Math.min(...boxes.map((b) => b.y)) - 56;
  const right = Math.max(...boxes.map((b) => b.x + b.width)) + 16;
  const bottom = Math.max(...boxes.map((b) => b.y + b.height)) + 16;
  await page.screenshot({
    path: join(out, "ai-access.png"),
    clip: { x: Math.max(0, left), y: Math.max(0, top), width: right - left, height: bottom - top },
  });
  console.log(`  ${lang}/images/ai-access.png`);
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");

  const tripTitle = lang === "fr" ? "Voyage à Lisbonne" : "Trip to Lisbon";
  await page.goto(`${BASE}/p/${await data.byTitle(tripTitle)}`);
  await page.locator(".ProseMirror").first().waitFor();
  await page.getByRole("button", { name: t("Assistant"), exact: true }).click();
  const panel = page.getByRole("complementary", { name: t("Assistant") });
  const input = panel.getByLabel(t("Question for the assistant"));
  await input.waitFor();
  await input.fill(
    lang === "fr"
      ? "Ajoute à l'agenda une relecture du budget vendredi à 10 h"
      : "Add a review of the budget to the calendar on Friday at 10:00",
  );
  await panel.getByRole("button", { name: t("Send"), exact: true }).click();
  const run = panel.getByRole("button", { name: t("Run"), exact: true });
  await run.waitFor();
  await page.evaluate(() => document.activeElement?.blur());
  await saveShot(page, out, lang, "ai-mcp-confirm");
  await run.click();
  await panel
    .getByText(lang === "fr" ? "vendredi à 10 h" : "Friday at 10:00", { exact: false })
    .last()
    .waitFor();
  await panel.getByRole("button", { name: t("Close the assistant") }).click();

  await ok(await data.api.put(choices, { data: { servers: [] } }), "MCP choice");
  await ok(await data.api.delete(`/api/v1/admin/ai/mcp-servers/${server}`), "MCP server");
}

/**
 * Semantic search (#121): the embedding model of the stand-in, the index filled by the
 * worker, a page found by meaning in search, an answer of the assistant with its sources,
 * and a page written in the Journal folder, following its template. Turned off at the end,
 * so that the other screenshots stay without it.
 */
async function semanticScene(lang, t, data, out, page) {
  if (!process.env.FAKE_LLM_URL) return;
  const [qwen] = await ok(await data.api.get("/api/v1/ai/keys?level=global"), "AI keys");
  const settings = await ok(await data.api.get("/api/v1/admin/ai/settings"), "AI settings");
  const { available: _a, index: _i, ...body } = settings;
  const put = async (change) =>
    ok(await data.api.put("/api/v1/admin/ai/settings", { data: { ...body, ...change } }), "save");
  await put({
    embedding_key: qwen.id,
    embedding_model: "nomic-embed-text",
    semantic_enabled: true,
  });
  // The worker indexes every minute.
  await until(
    "semantic index",
    async () => {
      const { index } = await ok(await data.api.get("/api/v1/admin/ai/settings"), "index");
      return index && index.indexed > 0 && index.pending === 0;
    },
    240_000,
  );

  // Search: "concert" is in no page, but the fado evening is.
  const tripTitle = lang === "fr" ? "Voyage à Lisbonne" : "Trip to Lisbon";
  const trip = await data.byTitle(tripTitle);
  await page.goto(`${BASE}/p/${trip}`);
  await page.locator(".ProseMirror").first().waitFor();
  await page.keyboard.press("Control+k");
  await page.getByPlaceholder(t("Search pages, their content, their properties…")).fill("concert");
  await page.getByText(t("Found by meaning"), { exact: true }).waitFor();
  await page.waitForTimeout(500);
  await saveShot(page, out, lang, "search-meaning");
  await page.keyboard.press("Escape");

  // The assistant, from the budget, answers from the rest of the workspace.
  const budget = await data.byTitle("Budget");
  await page.goto(`${BASE}/p/${budget}`);
  await page.locator(".ProseMirror").first().waitFor();
  await page.getByRole("button", { name: t("Assistant"), exact: true }).click();
  const panel = page.getByRole("complementary", { name: t("Assistant") });
  const input = panel.getByLabel(t("Question for the assistant"));
  await input.waitFor();
  await input.fill(lang === "fr" ? "Quand a lieu le concert ?" : "When is the concert?");
  await panel.getByRole("button", { name: t("Send"), exact: true }).click();
  await panel.getByText(t("Sources"), { exact: true }).waitFor();
  await page.evaluate(() => document.activeElement?.blur());
  await saveShot(page, out, lang, "ai-sources");
  await panel.getByRole("button", { name: t("Close the assistant") }).click();

  // A page written in the Journal folder follows the folder's template.
  const journal = t("Journal");
  const journalRow = page.getByRole("treeitem", { name: journal }).first();
  await journalRow.getByText(journal, { exact: true }).first().hover();
  await journalRow
    .getByRole("button", { name: t("Actions on {{name}}", { name: journal }) })
    .first()
    .click();
  await page.getByRole("menuitem", { name: t("Write a subpage with the assistant…") }).click();
  const writeDialog = page.getByRole("dialog", { name: t("Write this page with the assistant") });
  const prompt = writeDialog.getByLabel(t("What the page should contain"));
  await prompt.waitFor();
  await prompt.fill(
    lang === "fr"
      ? "Ma journée à Belém, le fado le soir"
      : "My day in Belém, with fado in the evening",
  );
  await writeDialog.getByText(data.content.daily.title, { exact: false }).first().waitFor();
  await writeDialog.getByRole("button", { name: t("Write"), exact: true }).click();
  const proposal = page.getByRole("region", { name: t("Proposal of the assistant") });
  const accept = proposal.getByRole("button", { name: t("Accept") });
  await accept.waitFor();
  const title = page.getByRole("textbox", { name: t("Page title") });
  await title.fill("Belém");
  await page.evaluate(() => document.activeElement?.blur());
  await saveShot(page, out, lang, "ai-write-template");
  await accept.click();
  await proposal.waitFor({ state: "detached" });

  await put({ embedding_key: null, embedding_model: null });
}

/** A whole workspace as a Trameo archive (#11): its export, then its import as a copy. */
async function trameoArchiveScene(lang, t, data, out, page) {
  const name = data.workspace.name;
  const switcher = page.getByRole("button", {
    name: t("Workspace: {{name}}. Switch workspace", { name }),
  });
  await switcher.click();
  await page.getByRole("menuitem", { name: t("Export as a Trameo archive…") }).click();
  const exporting = page.getByRole("dialog", { name: t("Export as a Trameo archive") });
  await exporting.getByRole("button", { name: t("Prepare the export") }).click();
  await exporting.getByRole("button", { name: t("Download") }).waitFor({ timeout: 120_000 });
  await saveShot(page, out, lang, "export-trameo");
  const [job] = await ok(
    await data.api.get(`/api/v1/workspaces/${data.workspace.id}/exports?format=trameo`),
    "exports",
  );
  const archive = await data.api.get(`/api/v1/exports/${job.id}/archive`);
  if (!archive.ok()) throw new Error(`archive: ${archive.status()}`);
  await page.keyboard.press("Escape");

  // The copy stays: deleted, it would show among the deleted workspaces of the
  // administration in the next language.
  await switcher.click();
  await page.getByRole("menuitem", { name: t("Import a Trameo workspace…") }).click();
  const importing = page.getByRole("dialog", { name: t("Import a Trameo workspace") });
  await importing.locator('input[type="file"]').setInputFiles({
    name: `${name}.trameo`,
    mimeType: "application/zip",
    buffer: await archive.body(),
  });
  await importing.getByRole("button", { name: t("Import"), exact: true }).click();
  await importing.getByText(t("Import done"), { exact: true }).waitFor({ timeout: 120_000 });
  await saveShot(page, out, lang, "import-trameo");
  await page.keyboard.press("Escape");
}

/**
 * Page history (#87): Bruno, now an editor, adds a block and renames the page; Ana opens
 * the history, looks at his version (his block marked), then restores her own version,
 * which takes his block and the new title away from the page.
 */
async function historyScene(lang, t, data, out, page) {
  const tripTitle = lang === "fr" ? "Voyage à Lisbonne" : "Trip to Lisbon";
  const renamed = lang === "fr" ? "Voyage à Lisbonne et Porto" : "Trip to Lisbon and Porto";
  const added =
    lang === "fr"
      ? "Une journée à Porto en train, aller-retour."
      : "A day trip to Porto by train, there and back.";
  const trip = await data.byTitle(tripTitle);
  const members = await ok(
    await data.api.get(`/api/v1/workspaces/${data.workspace.id}/members`),
    "members",
  );
  const member = members.find((m) => m.email === "bruno@example.com");
  await ok(
    await data.api.patch(`/api/v1/workspaces/${data.workspace.id}/members/${member.user_id}`, {
      data: { role: "editor" },
    }),
    "editor",
  );
  const context = await data.browser.newContext({
    baseURL: BASE,
    viewport: VIEWPORT,
    deviceScaleFactor: 1,
    colorScheme: "light",
    reducedMotion: "reduce",
    timezoneId: "Europe/Lisbon",
  });
  try {
    await ok(
      await context.request.post("/api/v1/auth/login", {
        data: { email: "bruno@example.com", password: "docs-screenshots-46" },
      }),
      "login",
    );
    const bruno = await context.newPage();
    await bruno.goto(`${BASE}/`);
    const session = await ok(await context.request.get("/api/v1/auth/session"), "session");
    await bruno.evaluate(
      ([key, id]) => localStorage.setItem(key, JSON.stringify(id)),
      [`trameo.workspace.${session.user.id}`, data.workspace.id],
    );
    await bruno.goto(`${BASE}/p/${trip}`);
    const editor = bruno.locator(".ProseMirror").first();
    await editor.waitFor();
    // At the end of the introduction, whatever its lines.
    const first = editor.locator("p", { hasText: "fado" }).first();
    const box = await first.boundingBox();
    if (!box) throw new Error("no first paragraph");
    // Past the end of its last line.
    await first.click({ position: { x: box.width - 2, y: box.height - 4 } });
    await bruno.keyboard.press("End");
    await bruno.keyboard.press("Enter");
    await bruno.keyboard.type(added);
    const title = bruno.getByRole("textbox", { name: t("Page title") });
    await title.click();
    await bruno.keyboard.press("End");
    await bruno.keyboard.type(renamed.slice(tripTitle.length));
    await until("synced", async () => (await bruno.getByText(t("Synced")).count()) > 0);
  } finally {
    await context.close();
  }

  await page.goto(`${BASE}/p/${trip}`);
  const live = page.locator(".ProseMirror").first();
  await live.getByText(added).waitFor();
  await page.getByRole("button", { name: t("History"), exact: true }).click();
  const panel = page.getByRole("complementary", { name: t("History") });
  const versions = panel.getByRole("listitem");
  await until("versions", async () => (await versions.count()) >= 2);
  await versions.first().getByRole("button").click();
  const preview = page.locator(".trameo-history-added", { hasText: added });
  await preview.waitFor();
  await saveShot(page, out, lang, "history");

  // Ana's version, before Bruno's: restored as a new change.
  await versions.nth(1).getByRole("button").click();
  await page.getByRole("button", { name: t("Restore this version") }).click();
  await page
    .getByRole("button", { name: t("Restore this version") })
    .waitFor({ state: "detached" });
  await until("restored", async () => (await live.getByText(added).count()) === 0);
  await until(
    "title restored",
    async () =>
      (await page.getByRole("textbox", { name: t("Page title") }).inputValue()).trim() ===
      tripTitle,
  );
  await page.getByRole("button", { name: t("Close the history") }).click();
}

/**
 * The activity of the day under today's journal page (#174): the pages Ana changed today,
 * in all her workspaces; one of them opens on her changes of the day.
 */
async function automationsScene(lang, t, data, out, page) {
  const fr = lang === "fr";
  const folder = await data.byTitle(data.content.folder);
  const tripTitle = fr ? "Voyage à Lisbonne" : "Trip to Lisbon";
  const trip = await data.byTitle(tripTitle);
  const base = `/api/v1/workspaces/${data.workspace.id}/automations`;
  const prepare = await ok(
    await data.api.post(base, {
      data: {
        name: fr ? "Préparer un voyage" : "Prepare a trip",
        description: "",
        trigger: { type: "core.page_created", config: { folder } },
        steps: [
          {
            id: "checklist",
            type: "action",
            action: "core.insert_blocks",
            config: {
              position: "end",
              markdown: fr
                ? "## À préparer\n- [ ] Billets\n- [ ] Hébergement"
                : "## To prepare\n- [ ] Tickets\n- [ ] Lodging",
            },
            catch: [
              {
                id: "warn",
                type: "action",
                action: "core.notify",
                config: {
                  to: ["author"],
                  title: fr ? "Liste non ajoutée" : "Checklist not added",
                  message: "{{error.message}}",
                },
              },
            ],
          },
          {
            id: "far",
            type: "if",
            condition: {
              type: "core.compare",
              config: {
                left: "{{trigger.title}}",
                operator: "contains",
                right: fr ? "Lisbonne" : "Lisbon",
              },
            },
            then: [
              {
                id: "tag",
                type: "action",
                action: "core.change_tags",
                config: { add: "portugal" },
              },
            ],
            else: [],
          },
        ],
        offline_mode: "online",
      },
    }),
    "automation",
  );
  await ok(
    await data.api.post(base, {
      data: {
        name: fr ? "Tâches faites" : "Tasks done",
        description: "",
        trigger: {
          type: "core.property_changed",
          config: { property: data.content.columns.status, to: fr ? "Terminé" : "Done" },
        },
        steps: [
          {
            id: "check",
            type: "action",
            action: "core.check_tasks",
            config: { checked: true },
          },
        ],
        offline_mode: "online",
      },
    }),
    "second automation",
  );
  // A webhook to an outside tool (#214), shown in the editor.
  const hookName = fr ? "Prévenir l'outil de l'équipe" : "Tell the team's tool";
  await ok(
    await data.api.post(base, {
      data: {
        name: hookName,
        description: "",
        // Manual: no call during the other scenes.
        trigger: { type: "core.manual" },
        steps: [
          {
            id: "hook",
            type: "action",
            action: "core.webhook",
            config: {
              url: "https://hooks.example.org/trameo/new-page",
              method: "POST",
              headers: "X-Api-Key: k-7f3a",
              body: '{\n  "title": "{{trigger.title}}",\n  "page": "{{trigger.page_id}}"\n}',
            },
          },
        ],
        offline_mode: "online",
      },
    }),
    "webhook automation",
  );
  // Started by another service (#215): its URL is made in the editor.
  const formName = fr ? "Demandes du formulaire" : "Requests from the form";
  await ok(
    await data.api.post(base, {
      data: {
        name: formName,
        description: "",
        trigger: { type: "core.webhook_received", config: { check: "url" } },
        steps: [
          {
            id: "create",
            type: "action",
            action: "core.create_page",
            config: {
              title: fr
                ? "Demande : {{trigger.body.subject}}"
                : "Request: {{trigger.body.subject}}",
              folder,
            },
          },
        ],
        offline_mode: "online",
      },
    }),
    "incoming webhook automation",
  );
  // Every Monday morning (#248).
  const weeklyName = fr ? "Revue de la semaine" : "Weekly review";
  await ok(
    await data.api.post(base, {
      data: {
        name: weeklyName,
        description: "",
        trigger: {
          type: "core.schedule",
          config: { every: "week", weekday: "monday", time: "09:00", time_zone: "Europe/Paris" },
        },
        steps: [
          {
            id: "notify",
            type: "action",
            action: "core.notify",
            config: {
              to: ["author"],
              title: fr ? "C'est l'heure de la revue" : "Time for the review",
            },
          },
        ],
        offline_mode: "online",
      },
    }),
    "scheduled automation",
  );
  // An AI agent (#97): every Friday, a digest of the folder in a new page.
  const agentName = fr ? "Digest du vendredi" : "Friday digest";
  await ok(
    await data.api.post(base, {
      data: {
        name: agentName,
        description: "",
        trigger: {
          type: "core.schedule",
          config: { every: "week", weekday: "friday", time: "17:00", time_zone: "Europe/Paris" },
        },
        steps: [
          {
            id: "agent",
            type: "action",
            action: "core.ai_agent",
            config: {
              prompt: fr
                ? "Résume en quelques points ce qui a été décidé cette semaine, puis liste les tâches ouvertes."
                : "Sum up in a few points what was decided this week, then list the open tasks.",
              sources: folder,
              mode: "new_page",
              folder,
              title: fr ? "Digest du {{date}}" : "Digest of {{date}}",
            },
          },
        ],
        offline_mode: "online",
      },
    }),
    "AI agent automation",
  );
  // Two runs: one that goes through, one without a page, caught by the error handler.
  for (const runData of [{ page_id: trip, title: tripTitle }, { title: "?" }]) {
    await ok(
      await data.api.post(`/api/v1/automations/${prepare.id}/run`, { data: { data: runData } }),
      "run",
    );
  }
  for (let i = 0; i < 60; i += 1) {
    const runs = await ok(await data.api.get(`/api/v1/automations/${prepare.id}/runs`), "runs");
    if (runs.every((r) => !["queued", "running", "waiting"].includes(r.state))) break;
    await new Promise((resolve) => setTimeout(resolve, 500));
  }

  await page
    .getByRole("button", {
      name: t("Workspace: {{name}}. Switch workspace", { name: data.workspace.name }),
    })
    .click();
  await page.getByRole("menuitem", { name: t("Members and settings") }).click();
  const settings = page.getByRole("dialog", { name: t("Workspace settings") });
  await settings.getByRole("tab", { name: t("Automations") }).click();
  await settings.getByText(t("Never run")).first().waitFor();
  await page.evaluate(() => document.activeElement?.blur());
  await settle(page);
  await settings.screenshot({ path: join(out, "automations.png") });
  console.log(`  ${lang}/images/automations.png`);

  // Bruno, an editor, allowed to manage his own automations (#211), then no longer.
  await settings.getByRole("tab", { name: t("Members") }).click();
  const manage = settings.getByRole("checkbox", { name: t("Manage automations") });
  await manage.click();
  await until("automations granted", () => manage.isChecked());
  await page.evaluate(() => document.activeElement?.blur());
  await settle(page);
  await settings.screenshot({ path: join(out, "automation-managers.png") });
  console.log(`  ${lang}/images/automation-managers.png`);
  await manage.click();
  await until("automations revoked", async () => !(await manage.isChecked()));
  await settings.getByRole("tab", { name: t("Automations") }).click();

  const name = fr ? "Préparer un voyage" : "Prepare a trip";
  await settings.getByRole("button", { name, exact: true }).click();
  await settings.getByText(t("If this step fails")).waitFor();
  // The error handler and the condition, below the trigger.
  await settings.getByText(t("Otherwise"), { exact: true }).scrollIntoViewIfNeeded();
  await page.evaluate(() => document.activeElement?.blur());
  await settle(page);
  await settings.screenshot({ path: join(out, "automation-editor.png") });
  console.log(`  ${lang}/images/automation-editor.png`);
  await settings.getByRole("button", { name: t("Cancel") }).click();

  await settings.getByRole("button", { name: formName, exact: true }).click();
  await settings.getByRole("button", { name: t("Create the URL") }).click();
  await settings.getByLabel(t("URL of the automation")).waitFor();
  await page.evaluate(() => document.activeElement?.blur());
  await settle(page);
  await settings.screenshot({ path: join(out, "automation-incoming-webhook.png") });
  console.log(`  ${lang}/images/automation-incoming-webhook.png`);
  // The URL works: a call with a JSON body starts a run.
  {
    const url = await settings.getByLabel(t("URL of the automation")).inputValue();
    const called = await data.api.post(new URL(url).pathname, {
      data: { subject: fr ? "Imprimante B2" : "Printer B2" },
    });
    if (called.status() !== 202 || !(await called.json()).accepted)
      throw new Error(`incoming webhook: ${called.status()} ${await called.text()}`);
    console.log("  incoming webhook: ok");
  }
  await settings.getByRole("button", { name: t("Cancel") }).click();

  await settings.getByRole("button", { name: weeklyName, exact: true }).click();
  await settings.getByLabel(t("Day of the week")).waitFor();
  await page.evaluate(() => document.activeElement?.blur());
  await settle(page);
  await settings.screenshot({ path: join(out, "automation-schedule.png") });
  console.log(`  ${lang}/images/automation-schedule.png`);
  await settings.getByRole("button", { name: t("Cancel") }).click();

  await settings.getByRole("button", { name: agentName, exact: true }).click();
  await settings.getByLabel(t("Task")).waitFor();
  await settings.getByLabel(t("Title of the new page")).scrollIntoViewIfNeeded();
  await page.evaluate(() => document.activeElement?.blur());
  await settle(page);
  await settings.screenshot({ path: join(out, "automation-ai-agent.png") });
  console.log(`  ${lang}/images/automation-ai-agent.png`);
  await settings.getByRole("button", { name: t("Cancel") }).click();

  await settings.getByRole("button", { name: hookName, exact: true }).click();
  await settings.getByLabel(t("Body (JSON)")).waitFor();
  await settings.getByLabel(t("Body (JSON)")).scrollIntoViewIfNeeded();
  await page.evaluate(() => document.activeElement?.blur());
  await settle(page);
  await settings.screenshot({ path: join(out, "automation-webhook.png") });
  console.log(`  ${lang}/images/automation-webhook.png`);
  await settings.getByRole("button", { name: t("Cancel") }).click();

  await settings.getByRole("button", { name: t("Actions on {{name}}", { name }) }).click();
  await page.getByRole("menuitem", { name: t("Run log") }).click();
  const rows = settings.locator("li button[aria-expanded]");
  await rows.first().waitFor();
  for (const row of await rows.all()) await row.click();
  await page.evaluate(() => document.activeElement?.blur());
  await settle(page);
  await settings.screenshot({ path: join(out, "automation-runs.png") });
  console.log(`  ${lang}/images/automation-runs.png`);
  await page.keyboard.press("Escape");

  // A button in a page (#250), set to run the automation, then clicked.
  await page.goto(`${BASE}/p/${trip}`);
  const editor = page.locator(".ProseMirror").first();
  await editor.locator("h2").first().click();
  await page.keyboard.press("Home");
  await page.keyboard.press("Enter");
  await page.keyboard.press("ArrowUp");
  await page.keyboard.type("/button");
  await page.keyboard.press("Enter");
  const block = page.locator(".trameo-button-block").first();
  await block.getByRole("button", { name: t("Button settings") }).click();
  await block.getByLabel(t("Automation")).selectOption({ label: name });
  await block.getByLabel(t("Label")).fill(fr ? "Préparer le voyage" : "Prepare the trip");
  await block.getByLabel(t("Icon")).fill("🧳");
  await block.getByLabel(t("Who can click")).selectOption("readers");
  await block.getByRole("button", { name: fr ? "Préparer le voyage" : "Prepare the trip" }).click();
  await block.getByText(t("Run finished"), { exact: true }).waitFor({ timeout: 30_000 });
  await page.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
  await settle(page);
  const box = await block.boundingBox();
  if (!box) throw new Error("button block not shown");
  await page.screenshot({
    path: join(out, "automation-button.png"),
    clip: { x: box.x - 16, y: box.y - 16, width: box.width + 32, height: box.height + 32 },
  });
  console.log(`  ${lang}/images/automation-button.png`);
  // Offline (#246): a button whose automation creates a page, then notifies. The device
  // creates the page; the server sends the notification once the network is back.
  {
    const offlineName = fr ? "Note hors ligne" : "Offline note";
    const made = await ok(
      await data.api.post(base, {
        data: {
          name: offlineName,
          description: "",
          trigger: { type: "core.manual" },
          offline_mode: "partial",
          steps: [
            {
              id: "create",
              type: "action",
              action: "core.create_page",
              config: { title: offlineName },
            },
            {
              id: "tell",
              type: "action",
              action: "core.notify",
              config: { to: ["trigger"], title: "{{steps.create.page_id}}" },
            },
          ],
        },
      }),
      "offline automation",
    );
    // Read again: the buttons list the automations the page knew when it opened.
    await page.reload();
    await editor.locator(".trameo-button-block").first().waitFor();
    await editor.locator("p").last().click();
    await page.keyboard.press("End");
    await page.keyboard.press("Enter");
    await page.keyboard.type("/button");
    await page.keyboard.press("Enter");
    const second = page.locator(".trameo-button-block").last();
    await second.getByRole("button", { name: t("Button settings") }).click();
    await second.getByLabel(t("Automation")).selectOption({ label: offlineName });
    await second.getByRole("button", { name: t("Button settings") }).click();
    const run = second.getByRole("button", { name: offlineName });
    await run.waitFor();
    // Shown online once: the device knows the automation.
    await page.waitForTimeout(1500);
    await page.context().setOffline(true);
    await run.click();
    await second.getByText(t("Finishes when the network is back"), { exact: true }).waitFor();
    await page.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
    await settle(page);
    const offlineBox = await second.boundingBox();
    if (!offlineBox) throw new Error("offline button not shown");
    await page.screenshot({
      path: join(out, "automation-offline.png"),
      clip: {
        x: offlineBox.x - 16,
        y: offlineBox.y - 16,
        width: offlineBox.width + 32,
        height: offlineBox.height + 32,
      },
    });
    console.log(`  ${lang}/images/automation-offline.png`);
    await page.context().setOffline(false);
    let runs = [];
    for (let i = 0; i < 60; i += 1) {
      runs = await ok(await data.api.get(`/api/v1/automations/${made.id}/runs`), "runs");
      if (runs.length && runs.every((r) => r.state === "succeeded")) break;
      await new Promise((resolve) => setTimeout(resolve, 500));
    }
    if (runs.length !== 1 || runs[0].state !== "succeeded" || !runs[0].device)
      throw new Error(
        `offline run: ${JSON.stringify(runs)} queue: ${await page.evaluate(() => localStorage.getItem("trameo.deviceRuns"))}`,
      );
    const [entry] = runs[0].log;
    if (!entry?.device) throw new Error(`offline run log: ${JSON.stringify(runs[0].log)}`);
    console.log("  offline button: ok");
  }
  // The error handler notified Ana: read, so that the bell of the next scenes is unchanged.
  const read = await data.api.post("/api/v1/notifications/read", { data: { ids: null } });
  if (!read.ok()) throw new Error(`read notifications: ${read.status()}`);
}

async function activityScene(lang, t, data, out, page) {
  const tripTitle = lang === "fr" ? "Voyage à Lisbonne" : "Trip to Lisbon";
  const todays = page.getByRole("button", { name: t("Today's journal") });
  // Today's page anew, from the template of this language (the personal workspace is
  // shared by the languages).
  await todays.click();
  await page.getByRole("region", { name: t("Journal") }).waitFor();
  await page.getByRole("button", { name: t("Page actions") }).click();
  await page.getByRole("menuitem", { name: t("Move to the trash") }).click();
  await settle(page);
  await todays.click();
  await page.getByRole("region", { name: t("Journal") }).waitFor();
  await page
    .locator(".ProseMirror h2", { hasText: data.content.daily.sections[0][0] })
    .first()
    .waitFor();
  const activity = page.getByRole("region", { name: t("Activity of the day") });
  const trip = activity.locator(`button[data-page-id="${await data.byTitle(tripTitle)}"]`);
  await trip.waitFor();
  // The end of the day's notes, the start of the activity under them.
  await activity.evaluate((node) => {
    node.scrollIntoView({ block: "start" });
    node.closest(".overflow-y-auto")?.scrollBy(0, -260);
  });
  await saveShot(page, out, lang, "journal-activity");

  await trip.click();
  await page.getByRole("button", { name: t("Back to the current page") }).waitFor();
  await page.getByRole("button", { name: t("Back to the current page") }).click();
  await page.getByRole("button", { name: t("Close the history") }).click();
}

/**
 * A discreet frame around the element a screenshot is about (#415), drawn over the page
 * until `unframe`.
 */
async function frame(page, ...locators) {
  const boxes = await Promise.all(locators.map((l) => l.boundingBox()));
  if (boxes.some((b) => !b)) throw new Error("frame: an element is not visible");
  const left = Math.min(...boxes.map((b) => b.x));
  const top = Math.min(...boxes.map((b) => b.y));
  const box = {
    x: left,
    y: top,
    width: Math.max(...boxes.map((b) => b.x + b.width)) - left,
    height: Math.max(...boxes.map((b) => b.y + b.height)) - top,
  };
  await page.evaluate((b) => {
    const el = document.createElement("div");
    el.dataset.docsFrame = "";
    Object.assign(el.style, {
      position: "fixed",
      left: `${b.x - 4}px`,
      top: `${b.y - 4}px`,
      width: `${b.width + 8}px`,
      height: `${b.height + 8}px`,
      border: "2px solid rgba(234, 88, 12, 0.85)",
      borderRadius: "8px",
      pointerEvents: "none",
      zIndex: "2147483647",
    });
    document.body.appendChild(el);
  }, box);
}

async function unframe(page) {
  await page.evaluate(() => {
    for (const el of document.querySelectorAll("[data-docs-frame]")) el.remove();
  });
}

/**
 * The steps of the tutorial (#415) that no reference screenshot shows: a folder, a tag,
 * a template, a collection, the members, the import and offline work. Last of the run in
 * each language: what it creates changes no other screenshot.
 */
async function tutorialScene(lang, t, data, out, page) {
  const { content } = data;
  const fr = lang === "fr";
  const shot = (name) => saveShot(page, out, lang, name);
  // An open sub-menu closes when the pointer leaves it: shot where the pointer is.
  const shotStill = async (name) => {
    await settle(page);
    await page.screenshot({ path: join(out, `${name}.png`) });
    console.log(`  ${lang}/images/${name}.png`);
  };
  const tripTitle = fr ? "Voyage à Lisbonne" : "Trip to Lisbon";
  const trip =
    (await data.byTitle(tripTitle)) ??
    (await data.byTitle(fr ? "Voyage à Lisbonne et Porto" : "Trip to Lisbon and Porto"));
  const openPage = async (id) => {
    await page.goto(`${BASE}/p/${id}`);
    await page.locator(".ProseMirror").first().waitFor();
    await settle(page);
  };

  // Lesson 2: the folder and what it holds.
  await openPage(trip);
  await page
    .getByRole("treeitem", { name: content.folder })
    .getByText(content.folder, { exact: true })
    .first()
    .click();
  await page.getByLabel(t("Folder title")).waitFor();
  await shot("folder-list");

  // Lesson 2: the pages of a tag, and its color.
  const tagName = fr ? "à préparer" : "to prepare";
  await openPage(await data.byTitle(fr ? "Itinéraire" : "Itinerary"));
  await page.getByRole("button", { name: tagName, exact: true }).first().click();
  await page.getByLabel(t("Tag name")).waitFor();
  await frame(page, page.getByLabel(t("Tag color")).first());
  await shot("tag-pages");
  await unframe(page);

  // Lesson 4: a page saved as a template, and the button that makes pages from it.
  await openPage(await data.byTitle(fr ? "Lisbonne" : "Lisbon"));
  await page.getByRole("button", { name: t("Page actions") }).click();
  await page.getByRole("menuitem", { name: t("Save as template") }).click();
  const fromTemplate = page.getByRole("button", { name: t("New page from this template") });
  await fromTemplate.waitFor();
  await frame(page, fromTemplate);
  await shot("template-page");
  await unframe(page);
  await page.getByRole("button", { name: t("Close the message") }).click();

  // Lesson 6: a collection of the pages to prepare, by a rule on their tag.
  await page.getByRole("button", { name: t("New collection") }).click();
  const collectionName = page.getByLabel(t("Collection name"));
  await collectionName.waitFor();
  await collectionName.fill(fr ? "À préparer" : "To prepare");
  await collectionName.press("Enter");
  const rules = page.getByRole("region", { name: t("Collection rules") });
  await rules.getByRole("button", { name: t("Add a rule") }).click();
  await rules.getByLabel(t("Value")).selectOption({ label: tagName });
  await page.getByText("Budget", { exact: true }).last().waitFor();
  await shot("collection");

  // Lesson 7: the members of the workspace, and adding a companion.
  await openPage(trip);
  const switcher = page.getByRole("button", {
    name: t("Workspace: {{name}}. Switch workspace", { name: data.workspace.name }),
  });
  await switcher.click();
  await page.getByRole("menuitem", { name: t("Members and settings") }).click();
  const settings = page.getByRole("dialog", { name: t("Workspace settings") });
  await settings.getByRole("tab", { name: t("Members") }).click();
  const addForm = settings
    .locator("form")
    .filter({ has: page.getByLabel(t("Add an existing account")) });
  await settings.getByLabel(t("Add an existing account")).fill("tom@example.com");
  await page.evaluate(() => document.activeElement?.blur());
  await frame(page, addForm);
  await shot("workspace-members");
  await unframe(page);
  await page.keyboard.press("Escape");
  await settings.waitFor({ state: "hidden" });

  // Lesson 8: importing notes, from the menu of the workspace.
  await switcher.click();
  await page.getByRole("menuitem", { name: t("Import notes…") }).click();
  await page.getByRole("dialog", { name: t("Import notes") }).waitFor();
  await shot("import-notes");
  await page.keyboard.press("Escape");

  // Folders: the template of new pages, a sub-menu of the folder actions.
  await openPage(trip);
  await page
    .getByRole("treeitem", { name: content.folder })
    .getByText(content.folder, { exact: true })
    .first()
    .click();
  await page.getByLabel(t("Folder title")).waitFor();
  await page.getByRole("button", { name: t("Folder actions") }).click();
  await page
    .getByRole("menuitem")
    .filter({ hasText: t("Template of new pages: {{template}}", { template: "" }).trim() })
    .hover();
  const templates = page.getByRole("menu", { name: t("Template of new pages") });
  await templates.waitFor();
  await frame(page, templates);
  await shotStill("folder-template");
  await unframe(page);
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");

  // Collections: adding a page by hand, a sub-menu of the page actions.
  await openPage(await data.byTitle("Budget"));
  await page.getByRole("button", { name: t("Page actions") }).click();
  await page.getByRole("menuitem", { name: t("Add to a collection") }).hover();
  const collections = page.getByRole("menu").filter({ hasText: t("New collection…") });
  await collections.waitFor();
  await frame(page, collections);
  await shotStill("add-to-collection");
  await unframe(page);
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");

  // Templates: applying a template to a page that has content.
  await openPage(await data.byTitle(fr ? "Itinéraire" : "Itinerary"));
  await page.getByRole("button", { name: t("Page actions") }).click();
  await page.getByRole("menuitem", { name: t("Apply a template…") }).click();
  await page.getByRole("dialog", { name: t("Apply a template") }).waitFor();
  await shot("apply-template");
  await page.keyboard.press("Escape");

  // Workspaces: the menu of the workspace, then a new shared workspace (cancelled).
  await switcher.click();
  const newWorkspace = page.getByRole("menuitem", { name: t("New shared workspace") });
  await newWorkspace.waitFor();
  await shot("workspace-menu");
  await newWorkspace.click();
  const creating = page.getByRole("dialog", { name: t("New shared workspace") });
  await creating.getByLabel(t("Workspace name")).fill("Porto 2028");
  await page.evaluate(() => document.activeElement?.blur());
  await shot("new-workspace");
  await page.keyboard.press("Escape");
  await creating.waitFor({ state: "hidden" });

  // Pages: the icon picker.
  await openPage(trip);
  await page
    .getByRole("button", { name: t("Change the icon of {{name}}", { name: tripTitle }) })
    .click();
  await page.getByLabel(t("Emojis")).first().waitFor();
  await shot("icon-picker");
  await page.keyboard.press("Escape");

  // Pages: the width, in the page actions.
  await page.getByRole("button", { name: t("Page actions") }).click();
  const narrow = page.getByRole("menuitemradio", { name: t("Narrow") });
  await narrow.waitFor();
  await frame(page, narrow, page.getByRole("menuitemradio", { name: t("Full width") }));
  await shot("page-width");
  await unframe(page);
  await page.keyboard.press("Escape");

  // Pages: the menu of a page in the tree.
  const tripItem = page.getByRole("treeitem", { name: tripTitle }).first();
  await tripItem.hover();
  await page.getByRole("button", { name: t("Actions on {{name}}", { name: tripTitle }) }).click();
  await page.getByRole("menuitem", { name: t("Rename") }).waitFor();
  await shot("tree-menu");
  await page.keyboard.press("Escape");

  // Pages: two pages selected in the tree, and the bar of the selection.
  const itineraryTitle = fr ? "Itinéraire" : "Itinerary";
  for (const title of ["Budget", itineraryTitle]) {
    await page
      .getByRole("treeitem", { name: title })
      .getByText(title, { exact: true })
      .first()
      .click({ modifiers: ["ControlOrMeta"] });
  }
  const cancelSelection = page.getByRole("button", { name: t("Cancel the selection") });
  await cancelSelection.waitFor();
  await frame(page, cancelSelection.locator(".."));
  await shot("select-pages");
  await unframe(page);
  await cancelSelection.click();

  // Editor: the two buttons on the left of a hovered block.
  await openPage(trip);
  await page.locator(".ProseMirror p").first().hover();
  const handle = page.getByRole("button", {
    name: t("Drag to move the block, click to select it"),
  });
  await handle.waitFor();
  await frame(page, page.getByRole("button", { name: t("Insert a block below") }), handle);
  await shotStill("block-handle");
  await unframe(page);

  // Editor: a right click on a link.
  // On "Itinerary": "Lisbon" now has a template of the same title.
  const itinerary = await data.byTitle(itineraryTitle);
  await ok(
    await data.api.post(`/api/v1/pages/${itinerary}/content`, {
      data: { markdown: "[visitlisboa.com](https://www.visitlisboa.com)" },
    }),
    "link",
  );
  await openPage(itinerary);
  await page
    .locator(".ProseMirror")
    .getByText("visitlisboa.com", { exact: true })
    .click({ button: "right" });
  const linkBar = page.getByRole("toolbar", { name: t("Link") });
  await linkBar.waitFor();
  await frame(page, linkBar);
  await shotStill("link-menu");
  await unframe(page);
  await page.keyboard.press("Escape");

  // Import: the steps of the Notion connection in the import window.
  await switcher.click();
  await page.getByRole("menuitem", { name: t("Import notes…") }).click();
  const importing = page.getByRole("dialog", { name: t("Import notes") });
  await importing.getByText("Notion", { exact: true }).click();
  await page.evaluate(() => document.activeElement?.blur());
  await shot("import-notion");
  await page.keyboard.press("Escape");
  await importing.waitFor({ state: "hidden" });

  // Import: the people of an AFFiNE export to map to members (#26), then cancelled.
  const waitingImport = await ok(
    await data.api.post(
      `/api/v1/workspaces/${data.workspace.id}/imports?source=affine&name=tasks.zip`,
      {
        headers: { "content-type": "application/zip" },
        data: affineWithPeople(fr ? "Tâches" : "Tasks", fr ? "Responsable" : "Owner"),
      },
    ),
    "people import",
  );
  for (let i = 0; ; i++) {
    const state = await ok(
      await data.api.get(`/api/v1/imports/${waitingImport.id}`),
      "people import status",
    );
    if (state.status === "waiting") break;
    if (i > 120) throw new Error(`people import: ${state.status}`);
    await page.waitForTimeout(250);
  }
  await switcher.click();
  await page.getByRole("menuitem", { name: t("Import notes…") }).click();
  const firstPerson = importing.getByLabel(t("Member for {{name}}", { name: "AFFiNE affine-ana" }));
  await firstPerson.waitFor();
  await firstPerson.selectOption({ label: "Ana" });
  await page.evaluate(() => document.activeElement?.blur());
  await shot("import-people");
  await importing.getByRole("button", { name: t("Cancel the import") }).click();
  await importing.getByText("Notion", { exact: true }).waitFor();
  await page.keyboard.press("Escape");
  await importing.waitFor({ state: "hidden" });

  // Import of a CSV file: the columns of the file, with the types they look like.
  await switcher.click();
  await page.getByRole("menuitem", { name: t("Import a CSV file…") }).click();
  const csv = page.getByRole("dialog", { name: t("Import a CSV file") });
  await csv.getByLabel(t("CSV file")).setInputFiles({
    name: lang === "fr" ? "Dépenses.csv" : "Expenses.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(
      lang === "fr"
        ? "Dépense;Catégorie;Montant;Jour;Payée\nTram;Transport;3,20;11.05.2027;Oui\nOcéanarium;Visite;25,00;12.05.2027;Oui\nTrain de Sintra;Transport;4,80;14.05.2027;Non\nPalais de Pena;Visite;14,00;14.05.2027;Non\n"
        : "Expense,Category,Amount,Day,Paid\nTram,Transport,3.20,2027-05-11,Yes\nOceanarium,Visit,25.00,2027-05-12,Yes\nTrain to Sintra,Transport,4.80,2027-05-14,No\nPena Palace,Visit,14.00,2027-05-14,No\n",
    ),
  });
  await csv.getByRole("list").waitFor();
  await page.evaluate(() => document.activeElement?.blur());
  await settle(page);
  await shot("import-csv");
  await page.keyboard.press("Escape");

  // Export: the export items of the page actions, then the export of the workspace.
  await openPage(trip);
  await page.getByRole("button", { name: t("Page actions") }).click();
  await frame(
    page,
    page.getByRole("menuitem", { name: t("Export as Markdown") }),
    page.getByRole("menuitem", { name: /PDF/ }),
  );
  await shot("export-page");
  await unframe(page);
  await page.getByRole("menuitem", { name: t("Export as HTML…") }).click();
  await page.getByLabel(t("With its subpages")).waitFor();
  await page.evaluate(() => document.activeElement?.blur());
  await shot("export-html");
  await page.keyboard.press("Escape");
  await switcher.click();
  await page.getByRole("menuitem", { name: t("Export as Markdown…") }).click();
  await page.getByRole("button", { name: t("Prepare the export") }).waitFor();
  await shot("export-workspace");
  await page.keyboard.press("Escape");

  // Databases: adding a column, then the list, gallery and calendar views.
  await page.goto(`${BASE}/p/${data.databaseId}`);
  await page
    .getByRole("button", { name: t("New row") })
    .first()
    .waitFor();
  await page.getByRole("button", { name: t("Add a column") }).click();
  await page.getByLabel(t("Property name")).fill(fr ? "Quartier" : "Neighbourhood");
  await page.getByRole("radio", { name: t("Text"), exact: true }).click();
  await shot("database-add-column");
  await page.keyboard.press("Escape");
  const firstRow = content.rows[0].title;
  for (const [view, name] of [
    ["List", "database-list"],
    ["Gallery", "database-gallery"],
    ["Calendar", "database-calendar"],
  ]) {
    await page.getByRole("button", { name: t("Add a view") }).click();
    await page.getByRole("menuitem", { name: t(view) }).click();
    if (view === "Calendar") {
      // The rows are in May 2027: months forward until they show.
      const next = page.getByRole("button", { name: t("Next month") });
      await next.waitFor();
      for (let i = 0; i < 36; i++) {
        if (await page.getByText(firstRow, { exact: true }).first().isVisible()) break;
        await next.click();
      }
    }
    await page.getByText(firstRow, { exact: true }).first().waitFor();
    await page.evaluate(() => document.activeElement?.blur());
    await shot(name);
  }

  // Databases: a chart of the rows (#103), grouped by the first column that groups.
  await page.getByRole("button", { name: t("Add a view") }).click();
  await page.getByRole("menuitem", { name: t("Chart") }).click();
  const chart = page.locator("figure").filter({ has: page.locator("svg rect, svg path") });
  await chart.first().waitFor();
  // The sum of the costs, set in the settings of the chart.
  await page.getByLabel(t("Measure"), { exact: true }).selectOption("sum");
  await page.getByLabel(t("Of"), { exact: true }).waitFor();
  await settle(page);
  const charted = await chart.first().locator("table tbody tr").count();
  if (charted === 0) throw new Error("the chart shows no group");
  await page.mouse.move(5, 5);
  await page.evaluate(() => document.activeElement?.blur());
  await shot("database-chart");

  // Databases: the row templates, next to New row (in the table).
  await page.getByText(t("Table"), { exact: true }).first().click();
  await page.getByRole("button", { name: t("Row templates") }).click();
  const rowTemplates = page.getByRole("menu").filter({ hasText: t("New row template") });
  await rowTemplates.waitFor();
  await frame(page, rowTemplates);
  await shot("row-templates");
  await unframe(page);
  await page.keyboard.press("Escape");

  // Databases: a relation to another database, shown on its other side (#416).
  const hoodTitle = fr ? "Quartiers" : "Neighbourhoods";
  const hoodColumn = fr ? "Quartier" : "Neighbourhood";
  await page.getByRole("treeitem", { name: content.folder }).first().hover();
  await page
    .getByRole("button", { name: t("Actions on {{name}}", { name: content.folder }) })
    .click();
  await page.getByRole("menuitem", { name: t("Add a database") }).click();
  const hoodField = page.getByLabel(t("Database title"));
  await hoodField.waitFor();
  await hoodField.fill(hoodTitle);
  await hoodField.press("Enter");
  await page.waitForURL("**/p/**");
  const hoodId = page.url().split("/p/")[1];
  const hoods = {};
  for (const name of ["Alfama", "Baixa", "Belém"]) {
    // The server knows the database once the tree is synced: a few tries.
    let response = await data.api.post(`/api/v1/databases/${hoodId}/rows`, {
      data: { title: name },
    });
    for (let i = 0; i < 30 && response.status() === 404; i++) {
      await page.waitForTimeout(500);
      response = await data.api.post(`/api/v1/databases/${hoodId}/rows`, {
        data: { title: name },
      });
    }
    const row = await ok(response, "neighbourhood");
    hoods[name] = row.id;
  }
  await page.goto(`${BASE}/p/${data.databaseId}`);
  await page.getByRole("button", { name: t("Add a column") }).click();
  await page.getByLabel(t("Property name")).fill(hoodColumn);
  await page.getByRole("radio", { name: t("Relation"), exact: true }).click();
  await page.getByRole("button", { name: t("Create"), exact: true }).click();
  await settle(page);
  const hoodHeader = page.getByRole("button", { name: hoodColumn, exact: true });
  await hoodHeader.click();
  await page.getByRole("menuitem", { name: new RegExp(`^${t("Links to")}`) }).click();
  // By the keyboard: a wide menu leaves the sub-menu little room to the right.
  const hoodTarget = page.getByRole("menuitem", {
    name: t("Rows of {{name}}", { name: hoodTitle }),
  });
  await hoodTarget.focus();
  await page.keyboard.press("Enter");
  await settle(page);
  const links = [
    [content.rows[0].title, [hoods.Alfama, hoods.Baixa]],
    [content.rows[2].title, [hoods.Alfama]],
  ];
  for (const [title, ids] of links) {
    const rowId = await data.byTitle(title);
    await ok(
      await data.api.patch(`/api/v1/databases/${data.databaseId}/rows/${rowId}`, {
        data: { values: { [hoodColumn]: ids } },
      }),
      "relation",
    );
  }
  await page.keyboard.press("Escape");
  await hoodHeader.click();
  const showIt = page.getByRole("menuitem", { name: t("Show in the linked database") });
  await showIt.waitFor();
  await page.waitForFunction(
    (label) =>
      [...document.querySelectorAll("[role=menuitem]")].some(
        (item) => item.textContent?.includes(label) && !item.hasAttribute("data-disabled"),
      ),
    t("Show in the linked database"),
  );
  await frame(page, showIt);
  await saveShotStill(page, out, lang, "relation-reverse-menu");
  await unframe(page);
  await showIt.click();
  await settle(page);
  await page.goto(`${BASE}/p/${hoodId}`);
  await page.getByText(content.rows[0].title, { exact: true }).first().waitFor();
  await page.evaluate(() => document.activeElement?.blur());
  await shot("database-reverse-relation");

  // Databases: a rollup over the reverse relation, the total cost (#417).
  await page.getByRole("button", { name: t("Add a column") }).click();
  await page.getByLabel(t("Property name")).fill(fr ? "Coût total" : "Total cost");
  await page.getByRole("radio", { name: t("Rollup"), exact: true }).click();
  await page.getByRole("button", { name: t("Create"), exact: true }).click();
  const rollupDialog = page.getByRole("dialog");
  await rollupDialog.getByLabel(t("Function")).waitFor();
  await rollupDialog.getByLabel(t("Column")).selectOption({ label: content.columns.cost });
  await rollupDialog.getByLabel(t("Function")).selectOption({ label: t("Sum") });
  await rollupDialog.getByRole("button", { name: t("Save") }).click();
  await rollupDialog.waitFor({ state: "detached" });
  await page.getByText("43", { exact: true }).first().waitFor();
  await page.evaluate(() => document.activeElement?.blur());
  await shot("database-rollup");

  // Linked pages (#98): two pages link to the trip, the panel lists them with their text.
  const itineraryName = fr ? "Itinéraire" : "Itinerary";
  for (const title of [itineraryName, "Budget"]) {
    const id = await data.byTitle(title);
    await ok(
      await data.api.post(`/api/v1/pages/${id}/content`, {
        data: {
          markdown: fr
            ? `Le programme complet est dans [[${tripTitle}]].`
            : `The whole plan is in [[${tripTitle}]].`,
        },
      }),
      "page link",
    );
  }
  await openPage(trip);
  const linksButton = page.getByRole("button", { name: t("Linked pages"), exact: true });
  const linksPanel = page.getByRole("complementary", { name: t("Linked pages") });
  // The server lists the links once it has read the pages: a few tries.
  for (let i = 0; i < 20; i++) {
    await linksButton.click();
    try {
      await linksPanel.getByText(itineraryName, { exact: true }).waitFor({ timeout: 1500 });
      break;
    } catch {
      await linksButton.click();
      await page.waitForTimeout(1000);
    }
  }
  await linksPanel.getByText("Budget", { exact: true }).waitFor();
  await page.mouse.move(640, 700);
  await saveShotStill(page, out, lang, "linked-pages");
  await linksButton.click();

  // Knowledge graph (#105): the whole workspace, once the layout has settled.
  await page.getByRole("button", { name: t("Graph"), exact: true }).click();
  await page
    .getByRole("list", { name: t("Pages of the graph") })
    .getByRole("button", { name: itineraryName, exact: true })
    .waitFor({ state: "attached" });
  await page.waitForTimeout(6000);
  await page.mouse.move(1270, 790);
  await saveShotStill(page, out, lang, "graph");

  // Lesson 8: writing offline; the status at the top of the page. Going offline does not
  // cut an open WebSocket: the sync socket goes through a route, closed once offline.
  let socket = null;
  await page.routeWebSocket(/\/sync(\?|$)/, (ws) => {
    socket = ws;
    ws.connectToServer();
  });
  await openPage(trip);
  await until("routed sync socket", async () => socket);
  await page.getByText(t("Synced"), { exact: true }).first().waitFor({ timeout: 30_000 });
  await page.context().setOffline(true);
  try {
    await socket.close();
    const status = page
      .getByRole("status")
      .filter({ hasText: t("Offline") })
      .first();
    await status.waitFor({ timeout: 30_000 });
    await frame(page, status);
    await shot("offline");
    await unframe(page);
  } finally {
    await page.context().setOffline(false);
  }
  await page.getByText(t("Synced"), { exact: true }).first().waitFor({ timeout: 60_000 });

  // Pages: the trash, with a page moved there (last: the trash shows in the sidebar).
  const old = await ok(
    await data.api.post(`/api/v1/workspaces/${data.workspace.id}/pages`, {
      data: { title: fr ? "Anciennes notes" : "Old notes" },
    }),
    "old page",
  );
  await openPage(old.id);
  await page.getByRole("button", { name: t("Page actions") }).click();
  await page.getByRole("menuitem", { name: t("Move to the trash") }).click();
  await page
    .getByRole("button", { name: new RegExp(`^${t("Trash")}`) })
    .last()
    .click();
  await page.getByRole("button", { name: t("Empty the trash") }).waitFor();
  await shot("trash");

  // Pages: an empty page deleted for good, with Undo (#435); its message is closed after.
  const blank = await ok(
    await data.api.post(`/api/v1/workspaces/${data.workspace.id}/pages`, { data: { title: "" } }),
    "empty page",
  );
  await openPage(blank.id);
  await page.waitForTimeout(1500);
  await page.getByRole("button", { name: t("Page actions") }).click();
  await page.getByRole("menuitem", { name: t("Move to the trash") }).click();
  const erased = page
    .getByRole("status")
    .filter({ has: page.getByRole("button", { name: t("Undo") }) })
    .first();
  await erased.waitFor({ timeout: 30_000 });
  await frame(page, erased);
  await shot("deleted-for-good");
  await unframe(page);
  await erased.getByRole("button", { name: t("Close the message") }).click();
  // Until it is erased: a reload before would leave it in the trash of later scenes.
  await page.waitForTimeout(16_000);

  // Databases: a view of the database at the end of the trip page.
  await openPage(trip);
  const tripEditor = page.locator(".ProseMirror").first();
  await tripEditor.click();
  await page.keyboard.press("ControlOrMeta+End");
  await page.keyboard.press("Enter");
  await page.keyboard.type("/linked-database");
  await settle(page);
  await page.keyboard.press("Enter");
  await page.getByLabel(t("Search a database")).fill(content.database);
  await page
    .getByRole("listbox", { name: t("Databases of the workspace") })
    .getByRole("option", { name: content.database, exact: true })
    .click();
  const embedded = tripEditor.getByRole("button", { name: t("Add a view") });
  await embedded.waitFor();
  await embedded.scrollIntoViewIfNeeded();
  await page.mouse.wheel(0, 200);
  await page.evaluate(() => document.activeElement?.blur());
  await shot("linked-database");

  // Databases: the views of the block (#439), its menu open.
  await tripEditor.getByRole("button", { name: t("Views of the block") }).click();
  const blockMenu = page.getByRole("menu");
  await blockMenu.getByRole("menuitemradio", { name: t("Views of this block") }).waitFor();
  await frame(page, blockMenu);
  await shot("block-views");
  await unframe(page);
  await page.keyboard.press("Escape");

  // Blocks: a page of examples written through the API, then blocks inserted in it with
  // the "/" menu, each shot with the cursor inside it (its toolbar shows).
  const examples = fr
    ? {
        title: "Exemples de blocs",
        callout: "Vérifier qu'ils sont valides au moins jusqu'en juin.",
        code: 'print("Olá, Lisboa")',
        slots: ["Adresses utiles :", "Deux colonnes :", "Des onglets :", "Qui vient :", "Quand :"],
        toggle: "L'hôtel",
        column: "Matin",
        column2: "Après-midi",
        pane: "Le premier jour",
        tabNames: ["Jour 1", "Jour 2"],
      }
    : {
        title: "Block examples",
        callout: "Check that they are valid until at least June.",
        code: 'print("Olá, Lisboa")',
        slots: ["Useful addresses:", "Two columns:", "Tabs:", "Who comes:", "When:"],
        toggle: "The hotel",
        column: "Morning",
        column2: "Afternoon",
        pane: "The first day",
        tabNames: ["Day 1", "Day 2"],
      };
  const markdown = [
    `## ${fr ? "Avant de partir" : "Before leaving"}`,
    "",
    `> [!tip] ${fr ? "Passeports" : "Passports"}`,
    `> ${examples.callout}`,
    "",
    "```python",
    examples.code,
    "```",
    "",
    "$$",
    "\\text{budget} = \\sum_{i=1}^{n} \\text{cost}_i",
    "$$",
    "",
    `## ${fr ? "Sur place" : "There"}`,
    "",
    ...examples.slots.flatMap((slot) => [slot, ""]),
  ].join("\n");
  const blocksPage = await ok(
    await data.api.post(`/api/v1/workspaces/${data.workspace.id}/pages`, {
      data: { title: examples.title, markdown },
    }),
    "blocks page",
  );
  // A Mermaid diagram (#502): its source and the diagram drawn above it.
  const mermaidPage = await ok(
    await data.api.post(`/api/v1/workspaces/${data.workspace.id}/pages`, {
      data: {
        title: fr ? "Itinéraire" : "Itinerary",
        markdown: [
          "```mermaid",
          "flowchart LR",
          fr
            ? "  A[Lisbonne] -->|train| B[Porto]\n  B -->|bus| C[Braga]\n  A -->|avion| D[Funchal]"
            : "  A[Lisbon] -->|train| B[Porto]\n  B -->|bus| C[Braga]\n  A -->|plane| D[Funchal]",
          "```",
        ].join("\n"),
      },
    }),
    "Mermaid page",
  );
  await openPage(mermaidPage.id);
  {
    const diagram = page.locator(".trameo-mermaid-image").first();
    await diagram.waitFor();
    await page
      .locator(".trameo-code")
      .first()
      .click({ position: { x: 40, y: 8 } });
    await page.locator(".trameo-code-body").first().click();
    await settle(page);
    const box = await page.locator(".trameo-code").first().boundingBox();
    const shown = { ...box };
    for (const bar of await page.locator("[role='toolbar']:visible").all()) {
      const b = await bar.boundingBox();
      if (!b) continue;
      const top = Math.min(shown.y, b.y);
      const bottom = Math.max(shown.y + shown.height, b.y + b.height);
      shown.y = top;
      shown.height = bottom - top;
    }
    await page.screenshot({
      path: join(out, "block-mermaid.png"),
      clip: {
        x: Math.max(0, shown.x - 24),
        y: Math.max(0, shown.y - 12),
        width: shown.width + 48,
        height: shown.height + 24,
      },
    });
    console.log(`  ${lang}/images/block-mermaid.png`);
    // The wizard (#503), on the same diagram.
    await page.getByRole("button", { name: t("Diagram wizard") }).click();
    const wizard = page.getByRole("dialog", { name: t("Flowchart") });
    await wizard.locator(".trameo-mermaid-image").waitFor();
    await page.evaluate(() => document.activeElement?.blur());
    await settle(page);
    await page.screenshot({ path: join(out, "diagram-wizard.png") });
    console.log(`  ${lang}/images/diagram-wizard.png`);
    await wizard.getByRole("button", { name: t("Cancel") }).click();
  }

  await openPage(blocksPage.id);
  const blocks = page.locator(".ProseMirror").first();
  // A band of the page around a block and the toolbars beside it, the pointer left where
  // it is (some toolbars show on hover).
  const bandShot = async (name, ...targets) => {
    await settle(page);
    const column = await blocks.boundingBox();
    const boxes = (await Promise.all(targets.map((l) => l.boundingBox()))).filter(Boolean);
    if (boxes.length === 0) throw new Error(`${name}: nothing to show`);
    const near = {
      top: Math.min(...boxes.map((b) => b.y)),
      bottom: Math.max(...boxes.map((b) => b.y + b.height)),
    };
    for (const bar of await page.locator("[role='toolbar']:visible").all()) {
      const b = await bar.boundingBox();
      if (b && b.y + b.height > near.top - 80 && b.y < near.bottom + 80) boxes.push(b);
    }
    const top = Math.max(0, Math.min(...boxes.map((b) => b.y)) - 12);
    const bottom = Math.min(VIEWPORT.height, Math.max(...boxes.map((b) => b.y + b.height)) + 12);
    const left = Math.max(0, Math.min(column.x, ...boxes.map((b) => b.x)) - 48);
    const right = Math.min(
      VIEWPORT.width,
      Math.max(column.x + column.width, ...boxes.map((b) => b.x + b.width)) + 48,
    );
    await page.screenshot({
      path: join(out, `${name}.png`),
      clip: { x: left, y: top, width: right - left, height: bottom - top },
    });
    console.log(`  ${lang}/images/${name}.png`);
  };
  const callout = blocks.getByText(examples.callout);
  await callout.scrollIntoViewIfNeeded();
  await callout.click();
  await blocks.locator(".trameo-callout-icon").first().click();
  const calloutMenu = page.getByRole("dialog", { name: t("Callout settings") });
  await calloutMenu.waitFor();
  await bandShot("block-callout", blocks.locator(".trameo-callout").first(), calloutMenu);
  await page.keyboard.press("Escape");
  const code = blocks.getByText(examples.code);
  await code.click();
  await bandShot("block-code", code);
  const formula = blocks.locator(".katex").first();
  await blocks.locator("h2").nth(1).click();
  await bandShot("block-formula", formula);

  // A table of contents above the first heading.
  await blocks.locator("h2").first().click();
  await page.keyboard.press("Home");
  await page.keyboard.press("Enter");
  await page.keyboard.press("ArrowUp");
  await page.keyboard.type("/toc");
  await settle(page);
  await page.keyboard.press("Enter");
  await settle(page);
  // The cursor off the empty line below, whose hint would show.
  await blocks.locator("h2").first().click();
  await page.mouse.wheel(0, -2000);
  await bandShot("block-toc", blocks.locator(".trameo-toc").first(), blocks.locator("h2").first());

  // After a sentence: a new block from the "/" menu.
  const after = async (slot, command) => {
    await blocks.getByText(slot, { exact: true }).click();
    await page.keyboard.press("End");
    await page.keyboard.press("Enter");
    await page.keyboard.type(command);
    await settle(page);
    await page.keyboard.press("Enter");
    await settle(page);
  };
  const slot = (i) => blocks.getByText(examples.slots[i]).first();
  await after(examples.slots[0], "/toggle");
  await page.keyboard.type(examples.toggle);
  await bandShot("block-toggle", slot(0), blocks.getByText(examples.toggle));
  await after(examples.slots[1], "/columns2");
  await page.keyboard.type(examples.column);
  await blocks.locator(".trameo-column").nth(1).click();
  await page.keyboard.type(examples.column2);
  await bandShot("block-columns", slot(1), blocks.locator(".trameo-columns").first());
  await after(examples.slots[2], "/tabs");
  await page.keyboard.type(examples.pane);
  // Tabs renamed, as the reader would.
  for (const [i, name] of examples.tabNames.entries()) {
    const tab = blocks.getByRole("tab").nth(i);
    await tab.click();
    await settle(page);
    await blocks.getByRole("tab").nth(i).press("F2");
    const field = blocks.getByLabel(t("Tab title"));
    await field.waitFor();
    await field.fill(name);
    await field.press("Enter");
  }
  await blocks.getByRole("tab").first().click();
  await blocks.getByText(examples.pane).click();
  await bandShot("block-tabs", slot(2), blocks.getByText(examples.pane));

  // A mention: the members offered after "@".
  await slot(3).click();
  await page.keyboard.press("End");
  await page.keyboard.type(" @");
  const members = page.getByRole("listbox").last();
  await members.waitFor();
  await bandShot("block-mention", slot(3), members);
  await page.keyboard.press("Escape");

  // A date, then its editor.
  await slot(4).click();
  await page.keyboard.press("End");
  await page.keyboard.type(` @${t("Tomorrow")}`);
  await settle(page);
  await page.keyboard.press("Enter");
  await settle(page);
  const chip = blocks.locator(".trameo-date-chip").first();
  await chip.click();
  const dateEditor = page.getByRole("dialog").last();
  await dateEditor.waitFor();
  await bandShot("block-date", slot(4), dateEditor);
  await page.keyboard.press("Escape");

  // A long table of contents (#637): a framed box that scrolls, expanded on demand, the
  // heading being read highlighted.
  const part = fr ? "Partie" : "Part";
  const step = fr ? "Étape" : "Step";
  const filler = fr
    ? "Quelques lignes pour que la page défile entre les titres."
    : "A few lines so that the page scrolls between the headings.";
  const sections = Array.from({ length: 6 }, (_, i) =>
    [
      `## ${part} ${i + 1}`,
      filler,
      ...[1, 2, 3].map((j) => `### ${step} ${i + 1}.${j}\n\n${filler}\n\n${filler}`),
    ].join("\n\n"),
  );
  const guide = await ok(
    await data.api.post(`/api/v1/workspaces/${data.workspace.id}/pages`, {
      data: {
        title: fr ? "Guide de l'équipe" : "Team handbook",
        markdown: [filler, ...sections].join("\n\n"),
      },
    }),
    "long page",
  );
  await openPage(guide.id);
  const handbook = page.locator(".ProseMirror").first();
  await handbook.getByText(filler).first().click();
  await page.keyboard.press("Home");
  await page.keyboard.press("Enter");
  await page.keyboard.press("ArrowUp");
  await page.keyboard.type("/toc");
  await settle(page);
  await page.keyboard.press("Enter");
  await settle(page);
  const toc = handbook.locator(".trameo-toc").first();
  const headings = toc.getByRole("region", { name: t("Headings") });
  const toggle = toc.getByRole("button", { name: t("Show all") });
  await toggle.waitFor();
  const sizes = await headings.evaluate((el) => [el.scrollHeight, el.clientHeight]);
  if (!(sizes[0] > sizes[1])) throw new Error("the long table of contents does not scroll");
  // Scrolling the list leaves the page where it is.
  const scrolledBefore = await page.evaluate(() =>
    [...document.querySelectorAll("*")].map((el) => el.scrollTop).reduce((a, b) => a + b, 0),
  );
  await headings.hover();
  await page.mouse.wheel(0, 120);
  await settle(page);
  const listMoved = await headings.evaluate((el) => el.scrollTop);
  const scrolledAfter = await page.evaluate(() =>
    [...document.querySelectorAll("*")].map((el) => el.scrollTop).reduce((a, b) => a + b, 0),
  );
  if (listMoved <= 0 || scrolledAfter - scrolledBefore !== listMoved) {
    throw new Error("scrolling the table of contents moved the page");
  }
  // Reading further down: the entry of the current heading is highlighted and in view.
  await handbook.getByRole("heading", { name: `${part} 4` }).scrollIntoViewIfNeeded();
  await handbook.getByRole("heading", { name: `${part} 4` }).evaluate((el) => {
    let box = el.parentElement;
    while (box && box.scrollHeight <= box.clientHeight) box = box.parentElement;
    if (box) box.scrollTop += el.getBoundingClientRect().top - 120;
  });
  await settle(page);
  const currentEntry = toc.locator('a[aria-current="location"]');
  await currentEntry.waitFor();
  const currentText = (await currentEntry.textContent()) ?? "";
  if (!currentText.startsWith(`${part} 4`) && !currentText.startsWith(`${step} 3.3`)) {
    throw new Error(`the current heading is not highlighted: ${currentText}`);
  }
  const inView = await currentEntry.evaluate((a) => {
    const box = a.closest("section").getBoundingClientRect();
    const r = a.getBoundingClientRect();
    return r.top >= box.top - 1 && r.bottom <= box.bottom + 1;
  });
  if (!inView) throw new Error("the current entry is outside the box");
  // Back at the top for the shot.
  await toc.evaluate((el) => el.scrollIntoView({ block: "start" }));
  await page.mouse.move(5, 5);
  await settle(page);
  await bandShot("block-toc-long", toc);
  await toggle.click();
  const less = toc.getByRole("button", { name: t("Show less") });
  if ((await less.getAttribute("aria-expanded")) !== "true") {
    throw new Error("the expanded table of contents does not say so");
  }
  const open = await headings.evaluate((el) => el.scrollHeight <= el.clientHeight + 1);
  if (!open) throw new Error("the expanded table of contents still scrolls");
  await less.click();
  await toggle.waitFor();

  // A table, with the cursor in a cell.
  await openPage(await data.byTitle("Budget"));
  await page.locator(".ProseMirror td").first().click();
  await settle(page);
  await saveShotStill(page, out, lang, "block-table");

  // A Chart block (#103) in a dashboard page: the database chosen, a chart of its own.
  const dashboard = await ok(
    await data.api.post(`/api/v1/workspaces/${data.workspace.id}/pages`, {
      data: { title: fr ? "Tableau de bord" : "Dashboard", markdown: "" },
    }),
    "dashboard",
  );
  await openPage(dashboard.id);
  await page.locator(".ProseMirror").first().click();
  await page.keyboard.type("/chart");
  await settle(page);
  await page.keyboard.press("Enter");
  await page.getByLabel(t("Search a database")).fill(content.database);
  await page
    .getByRole("listbox", { name: t("Databases of the workspace") })
    .getByRole("option", { name: content.database, exact: true })
    .click();
  await page
    .locator(".ProseMirror figure")
    .filter({ has: page.locator("svg rect, svg path") })
    .first()
    .waitFor();

  // Lists of pages (#93): the child pages of the trip, then the open tasks.
  const listsPage = await ok(
    await data.api.post(`/api/v1/workspaces/${data.workspace.id}/pages`, {
      data: { title: fr ? "Suivi du voyage" : "Trip overview", markdown: "" },
    }),
    "lists page",
  );
  await openPage(listsPage.id);
  await page.locator(".ProseMirror").first().click();
  await page.keyboard.type("/subpages");
  await settle(page);
  await page.keyboard.press("Enter");
  const childList = page.locator(".trameo-page-list").first();
  await childList.getByText(t("No page.")).waitFor();
  await childList.getByRole("button", { name: t("Settings of the list") }).click();
  const tripName = fr ? "Voyage à Lisbonne" : "Trip to Lisbon";
  await page.getByLabel(t("Search a page or a folder")).fill(tripName);
  await page
    .locator("[data-radix-popper-content-wrapper]")
    .getByRole("button", { name: new RegExp(`^${tripName}`) })
    .first()
    .click();
  await page.keyboard.press("Escape");
  await childList.getByRole("link", { name: "Budget" }).waitFor();
  const listTitle = await childList.locator("header").textContent();
  if (!listTitle?.includes(tripName)) throw new Error(`the list is not titled: ${listTitle}`);
  await page.locator(".ProseMirror > p").last().click();
  await page.keyboard.type("/open-tasks");
  await settle(page);
  await page.keyboard.press("Enter");
  const taskList = page.locator(".trameo-page-list").nth(1);
  const hotel = fr ? "Trouver un hôtel près de la Baixa" : "Find a hotel near Baixa";
  await taskList.getByText(hotel).waitFor({ timeout: 30_000 });
  if (await taskList.getByText(fr ? "Réserver les vols" : "Book the flights").count()) {
    throw new Error("a checked task is listed");
  }
  await page.mouse.move(5, 5);
  await bandShot("block-page-lists", childList, taskList);
}

/** An AFFiNE snapshot export whose database names two AFFiNE accounts (#26). */
function affineWithPeople(title, column) {
  let next = 0;
  const text = (value) => ({ "$blocksuite:internal:text$": true, delta: [{ insert: value }] });
  const block = (flavour, children = [], props = {}) => ({
    type: "block",
    id: `blk${next++}`,
    flavour,
    version: 1,
    props,
    children,
  });
  const rows = ["Plan", "Budget", "Tickets"].map((name) =>
    block("affine:paragraph", [], { type: "text", text: text(name) }),
  );
  const database = block("affine:database", rows, {
    title: text(title),
    columns: [{ id: "c1", name: column, type: "member", data: {} }],
    cells: {
      [rows[0].id]: { c1: { value: ["affine-ana"] } },
      [rows[1].id]: { c1: { value: ["affine-ana", "affine-tom"] } },
      [rows[2].id]: { c1: { value: ["affine-ana"] } },
    },
    views: [{ id: "v", name: "Table", mode: "table", columns: [] }],
  });
  const doc = {
    type: "page",
    meta: { id: "D", title, createDate: 1, tags: [] },
    blocks: block("affine:page", [block("affine:note", [database])], { title: text(title) }),
  };
  return zip({ [`${title}-D.snapshot.json`]: JSON.stringify(doc) });
}

/** A screenshot with the pointer left where it is (a toolbar that shows on hover stays). */
async function saveShotStill(page, out, lang, name) {
  await settle(page);
  await page.screenshot({ path: join(out, `${name}.png`) });
  console.log(`  ${lang}/images/${name}.png`);
}

async function saveShot(page, out, lang, name) {
  await page.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
  await settle(page);
  await page.screenshot({ path: join(out, `${name}.png`) });
  console.log(`  ${lang}/images/${name}.png`);
}

// Other accounts, for the administration screenshot: one administrator, one disabled.
async function addAccounts(browser, api) {
  const people = [
    { name: "Bruno Costa", email: "bruno@example.com", update: { is_admin: true } },
    { name: "Carla Mendes", email: "carla@example.com", update: { disabled: true } },
  ];
  for (const person of people) {
    const invitation = await ok(
      await api.post("/api/v1/invitations", { data: { email: person.email } }),
      "invitation",
    );
    const guest = await browser.newContext({ baseURL: BASE });
    const user = await ok(
      await guest.request.post(`/api/v1/invitations/token/${invitation.token}/accept`, {
        data: { name: person.name, password: "docs-screenshots-46" },
      }),
      "accept",
    );
    await guest.close();
    await ok(await api.patch(`/api/v1/users/${user.id}`, { data: person.update }), "account");
  }
}

// --- Main -------------------------------------------------------------------------

async function main() {
  const browser = await chromium.launch();
  const context = await browser.newContext({
    baseURL: BASE,
    viewport: VIEWPORT,
    deviceScaleFactor: 1,
    colorScheme: "light",
    reducedMotion: "reduce",
    timezoneId: "Europe/Lisbon",
  });
  const api = context.request;
  if (SETUP_CODE) {
    await ok(
      await api.post("/api/v1/auth/setup", {
        data: {
          setup_code: SETUP_CODE,
          email: "ana@example.com",
          name: "Ana",
          password: "docs-screenshots-46",
        },
      }),
      "setup",
    );
  } else {
    await ok(
      await api.post("/api/v1/auth/login", {
        data: { email: "ana@example.com", password: "docs-screenshots-46" },
      }),
      "login",
    );
  }
  const page = await context.newPage();
  try {
    if (SETUP_CODE) await addAccounts(browser, api);
    for (const lang of LANGUAGES) {
      console.log(lang);
      const t = translator(lang);
      const data = await prepare(api, lang, t, page);
      await shoot(page, lang, t, { ...data, browser });
    }
  } catch (error) {
    await page.screenshot({ path: join(ROOT, "scripts/docs-screenshots/failure.png") });
    throw error;
  } finally {
    await browser.close();
  }
}

await main();

/**
 * Presence (#88): Bruno, editor since the history scene, selects a passage of the trip;
 * Ana sees his avatar in the header and his selection with his name.
 */
async function presenceScene(lang, t, data, out, page) {
  const tripTitle = lang === "fr" ? "Voyage à Lisbonne" : "Trip to Lisbon";
  const renamed = lang === "fr" ? "Voyage à Lisbonne et Porto" : "Trip to Lisbon and Porto";
  const trip = (await data.byTitle(tripTitle)) ?? (await data.byTitle(renamed));
  const context = await data.browser.newContext({
    baseURL: BASE,
    viewport: VIEWPORT,
    deviceScaleFactor: 1,
    colorScheme: "light",
    reducedMotion: "reduce",
    timezoneId: "Europe/Lisbon",
  });
  try {
    // Ana leaves the trip, which the history scene left open: her cursor may sit in the
    // passage Bruno selects (#452). It stays shown a while after she left.
    await page.goto(`${BASE}/`);
    await ok(
      await context.request.post("/api/v1/auth/login", {
        data: { email: "bruno@example.com", password: "docs-screenshots-46" },
      }),
      "login",
    );
    const bruno = await context.newPage();
    await bruno.goto(`${BASE}/`);
    const session = await ok(await context.request.get("/api/v1/auth/session"), "session");
    await bruno.evaluate(
      ([key, id]) => localStorage.setItem(key, JSON.stringify(id)),
      [`trameo.workspace.${session.user.id}`, data.workspace.id],
    );
    await bruno.goto(`${BASE}/p/${trip}`);
    // The first words of the trip: the history scene put back an earlier version of it.
    const intro = bruno.locator(".ProseMirror").first().locator(":scope > p").first();
    // A first device of the account sometimes opens the page before its content arrives:
    // once more after a reload.
    await intro.waitFor({ timeout: 30_000 }).catch(async () => {
      await bruno.reload();
      await intro.waitFor({ timeout: 60_000 });
    });
    await intro.click();
    // Its text without the cursors of other people on the page, Ana's among them (#452).
    const text = await intro.evaluate((node) => {
      const copy = node.cloneNode(true);
      for (const cursor of copy.querySelectorAll(".trameo-remote-cursor")) cursor.remove();
      return copy.textContent ?? "";
    });
    const words = text.split(" ").slice(0, 4).join(" ");
    // Bruno's selection, once his editor holds it (#452): the editor reads the selection
    // of the document when it changes, and shares it from there.
    const select = async () => {
      await selectText(bruno, words);
      await bruno.waitForFunction(
        (wanted) => {
          const selection = window.getSelection();
          if (!selection?.rangeCount) return false;
          const copy = selection.getRangeAt(0).cloneContents();
          for (const cursor of copy.querySelectorAll(".trameo-remote-cursor")) cursor.remove();
          return copy.textContent === wanted;
        },
        words,
        { timeout: 10_000 },
      );
    };
    await select();

    await page.goto(`${BASE}/p/${trip}`);
    await page.locator(".ProseMirror").first().waitFor();
    await page
      .getByRole("img", { name: t("Also on this page: {{names}}", { names: "Bruno Costa" }) })
      .waitFor({ timeout: 30_000 });
    // What the shot shows: Bruno's name on his cursor and his selection. His presence may
    // reach Ana before his selection: if it does not come, he selects the passage again.
    const cursor = page
      .locator(".trameo-remote-cursor-label")
      .filter({ hasText: "Bruno Costa" })
      .first();
    const shown = async (timeout) => {
      await cursor.waitFor({ timeout });
      await page.locator(".trameo-remote-selection").first().waitFor({ timeout });
    };
    await shown(15_000).catch(async () => {
      await bruno.locator(".ProseMirror").first().click();
      await select();
      await shown(45_000);
    });
    await cursor.evaluate((label) => label.scrollIntoView({ block: "center" }));
    await saveShot(page, out, lang, "presence");
  } catch (error) {
    // Ana's page is saved by `main`; Bruno's side too, to tell which one was late.
    const bruno = context.pages()[0];
    await bruno
      ?.screenshot({ path: join(ROOT, "scripts/docs-screenshots/failure-bruno.png") })
      .catch(() => {});
    throw error;
  } finally {
    await context.close();
  }
}

async function phoneScene(lang, t, data, out) {
  const tripTitle = lang === "fr" ? "Voyage à Lisbonne" : "Trip to Lisbon";
  const renamed = lang === "fr" ? "Voyage à Lisbonne et Porto" : "Trip to Lisbon and Porto";
  const trip = (await data.byTitle(tripTitle)) ?? (await data.byTitle(renamed));
  const context = await data.browser.newContext({
    baseURL: BASE,
    viewport: { width: 390, height: 844 },
    deviceScaleFactor: 2,
    isMobile: true,
    hasTouch: true,
    colorScheme: "light",
    reducedMotion: "reduce",
    timezoneId: "Europe/Lisbon",
    userAgent: PHONE_AGENT,
  });
  try {
    await ok(
      await context.request.post("/api/v1/auth/login", {
        data: { email: "ana@example.com", password: "docs-screenshots-46" },
      }),
      "login",
    );
    const phone = await context.newPage();
    await phone.goto(`${BASE}/`);
    await phone.evaluate(
      ([key, value]) => localStorage.setItem(key, JSON.stringify(value)),
      [`trameo.workspace.${data.userId}`, data.workspace.id],
    );
    await phone.goto(`${BASE}/p/${trip}`);
    await phone.locator(".ProseMirror").first().waitFor({ timeout: 60_000 });

    // The formatting bar of a word selected by touch, at the bottom of the screen (#1042).
    const paragraph = phone.locator(".ProseMirror p").first();
    const word = (await paragraph.textContent()).split(/[\s,.]+/).find((w) => w.length > 4);
    await paragraph.evaluate((p) => {
      p.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, pointerType: "touch" }));
      p.closest(".ProseMirror").focus({ preventScroll: true });
    });
    // The editor restores its own selection just after the focus.
    await phone.waitForTimeout(100);
    await selectText(phone, word);
    await phone.locator(".trameo-bubble[data-docked]").waitFor();
    await settle(phone);
    await phone.screenshot({ path: join(out, "formatting-toolbar-phone.png") });
    console.log(`  ${lang}/images/formatting-toolbar-phone.png`);
    await phone.evaluate(() => {
      getSelection().collapseToEnd();
      document.activeElement?.blur();
    });

    await phone
      .getByRole("button", { name: t("Expand the sidebar") })
      .first()
      .click();
    await phone.getByRole("navigation", { name: t("Main navigation") }).waitFor();
    await settle(phone);
    await phone.screenshot({ path: join(out, "phone.png") });
    console.log(`  ${lang}/images/phone.png`);
  } finally {
    await context.close();
  }
}

async function desktopConnectScene(lang, t, data, out) {
  const context = await data.browser.newContext({
    baseURL: BASE,
    viewport: VIEWPORT,
    deviceScaleFactor: 1,
    colorScheme: "light",
    reducedMotion: "reduce",
    locale: LOCALES[lang],
  });
  try {
    await context.addInitScript(() => {
      window.__TRAMEO_NATIVE__ = { platform: "windows" };
    });
    await context.route("**/native/state", (route) => route.fulfill({ json: { server: null } }));
    const own = await context.newPage();
    await own.goto(BASE);
    await own.getByLabel(t("Server address")).fill("notes.example.org");
    await own.getByLabel(t("Email address")).fill("ana@example.com");
    await saveShot(own, out, lang, "desktop-connect");
  } finally {
    await context.close();
  }
}

// The Android application at its first launch: connecting to a server (#415).
async function phoneConnectScene(lang, t, data, out) {
  const context = await data.browser.newContext({
    baseURL: BASE,
    viewport: { width: 390, height: 844 },
    deviceScaleFactor: 2,
    isMobile: true,
    hasTouch: true,
    colorScheme: "light",
    reducedMotion: "reduce",
    locale: LOCALES[lang],
    userAgent: PHONE_AGENT,
  });
  try {
    await context.addInitScript(() => {
      window.__TRAMEO_NATIVE__ = { platform: "android" };
    });
    await context.route("**/native/state", (route) => route.fulfill({ json: { server: null } }));
    const phone = await context.newPage();
    await phone.goto(BASE);
    await phone.getByLabel(t("Server address")).fill("notes.example.org");
    await phone.getByLabel(t("Email address")).fill("ana@example.com");
    await phone.evaluate(() => document.activeElement?.blur());
    // The opening animation of a first launch is over.
    await phone.waitForTimeout(1500);
    await settle(phone);
    await phone.screenshot({ path: join(out, "phone-connect.png") });
    console.log(`  ${lang}/images/phone-connect.png`);
  } finally {
    await context.close();
  }
}

// In the application, the administration points to the browser (#352).
async function desktopBrowserOnlyScene(lang, t, data, out) {
  const context = await data.browser.newContext({
    baseURL: BASE,
    viewport: VIEWPORT,
    deviceScaleFactor: 1,
    colorScheme: "light",
    reducedMotion: "reduce",
    locale: LOCALES[lang],
  });
  try {
    await context.addInitScript(() => {
      window.__TRAMEO_NATIVE__ = { platform: "windows" };
    });
    await context.route("**/native/state", (route) =>
      route.fulfill({ json: { server: "https://notes.example.org" } }),
    );
    await ok(
      await context.request.post("/api/v1/auth/login", {
        data: { email: "ana@example.com", password: "docs-screenshots-46" },
      }),
      "login",
    );
    const own = await context.newPage();
    await own.goto(BASE);
    await own.getByRole("button", { name: t("Account: {{name}}", { name: "Ana" }) }).click();
    await own.getByRole("menuitem", { name: t("Administration") }).click();
    await own.getByRole("link", { name: t("Open in the browser") }).waitFor();
    await saveShot(own, out, lang, "desktop-browser-only");
  } finally {
    await context.close();
  }
}

// The application warns when its server runs another version (#353), with a link to the
// matching download (#928): on Windows, and on Android for an older server.
async function versionWarningScene(lang, data, out, platform) {
  const phone = platform === "android";
  const context = await data.browser.newContext({
    baseURL: BASE,
    viewport: phone ? { width: 390, height: 844 } : VIEWPORT,
    deviceScaleFactor: phone ? 2 : 1,
    ...(phone && { isMobile: true, hasTouch: true, userAgent: PHONE_AGENT }),
    colorScheme: "light",
    reducedMotion: "reduce",
    locale: LOCALES[lang],
  });
  try {
    await context.addInitScript((name) => {
      window.__TRAMEO_NATIVE__ = { platform: name, version: "0.5.0" };
    }, platform);
    await context.route("**/native/state", (route) =>
      route.fulfill({ json: { server: "https://notes.example.org" } }),
    );
    // The server of the screenshots, as if it ran an older version.
    await context.route("**/api/v1/instance", async (route) => {
      const response = await route.fetch();
      const json = await response.json();
      await route.fulfill({ response, json: json.version ? { ...json, version: "0.4.3" } : json });
    });
    await ok(
      await context.request.post("/api/v1/auth/login", {
        data: { email: "ana@example.com", password: "docs-screenshots-46" },
      }),
      "login",
    );
    const own = await context.newPage();
    await own.goto(BASE);
    await own.getByRole("alert").filter({ hasText: "0.5.0" }).getByRole("link").waitFor();
    await saveShot(own, out, lang, phone ? "phone-version-warning" : "desktop-version-warning");
  } finally {
    await context.close();
  }
}

// The modules of the server changed since the page loaded them (#355).
async function modulesChangedScene(lang, t, data, out) {
  const context = await data.browser.newContext({
    baseURL: BASE,
    viewport: VIEWPORT,
    deviceScaleFactor: 1,
    colorScheme: "light",
    reducedMotion: "reduce",
    locale: LOCALES[lang],
  });
  try {
    // The page starts with no module; the server lists one when asked again.
    let reads = 0;
    await context.route("**/api/v1/modules", async (route) => {
      reads += 1;
      if (reads === 1) {
        await route.fulfill({ json: { safe_mode: false, modules: [] } });
        return;
      }
      const response = await route.fetch();
      const json = await response.json();
      const modules = json.modules?.length
        ? json.modules
        : [
            {
              id: "progress",
              version: "1.0.0",
              sha256: "0".repeat(64),
              url: "/api/v1/modules/files/progress/0/index.js",
              styles: [],
              workspace_ids: [],
            },
          ];
      await route.fulfill({ response, json: { ...json, modules } });
    });
    await ok(
      await context.request.post("/api/v1/auth/login", {
        data: { email: "ana@example.com", password: "docs-screenshots-46" },
      }),
      "login",
    );
    const own = await context.newPage();
    await own.goto(BASE);
    await own.getByRole("button", { name: t("Reload") }).waitFor();
    await saveShot(own, out, lang, "modules-changed");
  } finally {
    await context.close();
  }
}

// The options of a select (#392): by name, with the pages that use them, one being edited.
async function selectOptionsScene(lang, t, data, out, page) {
  const { columns, rows } = data.content;
  await page.goto(`${BASE}/p/${data.databaseId}`);
  // The table view, left open by the formula scene.
  await page.getByRole("tab", { name: t("Table"), selected: true }).waitFor();
  const status = rows[1].status;
  await page
    .getByRole("button", {
      name: t("{{name}}: {{value}}", { name: columns.status, value: status }),
    })
    .first()
    .click();
  await page.getByRole("menuitemcheckbox", { name: status }).first().waitFor();
  await page.getByRole("button", { name: t("Edit {{name}}", { name: rows[3].status }) }).click();
  await page.getByLabel(t("Name of the option")).waitFor();
  await settle(page);
  await page.screenshot({ path: join(out, "select-options.png") });
  console.log(`  ${lang}/images/select-options.png`);
  await page.keyboard.press("Escape");
}

// The order in which pages show their properties (#395): one dragged by its handle. It is
// put back where it was, so the next screenshots keep their order.
async function propertyOrderScene(lang, t, _data, out, page) {
  await page.goto(`${BASE}/properties`);
  await page.getByRole("button", { name: t("page order") }).click();
  const rows = page.locator("[data-property-id]");
  await until("properties", async () => (await rows.count()) >= 3);
  const handle = await rows.nth(2).getByRole("button").first().boundingBox();
  const first = await rows.first().boundingBox();
  if (!handle || !first) throw new Error("properties not shown");
  const from = { x: handle.x + handle.width / 2, y: handle.y + handle.height / 2 };
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(from.x, first.y + 6, { steps: 8 });
  await settle(page);
  await page.screenshot({ path: join(out, "properties-order.png") });
  console.log(`  ${lang}/images/properties-order.png`);
  await page.mouse.move(from.x, from.y, { steps: 8 });
  await page.mouse.up();
}

// The order of the properties in one page (#396): the last one dragged by its handle to the
// top, then put back.
async function pagePropertyOrderScene(lang, t, out, page) {
  const rows = page.getByRole("region", { name: t("Properties") }).locator("[data-property-id]");
  const last = rows.last();
  await last.hover();
  const handle = await last.getByRole("button").first().boundingBox();
  const first = await rows.first().boundingBox();
  if (!handle || !first) throw new Error("properties not shown");
  const from = { x: handle.x + handle.width / 2, y: handle.y + handle.height / 2 };
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(from.x, first.y + 6, { steps: 8 });
  await settle(page);
  await page.screenshot({ path: join(out, "properties-page-order.png") });
  console.log(`  ${lang}/images/properties-page-order.png`);
  await page.mouse.move(from.x, from.y, { steps: 8 });
  await page.mouse.up();
}

// A relation property (#318): the city page linked to the trip, its picker open.
async function relationScene(lang, t, data, out, page) {
  const name = lang === "fr" ? "Voyage" : "Trip";
  const tripTitle = lang === "fr" ? "Voyage à Lisbonne" : "Trip to Lisbon";
  const city = await data.byTitle(lang === "fr" ? "Lisbonne" : "Lisbon");
  await page.goto(`${BASE}/p/${city}`);
  const region = page.getByRole("region", { name: t("Properties") });
  await region.waitFor();
  await page.getByRole("button", { name: t("Add a property") }).click();
  await page.getByLabel(t("Property name")).fill(name);
  await page.getByRole("radio", { name: t("Relation"), exact: true }).click();
  await page.getByRole("button", { name: t("Create"), exact: true }).click();
  await region
    .getByRole("button", { name: t("{{name}}: {{value}}", { name, value: t("empty") }) })
    .click();
  await page.getByLabel(t("Search a page"), { exact: true }).fill(tripTitle.slice(0, 6));
  await page.getByRole("menuitemcheckbox", { name: tripTitle }).click();
  await page.getByRole("menuitemcheckbox", { name: tripTitle, checked: true }).waitFor();
  await settle(page);
  await page.screenshot({ path: join(out, "relation-property.png") });
  console.log(`  ${lang}/images/relation-property.png`);
  await page.keyboard.press("Escape");
}

/** Rows offered in links (#1010), with a filter, removed after. */
async function rowsOfferedScene(lang, t, data, out, page) {
  const { rows, columns } = data.content;
  const costs = rows.map((row) => row.cost ?? 0).sort((a, b) => a - b);
  const limit = costs[Math.floor(costs.length / 2)];
  await page.goto(`${BASE}/p/${data.databaseId}`);
  await page.getByRole("button", { name: t("Database actions") }).click();
  await page.getByRole("menuitem", { name: t("Rows offered in links…") }).click();
  const dialog = page.getByRole("dialog", { name: t("Rows offered in links") });
  await dialog.getByRole("button", { name: t("Add a filter") }).click();
  await dialog.getByLabel(t("Filtered column")).selectOption({ label: columns.cost });
  await dialog.getByLabel(t("Condition")).selectOption("gte");
  await dialog.getByLabel(t("Value"), { exact: true }).fill(String(limit));
  const offered = costs.filter((cost) => cost >= limit).length;
  await dialog
    .getByRole("status")
    .filter({
      hasText: t("Rows offered: {{offered}} of {{total}}", { offered, total: rows.length }),
    })
    .waitFor();
  await settle(page);
  await page.screenshot({ path: join(out, "rows-offered-in-links.png") });
  console.log(`  ${lang}/images/rows-offered-in-links.png`);
  await dialog.getByRole("button", { name: t("Remove the filter") }).click();
  await page.keyboard.press("Escape");
}

/** The filter of the rows a relation offers (#1011), on a property removed after. */
async function relationFilterScene(lang, t, data, out, page) {
  const { columns, database, rows } = data.content;
  const name = lang === "fr" ? "Activité" : "Activity";
  const city = await data.byTitle(lang === "fr" ? "Lisbonne" : "Lisbon");
  await page.goto(`${BASE}/p/${city}`);
  const region = page.getByRole("region", { name: t("Properties") });
  await region.waitFor();
  await page.getByRole("button", { name: t("Add a property") }).click();
  const create = page.getByLabel(t("Property name"));
  await create.fill(name);
  await page.getByRole("radio", { name: t("Relation"), exact: true }).click();
  await page.getByRole("button", { name: t("Create"), exact: true }).click();
  const menu = () => region.getByRole("button", { name, exact: true }).click();
  await menu();
  await page.getByRole("menuitem", { name: t("Links to") }).click();
  await page.getByRole("menuitem", { name: t("Rows of {{name}}", { name: database }) }).click();
  await menu();
  await page.getByRole("menuitem", { name: t("Filter the rows offered…") }).click();
  const dialog = page.getByRole("dialog", { name: t("Filter the rows offered") });
  await dialog.getByRole("button", { name: t("Add a filter") }).click();
  await dialog.getByLabel(t("Filtered column")).selectOption({ label: columns.cost });
  await dialog.getByLabel(t("Condition")).selectOption("lt");
  await dialog.getByLabel(t("Value"), { exact: true }).fill("20");
  const offered = rows.filter((row) => row.cost < 20).length;
  await dialog
    .getByRole("status")
    .filter({
      hasText: t("Rows offered: {{offered}} of {{total}}", { offered, total: rows.length }),
    })
    .waitFor();
  await settle(page);
  await page.screenshot({ path: join(out, "relation-filter.png") });
  console.log(`  ${lang}/images/relation-filter.png`);
  await page.keyboard.press("Escape");
  await dialog.waitFor({ state: "detached" });
  await menu();
  await page.getByRole("menuitem", { name: t("Delete the property…") }).click();
  await page.getByRole("button", { name: t("Delete from all pages") }).click();
}

async function formulaScene(lang, t, data, out, page) {
  const name = lang === "fr" ? "Par personne" : "Per person";
  await page.goto(`${BASE}/p/${data.databaseId}`);
  // The record view is the one left open by the database scene.
  await page.getByRole("tab", { name: t("Table") }).click();
  await page.getByRole("button", { name: t("Add a column") }).click();
  await page.getByLabel(t("Property name")).fill(name);
  await page.getByRole("radio", { name: t("Formula"), exact: true }).click();
  await page.getByRole("button", { name: t("Create"), exact: true }).click();
  const header = page.locator("thead th[data-column]").filter({ hasText: name });
  await header.waitFor();
  await header.getByRole("button").first().click();
  await page.getByRole("menuitem", { name: t("Edit the formula…") }).click();
  const field = page.getByLabel(t("Formula"), { exact: true });
  await field.fill(`round(prop("${data.content.columns.cost}") / 2, 2)`);
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("status").filter({ hasText: /^$/ }).waitFor();
  await settle(page);
  await dialog.screenshot({ path: join(out, "formula.png") });
  console.log(`  ${lang}/images/formula.png`);
  await dialog.getByRole("button", { name: t("Save") }).click();
  await dialog.waitFor({ state: "detached" });
  const half = new Intl.NumberFormat(lang).format(data.content.rows[0].cost / 2);
  await page.locator("tbody td").filter({ hasText: half }).first().waitFor();
  // Adding the column scrolled the table to its end: back to the Name column.
  await page
    .locator("table")
    .first()
    .evaluate((table) => {
      for (let node = table.parentElement; node; node = node.parentElement) node.scrollLeft = 0;
    });
  // Wider, for the Name column and the formula to show together.
  await page.setViewportSize({ width: 1500, height: VIEWPORT.height });
  await saveShot(page, out, lang, "database-formula");
  await page.setViewportSize(VIEWPORT);
}

/** The reference module's package, built by run.sh (#108). */
function progressPackage() {
  return readFileSync(join(ROOT, "extensions/progress/progress-0.1.0.zip"));
}

/**
 * Checking a module before installing it (#108): the reference module's package, shown
 * with the security warning. Not installed: that would restart the server.
 */
async function modulesScene(lang, t, data, out, page) {
  await page.goto(`${BASE}/`);
  await page.getByRole("button", { name: t("Account: {{name}}", { name: "Ana" }) }).click();
  await page.getByRole("menuitem", { name: t("Administration") }).click();
  const admin = page.getByRole("dialog", { name: t("Administration") });
  await admin.getByRole("tab", { name: t("Modules") }).click();
  await admin.locator('input[type="file"]').setInputFiles({
    name: "progress-0.1.0.zip",
    mimeType: "application/zip",
    buffer: progressPackage(),
  });
  const review = admin.getByRole("form", { name: t("Review the module") });
  await review.waitFor({ timeout: 60_000 });
  await review.evaluate((form) => form.scrollIntoView({ block: "start" }));
  await page.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
  await settle(page);
  await review.screenshot({ path: join(out, "admin-modules.png") });
  console.log(`  ${lang}/images/admin-modules.png`);
  await review.getByRole("button", { name: t("Cancel") }).click();
  await page.keyboard.press("Escape");
  void data;
}

/**
 * Template content of rows (#347): a row template of the activities written with
 * variables, shown in every row; the row "Oceanarium" with its rendered block.
 */
async function rowTemplateScene(lang, t, data, out, page) {
  const fr = lang === "fr";
  const { status, day, cost } = data.content.columns;
  const title = fr ? "Fiche d'activité" : "Activity sheet";
  const lines = fr
    ? [
        `## Fiche : {{Name}}`,
        `Statut : {{prop:${status}}}`,
        `Jour : {{prop:${day}}}`,
        `Budget : {{prop:${cost}}} €`,
      ]
    : [
        `## Sheet: {{Name}}`,
        `Status: {{prop:${status}}}`,
        `Day: {{prop:${day}}}`,
        `Budget: €{{prop:${cost}}}`,
      ];
  await page.goto(`${BASE}/p/${data.databaseId}`);
  const menu = page.getByRole("button", { name: t("Row templates") });
  await menu.click();
  await page.getByRole("menuitem", { name: t("New row template") }).click();
  const titleField = page.getByLabel(t("Page title"));
  await titleField.waitFor();
  await titleField.fill(title);
  const editor = page.locator(".ProseMirror").first();
  await editor.click();
  for (const line of lines) {
    await page.keyboard.type(line);
    await page.keyboard.press("Enter");
  }
  await settle(page);

  await page.goto(`${BASE}/p/${data.databaseId}`);
  await menu.click();
  // The second list of templates: the one shown in the rows.
  await page.getByRole("menuitemradio", { name: title }).nth(1).click();
  await menu.click();
  await page.getByRole("menuitem", { name: t("Add the block to all rows") }).click();
  await settle(page);

  const row = await data.byTitle(fr ? "Océanarium" : "Oceanarium");
  await page.goto(`${BASE}/p/${row}`);
  const block = page.locator(".trameo-template-content");
  await block
    .getByText(fr ? "Fiche : Océanarium" : "Sheet: Oceanarium")
    .waitFor({ timeout: 30_000 });
  // The caret in the row's own text, under the block.
  await page.locator(".ProseMirror").first().locator(":scope > p").last().click();
  await page.evaluate(() => document.activeElement?.blur());
  await page.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
  await settle(page);
  await page.screenshot({ path: join(out, "database-template-content.png") });
  console.log(`  ${lang}/images/database-template-content.png`);

  // Managing the row templates (#433): the menu of one template, then the Templates page.
  await page.goto(`${BASE}/p/${data.databaseId}`);
  await menu.click();
  await page.getByRole("menuitem", { name: t("Manage the templates") }).click();
  await page
    .getByRole("menu", { name: t("Manage the templates") })
    .getByRole("menuitem", { name: title })
    .click();
  await page.getByRole("menuitem", { name: t("Rename…") }).waitFor();
  await page.waitForTimeout(300);
  await page.screenshot({ path: join(out, "row-templates-manage.png") });
  console.log(`  ${lang}/images/row-templates-manage.png`);
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");

  await page.goto(`${BASE}/templates`);
  const section = page.getByRole("region", { name: t("Row templates") });
  await section.getByText(title, { exact: true }).waitFor();
  await section.scrollIntoViewIfNeeded();
  await page.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
  await page.screenshot({ path: join(out, "templates-row-templates.png") });
  console.log(`  ${lang}/images/templates-row-templates.png`);

  // A row template inheriting from a workspace template (#432), then back to none.
  await section.getByText(title, { exact: true }).click();
  const parent = page.getByLabel(t("Parent template"));
  await parent.waitFor();
  await parent.selectOption({ label: data.content.daily.title });
  await page.getByText("{{PARENT}}", { exact: false }).first().waitFor();
  await page.mouse.move(VIEWPORT.width - 10, VIEWPORT.height - 10);
  await settle(page);
  await page.screenshot({ path: join(out, "row-template-parent.png") });
  console.log(`  ${lang}/images/row-template-parent.png`);
  await parent.selectOption("");
  await settle(page);
}
