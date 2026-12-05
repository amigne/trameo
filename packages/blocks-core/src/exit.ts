import { Extension } from "@tiptap/core";

/** Blocks that hold others and that one leaves as in Notion. */
const WRAPPERS = new Set(["callout", "blockquote"]);

/**
 * Enter on the last, empty paragraph of a callout or a quote: leaves the block (the
 * paragraph moves below). Without this, Enter adds paragraphs endlessly.
 */
export const ExitWrapperOnEnter = Extension.create({
  name: "trameoExitWrapper",
  addKeyboardShortcuts() {
    return {
      Enter: ({ editor }) => {
        const { $from, empty } = editor.state.selection;
        if (!empty || $from.depth < 2) return false;
        const paragraph = $from.parent;
        if (paragraph.type.name !== "paragraph" || paragraph.content.size > 0) return false;
        const wrapperDepth = $from.depth - 1;
        const wrapper = $from.node(wrapperDepth);
        if (!WRAPPERS.has(wrapper.type.name)) return false;
        const isLast = $from.index(wrapperDepth) === wrapper.childCount - 1;
        if (!isLast || wrapper.childCount < 2) return false;
        return editor.commands.lift(paragraph.type.name);
      },
    };
  },
});
