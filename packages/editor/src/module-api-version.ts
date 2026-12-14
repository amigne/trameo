/**
 * Version of the module API and the ranges modules declare (#226, ADR 0048): the same
 * rules as `trameo.core.modules.version` on the server.
 */

export const MODULE_API_VERSION = "1.0.0";

type Triple = [number, number, number];

const VERSION = /^(\d+)(?:\.(\d+))?(?:\.(\d+))?$/;
const COMPARATOR = /^(\^|~|>=|<=|>|<|=)?\s*(\S+)$/;

function parse(text: string): [Triple, number] {
  const found = VERSION.exec(text.trim());
  if (!found) throw new Error(`not a version: “${text}”`);
  const parts = found
    .slice(1)
    .filter((p): p is string => p !== undefined)
    .map(Number);
  const given = parts.length;
  while (parts.length < 3) parts.push(0);
  return [parts as Triple, given];
}

function compare(a: Triple, b: Triple): number {
  return a[0] - b[0] || a[1] - b[1] || a[2] - b[2];
}

function bump(v: Triple, index: number): Triple {
  if (index === 0) return [v[0] + 1, 0, 0];
  if (index === 1) return [v[0], v[1] + 1, 0];
  return [v[0], v[1], v[2] + 1];
}

function satisfies(version: Triple, comparator: string): boolean {
  if (comparator === "*" || comparator === "x") return true;
  const found = COMPARATOR.exec(comparator);
  if (!found) throw new Error(`not a comparator: “${comparator}”`);
  const op = found[1] ?? "=";
  const [target, given] = parse(found[2] ?? "");
  const within = (upper: Triple) => compare(target, version) <= 0 && compare(version, upper) < 0;
  switch (op) {
    case "^":
      return within(bump(target, target[0] > 0 || given === 1 ? 0 : 1));
    case "~":
      return within(bump(target, given === 1 ? 0 : 1));
    case "=":
      return given === 3 ? compare(version, target) === 0 : within(bump(target, given - 1));
    case ">=":
      return compare(version, target) >= 0;
    case "<=":
      return compare(version, target) <= 0;
    case ">":
      return compare(version, target) > 0;
    default:
      return compare(version, target) < 0;
  }
}

/** Whether `version` (by default this API's) is in `range`; throws for a range that cannot be read. */
export function supportsApi(range: string, version: string = MODULE_API_VERSION): boolean {
  const text = range.trim();
  if (!text) throw new Error("empty range");
  const [current] = parse(version);
  return text
    .replace(/(>=|<=|>|<|=|\^|~)\s+/g, "$1")
    .split(/[\s,]+/)
    .filter(Boolean)
    .every((c) => satisfies(current, c));
}

/** Why a module declaring the range `api` is refused, or null (no range: accepted). */
export function apiRefusal(moduleId: string, api: string | undefined): string | null {
  if (!api) return null;
  try {
    if (supportsApi(api)) return null;
  } catch (error) {
    return `module “${moduleId}”: ${(error as Error).message}`;
  }
  return `module “${moduleId}” needs the module API ${api}; this Trameo provides ${MODULE_API_VERSION}`;
}
