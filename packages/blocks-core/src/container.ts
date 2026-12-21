/** What the column and tab containers share (#569). */
import type { Editor } from "@tiptap/core";
import type { Node as PMNode } from "@tiptap/pm/model";
import { TextSelection, type Transaction } from "@tiptap/pm/state";
import type { ToolbarItem } from "@trameo/editor";

/** A button of a container's toolbar. */
export function tool(
  id: string,
  title: string,
  icon: ToolbarItem["icon"],
  run: (editor: Editor) => void,
): ToolbarItem {
  return { id, title, icon, run, isActive: () => false };
}

/**
 * Replaces the container at `pos` by the blocks of its parts, in order; `heading` may
 * put a block before the content of each part.
 */
export function unwrapContainer(
  tr: Transaction,
  pos: number,
  container: PMNode,
  heading?: (part: PMNode, index: number) => PMNode,
): void {
  const blocks: PMNode[] = [];
  container.forEach((part, _offset, index) => {
    if (heading) blocks.push(heading(part, index));
    part.forEach((child) => {
      blocks.push(child);
    });
  });
  tr.replaceWith(pos, pos + container.nodeSize, blocks);
  tr.setSelection(TextSelection.near(tr.doc.resolve(pos + 1)));
}
