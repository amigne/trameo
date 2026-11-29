import { type Editor, PageEditor } from "@trameo/editor";
import { Button, Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from "@trameo/ui";
import { purgePage, restorePage, titleText, trashPage } from "@trameo/workspace";
import { FileDown, FilePlus, MoreHorizontal, RotateCcw, Trash2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { registry } from "../modules.ts";
import { CenteredMessage, Header } from "./Header.tsx";
import { navigate } from "./navigation.ts";
import { createAndOpen } from "./PageTree.tsx";
import { useDocument } from "./sync.ts";
import { TitleInput } from "./TitleInput.tsx";
import { consumeTitleFocus } from "./ui-state.ts";
import { pageLabel, useWorkspace } from "./workspace.tsx";

export function PageView({
  pageId,
  onExpand,
}: {
  pageId: string;
  onExpand?: (() => void) | undefined;
}) {
  const workspace = useWorkspace();
  const { doc: root, tree } = workspace;
  const record = tree.get(pageId);
  // On n'ouvre (et ne crée) le document de la page que si l'arbre la connaît.
  const page = useDocument(record ? pageId : null);
  const [focusTitle] = useState(() => consumeTitleFocus(pageId));
  const editorRef = useRef<Editor | null>(null);
  // Entrée dans le titre avant que l'éditeur soit prêt : le focus lui sera donné à son arrivée.
  const pendingFocus = useRef(false);
  const onEditor = useCallback((editor: Editor | null) => {
    editorRef.current = editor;
    if (editor && pendingFocus.current) {
      pendingFocus.current = false;
      focusEditorStart(editor);
    }
  }, []);
  const enterContent = useCallback(() => {
    if (editorRef.current) {
      focusEditorStart(editorRef.current);
      return;
    }
    // Sans cela, la suite de la frappe continuerait dans le titre.
    pendingFocus.current = true;
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
  }, []);

  const label = record ? pageLabel(record.title) : "Page introuvable";
  useEffect(() => {
    document.title = `${record || workspace.settled ? label : "Chargement…"} · Trameo`;
  }, [label, record, workspace.settled]);

  if (!record || !root) {
    return (
      <>
        <Header onExpand={onExpand} crumbs={[]} synced={workspace.settled} />
        <CenteredMessage>
          {workspace.settled ? (
            <>
              <p>Cette page n'existe pas, ou elle a été supprimée définitivement.</p>
              <Button onClick={() => navigate("/")}>Retour à l'accueil</Button>
            </>
          ) : (
            <p>Chargement…</p>
          )}
        </CenteredMessage>
      </>
    );
  }

  const inTrash = tree.isInTrash(pageId);
  const text = titleText(root, pageId);
  const crumbs = [...tree.ancestors(pageId), record].map((p) => ({
    id: p.id,
    label: pageLabel(p.title),
  }));

  return (
    <>
      <Header
        onExpand={onExpand}
        crumbs={crumbs}
        synced={page.synced && workspace.synced}
        actions={
          <Menu>
            <MenuTrigger asChild>
              <Button variant="ghost" size="icon" aria-label="Actions sur la page">
                <MoreHorizontal className="size-4" />
              </Button>
            </MenuTrigger>
            <MenuContent align="end">
              <MenuItem icon={FilePlus} onSelect={() => createAndOpen(root, pageId)}>
                Ajouter une sous-page
              </MenuItem>
              <MenuItem
                icon={FileDown}
                onSelect={() =>
                  window.open(`/api/v1/pages/${pageId}/markdown`, "_blank", "noopener")
                }
              >
                Exporter en Markdown
              </MenuItem>
              {!inTrash && (
                <>
                  <MenuSeparator />
                  <MenuItem icon={Trash2} danger onSelect={() => trashPage(root, pageId)}>
                    Mettre à la corbeille
                  </MenuItem>
                </>
              )}
            </MenuContent>
          </Menu>
        }
      />
      {inTrash && (
        <TrashBanner
          onRestore={() => restorePage(root, pageId)}
          onPurge={() => {
            purgePage(root, pageId);
            navigate("/corbeille");
          }}
        />
      )}
      <main className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[760px] px-6 pt-16 pb-32 sm:px-12">
          {record.icon && (
            <div aria-hidden className="mb-3 text-[48px] leading-none">
              {record.icon}
            </div>
          )}
          {text && <TitleInput text={text} autoFocus={focusTitle} onSubmit={enterContent} />}
          {page.document && page.loaded ? (
            <PageEditor
              doc={page.document.doc}
              registry={registry}
              editable={!inTrash}
              autofocus={!focusTitle && !inTrash}
              onEditor={onEditor}
            />
          ) : (
            <p className="text-fg-faint">Chargement…</p>
          )}
        </div>
      </main>
    </>
  );
}

function TrashBanner({ onRestore, onPurge }: { onRestore: () => void; onPurge: () => void }) {
  const [confirming, setConfirming] = useState(false);
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center justify-center gap-x-3 gap-y-2 border-y border-danger/30 bg-danger/10 px-4 py-2 text-[13px]"
    >
      <span>Cette page est dans la corbeille.</span>
      <Button size="sm" onClick={onRestore}>
        <RotateCcw className="size-3.5" />
        Restaurer
      </Button>
      {confirming ? (
        <>
          <span className="text-fg-muted">Supprimer définitivement ?</span>
          <Button size="sm" className="border-danger text-danger" onClick={onPurge}>
            Oui, supprimer
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setConfirming(false)}>
            Annuler
          </Button>
        </>
      ) : (
        <Button size="sm" variant="ghost" onClick={() => setConfirming(true)}>
          Supprimer définitivement
        </Button>
      )}
    </div>
  );
}

/**
 * Passe du titre au début du contenu. `commands.focus` de TipTap est différé d'une image :
 * on donne le focus tout de suite, sinon la première lettre tapée tomberait dans le titre.
 */
function focusEditorStart(editor: Editor): void {
  editor.view.dom.focus();
  editor.commands.focus("start");
}
