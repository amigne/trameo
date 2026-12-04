import type { Editor } from "@tiptap/core";
import { useCallback, useSyncExternalStore } from "react";

/** Meta of the empty transaction sent when the editor turns editable or read-only. */
export const EDITABLE_META = "trameo:editable";

/**
 * Whether the editor is editable, kept current in a node view. A node view is not drawn
 * again when `setEditable` is called (a locked page, #4): read once, its buttons and
 * checkboxes would stay usable. The editor sends an empty transaction on that change.
 */
export function useEditable(editor: Editor): boolean {
  const subscribe = useCallback(
    (listener: () => void) => {
      editor.on("transaction", listener);
      editor.on("update", listener);
      return () => {
        editor.off("transaction", listener);
        editor.off("update", listener);
      };
    },
    [editor],
  );
  return useSyncExternalStore(subscribe, () => editor.isEditable);
}
