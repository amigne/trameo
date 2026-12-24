/**
 * Views of a database block (#439): a view of a database inserted in a page starts with
 * views of its own; adding one leaves the database's views alone, survives a reload, and
 * can be saved to the database. The block can show the database's views instead. Views
 * added by two people at the same time are both kept (#451).
 *
 * Runs against a disposable Trameo whose administrator account exists:
 *   TRAMEO_URL=http://localhost:8080 TRAMEO_ADMIN_EMAIL=… TRAMEO_ADMIN_PASSWORD=… \
 *     node scripts/e2e/block-views.mjs
 */
import { chromium } from "playwright-core";
import { BASE, check, log, ok, shareCookies, signIn } from "./harness.mjs";

const admin = await signIn();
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
  await shareCookies(admin, context);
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
  // The search field is focused on insertion; a few letters then Enter picks it (#774).
  await tab.getByLabel("Search a database").fill(DATABASE);
  await tab
    .getByRole("listbox", { name: "Databases of the workspace" })
    .getByRole("option", { name: DATABASE, exact: true })
    .waitFor();
  await tab.getByLabel("Search a database").press("Enter");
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

  // Two people change the block's views at the same time (#451): each adds a view while
  // offline, then both come back. Both views stay, on both sides.
  const other = await browser.newContext({
    baseURL: BASE,
    viewport: { width: 1280, height: 900 },
  });
  await shareCookies(admin, other);
  const second = await other.newPage();
  await tab.goto(`/p/${page.id}`);
  await second.goto(`/p/${page.id}`);
  const blockOf = (where) => where.locator(`[data-database-embed="${DATABASE}"]`);
  for (const where of [tab, second]) {
    await blockOf(where).getByRole("tab", { name: "Kanban" }).waitFor();
  }
  await tab.waitForTimeout(1000);
  await context.setOffline(true);
  await other.setOffline(true);
  for (const [where, kind] of [
    [tab, "List"],
    [second, "Gallery"],
  ]) {
    await blockOf(where).getByRole("button", { name: "Add a view" }).click();
    await where.getByRole("menuitem", { name: kind }).click();
    await blockOf(where).getByRole("tab", { name: kind }).waitFor();
  }
  await context.setOffline(false);
  await other.setOffline(false);
  await tab.waitForTimeout(4000);
  for (const [where, name] of [
    [tab, "first"],
    [second, "second"],
  ]) {
    await where.reload();
    await blockOf(where).getByRole("tab", { name: "Kanban" }).waitFor();
    await where.waitForTimeout(1500);
    const names = await blockOf(where)
      .getByRole("tablist", { name: "Views" })
      .getByRole("tab")
      .allTextContents();
    check(
      ["List", "Gallery"].every((kind) => names.some((n) => n.includes(kind))),
      `views added at the same time are both kept (${name} editor: ${names.join(", ")})`,
    );
  }
  await other.close();
} finally {
  await browser.close();
}
log("block views: all checks passed");
