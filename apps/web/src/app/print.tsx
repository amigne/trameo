/**
 * Version imprimable d'une page : « Exporter en PDF » ouvre la fenêtre d'impression du
 * navigateur (« Enregistrer au format PDF »). La feuille `print.css` masque l'interface et
 * déplie les blocs repliés ; ici, le titre de la page et ses notes de bas de page.
 */
import type { Editor } from "@trameo/editor";
import { useEffect, useSyncExternalStore } from "react";

const NONE: readonly string[] = [];

/** Notes de bas de page de l'éditeur, dans l'ordre de la page. */
function useFootnotes(editor: Editor | null): readonly string[] {
  return useSyncExternalStore(
    (onChange) => {
      if (!editor) return () => {};
      editor.on("update", onChange);
      editor.on("create", onChange);
      return () => {
        editor.off("update", onChange);
        editor.off("create", onChange);
      };
    },
    () => (editor && !editor.isDestroyed ? footnotesOf(editor) : NONE),
  );
}

let cache: { doc: unknown; notes: readonly string[] } | null = null;

function footnotesOf(editor: Editor): readonly string[] {
  const doc = editor.state.doc;
  if (cache?.doc === doc) return cache.notes;
  const notes: string[] = [];
  doc.descendants((node) => {
    if (node.type.name === "footnote") {
      notes.push(typeof node.attrs.note === "string" ? node.attrs.note : "");
    }
    return true;
  });
  cache = { doc, notes: notes.length > 0 ? notes : NONE };
  return cache.notes;
}

/** Notes en fin de page, visibles seulement à l'impression. */
export function PrintNotes({ editor }: { editor: Editor | null }) {
  const notes = useFootnotes(editor);
  if (notes.length === 0) return null;
  return (
    <section className="trameo-print-notes hidden print:block" aria-label="Notes">
      <h2>Notes</h2>
      <ol>
        {notes.map((note, index) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: une note est identifiée par son numéro.
          <li key={index}>{note || "—"}</li>
        ))}
      </ol>
    </section>
  );
}

/**
 * Pendant l'impression, le titre du document est celui de la page : c'est le nom que le
 * navigateur propose pour le fichier PDF.
 */
export function usePrintTitle(label: string): void {
  useEffect(() => {
    let saved: string | null = null;
    const before = () => {
      saved = document.title;
      document.title = label;
    };
    const after = () => {
      if (saved !== null) document.title = saved;
      saved = null;
    };
    window.addEventListener("beforeprint", before);
    window.addEventListener("afterprint", after);
    return () => {
      window.removeEventListener("beforeprint", before);
      window.removeEventListener("afterprint", after);
    };
  }, [label]);
}
