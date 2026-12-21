/**
 * Title focus after a creation (#434): a page, folder, database or row created from the
 * sidebar opens with the cursor in its title, so that typing names it right away.
 *
 * Runs against a disposable Trameo whose administrator account exists:
 *   TRAMEO_URL=http://localhost:8080 TRAMEO_ADMIN_EMAIL=… TRAMEO_ADMIN_PASSWORD=… \
 *     node scripts/e2e/title-focus.mjs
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
const parentTitle = `Parent ${stamp}`;
const parent = await ok(
  await admin.post(`/api/v1/workspaces/${space.id}/pages`, { data: { title: parentTitle } }),
  "parent page",
);

const TITLE_FIELD = {
  page: "Page title",
  folder: "Folder title",
  database: "Database title",
};

const browser = await chromium.launch();
try {
  const context = await browser.newContext({ baseURL: BASE });
  const { cookies } = await admin.storageState();
  await context.addCookies(cookies.map((cookie) => ({ ...cookie, secure: false })));
  const tab = await context.newPage();
  await tab.goto(`/p/${parent.id}`);
  await tab.getByRole("treeitem", { name: parentTitle }).first().waitFor();

  /**
   * Whether the focus reaches an element of this label within a few seconds: the focus
   * moves once a dialog, menu or page finishes opening or closing, a frame or more after
   * the action (#507). Read from the document each time, never from an element found
   * once: a row of the tree drawn again would leave that element behind (#563).
   */
  async function focusedOn(label) {
    return tab
      .waitForFunction(
        (wanted) => document.activeElement?.getAttribute("aria-label") === wanted,
        label,
        { timeout: 5000 },
      )
      .then(
        () => true,
        () => false,
      );
  }

  /** The page shown before the action: the new item's must replace it. */
  let shown = new URL(tab.url()).pathname;

  /**
   * Types a name right after the creation: it must land in the new item's title. The
   * page shown before has a title field of the same label, so the new item's address is
   * awaited first (#563).
   */
  async function typedIntoTitle(kind, what) {
    const name = `${kind} ${what} ${stamp}`;
    const before = shown;
    await tab.waitForURL((url) => url.pathname.startsWith("/p/") && url.pathname !== before, {
      timeout: 5000,
    });
    shown = new URL(tab.url()).pathname;
    check(
      await focusedOn(TITLE_FIELD[kind]),
      `${what}: the new ${kind} has the cursor in its title`,
    );
    await tab.keyboard.type(name);
    const value = await tab.evaluate(() => {
      const element = document.activeElement;
      return element && "value" in element ? element.value : element?.textContent;
    });
    check(value === name, `${what}: typing names the new ${kind}`);
    await tab.keyboard.press("Enter");
    return name;
  }

  async function fromRowMenu(rowName, item) {
    const row = tab.getByRole("treeitem", { name: rowName }).first();
    await row.hover();
    await tab.getByRole("button", { name: `Actions on ${rowName}` }).click();
    await tab.getByRole("menuitem", { name: item, exact: true }).click();
  }

  await fromRowMenu(parentTitle, "Add a subpage");
  await typedIntoTitle("page", "Add a subpage");
  await fromRowMenu(parentTitle, "Add a subfolder");
  const folder = await typedIntoTitle("folder", "Add a subfolder");
  await fromRowMenu(folder, "New page in this folder");
  await typedIntoTitle("page", "New page in this folder");
  await fromRowMenu(folder, "New subfolder");
  await typedIntoTitle("folder", "New subfolder");
  await fromRowMenu(parentTitle, "Add a database");
  const database = await typedIntoTitle("database", "Add a database");
  await fromRowMenu(database, "New row");
  await typedIntoTitle("page", "New row");

  for (const [button, kind] of [
    ["New page", "page"],
    ["New folder", "folder"],
    ["New database", "database"],
  ]) {
    await tab.getByRole("button", { name: button, exact: true }).last().click();
    await typedIntoTitle(kind, button);
  }

  // Keyboard use of the menu: closed without creating, the focus goes back to its trigger.
  const row = tab.getByRole("treeitem", { name: parentTitle }).first();
  await row.hover();
  await tab.getByRole("button", { name: `Actions on ${parentTitle}` }).click();
  await tab.getByRole("menu").waitFor();
  await tab.keyboard.press("Escape");
  check(
    await focusedOn(`Actions on ${parentTitle}`),
    "a menu closed without creating gives the focus back to its trigger",
  );
} finally {
  await browser.close();
}
log("title focus: all checks passed");
