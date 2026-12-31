/** Numbers as the reader types them, in the cells and the filters of number columns. */
import { currentFormats, formatNumber, parseNumber } from "@trameo/i18n";

/** What a field shows while editing: the reader's separators, without grouping. */
export function editedNumber(value: number): string {
  return formatNumber(value, currentFormats(), { maximumFractionDigits: 10, useGrouping: false });
}

/** Typed number, with the reader's separators: null when empty, NaN when unreadable. */
export function parseTyped(text: string): number | null {
  if (text.trim() === "") return null;
  return parseNumber(text, currentFormats()) ?? Number.NaN;
}
