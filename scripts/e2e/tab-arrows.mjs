/**
 * The tab bar when the tabs do not fit (#1018), in Chromium, Firefox and WebKit: no
 * scrollbar and no other height, an arrow at each end that hides tabs, the active tab in
 * view, and a tab dragged to a place that was out of view.
 *
 * Runs against a disposable Trameo whose administrator account exists:
 *   TRAMEO_URL=http://localhost:8080 TRAMEO_ADMIN_EMAIL=… TRAMEO_ADMIN_PASSWORD=… \
 *     node scripts/e2e/tab-arrows.mjs
 */
import { chromium, firefox, webkit } from "playwright-core";
import { BASE, check, log, ok, shareCookies, signIn } from "./harness.mjs";

const TABS = 20;
const LEFT = "Show the tabs on the left";
const RIGHT = "Show the tabs on the right";

const admin = await signIn();
const [space] = await ok(await admin.get("/api/v1/workspaces"), "workspaces");
const page = await ok(
  await admin.post(`/api/v1/workspaces/${space.id}/pages`, { data: { title: "Tab arrows" } }),
  "page",
);

const engines = { chromium, firefox, webkit };
for (const name of (process.env.E2E_BROWSERS ?? "chromium,firefox,webkit").split(",")) {
  const browser = await engines[name].launch();
  try {
    const context = await browser.newContext({
      baseURL: BASE,
      viewport: { width: 1280, height: 800 },
      reducedMotion: "reduce",
    });
    await shareCookies(admin, context);
    const tab = await context.newPage();
    await tab.goto(`/p/${page.id}`);
    const bar = tab.getByRole("tablist", { name: "Tabs" });
    await bar.waitFor();
    const left = tab.getByRole("button", { name: LEFT });
    const right = tab.getByRole("button", { name: RIGHT });
    const state = () =>
      bar.evaluate((list) => {
        const { left, right } = list.getBoundingClientRect();
        const active = list.querySelector("[aria-selected=true]").getBoundingClientRect();
        return {
          at: list.scrollLeft,
          end: list.scrollWidth - list.clientWidth,
          // The height the content has: a scrollbar would take some of it.
          bar: list.offsetHeight - list.clientHeight,
          height: list.parentElement.parentElement.offsetHeight,
          shown: active.left >= left - 1 && active.right <= right + 1,
        };
      });
    const until = async (what, test) => {
      for (let i = 0; i < 50; i++) {
        if (await test()) return check(true, `${name}: ${what}`);
        await tab.waitForTimeout(100);
      }
      check(false, `${name}: ${what} (${JSON.stringify(await state())})`);
    };
    const arrows = async () => [(await left.count()) === 1, (await right.count()) === 1].join();

    const before = await state();
    check((await arrows()) === "false,false", `${name}: no arrow while the tabs fit`);

    // Twenty tabs, as kept on the device; the last one is active.
    await tab.evaluate(
      ({ path, count }) => {
        const tabs = Array.from({ length: count }, (_, i) => ({
          id: crypto.randomUUID?.() ?? `00000000-0000-4000-8000-${String(i).padStart(12, "0")}`,
          path: i === count - 1 ? path : "/",
          title: `Tab ${i + 1}`,
          icon: null,
          workspaceId: null,
          back: [],
          forward: [],
          scroll: 0,
        }));
        const key = Object.keys(localStorage).find((one) => one.startsWith("trameo.tabs."));
        window.addEventListener("pagehide", () =>
          localStorage.setItem(key, JSON.stringify({ tabs, active: tabs.at(-1).id })),
        );
      },
      { path: `/p/${page.id}`, count: TABS },
    );
    await tab.reload();
    await bar.waitFor();
    await until("every tab is back", async () => (await bar.getByRole("tab").count()) === TABS);
    await until("the active tab is in view after a reload", async () => (await state()).shown);
    await until("only the left arrow, at the end", async () => (await arrows()) === "true,false");
    const full = await state();
    check(full.bar === 0 && full.height === before.height, `${name}: no scrollbar, same height`);
    check(
      await tab.getByRole("button", { name: "New tab (Alt+T)" }).isVisible(),
      `${name}: New tab stays visible`,
    );

    await left.click();
    await until("a click scrolls, and both arrows show", async () => {
      const now = await state();
      return now.at < full.end - 200 && (await arrows()) === "true,true";
    });
    // Held until the start of the list.
    const box = await left.boundingBox();
    await tab.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await tab.mouse.down();
    await until("held, it scrolls to the start", async () => (await state()).at === 0);
    await tab.mouse.up();
    await until(
      "only the right arrow, at the start",
      async () => (await arrows()) === "false,true",
    );

    await bar.hover();
    await tab.mouse.wheel(0, 300);
    await until("the wheel scrolls the tabs", async () => (await state()).at > 100);

    await tab.keyboard.press("Alt+1");
    await until("a tab chosen with the keyboard is in view", async () => {
      const now = await state();
      return now.at === 0 && now.shown;
    });

    // The first tab, dragged to the end of the bar and held there, then dropped.
    const first = await bar.getByRole("tab").first().getAttribute("data-tab-id");
    const from = await bar.getByRole("tab").first().boundingBox();
    const list = await bar.boundingBox();
    const y = from.y + from.height / 2;
    await tab.mouse.move(from.x + 30, y);
    await tab.mouse.down();
    await tab.mouse.move(from.x + 60, y, { steps: 4 });
    const edge = list.x + list.width - 20;
    await tab.mouse.move(edge, y, { steps: 8 });
    // A browser repeats the event while a real pointer is held still, not for this one. Two
    // moves: the first one on another tab only says that the former one was left.
    const hold = async () => {
      await tab.mouse.move(edge - 1, y);
      await tab.mouse.move(edge, y);
      await tab.mouse.move(edge - 1, y);
    };
    await until("a tab held near the end scrolls the bar", async () => {
      await hold();
      const now = await state();
      return now.at >= now.end - 1;
    });
    await hold();
    await tab.mouse.up();
    await until("and is dropped at a place that was out of view", async () => {
      const ids = await bar
        .getByRole("tab")
        .evaluateAll((tabs) => tabs.map((one) => one.getAttribute("data-tab-id")));
      return ids.indexOf(first) >= TABS - 2;
    });

    await tab.setViewportSize({ width: 900, height: 800 });
    for (let i = 0; i < TABS - 2; i++) await tab.keyboard.press("Alt+w");
    await until("no arrow once the tabs fit again", async () => (await arrows()) === "false,false");
  } finally {
    await browser.close();
  }
}
log("tab arrows: all checks passed");
