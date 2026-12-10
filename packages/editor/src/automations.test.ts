import { describe, expect, it } from "vitest";
import { AutomationCatalog } from "./automations.ts";
import { defineModule } from "./contract.ts";

const demo = defineModule({
  id: "demo",
  name: "Demo",
  automations: {
    triggers: [{ id: "x.demo.ping", label: "Ping", where: "both", personal: true }],
    conditions: [{ id: "x.demo.always", label: "Always", where: "local", check: () => true }],
    actions: [
      { id: "x.demo.local", label: "Local", where: "local", run: async () => ({ done: true }) },
      { id: "x.demo.server", label: "Server", where: "server" },
    ],
  },
});

describe("AutomationCatalog", () => {
  it("gathers the entries of the modules", () => {
    const catalog = new AutomationCatalog([demo]);
    expect(catalog.refused).toEqual([]);
    expect(catalog.triggers.get("x.demo.ping")?.module).toBe("demo");
    expect(catalog.runsLocally("action", "x.demo.local")).toBe(true);
    expect(catalog.runsLocally("action", "x.demo.server")).toBe(false);
    expect(catalog.runsLocally("condition", "x.demo.always")).toBe(true);
    expect(catalog.runsLocally("action", "x.unknown")).toBe(false);
  });

  it("refuses modules whose ids do not start with x. or clash", () => {
    const unprefixed = defineModule({
      id: "bad",
      name: "Bad",
      automations: { actions: [{ id: "bad.write", label: "Write", where: "server" }] },
    });
    const clash = defineModule({
      id: "other",
      name: "Other",
      automations: { actions: [{ id: "x.demo.local", label: "Again", where: "local" }] },
    });
    const core = defineModule({
      id: "core",
      name: "Core",
      automations: { actions: [{ id: "core.notify", label: "Notify", where: "server" }] },
    });
    const catalog = new AutomationCatalog([core, demo, unprefixed, clash]);
    expect(catalog.refused).toEqual([
      "module “bad”: “bad.write” must start with “x.”",
      "module “other”: “x.demo.local” is already declared by “demo”",
    ]);
    expect(catalog.actions.get("core.notify")?.module).toBe("core");
    expect(catalog.actions.get("x.demo.local")?.entry.label).toBe("Local");
  });
});
