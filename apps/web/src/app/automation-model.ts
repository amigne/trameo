/**
 * The steps of an automation as the editor changes them (#251, ADR 0044): actions with
 * their error handler, if / then / else branches, conditions. Pure functions, tested apart.
 */

export type Config = Record<string, unknown>;

export interface LeafCondition {
  type: string;
  config?: Config;
}
export type Condition =
  | LeafCondition
  | { all: Condition[] }
  | { any: Condition[] }
  | { not: Condition };

export interface ActionStep {
  id: string;
  type: "action";
  action: string;
  config: Config;
  catch?: Step[];
}
export interface IfStep {
  id: string;
  type: "if";
  condition: Condition;
  then: Step[];
  else: Step[];
}
export type Step = ActionStep | IfStep;

/** Where a list of steps sits: the top level, or a branch of a step. */
export type Branch = "then" | "else" | "catch";
export type ListPath = readonly (string | Branch)[];

export function allSteps(steps: readonly Step[]): Step[] {
  return steps.flatMap((step) => [
    step,
    ...(step.type === "if"
      ? [...allSteps(step.then), ...allSteps(step.else)]
      : allSteps(step.catch ?? [])),
  ]);
}

/** An id not used yet in the automation: `create`, `create2`… */
export function newId(steps: readonly Step[], base: string): string {
  const used = new Set(allSteps(steps).map((s) => s.id));
  const stem =
    base
      .replace(/^[a-z]+\./, "")
      .replace(/[^a-zA-Z0-9_]/g, "_")
      .slice(0, 32) || "step";
  if (!used.has(stem)) return stem;
  let n = 2;
  while (used.has(`${stem}${n}`)) n += 1;
  return `${stem}${n}`;
}

function childList(step: Step, branch: Branch): Step[] {
  if (step.type === "if") return branch === "else" ? step.else : step.then;
  return step.catch ?? [];
}

function withChild(step: Step, branch: Branch, list: Step[]): Step {
  if (step.type === "if")
    return branch === "else" ? { ...step, else: list } : { ...step, then: list };
  return list.length > 0 ? { ...step, catch: list } : withoutCatch(step);
}

function withoutCatch(step: ActionStep): ActionStep {
  const { catch: _dropped, ...rest } = step;
  return rest;
}

/** The steps with the list at `path` replaced by `change(list)`. */
export function changeList(
  steps: readonly Step[],
  path: ListPath,
  change: (list: Step[]) => Step[],
): Step[] {
  if (path.length === 0) return change([...steps]);
  const [id, branch, ...rest] = path as [string, Branch, ...(string | Branch)[]];
  return steps.map((step) =>
    step.id === id
      ? withChild(step, branch, changeList(childList(step, branch), rest, change))
      : step.type === "if"
        ? {
            ...step,
            then: changeList(step.then, path, change),
            else: changeList(step.else, path, change),
          }
        : step.catch
          ? { ...step, catch: changeList(step.catch, path, change) }
          : step,
  );
}

export function replaceStep(steps: readonly Step[], path: ListPath, next: Step): Step[] {
  return changeList(steps, path, (list) => list.map((s) => (s.id === next.id ? next : s)));
}

export function removeStep(steps: readonly Step[], path: ListPath, id: string): Step[] {
  return changeList(steps, path, (list) => list.filter((s) => s.id !== id));
}

export function moveStep(
  steps: readonly Step[],
  path: ListPath,
  id: string,
  delta: -1 | 1,
): Step[] {
  return changeList(steps, path, (list) => {
    const index = list.findIndex((s) => s.id === id);
    const target = index + delta;
    if (index < 0 || target < 0 || target >= list.length) return list;
    const next = [...list];
    [next[index], next[target]] = [next[target] as Step, next[index] as Step];
    return next;
  });
}

/** What a condition editor shows: a group of simple conditions, all or any of them. A
 * condition it cannot show that way (a `not`, nested groups) is kept as it is. */
export interface ConditionGroup {
  mode: "all" | "any";
  items: LeafCondition[];
}

export function isLeaf(condition: Condition): condition is LeafCondition {
  return "type" in condition;
}

export function asGroup(condition: Condition): ConditionGroup | null {
  if (isLeaf(condition)) return { mode: "all", items: [condition] };
  if ("all" in condition && condition.all.every(isLeaf))
    return { mode: "all", items: condition.all as LeafCondition[] };
  if ("any" in condition && condition.any.every(isLeaf))
    return { mode: "any", items: condition.any as LeafCondition[] };
  return null;
}

export function fromGroup(group: ConditionGroup): Condition {
  if (group.items.length === 1) return group.items[0] as LeafCondition;
  return group.mode === "all" ? { all: group.items } : { any: group.items };
}

export interface VariableOutputs {
  trigger: readonly string[];
  /** Outputs of each action, by action id. */
  action: (action: string) => readonly string[];
}

/**
 * The variables a step can use: the trigger's data, the outputs of the steps that ran
 * before it on its way (earlier steps of its list and of the lists that contain it), the
 * error inside an error handler, and the date and time.
 */
export function variablesFor(
  steps: readonly Step[],
  path: ListPath,
  index: number,
  outputs: VariableOutputs,
): string[] {
  const out = outputs.trigger.map((name) => `trigger.${name}`);
  const add = (list: readonly Step[], upTo: number) => {
    for (const step of list.slice(0, upTo)) {
      if (step.type === "action") {
        for (const name of outputs.action(step.action)) out.push(`steps.${step.id}.${name}`);
      }
    }
  };
  let list: readonly Step[] = steps;
  let inCatch = false;
  for (let i = 0; i < path.length; i += 2) {
    const id = path[i] as string;
    const branch = path[i + 1] as Branch;
    const at = list.findIndex((s) => s.id === id);
    add(list, at);
    const step = list[at];
    if (step === undefined) break;
    inCatch = branch === "catch";
    list = childList(step, branch);
  }
  add(list, index);
  if (inCatch) out.push("error.message", "error.step");
  out.push("date", "time");
  return out;
}

/** Where steps run: whether the automation mixes server-only steps with others, which is
 * when its offline mode matters (#246). */
export function mixesPlaces(
  steps: readonly Step[],
  where: (action: string) => string | undefined,
): boolean {
  const places = new Set(
    allSteps(steps)
      .filter((s): s is ActionStep => s.type === "action")
      .map((s) => (where(s.action) === "server" ? "server" : "device")),
  );
  return places.size > 1;
}

/** A copy whose secret settings (kept by the server, shown as `{secret: true}`) are
 * emptied: a duplicate does not get them. */
export function withoutSecrets(steps: readonly Step[]): Step[] {
  const clean = (config: Config): Config =>
    Object.fromEntries(
      Object.entries(config).map(([k, v]) => [
        k,
        v && typeof v === "object" && (v as Config).secret === true ? "" : v,
      ]),
    );
  return steps.map((step) =>
    step.type === "if"
      ? { ...step, then: withoutSecrets(step.then), else: withoutSecrets(step.else) }
      : {
          ...step,
          config: clean(step.config),
          ...(step.catch ? { catch: withoutSecrets(step.catch) } : {}),
        },
  );
}

/** Whether a setting applies, given the others: a schedule's day of the week only for a
 * weekly one, and so on. */
export function applies(entry: string, name: string, config: Config): boolean {
  if (entry === "core.schedule") {
    const every = config.every ?? "day";
    if (name === "weekday") return every === "week";
    if (name === "day") return every === "month";
    if (name === "cron") return every === "cron";
    if (name === "time") return every !== "cron";
  }
  if (entry === "core.date_reached" && name === "days")
    return config.when === "before" || config.when === "after";
  if (entry === "core.webhook_received" && name === "secret") return config.check === "signature";
  if (entry === "core.ai_agent") {
    const creates = config.mode === "new_page";
    if (name === "page") return !creates;
    if (name === "folder" || name === "template" || name === "title") return creates;
  }
  return true;
}
