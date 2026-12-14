/**
 * Automation catalogs on the device (ADR 0044, #226): the triggers, conditions and actions
 * the installed modules add, checked like on the server.
 *
 * The ids of a module other than the core start with `x.`; a module that breaks this rule,
 * or reuses an id already declared, has its automation entries refused as a whole (its
 * blocks stay).
 */
import type {
  AutomationAction,
  AutomationCondition,
  AutomationEntry,
  AutomationTrigger,
  TrameoModule,
} from "./contract.ts";
import { apiRefusal } from "./module-api-version.ts";

export const CORE_MODULE = "core";
export const EXTERNAL_PREFIX = "x.";

export interface Owned<T extends AutomationEntry> {
  readonly entry: T;
  readonly module: string;
}

export class AutomationCatalog {
  readonly triggers: ReadonlyMap<string, Owned<AutomationTrigger>>;
  readonly conditions: ReadonlyMap<string, Owned<AutomationCondition>>;
  readonly actions: ReadonlyMap<string, Owned<AutomationAction>>;
  /** Why the refused modules were refused. */
  readonly refused: readonly string[];

  constructor(modules: readonly TrameoModule[]) {
    const triggers = new Map<string, Owned<AutomationTrigger>>();
    const conditions = new Map<string, Owned<AutomationCondition>>();
    const actions = new Map<string, Owned<AutomationAction>>();
    const refused: string[] = [];
    for (const module of modules) {
      const given = module.automations;
      if (!given) continue;
      const outside = apiRefusal(module.id, module.api);
      if (outside) {
        refused.push(outside);
        continue;
      }
      const parts: [Map<string, Owned<AutomationEntry>>, readonly AutomationEntry[]][] = [
        [triggers, given.triggers ?? []],
        [conditions, given.conditions ?? []],
        [actions, given.actions ?? []],
      ];
      const problem = check(module.id, parts);
      if (problem) {
        refused.push(problem);
        continue;
      }
      for (const [into, entries] of parts) {
        for (const entry of entries) into.set(entry.id, { entry, module: module.id });
      }
    }
    this.triggers = triggers;
    this.conditions = conditions;
    this.actions = actions;
    this.refused = refused;
  }

  /** Whether the device can run this action or check this condition without a network. */
  runsLocally(kind: "condition" | "action", id: string): boolean {
    const found = kind === "action" ? this.actions.get(id) : this.conditions.get(id);
    if (!found || found.entry.where === "server") return false;
    return kind === "action"
      ? typeof (found.entry as AutomationAction).run === "function"
      : typeof (found.entry as AutomationCondition).check === "function";
  }
}

function check(
  moduleId: string,
  parts: [Map<string, Owned<AutomationEntry>>, readonly AutomationEntry[]][],
): string | null {
  for (const [into, entries] of parts) {
    const seen = new Set<string>();
    for (const entry of entries) {
      if (
        moduleId !== CORE_MODULE &&
        (!entry.id.startsWith(EXTERNAL_PREFIX) || entry.id.length <= EXTERNAL_PREFIX.length)
      ) {
        return `module “${moduleId}”: “${entry.id}” must start with “${EXTERNAL_PREFIX}”`;
      }
      const owner = into.get(entry.id)?.module ?? (seen.has(entry.id) ? moduleId : null);
      if (owner) return `module “${moduleId}”: “${entry.id}” is already declared by “${owner}”`;
      seen.add(entry.id);
    }
  }
  return null;
}
