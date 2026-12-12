/**
 * Presence on a page (#88): two members on the same page see each other's avatar in the
 * header, the other's cursor with their name in the editor, and both go away when the
 * other leaves.
 *
 * Runs against a disposable Trameo whose administrator account exists:
 *   TRAMEO_URL=http://localhost:8080 TRAMEO_ADMIN_EMAIL=… TRAMEO_ADMIN_PASSWORD=… \
 *     node scripts/e2e/presence.mjs
 */
import { chromium, request } from "playwright-core";
import { zip } from "../docs-screenshots/content.mjs";

const BASE = process.env.TRAMEO_URL ?? "http://localhost:8080";
const ADMIN = {
  email: process.env.TRAMEO_ADMIN_EMAIL,
  password: process.env.TRAMEO_ADMIN_PASSWORD,
};
if (!ADMIN.email || !ADMIN.password) throw new Error("TRAMEO_ADMIN_EMAIL/PASSWORD missing");
const GUEST = {
  email: `presence-${Date.now()}@example.com`,
  name: "Camille Presence",
  password: "presence guest password",
};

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

const admin = await request.newContext({ baseURL: BASE });
await ok(await admin.post("/api/v1/auth/login", { data: ADMIN }), "admin sign-in");
const me = (await ok(await admin.get("/api/v1/auth/session"), "session")).user;
// A personal workspace is not shared: one of its own.
const space = await ok(
  await admin.post("/api/v1/workspaces", { data: { name: `Presence ${Date.now()}` } }),
  "workspace",
);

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
await ok(
  await admin.post(`/api/v1/workspaces/${space.id}/members`, {
    data: { email: GUEST.email, role: "editor" },
  }),
  "add member",
);

const title = `Presence${Date.now()}`;
const job = await ok(
  await admin.post(`/api/v1/workspaces/${space.id}/imports?source=markdown&name=p.zip`, {
    headers: { "content-type": "application/zip" },
    data: zip({ [`Presence/${title}.md`]: `# ${title}\n\nShared paragraph.\n` }),
  }),
  "import",
);
for (let i = 0; ; i++) {
  const state = await ok(await admin.get(`/api/v1/imports/${job.id}`), "import status");
  if (state.status === "done") break;
  if (state.status === "failed" || i > 120) throw new Error(`import: ${state.status}`);
  await sleep(500);
}
const page = (await ok(await admin.get(`/api/v1/workspaces/${space.id}/pages`), "pages")).find(
  (p) => p.title === title,
);
check(page, "the page is imported");

const guestUser = (await ok(await guest.get("/api/v1/auth/session"), "guest session")).user;

async function signedIn(browser, account, user) {
  const api = await request.newContext({ baseURL: BASE });
  await ok(await api.post("/api/v1/auth/login", { data: account }), "sign-in");
  const context = await browser.newContext({ baseURL: BASE });
  const { cookies } = await api.storageState();
  await context.addCookies(cookies.map((cookie) => ({ ...cookie, secure: false })));
  // The application opens on the last workspace used: the guest has its own too.
  await context.addInitScript(
    ([key, id]) => {
      try {
        localStorage.setItem(key, id);
      } catch {}
    },
    [`trameo.workspace.${user.id}`, JSON.stringify(space.id)],
  );
  return context;
}

const browser = await chromium.launch();
try {
  const first = await (await signedIn(browser, ADMIN, me)).newPage();
  await first.goto(`/p/${page.id}`);
  await first.getByText("Shared paragraph.").waitFor();

  const second = await (await signedIn(browser, GUEST, guestUser)).newPage();
  await second.goto(`/p/${page.id}`);
  await second.getByText("Shared paragraph.").waitFor();

  await first.getByRole("img", { name: `Also on this page: ${GUEST.name}` }).waitFor();
  check(true, "the first member sees the second's avatar");
  await second.getByRole("img", { name: `Also on this page: ${me.name}` }).waitFor();
  check(true, "the second member sees the first's avatar");

  await second.getByText("Shared paragraph.").click();
  await second.keyboard.press("End");
  const cursor = first.locator(".trameo-remote-cursor-label", { hasText: GUEST.name });
  await cursor.waitFor();
  check(true, "the second member's cursor shows with their name");

  await second.close();
  await first
    .getByRole("img", { name: `Also on this page: ${GUEST.name}` })
    .waitFor({ state: "detached", timeout: 10_000 });
  await cursor.waitFor({ state: "detached", timeout: 10_000 });
  check(true, "avatar and cursor go away when the member leaves");
} finally {
  await browser.close();
}
log("presence: all checks passed");
