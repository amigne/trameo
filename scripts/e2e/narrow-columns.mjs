/**
 * Narrow table columns (#436): a column narrower than its label keeps the label inside
 * it, with the type icon visible, the name cut and given whole on hover.
 *
 * Runs against a disposable Trameo whose administrator account exists:
 *   TRAMEO_URL=http://localhost:8080 TRAMEO_ADMIN_EMAIL=… TRAMEO_ADMIN_PASSWORD=… \
 *     node scripts/e2e/narrow-columns.mjs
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

const admin = await request.newContext({ baseURL: BASE });
const login = await admin.post("/api/v1/auth/login", { data: ADMIN });
if (!login.ok()) throw new Error(`admin sign-in: ${login.status()}`);

const NAME = "A very long equipment type name";
const NEXT = "Criticality";
const browser = await chromium.launch();
try {
  const context = await browser.newContext({
    baseURL: BASE,
    viewport: { width: 1280, height: 800 },
  });
  const { cookies } = await admin.storageState();
  await context.addCookies(cookies.map((cookie) => ({ ...cookie, secure: false })));
  const tab = await context.newPage();
  await tab.goto("/");
  await tab.getByRole("button", { name: "New database", exact: true }).click();
  const title = tab.getByLabel("Database title");
  await title.waitFor();
  await title.fill(`Inventory ${Date.now()}`);
  await title.press("Enter");
  for (const name of [NAME, NEXT]) {
    await tab.getByRole("button", { name: "Add a column" }).click();
    await tab.getByLabel("Property name").fill(name);
    await tab.getByRole("radio", { name: "Text", exact: true }).click();
    await tab.getByRole("button", { name: "Create", exact: true }).click();
    await tab.getByRole("columnheader", { name: name }).waitFor();
  }

  // Narrow the first column well below the width of its name.
  const header = tab.getByRole("columnheader", { name: NAME });
  const handle = header.locator(`[data-resize="${NAME}"]`);
  const box = await handle.boundingBox();
  if (!box) throw new Error("no resize handle");
  await tab.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await tab.mouse.down();
  await tab.mouse.move(box.x - 140, box.y + box.height / 2, { steps: 10 });
  await tab.mouse.up();

  const cell = await header.boundingBox();
  const label = header.getByRole("button", { name: NAME });
  const labelBox = await label.boundingBox();
  check(cell && labelBox, "the column and its label are shown");
  check(cell.width < 120, `the column is narrow (${Math.round(cell.width)} px)`);
  check(
    labelBox.x + labelBox.width <= cell.x + cell.width + 0.5,
    "the label stays inside its column",
  );
  const next = await tab
    .getByRole("columnheader", { name: NEXT })
    .getByRole("button")
    .boundingBox();
  check(next && labelBox.x + labelBox.width <= next.x, "the label does not cover the next header");
  const icon = await label.locator("svg").first().boundingBox();
  check(
    icon && icon.width > 0 && icon.x + icon.width <= cell.x + cell.width,
    "the type icon stays visible",
  );
  const cut = await label
    .locator("span")
    .first()
    .evaluate((span) => span.scrollWidth > span.clientWidth);
  check(cut, "the name is cut");
  check((await label.getAttribute("title")) === NAME, "the whole name is given on hover");

  // A short name leaves the rest of its header free: the column can be dragged by it.
  const order = () =>
    tab.locator("thead th[data-column]").evaluateAll((ths) => ths.map((th) => th.dataset.column));
  const shortHeader = tab.getByRole("columnheader", { name: NEXT });
  const shortCell = await shortHeader.boundingBox();
  const shortLabel = await shortHeader.getByRole("button", { name: NEXT }).boundingBox();
  check(
    shortCell && shortLabel && shortLabel.width < shortCell.width - 40,
    "a short label leaves room in its header",
  );
  const before = await order();
  await shortHeader.dragTo(tab.getByRole("columnheader", { name: NAME }), {
    sourcePosition: { x: shortCell.width - 30, y: shortCell.height / 2 },
    targetPosition: { x: 8, y: 10 },
  });
  const deadline = Date.now() + 10_000;
  while ((await order()).indexOf(NEXT) > (await order()).indexOf(NAME)) {
    if (Date.now() > deadline) throw new Error("failed: the column is moved by its header");
    await tab.waitForTimeout(200);
  }
  check(
    true,
    `a column is dragged by its header (${before.join(", ")} → ${(await order()).join(", ")})`,
  );
} finally {
  await browser.close();
}
log("narrow columns: all checks passed");
