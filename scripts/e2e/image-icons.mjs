/**
 * Image icons (#22), in Chromium, Firefox and WebKit: an image chosen in the icon picker
 * becomes the page's icon, cropped to a square, shown in the header and the sidebar,
 * kept after a reload and on another device, then removed.
 *
 * Runs against a disposable Trameo whose administrator account exists:
 *   TRAMEO_URL=http://localhost:8080 TRAMEO_ADMIN_EMAIL=… TRAMEO_ADMIN_PASSWORD=… \
 *     node scripts/e2e/image-icons.mjs
 */
import { chromium, firefox, request, webkit } from "playwright-core";
import { zip } from "../docs-screenshots/content.mjs";

const BASE = process.env.TRAMEO_URL ?? "http://localhost:8080";
const ADMIN = {
  email: process.env.TRAMEO_ADMIN_EMAIL,
  password: process.env.TRAMEO_ADMIN_PASSWORD,
};
if (!ADMIN.email || !ADMIN.password) throw new Error("TRAMEO_ADMIN_EMAIL/PASSWORD missing");

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const log = (...args) => console.log(new Date().toISOString().slice(11, 23), ...args);

function check(condition, what) {
  if (!condition) throw new Error(`failed: ${what}`);
  log("ok:", what);
}

async function ok(response, what) {
  if (!response.ok()) throw new Error(`${what}: ${response.status()} ${await response.text()}`);
  return response.status() === 204 ? null : response.json();
}

async function until(what, probe, timeout = 20_000) {
  const end = Date.now() + timeout;
  for (;;) {
    const value = await probe();
    if (value) return value;
    if (Date.now() > end) throw new Error(`timeout: ${what}`);
    await sleep(250);
  }
}

// A red PNG of 3×2 pixels: not square.
const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAMAAAACCAYAAACddGYaAAAAEUlEQVR4nGP4z8DwH4YZkDkAm34L9XKwuTwAAAAASUVORK5CYII=",
  "base64",
);

const admin = await request.newContext({ baseURL: BASE });
await ok(await admin.post("/api/v1/auth/login", { data: ADMIN }), "admin sign-in");
const [space] = await ok(await admin.get("/api/v1/workspaces"), "workspaces");

async function newPage(title) {
  const job = await ok(
    await admin.post(`/api/v1/workspaces/${space.id}/imports?source=markdown&name=icon.zip`, {
      headers: { "content-type": "application/zip" },
      data: zip({ [`Icons/${title}.md`]: `# ${title}\n\nText.\n` }),
    }),
    "import",
  );
  for (let i = 0; ; i++) {
    const state = await ok(await admin.get(`/api/v1/imports/${job.id}`), "import status");
    if (state.status === "done") break;
    if (state.status === "failed" || i > 120) throw new Error(`import: ${state.status}`);
    await sleep(500);
  }
  const pages = await ok(await admin.get(`/api/v1/workspaces/${space.id}/pages`), "pages");
  return pages.find((p) => p.title === title);
}

/** A browser context signed in as the administrator. WebKit drops `Secure` cookies over
 * plain HTTP (the test stack has no TLS): the session is given without that flag. */
async function signedIn(browser) {
  const context = await browser.newContext({ baseURL: BASE });
  const { cookies } = await admin.storageState();
  await context.addCookies(cookies.map((cookie) => ({ ...cookie, secure: false })));
  return context;
}

async function storedIcon(pageId) {
  const pages = await ok(await admin.get(`/api/v1/workspaces/${space.id}/pages`), "pages");
  return pages.find((p) => p.id === pageId)?.icon ?? null;
}

for (const [name, engine] of [
  ["chromium", chromium],
  ["firefox", firefox],
  ["webkit", webkit],
]) {
  const title = `IconPage${name}${Date.now()}`;
  const page = await newPage(title);
  check(page, `${name}: the page is imported`);
  const browser = await engine.launch();
  try {
    const context = await signedIn(browser);
    const tab = await context.newPage();
    await tab.goto(`/p/${page.id}`);
    await tab.getByText("Text.").waitFor();

    await tab.getByRole("button", { name: "Add an icon" }).click();
    await tab.getByRole("tab", { name: "Image" }).click();
    await tab
      .getByLabel("Icon image")
      .setInputFiles({ name: "wide.png", mimeType: "image/png", buffer: PNG });
    const header = tab.getByRole("button", { name: `Change the icon of ${title}` }).locator("img");
    await header.waitFor();
    const natural = await header.evaluate(async (img) => {
      await img.decode();
      return [img.naturalWidth, img.naturalHeight];
    });
    check(natural[0] === 2 && natural[1] === 2, `${name}: the image is cropped to a square`);
    const sidebar = tab.locator(`[role="treeitem"][data-page-id="${page.id}"] img`).first();
    await sidebar.waitFor();
    check(true, `${name}: the icon shows in the sidebar`);

    const stored = await until("icon saved on the server", async () => {
      const icon = await storedIcon(page.id);
      return icon?.startsWith("file:") ? icon : null;
    });
    const fileId = stored.slice(5);
    await until("file uploaded", async () => (await admin.get(`/api/v1/files/${fileId}`)).ok());
    check(true, `${name}: the icon and its file are on the server`);

    await tab.reload();
    await header.waitFor();
    check(true, `${name}: the icon is kept after a reload`);

    const other = await signedIn(browser);
    const device = await other.newPage();
    await device.goto(`/p/${page.id}`);
    const elsewhere = device.locator(`img[data-icon-file="${fileId}"]`).first();
    await elsewhere.waitFor();
    check(
      await elsewhere.evaluate((img) => img.decode().then(() => img.naturalWidth > 0)),
      `${name}: the icon shows on another device`,
    );
    await other.close();

    await header.click();
    await tab.getByRole("button", { name: "Remove" }).click();
    await until("icon removed", async () => (await storedIcon(page.id)) === null);
    check(true, `${name}: the icon is removed`);
  } finally {
    await browser.close();
  }
}
log("image icons: all checks passed");
