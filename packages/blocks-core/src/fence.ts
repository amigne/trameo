/** The fence of a code block: longer than any run of backticks in its text. */
export function fenceOf(text: string): string {
  let longest = 2;
  for (const [run] of text.matchAll(/`{3,}/g)) longest = Math.max(longest, run.length);
  return "`".repeat(longest + 1);
}
