/**
 * PDF made by the server (#2, ADR 0038), with the real rendering service (compose profile
 * `pdf`): the administrator chooses it, the page menu downloads a PDF of the page, its
 * text and its image included; back to the browser's print window afterwards.
 *
 * Runs against a disposable Trameo started with `--profile pdf`, whose administrator
 * account exists:
 *   TRAMEO_URL=http://localhost:8080 TRAMEO_ADMIN_EMAIL=… TRAMEO_ADMIN_PASSWORD=… \
 *     node scripts/e2e/server-pdf.mjs
 */
import { inflateSync } from "node:zlib";
import { chromium, request } from "playwright-core";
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

// A 1×1 red PNG.
const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==",
  "base64",
);

/** The text drawn in a PDF: its streams inflated, hex and literal strings joined. */
function pdfText(pdf) {
  const text = [];
  const source = pdf.toString("latin1");
  for (const match of source.matchAll(/stream\r?\n([\s\S]*?)\r?\nendstream/g)) {
    try {
      text.push(inflateSync(Buffer.from(match[1], "latin1")).toString("latin1"));
    } catch {
      // Not deflated (an image, a font): skipped.
    }
  }
  return text.join("\n");
}

const admin = await request.newContext({ baseURL: BASE });
await ok(await admin.post("/api/v1/auth/login", { data: ADMIN }), "admin sign-in");
const [space] = await ok(await admin.get("/api/v1/workspaces"), "workspaces");

const marker = `PdfMarker${Date.now()}`;
const job = await ok(
  await admin.post(`/api/v1/workspaces/${space.id}/imports?source=markdown&name=pdf.zip`, {
    headers: { "content-type": "application/zip" },
    data: zip({
      [`PDF/${marker}.md`]: `# ${marker}\n\n${marker} paragraph.\n\n![Red](red.png)\n\n- first item\n- second item\n`,
      "PDF/red.png": PNG,
    }),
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
const page = pages.find((p) => p.title === marker);
check(page, "the page to print is imported");

await ok(
  await admin.put("/api/v1/admin/pdf", { data: { mode: "browser" } }),
  "start in browser mode",
);
let settings = await ok(await admin.get("/api/v1/admin/pdf"), "pdf settings");
for (let i = 0; !settings.renderer_available && i < 60; i++) {
  await sleep(2000);
  settings = await ok(await admin.get("/api/v1/admin/pdf"), "pdf settings");
}
check(settings.renderer_available, "the rendering service answers");

const browser = await chromium.launch();
try {
  const context = await browser.newContext({ baseURL: BASE, acceptDownloads: true });
  await ok(await context.request.post("/api/v1/auth/login", { data: ADMIN }), "sign-in");
  const tab = await context.newPage();
  await tab.goto("/");
  await tab.getByRole("button", { name: /^Account: / }).click();
  await tab.getByRole("menuitem", { name: "Administration" }).click();
  await tab.getByRole("tab", { name: "PDF export" }).click();
  await tab.getByText("The rendering service answers.").waitFor();
  await Promise.all([
    tab.waitForResponse((r) => r.request().method() === "PUT" && r.url().endsWith("/admin/pdf")),
    tab.getByRole("radio", { name: /Made by the server/ }).check(),
  ]);
  check(
    (await ok(await admin.get("/api/v1/admin/pdf"), "pdf settings")).mode === "server",
    "the administrator chooses the server",
  );
  await tab.keyboard.press("Escape");

  await tab.goto(`/p/${page.id}`);
  await tab.getByText(`${marker} paragraph.`).waitFor();
  await tab.reload();
  await tab.getByText(`${marker} paragraph.`).waitFor();
  await tab.getByRole("button", { name: "Page actions" }).click();
  const [download] = await Promise.all([
    tab.waitForEvent("download", { timeout: 90_000 }),
    tab.getByRole("menuitem", { name: "Export as PDF", exact: true }).click(),
  ]);
  check(download.suggestedFilename() === `${marker}.pdf`, "the PDF is named after the page");
  const chunks = [];
  for await (const chunk of await download.createReadStream()) chunks.push(chunk);
  const pdf = Buffer.concat(chunks);
  check(pdf.subarray(0, 4).toString() === "%PDF", "the download is a PDF");
  const text = pdfText(pdf);
  check(/\/Subtype\s*\/Image/.test(pdf.toString("latin1")), "the image is in the PDF");
  check(text.length > 0, "the PDF has text");

  // Back to the browser's print window.
  await ok(await admin.put("/api/v1/admin/pdf", { data: { mode: "browser" } }), "browser mode");
  const refused = await admin.get(`/api/v1/pages/${page.id}/pdf`);
  check(refused.status() === 409, "the server no longer makes PDFs once the setting is back");
  log("server pdf: all checks passed");
} finally {
  await browser.close();
}
