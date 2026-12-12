/**
 * Personal access tokens (#212, ADR 0037): a token created in "My account" reaches the API
 * through the reverse proxy, from another origin too; a read-only token cannot write; the
 * administrator sees it; revoking it stops it at once.
 *
 * Runs against a disposable Trameo whose administrator account exists (the CI stack):
 *   TRAMEO_URL=http://localhost:8080 TRAMEO_ADMIN_EMAIL=… TRAMEO_ADMIN_PASSWORD=… \
 *     node scripts/e2e/api-tokens.mjs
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

/** A client with only the token: no cookie, as a script would. */
async function withToken(token, origin) {
  return request.newContext({
    baseURL: BASE,
    extraHTTPHeaders: {
      Authorization: `Bearer ${token}`,
      ...(origin ? { Origin: origin } : {}),
    },
  });
}

async function openTab(page, menu, tab) {
  await page.getByRole("button", { name: /^Account: / }).click();
  await page.getByRole("menuitem", { name: menu }).click();
  await page.getByRole("tab", { name: tab }).click();
}

/** Creates a token from "My account" and reads it from the copy field. */
async function createToken(page, name, access) {
  await page.getByRole("button", { name: "New token" }).click();
  await page.getByLabel("Name").fill(name);
  await page.getByLabel("Access").selectOption({ label: access });
  await page.getByRole("button", { name: "Create token" }).click();
  const field = page.getByLabel("New token");
  await field.waitFor();
  const token = await field.inputValue();
  await page.getByRole("button", { name: "Done" }).click();
  return token;
}

const browser = await chromium.launch();
try {
  const page = await browser.newPage();
  await page.goto(BASE);
  await page.getByLabel("Email address").fill(ADMIN.email);
  await page.getByLabel("Password", { exact: true }).fill(ADMIN.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByRole("navigation", { name: "Main navigation" }).waitFor();

  await openTab(page, "My account", "API tokens");
  const writer = await createToken(page, `e2e writer ${Date.now()}`, "Read and write");
  check(/^trm_[\w-]{43}$/.test(writer), "the new token is shown once, with its prefix");
  const reader = await createToken(page, `e2e reader ${Date.now()}`, "Read only");

  const api = await withToken(writer);
  const spaces = await api.get("/api/v1/workspaces");
  check(spaces.ok(), "the token reads the workspaces through the proxy");
  const remote = await withToken(writer, "https://elsewhere.example");
  const created = await remote.post("/api/v1/workspaces", { data: { name: "e2e token space" } });
  check(created.status() === 201, "a token writes from another origin");
  const space = await created.json();
  check(
    (await remote.post("/api/v1/me/tokens", { data: { name: "x", access: "read" } })).status() ===
      403,
    "a token cannot create tokens",
  );

  const readOnly = await withToken(reader);
  check((await readOnly.get("/api/v1/workspaces")).ok(), "a read-only token reads");
  const refused = await readOnly.patch(`/api/v1/workspaces/${space.id}`, {
    data: { name: "renamed" },
  });
  check(
    refused.status() === 403 && (await refused.json()).code === "token_read_only",
    "a read-only token cannot write",
  );

  // The list shows when each token was last used.
  const writerRow = page.getByRole("listitem").filter({ hasText: "e2e writer" });
  await page.getByRole("tab", { name: "Devices" }).click();
  await page.getByRole("tab", { name: "API tokens" }).click();
  await writerRow.getByText("used within the last hour").waitFor();
  check(true, "the last use is listed");

  await writerRow.getByRole("button", { name: /^Revoke / }).click();
  await writerRow.waitFor({ state: "detached" });
  check((await api.get("/api/v1/workspaces")).status() === 401, "a revoked token stops at once");
  await page.keyboard.press("Escape");

  await openTab(page, "Administration", "API tokens");
  const readerRow = page.getByRole("listitem").filter({ hasText: "e2e reader" });
  await readerRow.getByText(ADMIN.email).waitFor();
  check(true, "the administrator sees the token and its owner");
  await readerRow.getByRole("button", { name: /^Revoke / }).click();
  await readerRow.waitFor({ state: "detached" });
  check(
    (await readOnly.get("/api/v1/workspaces")).status() === 401,
    "the administrator revokes it",
  );
  log("api tokens: all checks passed");
} finally {
  await browser.close();
}
