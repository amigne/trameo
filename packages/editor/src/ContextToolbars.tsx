/**
 * Barres d'outils contextuelles : tant que le curseur est dans un bloc qui en déclare une
 * (un tableau, par exemple), elle s'affiche au-dessus de ce bloc.
 */
import type { Editor } from "@tiptap/core";
import type { EditorState } from "@tiptap/pm/state";
import { useEditorState } from "@tiptap/react";
import { BubbleMenu } from "@tiptap/react/menus";
import { useState } from "react";
import type { ContextToolbar, ToolbarItem } from "./contract.ts";

interface Found {
  type: string;
  toolbar: ContextToolbar;
  pos: number;
}

/** Le bloc le plus proche du curseur qui a une barre contextuelle. */
function findContext(
  state: EditorState,
  toolbars: ReadonlyMap<string, ContextToolbar>,
): Found | null {
  const $from = state.selection.$from;
  for (let depth = $from.depth; depth > 0; depth--) {
    const type = $from.node(depth).type.name;
    const toolbar = toolbars.get(type);
    if (toolbar) return { type, toolbar, pos: $from.before(depth) };
  }
  return null;
}

/** Sélection de texte en cours : la barre de mise en forme a la priorité. */
function selectingText(state: EditorState): boolean {
  const { selection } = state;
  if (selection.empty) return false;
  return !("$anchorCell" in selection) && !("node" in selection);
}

export function ContextToolbars({
  editor,
  toolbars,
}: {
  editor: Editor;
  toolbars: ReadonlyMap<string, ContextToolbar>;
}) {
  if (toolbars.size === 0) return null;
  return <ContextToolbarMenu editor={editor} toolbars={toolbars} />;
}

function ContextToolbarMenu({
  editor,
  toolbars,
}: {
  editor: Editor;
  toolbars: ReadonlyMap<string, ContextToolbar>;
}) {
  const [panel, setPanel] = useState<ToolbarItem | null>(null);
  const state = useEditorState({
    editor,
    selector: ({ editor: e }) => {
      const found = findContext(e.state, toolbars);
      return {
        type: found?.type ?? null,
        active: found?.toolbar.items.map((item) => item.isActive(e)) ?? [],
      };
    },
    equalityFn: (a, b) =>
      b !== null &&
      a.type === b.type &&
      a.active.length === b.active.length &&
      a.active.every((v, i) => v === b.active[i]),
  });
  const toolbar = state?.type ? toolbars.get(state.type) : undefined;

  return (
    <BubbleMenu
      editor={editor}
      pluginKey="trameoContextToolbar"
      className="trameo-bubble trameo-context-toolbar"
      updateDelay={0}
      options={{ placement: "top-start", offset: 6, onHide: () => setPanel(null) }}
      shouldShow={({ editor: e, state: s }) =>
        e.isEditable && !selectingText(s) && findContext(s, toolbars) !== null
      }
      getReferencedVirtualElement={() => {
        const found = findContext(editor.state, toolbars);
        const dom = found ? editor.view.nodeDOM(found.pos) : null;
        if (!(dom instanceof HTMLElement)) return null;
        return { getBoundingClientRect: () => dom.getBoundingClientRect() };
      }}
    >
      {panel?.panel ? (
        <panel.panel editor={editor} close={() => setPanel(null)} />
      ) : toolbar ? (
        <div className="trameo-bubble-row" role="toolbar" aria-label={toolbar.label}>
          {toolbar.items.map((item, index) => {
            const Icon = item.icon;
            return (
              <button
                key={item.id}
                type="button"
                className="trameo-bubble-button"
                aria-label={item.title}
                aria-pressed={item.panel ? undefined : (state?.active[index] ?? false)}
                title={item.title}
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => (item.panel ? setPanel(item) : item.run(editor))}
              >
                <Icon size={16} strokeWidth={2} />
              </button>
            );
          })}
        </div>
      ) : null}
    </BubbleMenu>
  );
}
