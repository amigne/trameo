/**
 * Place of the formatting bar (#1042): at the bottom of the visible area when text is
 * selected by touch, above the selection with a mouse.
 *
 * Runs against a disposable Trameo whose administrator account exists:
 *   TRAMEO_URL=http://localhost:8080 TRAMEO_ADMIN_EMAIL=… TRAMEO_ADMIN_PASSWORD=… \
 *     node scripts/e2e/touch-formatting-bar.mjs
 */
import { chromium, request } from "playwright-core";
import { zip } from "../docs-screenshots/content.mjs";
import { BASE, check, log, ok, shareCookies, signIn } from "./harness.mjs";

const PHONE = { width: 390, height: 844 };

const admin = await signIn();
await ok(
  await admin.patch("/api/v1/me", { data: { preferences: { locale: "en-US" } } }),
  "language",
);

/** A page shared with someone who can only comment it. */
async function commentedPage() {
  const email = `touch-${Date.now()}@example.com`;
  const password = "commenter guest password";
  const space = await ok(
    await admin.post("/api/v1/workspaces", { data: { name: `Touch ${Date.now()}` } }),
    "workspace",
  );
  const invitation = await ok(
    await admin.post("/api/v1/invitations", { data: { email } }),
    "invitation",
  );
  const guest = await request.newContext({ baseURL: BASE });
  const user = await ok(
    await guest.post(`/api/v1/invitations/token/${invitation.token}/accept`, {
      data: { name: "Commenter", password },
    }),
    "accept",
  );
  await ok(
    await admin.post(`/api/v1/workspaces/${space.id}/members`, {
      data: { email, role: "commenter" },
    }),
    "add member",
  );
  const job = await ok(
    await admin.post(`/api/v1/workspaces/${space.id}/imports?source=markdown&name=p.zip`, {
      headers: { "content-type": "application/zip" },
      data: zip({ "Touch/Shared.md": "# Shared\n\nLine1 of the page\n" }),
    }),
    "import",
  );
  for (let i = 0; ; i++) {
    const state = await ok(await admin.get(`/api/v1/imports/${job.id}`), "import status");
    if (state.status === "done") break;
    if (state.status === "failed" || i > 120) throw new Error(`import: ${state.status}`);
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  const pages = await ok(await admin.get(`/api/v1/workspaces/${space.id}/pages`), "pages");
  return { guest, user, space, page: pages.find((p) => p.title === "Shared") };
}

const browser = await chromium.launch();
try {
  const desktop = await browser.newContext({
    baseURL: BASE,
    viewport: { width: 1280, height: 800 },
  });
  await shareCookies(admin, desktop);
  const writer = await desktop.newPage();
  await writer.goto("/");
  await writer.getByRole("button", { name: "New page", exact: true }).first().click();
  await writer.keyboard.type(`Formatting bar ${Date.now()}`);
  await writer.keyboard.press("Enter");
  await writer.locator(".ProseMirror").first().click();
  for (let i = 0; i < 40; i++) {
    await writer.keyboard.type(`Line${i} of the page`);
    await writer.keyboard.press("Enter");
  }
  await writer.waitForTimeout(1500);
  const address = writer.url();
  // Its cursor would be shown in the page, and could split a word to select.
  await desktop.close();

  const context = await browser.newContext({
    baseURL: BASE,
    viewport: PHONE,
    isMobile: true,
    hasTouch: true,
  });
  await shareCookies(admin, context);
  const tab = await context.newPage();
  await tab.goto(address);
  const bar = tab.getByRole("toolbar", { name: "Formatting", exact: true });
  const line = (n) => tab.locator(".ProseMirror p", { hasText: `Line${n} ` }).first();
  await line(0).waitFor();

  /**
   * Selects the first word of a line, as a long press does: a touch, then the selection.
   * The editor restores its own selection after the focus, late on a slow machine (#1110):
   * the word is selected again when that undid it. A selection that holds must show the bar.
   */
  const selectByTouch = async (n) => {
    await tab.locator(".ProseMirror[contenteditable=true]").first().waitFor();
    await line(n).evaluate((p) => {
      p.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, pointerType: "touch" }));
      p.closest(".ProseMirror").focus({ preventScroll: true });
    });
    const deadline = Date.now() + 30_000;
    let held = false;
    while (!held) {
      if (Date.now() > deadline) throw new Error(`the selection of line ${n} does not hold`);
      await tab.waitForTimeout(100);
      await line(n).evaluate((p) => {
        const text = document.createTreeWalker(p, NodeFilter.SHOW_TEXT).nextNode();
        getSelection().setBaseAndExtent(text, 0, text, text.data.indexOf(" "));
      });
      await tab.waitForTimeout(400);
      held = await tab.evaluate((word) => getSelection().toString() === word, `Line${n}`);
    }
    await bar.waitFor();
    await tab.waitForTimeout(400);
  };
  const unselect = async () => {
    await tab.waitForTimeout(100);
    await tab.evaluate(() => getSelection().collapseToEnd());
    await tab.locator(".trameo-bubble").waitFor({ state: "detached" });
  };
  const box = () => tab.locator(".trameo-bubble").boundingBox();
  const selected = () => tab.evaluate(() => getSelection().toString());
  const selectionBottom = () =>
    tab.evaluate(() => getSelection().getRangeAt(0).getBoundingClientRect().bottom);
  const atBottom = async (what) => {
    const { x, y, width, height } = await box();
    const screen = tab.viewportSize();
    check(
      Math.abs(y + height - screen.height) < 1 && x === 0 && Math.abs(width - screen.width) < 1,
      `${what}: across the bottom (${Math.round(y)} to ${Math.round(y + height)} of ${screen.height})`,
    );
    check((await selectionBottom()) + 20 < y, `${what}: the selected text is not covered`);
  };

  await selectByTouch(1);
  await atBottom("selected by touch");
  const before = await selected();

  // Every button can be reached: the bar scrolls sideways.
  const row = await bar.evaluate((e) => ({ seen: e.clientWidth, all: e.scrollWidth }));
  const last = bar.getByRole("button").last();
  await last.scrollIntoViewIfNeeded();
  const end = await last.boundingBox();
  check(
    row.all > row.seen && end.x + end.width <= PHONE.width,
    `the bar scrolls sideways (${row.all} px in ${row.seen})`,
  );

  await bar.getByRole("button", { name: "Bold", exact: true }).tap();
  check((await selected()) === before, "a tap on a button keeps the selection");
  check((await line(1).locator("strong").count()) === 1, "the text is in bold");
  await bar.getByRole("button", { name: "Color and highlight", exact: true }).tap();
  await tab.waitForTimeout(200);
  await atBottom("panel of the colors");
  await tab.locator(".trameo-bubble").getByRole("button", { name: "Yellow" }).last().tap();
  check((await selected()) === before, "a color keeps the selection");

  // The keyboard makes the application shorter; turning the phone changes both sizes.
  await unselect();
  check(true, "nothing selected: no bar");
  await selectByTouch(12);
  await tab.setViewportSize({ width: 390, height: 420 });
  await tab.waitForTimeout(300);
  await atBottom("keyboard open");
  await tab.setViewportSize(PHONE);
  await tab.waitForTimeout(300);
  await atBottom("keyboard closed");
  await tab.setViewportSize({ width: 844, height: 390 });
  await tab.waitForTimeout(300);
  await atBottom("phone turned");
  await tab.setViewportSize(PHONE);

  // The last line of the page.
  await line(39).evaluate((p) => p.scrollIntoView({ block: "end" }));
  await selectByTouch(39);
  await atBottom("last line");

  // The link editor takes the focus: it stays, and the text keeps its link.
  await bar.getByRole("button", { name: "Link", exact: true }).tap();
  const input = tab.getByLabel("Link address");
  await input.fill("example.org");
  await tab.setViewportSize({ width: 390, height: 420 });
  await tab.waitForTimeout(300);
  await atBottom("link, keyboard open");
  await tab.getByRole("button", { name: "OK", exact: true }).tap();
  check((await line(39).locator("a").count()) === 1, "the link is set");
  await tab.setViewportSize(PHONE);

  // A mouse on the same device: above the selection.
  await unselect();
  await tab.waitForTimeout(300);
  await line(5).evaluate((p) => p.scrollIntoView({ block: "center" }));
  const word = await line(5).boundingBox();
  await tab.mouse.dblclick(word.x + 10, word.y + word.height / 2);
  await bar.waitFor();
  await tab.waitForTimeout(400);
  check((await selected()).trim() === "Line5", "a word selected with a mouse");
  const above = await box();
  check(
    above.y + above.height <= word.y + 2 && above.y > 0,
    `selected with a mouse: above the text (${Math.round(above.y)}, text at ${Math.round(word.y)})`,
  );
  check(
    (await tab.locator(".trameo-bubble[data-docked]").count()) === 0,
    "selected with a mouse: the usual bar",
  );
  await selectByTouch(5);
  await atBottom("the same word by touch");
  await tab.mouse.dblclick(word.x + 10, word.y + word.height / 2);
  await tab.waitForTimeout(400);
  check((await box()).y + above.height <= word.y + 2, "the same word with a mouse: above it");

  // The Comment button of a page open for reading only.
  const { guest, user, space, page } = await commentedPage();
  const reading = await browser.newContext({
    baseURL: BASE,
    viewport: PHONE,
    isMobile: true,
    hasTouch: true,
  });
  await shareCookies(guest, reading);
  await reading.addInitScript(
    ([key, id]) => localStorage.setItem(key, id),
    [`trameo.workspace.${user.id}`, JSON.stringify(space.id)],
  );
  const reader = await reading.newPage();
  await reader.goto(`/p/${page.id}`);
  const text = reader.locator(".ProseMirror p", { hasText: "Line1" });
  await text.waitFor();
  await text.evaluate((p) => {
    p.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, pointerType: "touch" }));
    const node = document.createTreeWalker(p, NodeFilter.SHOW_TEXT).nextNode();
    getSelection().setBaseAndExtent(node, 0, node, 5);
  });
  const comment = reader.locator(".trameo-bubble[data-docked]");
  await comment.waitFor();
  await reader.waitForTimeout(400);
  const place = await comment.boundingBox();
  check(
    Math.abs(place.y + place.height - PHONE.height) < 1,
    `reading only: Comment at the bottom (${Math.round(place.y)})`,
  );
  await comment.getByRole("button", { name: "Comment", exact: true }).tap();
  await reader.getByRole("textbox").first().waitFor();
  check(true, "reading only: Comment opens the comment");
  await guest.dispose();
  log("touch formatting bar: all checks passed");
} finally {
  await browser.close();
  await admin.dispose();
}
