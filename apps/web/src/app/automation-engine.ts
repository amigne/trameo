/**
 * The part of an automation a device runs without a network (#246, ADR 0044): the same
 * walk as the server's engine (steps, branches, error handlers), the same cursor and
 * variables, so that the server can continue a run where the device stopped.
 *
 * Pure: the actions are given by the caller. An action that cannot run here throws
 * `NeedsServer`; the run then stops before it, to be continued by the server.
 */

export type Config = Record<string, unknown>;
export type Step = {
  id: string;
  type: "action" | "if";
  action?: string;
  config?: Config;
  condition?: Condition;
  then?: Step[];
  else?: Step[];
  catch?: Step[];
};
export type Condition =
  | { all: Condition[] }
  | { any: Condition[] }
  | { type: string; config?: Config };
export type Frame = { path: (number | string)[]; i: number; attempts: number };
export type Variables = { trigger: Record<string, unknown>; steps: Record<string, unknown> } & {
  error?: { message: string; step: string };
};
export type LogEntry = Record<string, unknown>;

export interface EngineResult {
  /** Ran to the end on the device. */
  finished: boolean;
  failed: boolean;
  error: string | null;
  log: LogEntry[];
  cursor: Frame[];
  variables: Variables;
}

export type LocalAction = (config: Config) => Promise<Record<string, unknown> | undefined>;

/** The step needs the server: the device stops before it. */
export class NeedsServer extends Error {}

/** An action failed for good (same as the server's StepError). */
export class StepFailed extends Error {}

const VARIABLE = /\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}/g;
const MISSING = Symbol("missing");

function lookup(scope: unknown, path: string): unknown {
  let value: unknown = scope;
  for (const part of path.split(".")) {
    if (value && typeof value === "object" && !Array.isArray(value) && part in value) {
      value = (value as Record<string, unknown>)[part];
    } else if (Array.isArray(value) && /^\d+$/.test(part) && Number(part) < value.length) {
      value = value[Number(part)];
    } else {
      return MISSING;
    }
  }
  return value;
}

function asText(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "boolean") return value ? "true" : "false";
  if (Array.isArray(value)) return value.map(asText).join(", ");
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

const pad = (n: number) => String(n).padStart(2, "0");

/** The settings with their {{variables}} replaced, as the server's `resolve`. */
export function resolve(value: unknown, variables: Record<string, unknown>, now: Date): unknown {
  if (Array.isArray(value)) return value.map((v) => resolve(v, variables, now));
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value).map(([k, v]) => [k, resolve(v, variables, now)]),
    );
  }
  if (typeof value !== "string" || !value.includes("{{")) return value;
  const scope = {
    date: `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`,
    time: `${pad(now.getHours())}:${pad(now.getMinutes())}`,
    ...variables,
  };
  const whole = /^\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}$/.exec(value.trim());
  if (whole) {
    const found = lookup(scope, whole[1] ?? "");
    return found === MISSING ? value : found;
  }
  return value.replace(VARIABLE, (match, name: string) => {
    const found = lookup(scope, name);
    return found === MISSING ? match : asText(found);
  });
}

function number(value: unknown): number | null {
  if (typeof value === "boolean" || value === null || value === undefined || value === "")
    return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

/** The server's `compare`, for the conditions. */
export function compare(left: unknown, operator: string, right: unknown): boolean {
  const empty = (v: unknown) =>
    v === null ||
    v === undefined ||
    v === "" ||
    (Array.isArray(v) && v.length === 0) ||
    (typeof v === "object" && v !== null && !Array.isArray(v) && Object.keys(v).length === 0);
  switch (operator) {
    case "empty":
      return empty(left);
    case "not_empty":
      return !empty(left);
    case "contains":
      if (Array.isArray(left))
        return left.includes(right) || left.map(asText).includes(asText(right));
      return asText(left).toLowerCase().includes(asText(right).toLowerCase());
    case "greater":
    case "less": {
      const a = number(left);
      const b = number(right);
      if (a === null || b === null) {
        return operator === "greater" ? asText(left) > asText(right) : asText(left) < asText(right);
      }
      return operator === "greater" ? a > b : a < b;
    }
    case "differs":
      return !compare(left, "equals", right);
    default: {
      if (left === right) return true;
      const a = number(left);
      const b = number(right);
      if (a !== null && b !== null) return a === b;
      return asText(left) === asText(right);
    }
  }
}

function condition(node: Condition, variables: Record<string, unknown>, now: Date): boolean {
  if ("all" in node) return node.all.every((part) => condition(part, variables, now));
  if ("any" in node) return node.any.some((part) => condition(part, variables, now));
  if (node.type !== "core.compare") throw new NeedsServer(node.type);
  const config = resolve(node.config ?? {}, variables, now) as Config;
  return compare(config.left, String(config.operator ?? "equals"), config.right);
}

function stepsAt(steps: Step[], path: (number | string)[]): Step[] {
  let current: unknown = steps;
  for (let i = 0; i < path.length; i += 2) {
    const step = (current as Step[])[path[i] as number] as Record<string, unknown> | undefined;
    current = step?.[path[i + 1] as string] ?? [];
  }
  return current as Step[];
}

/** Whether a definition can start on the device: all its actions run here, or it may
 * run partially. */
export function startsOnDevice(
  steps: Step[],
  offlineMode: string,
  local: (action: string) => boolean,
): boolean {
  const places = new Set<string>();
  const walk = (items: Step[]) => {
    for (const step of items) {
      if (step.type === "if") {
        walk(step.then ?? []);
        walk(step.else ?? []);
        continue;
      }
      places.add(local(step.action ?? "") ? "device" : "server");
      walk(step.catch ?? []);
    }
  };
  walk(steps);
  if (!places.has("server")) return true;
  return offlineMode === "partial" && places.has("device");
}

/**
 * Runs the steps the device can run, from the start, until the end, a failure, or the
 * first step that needs the server.
 */
export async function runOnDevice(
  steps: Step[],
  trigger: Record<string, unknown>,
  actions: (action: string) => LocalAction | undefined,
  now: () => Date = () => new Date(),
): Promise<EngineResult> {
  const cursor: Frame[] = [{ path: [], i: 0, attempts: 0 }];
  const variables: Variables = { trigger, steps: {} };
  const log: LogEntry[] = [];
  const stop = (): EngineResult => ({
    finished: false,
    failed: false,
    error: null,
    log,
    cursor,
    variables,
  });
  while (cursor.length > 0) {
    const frame = cursor[cursor.length - 1] as Frame;
    const items = stepsAt(steps, frame.path);
    if (frame.i >= items.length) {
      cursor.pop();
      continue;
    }
    const index = frame.i;
    const step = items[index] as Step;
    const at = now();
    const entry: LogEntry = { step: step.id, type: step.type, at: at.toISOString() };
    const started = Date.now();
    if (step.type === "if") {
      let result: boolean;
      try {
        result = condition(step.condition ?? { all: [] }, variables, at);
      } catch (error) {
        if (error instanceof NeedsServer) return stop();
        throw error;
      }
      log.push({ ...entry, result, ms: Date.now() - started, device: true });
      frame.i = index + 1;
      cursor.push({ path: [...frame.path, index, result ? "then" : "else"], i: 0, attempts: 0 });
      continue;
    }
    const run = actions(step.action ?? "");
    if (!run) return stop();
    entry.action = step.action;
    entry.attempt = 1;
    try {
      const config = resolve(step.config ?? {}, variables, at) as Config;
      const outputs = await run(config);
      log.push({ ...entry, result: "ok", ms: Date.now() - started, device: true });
      variables.steps[step.id] = { ...(outputs ?? {}) };
      frame.i = index + 1;
    } catch (error) {
      if (error instanceof NeedsServer) return stop();
      const message = error instanceof Error ? error.message : String(error);
      log.push({
        ...entry,
        result: "error",
        error: message,
        ms: Date.now() - started,
        device: true,
      });
      frame.i = index + 1;
      if (step.catch?.length) {
        variables.error = { message, step: step.id };
        cursor.push({ path: [...frame.path, index, "catch"], i: 0, attempts: 0 });
        continue;
      }
      return { finished: true, failed: true, error: message, log, cursor: [], variables };
    }
  }
  return { finished: true, failed: false, error: null, log, cursor: [], variables };
}
