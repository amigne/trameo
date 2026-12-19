/**
 * Views of a database block (#439): a view of a database inserted in a page starts with
 * views of its own; adding one leaves the database's views alone, survives a reload, and
 * can be saved to the database. The block can show the database's views instead.
 *
 * Runs against a disposable Trameo whose administrator account exists:
 *   TRAMEO_URL=http://localhost:8080 TRAMEO_ADMIN_EMAIL=… TRAMEO_ADMIN_PASSWORD=… \
 *     node scripts/e2e/block-views.mjs
 */
import { chromium, request } from "playwright-core";

const BASE = process.env.TRAMEO_URL ?? "http://localhost:8080";
const ADMIN = {
  email: process.env.TRAMEO_ADMIN_EMAIL,
  password: process.env.TRAMEO_ADMIN_PASSWORD,
};
if (!ADMIN.email || !ADMIN.password) throw new Error("TRAMEO_ADMIN_EMAIL/PASSWORD missing");

const log = (...args) => console.log(new Date().toISOString().slice(11, 23), ...args);

function check(condition, what) {
  if (!condition) throw new Error(`failed: ${what}`);
  log("ok:", what);
}

async function ok(response, what) {
  if (!response.ok()) throw new Error(`${what}: ${response.status()} ${await response.text()}`);
  return response.status() === 204 ? null : response.json();
}

const admin = await request.newContext({ baseURL: BASE });
await ok(await admin.post("/api/v1/auth/login", { data: ADMIN }), "admin sign-in");
const [space] = await ok(await admin.get("/api/v1/workspaces"), "workspaces");
const stamp = Date.now();
const DATABASE = `Tasks ${stamp}`;
const page = await ok(
  await admin.post(`/api/v1/workspaces/${space.id}/pages`, {
    data: { title: `Dashboard ${stamp}` },
  }),
  "page",
);

const browser = await chromium.launch();
try {
  const context = await browser.newContext({
    baseURL: BASE,
    viewport: { width: 1280, height: 900 },
  });
  const { cookies } = await admin.storageState();
  await context.addCookies(cookies.map((cookie) => ({ ...cookie, secure: false })));
  const tab = await context.newPage();

  // A database with one column, its default view only.
  await tab.goto("/");
  await tab.getByRole("button", { name: "New database", exact: true }).click();
  const title = tab.getByLabel("Database title");
  await title.waitFor();
  await title.fill(DATABASE);
  await title.press("Enter");
  await tab.getByRole("button", { name: "Add a column" }).click();
  await tab.getByLabel("Property name").fill("Status");
  await tab.getByRole("radio", { name: "Text", exact: true }).click();
  await tab.getByRole("button", { name: "Create", exact: true }).click();
  await tab.getByRole("columnheader", { name: "Status" }).waitFor();
  const databaseUrl = tab.url();
  const databaseTabs = async () => {
    await tab.goto(databaseUrl);
    await tab.getByRole("columnheader", { name: "Status" }).waitFor();
    await tab.waitForTimeout(500);
    return tab.getByRole("tablist", { name: "Views" }).getByRole("tab").count();
  };
  check((await databaseTabs()) === 1, "the database has one view");

  // A view of it in the page.
  await tab.goto(`/p/${page.id}`);
  const editor = tab.locator(".ProseMirror").first();
  await editor.click();
  await tab.keyboard.type("/linked-database");
  await tab.waitForTimeout(300);
  await tab.keyboard.press("Enter");
  await tab.getByLabel("Search a database").fill(DATABASE);
  await tab
    .getByRole("list", { name: "Databases of the workspace" })
    .getByText(DATABASE, { exact: true })
    .click();
  const block = tab.locator(`[data-database-embed="${DATABASE}"]`);
  const blockTabs = () => block.getByRole("tablist", { name: "Views" }).getByRole("tab");
  await block.getByRole("button", { name: "Add a view" }).waitFor();
  await block.getByRole("button", { name: "Add a view" }).click();
  await tab.getByRole("menuitem", { name: "Kanban" }).click();
  await block.getByRole("tab", { name: "Kanban" }).waitFor();
  check((await blockTabs().count()) === 2, "a view is added to the block");
  await tab.waitForTimeout(1500);

  check((await databaseTabs()) === 1, "the database keeps its own views");

  await tab.goto(`/p/${page.id}`);
  await block.getByRole("tab", { name: "Kanban" }).waitFor();
  check((await blockTabs().count()) === 2, "the block's views survive a reload");

  const menu = () => block.getByRole("button", { name: "Views of the block" }).click();
  await menu();
  await tab.getByRole("menuitemradio", { name: "Views of the database" }).click();
  await block.getByRole("tab", { name: "Kanban" }).waitFor({ state: "detached" });
  check((await blockTabs().count()) === 1, "the block can show the database's views");
  await menu();
  await tab.getByRole("menuitemradio", { name: "Views of this block" }).click();
  await block.getByRole("tab", { name: "Kanban" }).waitFor();
  check((await blockTabs().count()) === 2, "its own views come back");

  // The Kanban view is the one shown (chosen when it was added).
  check(
    (await block.getByRole("tab", { name: "Kanban" }).getAttribute("aria-selected")) === "true",
    "the view added is the one shown",
  );
  await menu();
  await tab.getByRole("menuitem", { name: "Save the view to the database" }).click();
  await tab.getByText("The view was saved to the database.").waitFor();
  await tab.waitForTimeout(1500);
  check((await databaseTabs()) === 2, "a view of the block is saved to the database");
} finally {
  await browser.close();
}
log("block views: all checks passed");
