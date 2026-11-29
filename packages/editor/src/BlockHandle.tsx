/**
 * Poignée à gauche du bloc survolé : « + » insère un bloc en dessous et ouvre le menu « / »,
 * « ⋮⋮ » se glisse pour déplacer le bloc, ou se clique pour le sélectionner.
 */
import type { Editor } from "@tiptap/core";
import { DragHandle } from "@tiptap/extension-drag-handle-react";
import type { Node as PMNode } from "@tiptap/pm/model";
import { GripVertical, Plus } from "lucide-react";
import { useRef } from "react";

interface Hovered {
  node: PMNode;
  pos: number;
}

export function BlockHandle({ editor }: { editor: Editor }) {
  const hovered = useRef<Hovered | null>(null);

  const insertBelow = () => {
    const current = hovered.current;
    if (!current) return;
    const at = current.pos + current.node.nodeSize;
    // Un paragraphe vide au survol : on y tape directement, comme dans Notion.
    if (current.node.type.name === "paragraph" && current.node.content.size === 0) {
      editor
        .chain()
        .focus()
        .setTextSelection(current.pos + 1)
        .insertContent("/")
        .run();
      return;
    }
    editor
      .chain()
      .focus()
      .insertContentAt(at, { type: "paragraph", content: [{ type: "text", text: "/" }] })
      .setTextSelection(at + 2)
      .run();
  };

  const select = () => {
    const current = hovered.current;
    if (current) editor.chain().focus().setNodeSelection(current.pos).run();
  };

  return (
    <DragHandle
      editor={editor}
      className="trameo-handle"
      computePositionConfig={{ placement: "left-start", strategy: "absolute" }}
      onNodeChange={({ node, pos }) => {
        hovered.current = node ? { node, pos } : null;
      }}
    >
      <div className="trameo-handle-inner">
        <button
          type="button"
          className="trameo-handle-button"
          aria-label="Insérer un bloc en dessous"
          title="Insérer un bloc en dessous"
          onMouseDown={(event) => event.preventDefault()}
          onClick={insertBelow}
        >
          <Plus size={16} strokeWidth={1.75} />
        </button>
        <button
          type="button"
          className="trameo-handle-button trameo-handle-grip"
          aria-label="Glisser pour déplacer le bloc, cliquer pour le sélectionner"
          title="Glisser pour déplacer · cliquer pour sélectionner"
          onClick={select}
        >
          <GripVertical size={16} strokeWidth={1.75} />
        </button>
      </div>
    </DragHandle>
  );
}
