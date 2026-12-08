/**
 * Several tabs of one browser (#171): signing out, signing in with another account, signing
 * out again, then signing in again with the first account. Every sign-out must reach the
 * sign-in screen, and the first account must find its workspace content again.
 *
 * Runs against a disposable Trameo whose administrator account exists (the CI stack):
 *   TRAMEO_URL=http://localhost:8080 TRAMEO_ADMIN_EMAIL=… TRAMEO_ADMIN_PASSWORD=… \
 *     node scripts/e2e/multi-tab-signout.mjs
 */
import { chromium, request } from "playwright-core";
import { zip } from "../docs-screenshots/content.mjs";

const BASE = process.env.TRAMEO_URL ?? "http://localhost:8080";
const ADMIN = {
  email: process.env.TRAMEO_ADMIN_EMAIL,
  password: process.env.TRAMEO_ADMIN_PASSWORD,
};
const TABS = 3;
const GUEST = {
  email: `guest-${Date.now()}@example.com`,
  name: "Multi-tab guest",
  password: "multi-tab guest password",
};

if (!ADMIN.email || !ADMIN.password) throw new Error("TRAMEO_ADMIN_EMAIL/PASSWORD missing");

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const log = (...args) => console.log(new Date().toISOString().slice(11, 23), ...args);

async function ok(response, what) {
  if (!response.ok()) throw new Error(`${what}: ${response.status()} ${await response.text()}`);
  return response.status() === 204 ? null : response.json();
}

async function importPages(api, workspaceId, folder, count) {
  const files = {};
  for (let i = 1; i <= count; i++) files[`${folder}/Page ${i}.md`] = `# Page ${i}\n\nText.\n`;
  const job = await ok(
    await api.post(`/api/v1/workspaces/${workspaceId}/imports?source=markdown&name=${folder}.zip`, {
      headers: { "content-type": "application/zip" },
      data: zip(files),
    }),
    "import",
  );
  for (let i = 0; i < 120; i++) {
    const state = await ok(await api.get(`/api/v1/imports/${job.id}`), "import status");
    if (state.status === "done") return;
    if (state.status === "failed") throw new Error(`import failed: ${state.error}`);
    await sleep(500);
  }
  throw new Error("import too long");
}

/** What a tab shows: the sign-in form, or the imported folder in the sidebar. */
async function shows(page, folder) {
  try {
    return await page.evaluate((name) => {
      const signIn = !!document.querySelector('input[type="password"]');
      const nav = document.querySelector('nav[aria-label="Main navigation"]');
      return { signIn, folder: !!nav && nav.textContent.includes(name) };
    }, folder);
  } catch {
    return { signIn: false, folder: false }; // reloading
  }
}

async function expect(page, what, test, timeout) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    if (test(await shows(page, what.folder ?? "\u0000"))) return;
    await sleep(250);
  }
  throw new Error(`timeout (${timeout} ms): ${what.label}`);
}

async function signIn(page, who) {
  await page.getByLabel("Email address").fill(who.email);
  await page.getByLabel("Password", { exact: true }).fill(who.password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

async function signOut(page, name) {
  await page.getByRole("button", { name: `Account: ${name}` }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
}

// --- Accounts and content -----------------------------------------------------------
const admin = await request.newContext({ baseURL: BASE });
await ok(await admin.post("/api/v1/auth/login", { data: ADMIN }), "admin sign-in");
const adminUser = (await ok(await admin.get("/api/v1/auth/session"), "session")).user;
// The application opens on the first workspace: the administrator has only its own yet.
const [adminSpace] = await ok(await admin.get("/api/v1/workspaces"), "workspaces");
await importPages(admin, adminSpace.id, "MultiTabFirst", 10);

const invitation = await ok(
  await admin.post("/api/v1/invitations", { data: { email: GUEST.email } }),
  "invitation",
);
const guest = await request.newContext({ baseURL: BASE });
await ok(
  await guest.post(`/api/v1/invitations/token/${invitation.token}/accept`, {
    data: { name: GUEST.name, password: GUEST.password },
  }),
  "accept",
);
const guestSpace = (await ok(await guest.get("/api/v1/workspaces"), "guest workspaces"))[0];

// --- Browser --------------------------------------------------------------------------
const browser = await chromium.launch();
try {
  const context = await browser.newContext({ baseURL: BASE });
  await ok(await context.request.post("/api/v1/auth/login", { data: ADMIN }), "sign-in");
  const tabs = [];
  for (let i = 0; i < TABS; i++) {
    const tab = await context.newPage();
    await tab.goto("/");
    tabs.push(tab);
  }
  const [tab] = tabs;
  for (const t of tabs) {
    await expect(
      t,
      { label: "first account content", folder: "MultiTabFirst" },
      (s) => s.folder,
      30_000,
    );
  }
  log("first account open in", TABS, "tabs");

  await signOut(tab, adminUser.name);
  await expect(tab, { label: "sign-in screen after the first sign-out" }, (s) => s.signIn, 15_000);
  log("first sign-out");

  await signIn(tab, GUEST);
  await expect(tab, { label: "second account" }, (s) => !s.signIn, 15_000);
  await importPages(guest, guestSpace.id, "MultiTabSecond", 20);
  await expect(
    tab,
    { label: "second account content", folder: "MultiTabSecond" },
    (s) => s.folder,
    30_000,
  );
  log("second account signed in, content imported");

  await signOut(tab, GUEST.name);
  await expect(tab, { label: "sign-in screen after the second sign-out" }, (s) => s.signIn, 15_000);
  log("second sign-out");

  await signIn(tab, ADMIN);
  await expect(
    tab,
    { label: "first account content again", folder: "MultiTabFirst" },
    (s) => s.folder,
    30_000,
  );
  log("first account finds its content again: OK");
} finally {
  await browser.close();
}
