import { type ClassValue, clsx } from "clsx";

/** Assemble des classes CSS conditionnelles. */
export function cn(...values: ClassValue[]): string {
  return clsx(values);
}
