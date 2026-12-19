/**
 * Deleting empty items for good (#435): an untitled page with nothing in it is erased
 * once the Undo time of its message is over, Undo brings it back, and a page with content
 * goes to the trash as before.
 *
 * Runs against a disposable Trameo whose administrator account exists:
 *   TRAMEO_URL=http://localhost:8080 TRAMEO_ADMIN_EMAIL=… TRAMEO_ADMIN_PASSWORD=… \
 *     node scripts/e2e/delete-empty.mjs
 */
import { chromium, request } from "playwright-core";

const BASE = process.env.TRAMEO_URL ?? "http://localhost:8080";
const ADMIN = {
  email: process.env.TRAMEO_ADMIN_EMAIL,
  password: process.env.TRAMEO_ADMIN_PASSWORD,
};
if (!ADMIN.email || !ADMIN.password) throw new Error("TRAMEO_ADMIN_EMAIL/PASSWORD missing");

const ERASE_AFTER = 15_000;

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

const create = async (data, what) =>
  ok(await admin.post(`/api/v1/workspaces/${space.id}/pages`, { data }), what);

/** "live", "trashed" or "gone", as the server lists the page. */
async function stateOf(id) {
  const pages = await ok(await admin.get(`/api/v1/workspaces/${space.id}/pages`), "pages");
  const page = pages.find((p) => p.id === id);
  if (!page) return "gone";
  return page.trashed_at ? "trashed" : "live";
}

/** Waits for the server to list the page in `wanted` (the projection follows shortly). */
async function becomes(id, wanted, timeout = 10_000) {
  const end = Date.now() + timeout;
  let state = await stateOf(id);
  while (state !== wanted && Date.now() < end) {
    await new Promise((resolve) => setTimeout(resolve, 500));
    state = await stateOf(id);
  }
  return state === wanted;
}

const empty = await create({ title: "" }, "empty page");
const undone = await create({ title: "" }, "empty page to bring back");
const written = await create(
  { title: "", markdown: "Something worth keeping" },
  "page with content",
);

const browser = await chromium.launch();
try {
  const context = await browser.newContext({ baseURL: BASE });
  const { cookies } = await admin.storageState();
  await context.addCookies(cookies.map((cookie) => ({ ...cookie, secure: false })));
  const tab = await context.newPage();

  async function deleteFromPage(id) {
    await tab.goto(`/p/${id}`);
    await tab.getByLabel("Page title", { exact: true }).waitFor();
    // Let the page's documents load and sync.
    await tab.waitForTimeout(1500);
    await tab.getByRole("button", { name: "Page actions" }).click();
    await tab.getByRole("menuitem", { name: "Move to the trash" }).click();
  }
  const message = tab.getByRole("status").filter({ hasText: "Deleted for good." });

  await deleteFromPage(empty.id);
  await message.waitFor();
  check(await message.getByRole("button", { name: "Undo" }).isVisible(), "the message offers Undo");
  check(
    await tab.getByRole("alert").filter({ hasText: "This page is deleted for good." }).isVisible(),
    "the open page says it is deleted for good",
  );
  // In the application (a reload would drop the erase in progress: the page stays in the trash).
  await tab.getByRole("button", { name: /^Trash/ }).click();
  const main = tab.getByRole("main");
  await main.getByText(/trash/i).first().waitFor();
  check(
    (await main.getByText("Untitled", { exact: true }).count()) === 0,
    "the empty page is not shown in the trash",
  );
  check(await becomes(empty.id, "gone", ERASE_AFTER + 10_000), "the empty page is erased");

  await deleteFromPage(undone.id);
  await message.waitFor();
  await message.getByRole("button", { name: "Undo" }).click();
  await tab.waitForTimeout(ERASE_AFTER + 2000);
  check(await becomes(undone.id, "live"), "Undo brings the empty page back");

  await deleteFromPage(written.id);
  await tab.waitForTimeout(4000);
  check((await message.count()) === 0, "a page with content shows no erase message");
  check(await becomes(written.id, "trashed"), "a page with content goes to the trash");
  await tab.waitForTimeout(ERASE_AFTER);
  check(await becomes(written.id, "trashed"), "a page with content stays in the trash");
} finally {
  await browser.close();
}
log("delete empty: all checks passed");
