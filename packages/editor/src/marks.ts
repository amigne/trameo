import type { JSONContent } from "@tiptap/core";

type JsonMark = NonNullable<JSONContent["marks"]>[number];

/**
 * Marks the same text may bear together. Code excludes all the others in the editor, which
 * refuses blocks that combine them: it stays alone, unless it bears a link, kept in its place.
 * The server follows the same rule when it writes a page (`_compatible`, `blocks/content.py`).
 */
function compatible(marks: readonly JsonMark[]): JsonMark[] {
  const code = marks.find((mark) => mark.type === "code");
  if (!code || marks.length === 1) return [...marks];
  if (marks.some((mark) => mark.type === "link")) {
    return marks.filter((mark) => mark.type !== "code");
  }
  return [code];
}

/**
 * Blocks to insert, with only marks the editor accepts together: a merge or an answer of the
 * assistant can make a text both bold and code (#1001).
 */
export function insertable<T>(blocks: readonly T[]): T[] {
  return blocks.map((block) => {
    if (block === null || typeof block !== "object") return block;
    const { content, marks } = block as JSONContent;
    return {
      ...block,
      ...(Array.isArray(content) && { content: insertable(content) }),
      ...(Array.isArray(marks) && { marks: compatible(marks) }),
    };
  });
}
