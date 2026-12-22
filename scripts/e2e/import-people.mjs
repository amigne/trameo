/**
 * People of an import mapped by hand (#26), in Chromium, Firefox and WebKit: an AFFiNE
 * export naming two accounts waits for answers; after a reload, the import window asks
 * again; one account goes to the administrator, the other is not kept.
 *
 * Runs against a disposable Trameo whose administrator account exists:
 *   TRAMEO_URL=http://localhost:8080 TRAMEO_ADMIN_EMAIL=… TRAMEO_ADMIN_PASSWORD=… \
 *     node scripts/e2e/import-people.mjs
 */
import { chromium, firefox, webkit } from "playwright-core";
import { zip } from "../docs-screenshots/content.mjs";
import { BASE, check, log, ok, shareCookies, signIn } from "./harness.mjs";

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

let counter = 0;
const id = () => `b${Date.now().toString(36)}${(counter++).toString(36)}`;
const text = (value) => ({ "$blocksuite:internal:text$": true, delta: [{ insert: value }] });
const block = (flavour, children = [], props = {}) => ({
  type: "block",
  id: id(),
  flavour,
  version: 1,
  props,
  children,
});

/** An AFFiNE snapshot export: a page holding a database whose rows name two accounts. */
function snapshot(title) {
  const rows = [
    block("affine:paragraph", [], { type: "text", text: text("Plan") }),
    block("affine:paragraph", [], { type: "text", text: text("Budget") }),
  ];
  const database = block("affine:database", rows, {
    title: text(`${title} tasks`),
    columns: [{ id: "c1", name: "Owner", type: "member", data: {} }],
    cells: {
      [rows[0].id]: { c1: { value: ["affine-user-1"] } },
      [rows[1].id]: { c1: { value: ["affine-user-2", "affine-user-1"] } },
    },
    views: [{ id: "v", name: "Table", mode: "table", columns: [] }],
  });
  const doc = {
    type: "page",
    meta: { id: "D", title, createDate: 1, tags: [] },
    blocks: block("affine:page", [block("affine:note", [database])], { title: text(title) }),
  };
  return zip({ [`${title}-D.snapshot.json`]: JSON.stringify(doc) });
}

const admin = await signIn();
const [space] = await ok(await admin.get("/api/v1/workspaces"), "workspaces");
const me = await ok(await admin.get("/api/v1/auth/session"), "session");
const myName = me.user.name || me.user.email;

async function job(jobId, until) {
  for (let i = 0; ; i++) {
    const state = await ok(await admin.get(`/api/v1/imports/${jobId}`), "import status");
    if (until(state.status)) return state;
    if (state.status === "failed" || i > 120) throw new Error(`import: ${state.status}`);
    await sleep(500);
  }
}

for (const [name, engine] of [
  ["chromium", chromium],
  ["firefox", firefox],
  ["webkit", webkit],
]) {
  const title = `People${name}${Date.now()}`;
  const started = await ok(
    await admin.post(`/api/v1/workspaces/${space.id}/imports?source=affine&name=${title}.zip`, {
      headers: { "content-type": "application/zip" },
      data: snapshot(title),
    }),
    "import",
  );
  const waiting = await job(started.id, (status) => status === "waiting");
  check(waiting.report.people.length === 2, `${name}: the import waits for two accounts`);
  const browser = await engine.launch();
  try {
    const context = await browser.newContext({ baseURL: BASE });
    await shareCookies(admin, context);
    const tab = await context.newPage();
    // As after a reload: the import window shows the question again.
    await tab.goto("/");
    await tab.getByRole("button", { name: /^Workspace: .*\. Switch workspace$/ }).click();
    await tab.getByRole("menuitem", { name: "Import notes…" }).click();
    const dialog = tab.getByRole("dialog", { name: "Import notes" });
    const first = dialog.getByLabel("Member for AFFiNE affine-user-1");
    await first.waitFor();
    check(true, `${name}: the import window asks about the people`);
    check(
      (await dialog.getByText("2 values, in Owner").count()) === 1,
      `${name}: the most used account comes with its count`,
    );
    await first.selectOption({ label: myName });
    await dialog
      .getByLabel("Member for AFFiNE affine-user-2")
      .selectOption({ label: "Do not keep" });
    await dialog.getByRole("button", { name: "Continue" }).click();
    await dialog.getByRole("button", { name: "Open the folder" }).waitFor({ timeout: 60_000 });
    const done = await job(started.id, (status) => status === "done");
    check(
      done.report.warnings.some((w) => w.includes("AFFiNE affine-user-2")),
      `${name}: the account not kept is in the report`,
    );
    const pages = await ok(await admin.get(`/api/v1/workspaces/${space.id}/pages`), "pages");
    const database = pages.find((p) => p.title === `${title} tasks`);
    check(database, `${name}: the database is imported`);
    const csv = await (await admin.get(`/api/v1/pages/${database.id}/csv`)).text();
    check(
      csv.split("\n").filter((line) => line.includes(myName)).length === 2,
      `${name}: both rows name the member chosen`,
    );
  } finally {
    await browser.close();
  }
}
log("import people: all checks passed");
