/**
 * Gallery of covers (#29), in Chromium, Firefox and WebKit: a cover shipped with Trameo
 * is picked, kept after a reload and on another device, exported with the page; an image
 * the workspace already uses is offered and picked again without a new upload.
 *
 * Runs against a disposable Trameo whose administrator account exists:
 *   TRAMEO_URL=http://localhost:8080 TRAMEO_ADMIN_EMAIL=… TRAMEO_ADMIN_PASSWORD=… \
 *     node scripts/e2e/cover-gallery.mjs
 */
import { chromium, firefox, webkit } from "playwright-core";
import { zip } from "../docs-screenshots/content.mjs";
import { BASE, check, log, ok, shareCookies, signIn } from "./harness.mjs";

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function until(what, probe, timeout = 20_000) {
  const end = Date.now() + timeout;
  for (;;) {
    const value = await probe();
    if (value) return value;
    if (Date.now() > end) throw new Error(`timeout: ${what}`);
    await sleep(250);
  }
}

// A red PNG of 3×2 pixels.
const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAMAAAACCAYAAACddGYaAAAAEUlEQVR4nGP4z8DwH4YZkDkAm34L9XKwuTwAAAAASUVORK5CYII=",
  "base64",
);

const admin = await signIn();
const [space] = await ok(await admin.get("/api/v1/workspaces"), "workspaces");

async function newPage(title, body = "Text.", extra = {}) {
  const job = await ok(
    await admin.post(`/api/v1/workspaces/${space.id}/imports?source=markdown&name=cover.zip`, {
      headers: { "content-type": "application/zip" },
      data: zip({ [`Covers/${title}.md`]: `# ${title}\n\n${body}\n`, ...extra }),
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

async function signedIn(browser) {
  const context = await browser.newContext({ baseURL: BASE });
  await shareCookies(admin, context);
  return context;
}

async function markdown(pageId) {
  const response = await admin.get(`/api/v1/pages/${pageId}/markdown`);
  return response.ok() ? await response.text() : "";
}

// An image a page of the workspace already shows (imported with it).
const imageName = `harbour-${Date.now()}.png`;
await newPage(`Harbour${Date.now()}`, `![harbour](${imageName})`, {
  [`Covers/${imageName}`]: PNG,
});
const imageId = await until("image listed", async () => {
  const found = await ok(
    await admin.get(`/api/v1/workspaces/${space.id}/images?q=${imageName}`),
    "images",
  );
  return found[0]?.id;
});

for (const [name, engine] of [
  ["chromium", chromium],
  ["firefox", firefox],
  ["webkit", webkit],
]) {
  const title = `CoverPage${name}${Date.now()}`;
  const page = await newPage(title);
  check(page, `${name}: the page is imported`);
  const browser = await engine.launch();
  try {
    const context = await signedIn(browser);
    const tab = await context.newPage();
    await tab.goto(`/p/${page.id}`);
    await tab.getByText("Text.").waitFor();

    await tab.getByLabel("Page title").hover();
    await tab.getByRole("button", { name: "Add a cover" }).click();
    const chooser = tab.getByRole("dialog", { name: "Page cover" });
    await chooser.getByRole("button", { name: "The Great Wave" }).click();
    const banner = tab.locator('img[src*="/covers/gallery/photo-great-wave.jpg"]').first();
    await banner.waitFor();
    check(
      await banner.evaluate((img) => img.decode().then(() => img.naturalWidth > 0)),
      `${name}: the gallery cover shows`,
    );
    await until("cover exported", async () =>
      (await markdown(page.id)).includes("cover: couvertures/photo-great-wave.jpg"),
    );
    check(true, `${name}: the export names the gallery cover`);

    await tab.reload();
    await banner.waitFor();
    check(true, `${name}: the cover is kept after a reload`);
    const other = await signedIn(browser);
    const device = await other.newPage();
    await device.goto(`/p/${page.id}`);
    await device.locator('img[src*="/covers/gallery/photo-great-wave.jpg"]').first().waitFor();
    check(true, `${name}: the cover shows on another device`);
    await other.close();

    // An image of the workspace, reused as it is.
    await banner.hover();
    await tab.getByRole("button", { name: "Change the cover" }).click();
    await chooser.getByLabel("Search the images").fill(imageName);
    await chooser.getByRole("button", { name: imageName }).click();
    await until("image cover exported", async () =>
      (await markdown(page.id)).includes(`cover: fichiers/${imageId.slice(0, 8)}-${imageName}`),
    );
    const images = await ok(
      await admin.get(`/api/v1/workspaces/${space.id}/images?q=${imageName}`),
      "images",
    );
    check(images.length === 1, `${name}: the image is reused, not uploaded again`);
  } finally {
    await browser.close();
  }
}
log("cover gallery: all checks passed");
