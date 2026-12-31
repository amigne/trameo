/**
 * Changes made offline when the session ends (#860): the device keeps them, says so on the
 * sign-in screen, and sends them once the same account signs in again, on whatever page.
 * Those of a tab closed offline are sent by another tab that shows the same page (#988).
 *
 * Runs against a disposable Trameo whose administrator account exists (the CI stack):
 *   TRAMEO_URL=http://localhost:8080 TRAMEO_ADMIN_EMAIL=… TRAMEO_ADMIN_PASSWORD=… \
 *     node scripts/e2e/unsent-changes.mjs
 */
import { chromium } from "playwright-core";
import { ADMIN, BASE, log, ok, signIn } from "./harness.mjs";

const api = await signIn();
const [space] = await ok(await api.get("/api/v1/workspaces"), "workspaces");
const created = await ok(
  await api.post(`/api/v1/workspaces/${space.id}/pages`, {
    data: { title: "Unsent changes", markdown: "Sent text." },
  }),
  "page",
);
const other = await ok(
  await api.post(`/api/v1/workspaces/${space.id}/pages`, {
    data: { title: "Another page", markdown: "Elsewhere." },
  }),
  "another page",
);
const markdown = async () => (await api.get(`/api/v1/pages/${created.id}/markdown`)).text();

const notice = (page) => page.getByRole("region", { name: "Changes not sent" });

async function open(page) {
  await page.goto(`/p/${created.id}`);
  await page.getByText("Sent text.").waitFor({ timeout: 30_000 });
  await page.getByText("Synced", { exact: true }).first().waitFor({ timeout: 30_000 });
}

/** Ends the connection of a page already offline. Without waiting for a close that the
 * network would have to confirm. */
async function loseConnection(page) {
  await page.evaluate(() => {
    for (const socket of window.sockets) {
      socket.onclose?.(new CloseEvent("close", { code: 1006 }));
      socket.close();
    }
  });
  await page.getByText("Offline", { exact: true }).first().waitFor({ timeout: 30_000 });
}

/** Ends this browser's session from outside, like an expiry: nothing is erased by hand. */
async function endSession(context) {
  const cookies = await context.cookies();
  const cookie = cookies.map((c) => `${c.name}=${c.value}`).join("; ");
  const answer = await fetch(`${BASE}/api/v1/auth/logout`, {
    method: "POST",
    headers: { cookie, origin: BASE },
  });
  if (!answer.ok) throw new Error(`logout: ${answer.status}`);
}

const browser = await chromium.launch();
try {
  const context = await browser.newContext({ baseURL: BASE });
  await ok(await context.request.post("/api/v1/auth/login", { data: ADMIN }), "sign-in");
  const page = await context.newPage();
  // `setOffline` leaves the open WebSocket alone: keep hold of it, to close it.
  await context.addInitScript(() => {
    const Native = window.WebSocket;
    window.sockets = [];
    window.WebSocket = class extends Native {
      constructor(...args) {
        super(...args);
        window.sockets.push(this);
      }
    };
  });
  await open(page);

  await context.setOffline(true);
  await loseConnection(page);
  await page.getByText("Sent text.").click();
  await page.keyboard.press("End");
  await page.keyboard.type(" Written offline.");
  await page.waitForTimeout(1500);
  await endSession(context);
  await context.setOffline(false);
  await page.reload();
  await notice(page).waitFor({ timeout: 30_000 });
  log("the sign-in screen tells of the changes");
  if ((await markdown()).includes("Written offline.")) throw new Error("already sent");

  // Signing in on another page: the changed one is sent without being shown.
  await page.goto(`/p/${other.id}`);
  await notice(page).waitFor({ timeout: 30_000 });
  await page.getByLabel("Email address").fill(ADMIN.email);
  await page.getByLabel("Password", { exact: true }).fill(ADMIN.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  for (let i = 0; !(await markdown()).includes("Written offline."); i++) {
    if (i === 60) throw new Error("the changes were not sent");
    await page.waitForTimeout(500);
  }
  if (!page.url().includes(other.id)) throw new Error(`not on the other page: ${page.url()}`);
  log("sent once signed in again, from another page");

  // Two tabs show the page. One changes it offline and is closed: the other one, which never
  // had the change, sends it before it says that nothing waits.
  const closed = await context.newPage();
  await open(page);
  await open(closed);
  await context.setOffline(true);
  for (const tab of [page, closed]) await loseConnection(tab);
  await closed.getByText("Sent text.").click();
  await closed.keyboard.press("End");
  await closed.keyboard.type(" From a closed tab.");
  await closed.waitForTimeout(1500);
  await closed.close();
  const waiting = () =>
    page.evaluate(() => Object.keys(localStorage).some((key) => key.startsWith("trameo.unsent.")));
  if (!(await waiting())) throw new Error("the change is not marked as waiting");
  await context.setOffline(false);
  for (let i = 0; await waiting(); i++) {
    if (i === 60) throw new Error("the mark stays");
    await page.waitForTimeout(500);
  }
  await page.waitForTimeout(500);
  if (!(await markdown()).includes("From a closed tab."))
    throw new Error("the mark is lifted, yet the server lacks the change");
  log("the change of a closed tab is sent by another one");

  // Everything sent: the end of the session erases the device.
  await open(page);
  await endSession(context);
  await page.reload();
  await page.getByRole("button", { name: "Sign in" }).waitFor({ timeout: 30_000 });
  await page.waitForTimeout(2000);
  if (await notice(page).isVisible()) throw new Error("nothing waits, yet the notice shows");
  const left = await page.evaluate(async () => (await indexedDB.databases()).map((d) => d.name));
  if (left.some((name) => name.startsWith("trameo:"))) throw new Error(`left: ${left}`);
  log("nothing left once everything is sent: OK");
} finally {
  await browser.close();
}
