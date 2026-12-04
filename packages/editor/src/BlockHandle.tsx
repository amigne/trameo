/**
 * Poignée à gauche du bloc survolé : « + » insère un bloc en dessous et ouvre le menu « / »,
 * « ⋮⋮ » se glisse pour déplacer le bloc, ou se clique pour le sélectionner.
 * Each list item has its own handle, so items can be reordered (#31).
 */

import { offset } from "@floating-ui/dom";
import type { Editor } from "@tiptap/core";
import { DragHandle } from "@tiptap/extension-drag-handle-react";
import type { Node as PMNode } from "@tiptap/pm/model";
import { GripVertical, Plus } from "lucide-react";
import { useMemo, useRef } from "react";
import { insertBelow, NESTED_HANDLE } from "./handle.ts";

interface Hovered {
  node: PMNode;
  pos: number;
}

/** Room for the bullet or number of a list item, left of its box. */
const LIST_MARKER_SPACE = 20;

export function BlockHandle({ editor }: { editor: Editor }) {
  const hovered = useRef<Hovered | null>(null);

  const positionConfig = useMemo(
    () => ({
      placement: "left-start" as const,
      strategy: "absolute" as const,
      middleware: [
        // The bullet or number sits outside the item box: keep the handle clear of it.
        offset(() => (hovered.current?.node.type.name === "listItem" ? LIST_MARKER_SPACE : 0)),
      ],
    }),
    [],
  );

  const insert = () => {
    const current = hovered.current;
    if (current) insertBelow(editor, current.node, current.pos);
  };

  const select = () => {
    const current = hovered.current;
    if (current) editor.chain().focus().setNodeSelection(current.pos).run();
  };

  return (
    <DragHandle
      editor={editor}
      className="trameo-handle"
      nested={NESTED_HANDLE}
      computePositionConfig={positionConfig}
      onNodeChange={({ node, pos }) => {
        hovered.current = node ? { node, pos } : null;
      }}
      onElementDragEnd={() => {
        // The handle only shows again when the hovered block changes, and after a drop it still
        // thinks it is over the moved block: it would stay hidden over it. A "mouseleave"
        // makes it forget that block.
        setTimeout(() => editor.view.dom.dispatchEvent(new MouseEvent("mouseleave")), 0);
      }}
    >
      <div className="trameo-handle-inner">
        <button
          type="button"
          className="trameo-handle-button"
          aria-label="Insérer un bloc en dessous"
          title="Insérer un bloc en dessous"
          onMouseDown={(event) => event.preventDefault()}
          onClick={insert}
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
