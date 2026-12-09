import { expect, describe as group, it } from "vitest";
import {
  activate,
  activeTab,
  closeTab,
  cycle,
  describe,
  goBack,
  goForward,
  initialTabs,
  MAX_TABS,
  moveTab,
  openTab,
  parseTabs,
  rememberScroll,
  restore,
  type TabsState,
  visit,
} from "./tabs-model.ts";

const paths = (state: TabsState) => state.tabs.map((t) => t.path);

group("tabs (#186)", () => {
  it("keeps a history per tab", () => {
    let state = initialTabs("a", "/p/1", "w1");
    state = visit(state, "/p/2", "w1");
    state = visit(state, "/p/3", "w1");
    expect(activeTab(state).back).toEqual(["/p/1", "/p/2"]);
    state = goBack(state);
    expect(activeTab(state).path).toBe("/p/2");
    expect(activeTab(state).forward).toEqual(["/p/3"]);
    state = goForward(state);
    expect(activeTab(state).path).toBe("/p/3");
    // Another tab has its own.
    state = openTab(state, "b", "/p/9", "w2") ?? state;
    expect(activeTab(state).back).toEqual([]);
    state = activate(state, "a");
    expect(activeTab(state).back).toEqual(["/p/1", "/p/2"]);
  });

  it("follows the browser's back and forward buttons", () => {
    let state = initialTabs("a", "/p/1", "w1");
    state = visit(state, "/p/2", "w1");
    state = visit(state, "/p/1", "w1");
    expect(activeTab(state).path).toBe("/p/1");
    expect(activeTab(state).forward).toEqual(["/p/2"]);
    state = visit(state, "/p/2", "w1");
    expect(activeTab(state).back).toEqual(["/p/1"]);
    // Somewhere new drops the forward history.
    state = goBack(state);
    state = visit(state, "/p/5", "w1");
    expect(activeTab(state).forward).toEqual([]);
    // The home of a new tab is not kept to go back to.
    state = openTab(state, "b", "/", "w1") ?? state;
    state = visit(state, "/p/1", "w1");
    expect(activeTab(state).back).toEqual([]);
  });

  it("opens a tab after the active one, up to the limit", () => {
    let state = initialTabs("a", "/p/1", "w1");
    state = openTab(state, "b", "/p/2", "w1") ?? state;
    state = activate(state, "a");
    state = openTab(state, "c", "/p/3", "w2", { background: true }) ?? state;
    expect(paths(state)).toEqual(["/p/1", "/p/3", "/p/2"]);
    expect(state.active).toBe("a");
    for (let i = state.tabs.length; i < MAX_TABS; i++) {
      state = openTab(state, `t${i}`, `/p/${i}`, null) ?? state;
    }
    expect(state.tabs).toHaveLength(MAX_TABS);
    expect(openTab(state, "x", "/p/x", null)).toBeNull();
  });

  it("closes a tab and shows its neighbour, a new tab after the last one", () => {
    let state = initialTabs("a", "/p/1", "w1");
    state = openTab(state, "b", "/p/2", "w1") ?? state;
    state = openTab(state, "c", "/p/3", "w1") ?? state;
    state = activate(state, "b");
    state = closeTab(state, "b", "new");
    expect(state.active).toBe("c");
    state = closeTab(state, "c", "new");
    expect(state.active).toBe("a");
    state = closeTab(state, "a", "new");
    expect(state.tabs).toEqual([
      expect.objectContaining({ id: "new", path: "/", workspaceId: "w1" }),
    ]);
  });

  it("switches, cycles and reorders tabs", () => {
    let state = initialTabs("a", "/p/1", null);
    state = openTab(state, "b", "/p/2", null) ?? state;
    state = openTab(state, "c", "/p/3", null) ?? state;
    expect(cycle(state, 1).active).toBe("a");
    expect(cycle(state, -1).active).toBe("b");
    expect(paths(moveTab(state, "c", 0))).toEqual(["/p/3", "/p/1", "/p/2"]);
    expect(paths(moveTab(state, "a", 99))).toEqual(["/p/2", "/p/3", "/p/1"]);
  });

  it("keeps the title, the icon and the scroll of a tab", () => {
    let state = initialTabs("a", "/p/1", "w1");
    state = describe(state, "a", "Budget", "📊");
    state = rememberScroll(state, "a", 420);
    expect(activeTab(state)).toMatchObject({ title: "Budget", icon: "📊", scroll: 420 });
    // A new address starts at the top.
    expect(activeTab(visit(state, "/p/2", "w1")).scroll).toBe(0);
  });

  it("restores saved tabs, and opens a followed link in the active tab", () => {
    let saved = initialTabs("a", "/p/1", "w1");
    saved = openTab(saved, "b", "/p/2", "w2") ?? saved;
    const stored = parseTabs(JSON.parse(JSON.stringify(saved)));
    expect(stored).toEqual(saved);
    if (!stored) return;
    expect(restore(stored, "/p/1", "w1").active).toBe("a");
    expect(restore(stored, "/", null).active).toBe("b");
    const followed = restore(stored, "/p/7", "w1");
    expect(activeTab(followed)).toMatchObject({ id: "b", path: "/p/7", back: ["/p/2"] });
    expect(parseTabs({ tabs: [{ id: 1 }], active: "x" })).toBeNull();
    expect(parseTabs(null)).toBeNull();
  });
});
