import { Extension } from "@tiptap/core";

/** Blocs qui en contiennent d'autres et dont on sort comme dans Notion. */
const WRAPPERS = new Set(["callout", "blockquote"]);

/**
 * Entrée sur le dernier paragraphe, vide, d'un encadré ou d'une citation : on sort du bloc
 * (le paragraphe passe en dessous). Sans cela, Entrée ajoute des paragraphes sans fin.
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
