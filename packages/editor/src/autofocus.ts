import { Selection } from "@tiptap/pm/state";
import type { Editor } from "@tiptap/react";

/** Whether the person is already in a field (title, description, property) of the editor's page. */
function inFieldOfPage(editor: Editor): boolean {
  const active = document.activeElement;
  return (
    (active instanceof HTMLInputElement || active instanceof HTMLTextAreaElement) &&
    editor.view.dom.closest("main")?.contains(active) === true
  );
}

/**
 * Puts the caret at the start of a page that opens (at the end, it would scroll a long page
 * to the bottom), unless the person already writes in a field of this page: the editor
 * arrives after the title, and would take the rest of the typing (#814).
 *
 * Instead of TipTap's `autofocus`, which looks at nothing and focuses one frame later: a
 * field reached during that frame would lose the focus.
 */
export function focusOnOpening(editor: Editor): void {
  if (editor.isDestroyed || inFieldOfPage(editor)) return;
  const { state, view } = editor;
  view.dispatch(state.tr.setSelection(Selection.atStart(state.doc)));
  view.focus();
}
