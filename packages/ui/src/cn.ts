import { type ClassValue, clsx } from "clsx";

/** Joins conditional CSS classes. */
export function cn(...values: ClassValue[]): string {
  return clsx(values);
}
