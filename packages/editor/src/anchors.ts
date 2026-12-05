/**
 * Arriving on a heading through its anchor (`/p/<id>#heading`): scrolling and a brief
 * highlight, through a decoration (the editor's DOM belongs to ProseMirror).
 */
import { Extension } from "@tiptap/core";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";
import { anchorOf } from "./pages.ts";

const flashKey = new PluginKey<DecorationSet>("trameoAnchorFlash");
const FLASH_MS = 1600;

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    trameoAnchors: {
      /** Scrolls to the heading with the given anchor and highlights it. */
      revealAnchor: (anchor: string) => ReturnType;
    };
  }
}

export const AnchorFlash = Extension.create({
  name: "trameoAnchors",
  addCommands() {
    return {
      revealAnchor:
        (anchor) =>
        ({ state, view, dispatch }) => {
          let found: { pos: number; size: number } | null = null;
          state.doc.descendants((node, pos) => {
            if (found) return false;
            if (node.type.name === "heading" && anchorOf(node.textContent) === anchor) {
              found = { pos, size: node.nodeSize };
              return false;
            }
            return true;
          });
          if (!found) return false;
          const { pos, size } = found;
          if (dispatch) {
            dispatch(state.tr.setMeta(flashKey, { from: pos, to: pos + size }));
            const dom = view.nodeDOM(pos);
            if (dom instanceof HTMLElement)
              dom.scrollIntoView({ block: "start", behavior: "smooth" });
            window.setTimeout(() => {
              if (!view.isDestroyed) view.dispatch(view.state.tr.setMeta(flashKey, null));
            }, FLASH_MS);
          }
          return true;
        },
    };
  },
  addProseMirrorPlugins() {
    return [
      new Plugin<DecorationSet>({
        key: flashKey,
        state: {
          init: () => DecorationSet.empty,
          apply: (tr, old) => {
            const meta = tr.getMeta(flashKey) as { from: number; to: number } | null | undefined;
            if (meta === null) return DecorationSet.empty;
            if (meta) {
              return DecorationSet.create(tr.doc, [
                Decoration.node(meta.from, meta.to, { class: "trameo-anchor-target" }),
              ]);
            }
            return old.map(tr.mapping, tr.doc);
          },
        },
        props: { decorations: (state) => flashKey.getState(state) },
      }),
    ];
  },
});

/** Goes to the heading targeted by the anchor; false if the page does not have it (yet). */
export function revealAnchor(editor: import("@tiptap/core").Editor, anchor: string): boolean {
  return editor.commands.revealAnchor(anchor);
}
