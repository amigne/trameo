/** Reading node attributes, which may hold anything once synced (#569). */

/** A non-empty string, else null. */
export function textOf(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

/** A string, else "". */
export function str(value: unknown): string {
  return typeof value === "string" ? value : "";
}
