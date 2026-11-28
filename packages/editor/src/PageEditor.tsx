import Collaboration from "@tiptap/extension-collaboration";
import { Placeholder } from "@tiptap/extensions";
import { type Editor, EditorContent, useEditor } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import { useEffect } from "react";
import type * as Y from "yjs";

export interface PageEditorProps {
  /** Document Yjs de la page ; le contenu de l'éditeur vit dans son fragment `content`. */
  doc: Y.Doc;
  placeholder?: string;
  autofocus?: boolean;
  /** Reçoit l'éditeur une fois créé (pour lui donner le focus, par exemple), puis null. */
  onEditor?: (editor: Editor | null) => void;
}

/** Nom du fragment Yjs qui contient les blocs d'une page. */
export const CONTENT_FIELD = "content";

export function PageEditor({
  doc,
  placeholder = "Commencez à écrire…",
  autofocus = false,
  onEditor,
}: PageEditorProps) {
  const editor = useEditor(
    {
      extensions: [
        // L'historique d'annulation est remplacé par celui de Yjs (fourni par Collaboration).
        StarterKit.configure({ undoRedo: false }),
        Collaboration.configure({ document: doc, field: CONTENT_FIELD }),
        Placeholder.configure({ placeholder }),
      ],
      autofocus: autofocus ? "end" : false,
      editorProps: {
        attributes: {
          class: "trameo-prose",
          "aria-label": "Contenu de la page",
          spellcheck: "true",
        },
      },
    },
    [doc],
  );

  useEffect(() => {
    if (!onEditor || !editor) return;
    onEditor(editor);
    return () => onEditor(null);
  }, [editor, onEditor]);

  return <EditorContent editor={editor} />;
}
