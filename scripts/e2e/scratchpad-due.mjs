/**
 * Due date of a scratchpad note (#474): no lifetime menu on the list, a new note takes the
 * default lifetime, and its due date is changed in the note and from the list, only between
 * tomorrow and 31 days from today.
 *
 * Runs against a disposable Trameo whose administrator account exists:
 *   TRAMEO_URL=http://localhost:8080 TRAMEO_ADMIN_EMAIL=… TRAMEO_ADMIN_PASSWORD=… \
 *     node scripts/e2e/scratchpad-due.mjs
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

/** `YYYY-MM-DD`, `days` after today, in the browser's time zone (UTC here). */
function dayIn(days) {
  const date = new Date();
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

const admin = await request.newContext({ baseURL: BASE });
const signIn = await admin.post("/api/v1/auth/login", { data: ADMIN });
if (!signIn.ok()) throw new Error(`admin sign-in: ${signIn.status()}`);

const browser = await chromium.launch();
try {
  const context = await browser.newContext({
    baseURL: BASE,
    viewport: { width: 1280, height: 900 },
    timezoneId: "UTC",
  });
  const { cookies } = await admin.storageState();
  await context.addCookies(cookies.map((cookie) => ({ ...cookie, secure: false })));
  const tab = await context.newPage();
  await tab.goto("/");

  const openScratchpad = () =>
    tab
      .getByRole("navigation", { name: "Main navigation" })
      .getByRole("button", { name: "Scratchpad", exact: true })
      .click();

  // The list has no lifetime menu; a new note takes the default lifetime (7 days).
  await openScratchpad();
  const newNote = tab.getByRole("button", { name: "New note", exact: true });
  await newNote.waitFor();
  check((await tab.getByLabel("Lifetime", { exact: true }).count()) === 0, "no lifetime menu");
  await newNote.click();
  await tab.waitForURL("**/p/**");
  const title = tab.getByLabel("Page title");
  await title.fill("Due date note");
  await title.press("Enter");
  await tab.getByRole("tab", { name: "Due date note", selected: true }).waitFor();

  // The open note shows its due date, between tomorrow and 31 days from today.
  const banner = tab.getByRole("note").filter({ hasText: "Scratchpad note" });
  const field = banner.getByLabel("Due date", { exact: true });
  await field.waitFor();
  check((await field.inputValue()) === dayIn(7), "the default lifetime gives the due date");
  check((await field.getAttribute("min")) === dayIn(1), "tomorrow at the earliest");
  check((await field.getAttribute("max")) === dayIn(31), "31 days from today at the latest");
  check(
    (await banner.getByRole("button", { name: /Postpone/ }).count()) === 0,
    "no Postpone action",
  );

  // Later, then earlier: kept. Out of range: not kept.
  await field.fill(dayIn(31));
  await field.blur();
  check((await field.inputValue()) === dayIn(31), "a later due date is kept");
  await field.fill(dayIn(1));
  await field.blur();
  check((await field.inputValue()) === dayIn(1), "an earlier due date is kept");
  await field.fill(dayIn(32));
  await field.blur();
  check((await field.inputValue()) === dayIn(1), "32 days from today is not kept");

  // From the list: its reminder date, and the due date in the note's actions.
  await openScratchpad();
  const row = tab
    .getByRole("list", { name: "Scratchpad notes" })
    .getByRole("listitem")
    .filter({ hasText: "Due date note" });
  await row.waitFor();
  check((await row.textContent()).includes("Reminder on"), "the list shows the reminder day");
  await row.getByRole("button", { name: "Due date Due date note" }).click();
  const popped = tab.getByRole("dialog").getByLabel("Due date", { exact: true });
  check((await popped.inputValue()) === dayIn(1), "the list opens the note's due date");
  await popped.fill(dayIn(12));
  await popped.blur();
  await tab.keyboard.press("Escape");
  await row.getByRole("button", { name: "Due date Due date note" }).click();
  check(
    (await tab.getByRole("dialog").getByLabel("Due date", { exact: true }).inputValue()) ===
      dayIn(12),
    "the due date changed from the list is kept",
  );
  log("all checks passed");
} finally {
  await browser.close();
}
