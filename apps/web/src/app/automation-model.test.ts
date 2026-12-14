import { describe, expect, it } from "vitest";
import {
  applies,
  asGroup,
  changeList,
  fromGroup,
  mixesPlaces,
  moveStep,
  newId,
  removeStep,
  type Step,
  variablesFor,
  withoutSecrets,
} from "./automation-model.ts";

const notify = (id: string): Step => ({ id, type: "action", action: "core.notify", config: {} });
const create = (id: string, extra: Partial<Step> = {}): Step =>
  ({ id, type: "action", action: "core.create_page", config: {}, ...extra }) as Step;

const steps: Step[] = [
  create("create", { catch: [notify("warn")] } as Partial<Step>),
  {
    id: "check",
    type: "if",
    condition: { type: "core.compare", config: {} },
    then: [create("again"), notify("done")],
    else: [],
  },
];

const outputs = {
  trigger: ["page_id"],
  action: (action: string) => (action === "core.create_page" ? ["page_id"] : ["sent"]),
};

describe("automation steps", () => {
  it("gives new ids", () => {
    expect(newId(steps, "core.create_page")).toBe("create_page");
    expect(newId(steps, "create")).toBe("create2");
    expect(newId([], "")).toBe("step");
  });

  it("changes nested lists", () => {
    const added = changeList(steps, ["check", "else"], (list) => [...list, notify("other")]);
    expect((added[1] as Extract<Step, { type: "if" }>).else.map((s) => s.id)).toEqual(["other"]);
    const moved = moveStep(steps, ["check", "then"], "done", -1);
    expect((moved[1] as Extract<Step, { type: "if" }>).then.map((s) => s.id)).toEqual([
      "done",
      "again",
    ]);
    const removed = removeStep(steps, ["create", "catch"], "warn");
    expect("catch" in (removed[0] as Step)).toBe(false);
  });

  it("lists the variables a step can use", () => {
    expect(variablesFor(steps, ["check", "then"], 1, outputs)).toEqual([
      "trigger.page_id",
      "steps.create.page_id",
      "steps.again.page_id",
      "date",
      "time",
    ]);
    expect(variablesFor(steps, ["create", "catch"], 0, outputs)).toEqual([
      "trigger.page_id",
      "error.message",
      "error.step",
      "date",
      "time",
    ]);
  });

  it("shows conditions as a group when it can", () => {
    const leaf = { type: "core.compare", config: { left: "a" } };
    expect(asGroup(leaf)).toEqual({ mode: "all", items: [leaf] });
    expect(fromGroup({ mode: "any", items: [leaf, leaf] })).toEqual({ any: [leaf, leaf] });
    expect(fromGroup({ mode: "any", items: [leaf] })).toEqual(leaf);
    expect(asGroup({ not: leaf })).toBeNull();
  });

  it("tells when places mix, and drops secrets", () => {
    const where = (a: string) => (a === "core.notify" ? "server" : "both");
    expect(mixesPlaces(steps, where)).toBe(true);
    expect(mixesPlaces([create("a")], where)).toBe(false);
    const secret: Step[] = [
      { id: "h", type: "action", action: "x.hook", config: { token: { secret: true }, url: "u" } },
    ];
    expect((withoutSecrets(secret)[0] as Extract<Step, { type: "action" }>).config).toEqual({
      token: "",
      url: "u",
    });
  });
});

describe("applies", () => {
  it("shows only the settings of the chosen schedule", () => {
    const week = { every: "week" };
    expect(applies("core.schedule", "weekday", week)).toBe(true);
    expect(applies("core.schedule", "day", week)).toBe(false);
    expect(applies("core.schedule", "cron", week)).toBe(false);
    expect(applies("core.schedule", "time", { every: "cron" })).toBe(false);
    expect(applies("core.schedule", "cron", { every: "cron" })).toBe(true);
    expect(applies("core.schedule", "time", {})).toBe(true);
    expect(applies("core.date_reached", "days", {})).toBe(false);
    expect(applies("core.date_reached", "days", { when: "before" })).toBe(true);
    expect(applies("core.webhook_received", "secret", { check: "token" })).toBe(false);
    expect(applies("core.notify", "title", {})).toBe(true);
  });
});

describe("AI agent settings", () => {
  it("shows where it writes for the chosen mode", () => {
    expect(applies("core.ai_agent", "page", { mode: "append" })).toBe(true);
    expect(applies("core.ai_agent", "folder", { mode: "append" })).toBe(false);
    expect(applies("core.ai_agent", "page", { mode: "new_page" })).toBe(false);
    expect(applies("core.ai_agent", "title", { mode: "new_page" })).toBe(true);
    expect(applies("core.ai_agent", "prompt", {})).toBe(true);
  });
});
