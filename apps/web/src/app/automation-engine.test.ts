import { describe, expect, it } from "vitest";
import {
  compare,
  type LocalAction,
  NeedsServer,
  resolve,
  runOnDevice,
  type Step,
  StepFailed,
  startsOnDevice,
} from "./automation-engine.ts";

const NOW = new Date(2026, 11, 14, 9, 5);

const action = (id: string, name: string, config = {}, extra: Partial<Step> = {}): Step => ({
  id,
  type: "action",
  action: name,
  config,
  ...extra,
});

describe("resolve", () => {
  it("replaces variables, keeping the type of a lone one", () => {
    const vars = { trigger: { n: 3, title: "Hi" }, steps: { a: { page_id: "p1" } } };
    expect(resolve("{{trigger.n}}", vars, NOW)).toBe(3);
    expect(resolve("#{{trigger.n}} {{trigger.title}}", vars, NOW)).toBe("#3 Hi");
    expect(resolve({ page: "{{steps.a.page_id}}" }, vars, NOW)).toEqual({ page: "p1" });
    expect(resolve("{{nothing}}", vars, NOW)).toBe("{{nothing}}");
    expect(resolve("{{date}} {{time}}", vars, NOW)).toBe("2026-12-14 09:05");
  });
});

describe("compare", () => {
  it("compares as the server does", () => {
    expect(compare("10", "greater", 5)).toBe(true);
    expect(compare(["a", "b"], "contains", "b")).toBe(true);
    expect(compare("Lisbon trip", "contains", "lisbon")).toBe(true);
    expect(compare("", "empty", null)).toBe(true);
    expect(compare(2, "equals", "2")).toBe(true);
    expect(compare("x", "differs", "y")).toBe(true);
  });
});

describe("startsOnDevice", () => {
  const local = (a: string) => a === "core.create_page";
  const steps = [action("c", "core.create_page"), action("n", "core.notify")];
  it("runs all-local definitions, and mixed ones in partial mode only", () => {
    expect(startsOnDevice([action("c", "core.create_page")], "online", local)).toBe(true);
    expect(startsOnDevice(steps, "online", local)).toBe(false);
    expect(startsOnDevice(steps, "partial", local)).toBe(true);
    expect(startsOnDevice([action("n", "core.notify")], "partial", local)).toBe(false);
  });
});

describe("runOnDevice", () => {
  const calls: string[] = [];
  const actions = (name: string): LocalAction | undefined => {
    if (name === "core.notify") return undefined;
    return async (config) => {
      calls.push(`${name}:${JSON.stringify(config)}`);
      if (name === "x.fail") throw new StepFailed("broken");
      if (name === "x.later") throw new NeedsServer(name);
      return { page_id: "new-page" };
    };
  };

  it("stops before the first step that needs the server, with the server's cursor", async () => {
    calls.length = 0;
    const result = await runOnDevice(
      [
        action("create", "core.create_page", { title: "{{trigger.title}}" }),
        {
          id: "big",
          type: "if",
          condition: { type: "core.compare", config: { left: 2, operator: "greater", right: 1 } },
          // biome-ignore lint/suspicious/noThenProperty: a branch, as definitions store it.
          then: [action("tell", "core.notify", { title: "{{steps.create.page_id}}" })],
          else: [],
        },
      ],
      { title: "Trip" },
      actions,
      () => NOW,
    );
    expect(calls).toEqual(['core.create_page:{"title":"Trip"}']);
    expect(result.finished).toBe(false);
    expect(result.cursor).toEqual([
      { path: [], i: 2, attempts: 0 },
      { path: [1, "then"], i: 0, attempts: 0 },
    ]);
    expect(result.variables.steps).toEqual({ create: { page_id: "new-page" } });
    expect(result.log.map((e) => [e.step, e.result])).toEqual([
      ["create", "ok"],
      ["big", true],
    ]);
  });

  it("runs to the end, error handlers included", async () => {
    const result = await runOnDevice(
      [
        action(
          "try",
          "x.fail",
          {},
          { catch: [action("after", "core.move_page", { m: "{{error.message}}" })] },
        ),
        action("last", "core.change_tags"),
      ],
      {},
      actions,
      () => NOW,
    );
    expect(result).toMatchObject({ finished: true, failed: false, cursor: [] });
    expect(result.log.map((e) => [e.step, e.result])).toEqual([
      ["try", "error"],
      ["after", "ok"],
      ["last", "ok"],
    ]);
  });

  it("fails without a handler, and hands over an action that needs the server", async () => {
    const failed = await runOnDevice([action("f", "x.fail")], {}, actions, () => NOW);
    expect(failed).toMatchObject({ finished: true, failed: true, error: "broken" });
    const later = await runOnDevice(
      [action("a", "core.create_page"), action("b", "x.later")],
      {},
      actions,
      () => NOW,
    );
    expect(later.finished).toBe(false);
    expect(later.cursor).toEqual([{ path: [], i: 1, attempts: 0 }]);
  });
});
