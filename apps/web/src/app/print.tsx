/**
 * Printable version of a page: "Export as PDF" opens the browser's print window ("Save as
 * PDF"). The `print.css` sheet hides the interface and unfolds folded blocks; here, the
 * page's title and its footnotes.
 */
import type { Editor } from "@trameo/editor";
import { useEffect, useSyncExternalStore } from "react";
import { t } from "./i18n.ts";

const NONE: readonly string[] = [];

/** The editor's footnotes, in the page's order. */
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

/** Notes at the end of the page, only visible when printing. */
export function PrintNotes({ editor }: { editor: Editor | null }) {
  const notes = useFootnotes(editor);
  if (notes.length === 0) return null;
  return (
    <section className="trameo-print-notes hidden print:block" aria-label={t("Notes")}>
      <h2>{t("Notes")}</h2>
      <ol>
        {notes.map((note, index) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: a note is identified by its number.
          <li key={index}>{note || "—"}</li>
        ))}
      </ol>
    </section>
  );
}

/**
 * While printing, the document's title is the page's: it is the name the browser offers
 * for the PDF file.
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

/**
 * Downloads the PDF made by the server (#2, ADR 0038). If the server cannot make it (the
 * service went down meanwhile), the browser's print window opens instead.
 */
export async function downloadPdf(pageId: string, label: string): Promise<void> {
  try {
    const response = await fetch(`/api/v1/pages/${pageId}/pdf`, { credentials: "same-origin" });
    if (!response.ok) throw new Error(String(response.status));
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = `${label.replaceAll("/", "-")}.pdf`;
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
  } catch {
    window.print();
  }
}
