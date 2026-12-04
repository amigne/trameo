import { type Editor, EditorContent, useEditor } from "@tiptap/react";
import { useEffect, useMemo, useRef, useState } from "react";
import type * as Y from "yjs";
import { BlockHandle } from "./BlockHandle.tsx";
import { BubbleToolbar, LinkBubble } from "./BubbleToolbar.tsx";
import { ContextToolbars } from "./ContextToolbars.tsx";
import type { DatabaseHost } from "./databases.ts";
import type { DateHost } from "./dates.ts";
import { EDITABLE_META } from "./editable.ts";
import { CONTENT_FIELD, editorExtensions } from "./extensions.ts";
import type { FileHost } from "./files.ts";
import type { PageHost } from "./pages.ts";
import type { PeopleHost } from "./people.ts";
import { scanUnknown, type UnknownContent, watchUnknown } from "./preserve.ts";
import type { BlockRegistry } from "./registry.ts";
import { SlashCommand } from "./slash.tsx";
import type { TemplateHost } from "./templates.ts";

export interface PageEditorProps {
  /** Document Yjs de la page ; le contenu de l'éditeur vit dans son fragment `content`. */
  doc: Y.Doc;
  /** Blocs des modules installés. */
  registry: BlockRegistry;
  placeholder?: string;
  autofocus?: boolean;
  editable?: boolean;
  /** Fichiers joints : envoi et adresses. */
  files?: FileHost | null;
  /** Liens entre pages. */
  pages?: PageHost | null;
  /** Membres de l'espace, pour les mentions. */
  people?: PeopleHost | null;
  /** Préférences du lecteur pour l'affichage des dates. */
  dates?: DateHost | null;
  /** Databases shown inside the page (#17). */
  databases?: DatabaseHost | null;
  /** Templates inserted from the slash menu (#19). */
  templates?: TemplateHost | null;
  /** Reçoit l'éditeur une fois créé (pour lui donner le focus, par exemple), puis null. */
  onEditor?: (editor: Editor | null) => void;
}

/** Contenu inconnu du schéma, mis à jour quand un bloc d'un module absent arrive. */
function useUnknownContent(doc: Y.Doc, registry: BlockRegistry): UnknownContent {
  const fragment = useMemo(() => doc.getXmlFragment(CONTENT_FIELD), [doc]);
  const [state, setState] = useState(() => ({
    fragment,
    registry,
    unknown: scanUnknown(fragment, registry.known),
  }));
  const current = state.fragment === fragment && state.registry === registry ? state : null;
  const unknown = current?.unknown ?? scanUnknown(fragment, registry.known);
  const latest = useRef(unknown);
  latest.current = unknown;

  useEffect(() => {
    const update = (next: UnknownContent) => {
      setState((prev) =>
        prev.fragment === fragment &&
        prev.registry === registry &&
        prev.unknown.signature === next.signature
          ? prev
          : { fragment, registry, unknown: next },
      );
    };
    update(scanUnknown(fragment, registry.known));
    return watchUnknown(fragment, registry.known, () => latest.current, update);
  }, [fragment, registry]);
  return unknown;
}

export function PageEditor({
  doc,
  registry,
  placeholder = "Commencez à écrire, ou tapez « / »…",
  autofocus = false,
  editable = true,
  files = null,
  pages = null,
  people = null,
  dates = null,
  databases = null,
  templates = null,
  onEditor,
}: PageEditorProps) {
  const unknown = useUnknownContent(doc, registry);
  const signature = unknown.signature;
  // biome-ignore lint/correctness/useExhaustiveDependencies: la signature suffit à décrire `unknown`.
  const extensions = useMemo(
    () =>
      editorExtensions({
        registry,
        doc,
        unknown,
        placeholder,
        files,
        pages,
        people,
        dates,
        databases,
        extra: [SlashCommand.configure({ items: registry.slashItems, templates })],
      }),
    [registry, doc, signature, placeholder, files, pages, people, dates, databases, templates],
  );
  // Contenu que même le schéma complété ne sait pas afficher : on passe en lecture seule
  // plutôt que de risquer de l'écraser.
  const [brokenFor, setBrokenFor] = useState<unknown>(null);
  const broken = brokenFor === extensions;

  const editor = useEditor(
    {
      extensions,
      enableContentCheck: true,
      onContentError: ({ editor: e }) => {
        e.setEditable(false, false);
        setBrokenFor(extensions);
      },
      editable: editable && !broken,
      // Au début : le curseur à la fin ferait défiler une longue page jusqu'en bas.
      autofocus: autofocus ? "start" : false,
      editorProps: {
        attributes: {
          class: "trameo-prose",
          "aria-label": "Contenu de la page",
          spellcheck: "true",
        },
      },
    },
    [extensions],
  );

  useEffect(() => {
    if (!editor || editor.isDestroyed) return;
    const next = editable && !broken;
    if (editor.isEditable === next) return;
    editor.setEditable(next, false);
    // Node views follow it through `useEditable` (a locked page, #4).
    editor.view.dispatch(
      editor.state.tr.setMeta(EDITABLE_META, next).setMeta("addToHistory", false),
    );
  }, [editor, editable, broken]);

  useEffect(() => {
    if (!onEditor || !editor) return;
    onEditor(editor);
    return () => onEditor(null);
  }, [editor, onEditor]);

  return (
    <div className="trameo-editor">
      {broken && (
        <p className="trameo-editor-warning" role="alert">
          Cette page contient du contenu que cette version de Trameo ne sait pas afficher. Elle
          reste en lecture seule pour ne rien perdre.
        </p>
      )}
      {editor && editable && !broken && (
        <>
          <BlockHandle editor={editor} />
          <BubbleToolbar editor={editor} items={registry.toolbarItems} />
          <LinkBubble editor={editor} />
          <ContextToolbars editor={editor} toolbars={registry.contextToolbars} />
        </>
      )}
      <EditorContent editor={editor} />
    </div>
  );
}
