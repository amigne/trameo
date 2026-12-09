/**
 * Blocks a version of the page changed (#87): top-level blocks marked as added or edited,
 * by their place in the page, through node decorations (the editor's DOM belongs to
 * ProseMirror). Shown in the read-only preview of a past version.
 */
import { Extension } from "@tiptap/core";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";

export type HistoryMark = { index: number; mark: "added" | "edited" };

const marksKey = new PluginKey<DecorationSet>("trameoHistoryMarks");

export const HistoryMarks = Extension.create<{ marks: readonly HistoryMark[] }>({
  name: "trameoHistoryMarks",
  addOptions() {
    return { marks: [] };
  },
  addProseMirrorPlugins() {
    const byIndex = new Map(this.options.marks.map((m) => [m.index, m.mark]));
    if (byIndex.size === 0) return [];
    return [
      new Plugin<DecorationSet>({
        key: marksKey,
        props: {
          decorations(state) {
            const found: Decoration[] = [];
            state.doc.forEach((node, offset, index) => {
              const mark = byIndex.get(index);
              if (mark) {
                found.push(
                  Decoration.node(offset, offset + node.nodeSize, {
                    class: `trameo-history-${mark}`,
                  }),
                );
              }
            });
            return DecorationSet.create(state.doc, found);
          },
        },
      }),
    ];
  },
});
