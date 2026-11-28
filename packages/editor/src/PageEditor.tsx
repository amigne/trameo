import Collaboration from "@tiptap/extension-collaboration";
import { Placeholder } from "@tiptap/extensions";
import { EditorContent, useEditor } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import type * as Y from "yjs";

export interface PageEditorProps {
  /** Document Yjs de la page ; le contenu de l'éditeur vit dans son fragment `content`. */
  doc: Y.Doc;
  placeholder?: string;
  autofocus?: boolean;
}

/** Nom du fragment Yjs qui contient les blocs d'une page. */
export const CONTENT_FIELD = "content";

export function PageEditor({
  doc,
  placeholder = "Commencez à écrire…",
  autofocus = false,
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

  return <EditorContent editor={editor} />;
}
