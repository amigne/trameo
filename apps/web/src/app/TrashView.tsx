import { Button } from "@trameo/ui";
import { emptyTrash, purgePage, restorePage } from "@trameo/workspace";
import { FileText, RotateCcw, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Header } from "./Header.tsx";
import { navigateToPage } from "./navigation.ts";
import { pageLabel, useWorkspace } from "./workspace.tsx";

const dateFormat = new Intl.DateTimeFormat("fr-FR", { dateStyle: "medium", timeStyle: "short" });

export function TrashView({ onExpand }: { onExpand?: (() => void) | undefined }) {
  const { doc, tree, settled, canWrite } = useWorkspace();
  const [confirmEmpty, setConfirmEmpty] = useState(false);
  const pages = tree.trash;

  useEffect(() => {
    document.title = "Corbeille · Trameo";
  }, []);

  return (
    <>
      <Header onExpand={onExpand} crumbs={[{ id: "trash", label: "Corbeille" }]} synced={settled} />
      <main className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[760px] px-6 pt-16 pb-32 sm:px-12">
          <div className="mb-6 flex flex-wrap items-center gap-3">
            <h1 className="text-[32px] leading-tight font-semibold tracking-tight">Corbeille</h1>
            {doc && canWrite && pages.length > 0 && (
              <div className="ml-auto flex items-center gap-2">
                {confirmEmpty ? (
                  <>
                    <span className="text-[13px] text-fg-muted">
                      Supprimer définitivement{" "}
                      {pages.length > 1 ? `ces ${pages.length} pages` : "cette page"} ?
                    </span>
                    <Button
                      size="sm"
                      className="border-danger text-danger"
                      onClick={() => {
                        emptyTrash(doc);
                        setConfirmEmpty(false);
                      }}
                    >
                      Oui, vider
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => setConfirmEmpty(false)}>
                      Annuler
                    </Button>
                  </>
                ) : (
                  <Button size="sm" onClick={() => setConfirmEmpty(true)}>
                    <Trash2 className="size-3.5" />
                    Vider la corbeille
                  </Button>
                )}
              </div>
            )}
          </div>
          {pages.length === 0 ? (
            <p className="text-fg-muted">La corbeille est vide.</p>
          ) : (
            <ul className="flex flex-col divide-y divide-border border-y border-border">
              {pages.map((page) => (
                <TrashRow
                  key={page.id}
                  title={pageLabel(page.title)}
                  icon={page.icon}
                  trashedAt={page.trashedAt}
                  subpages={doc ? tree.subtree(page.id).length - 1 : 0}
                  onOpen={() => navigateToPage(page.id)}
                  onRestore={canWrite ? () => doc && restorePage(doc, page.id) : undefined}
                  onPurge={canWrite ? () => doc && purgePage(doc, page.id) : undefined}
                />
              ))}
            </ul>
          )}
        </div>
      </main>
    </>
  );
}

function TrashRow({
  title,
  icon,
  trashedAt,
  subpages,
  onOpen,
  onRestore,
  onPurge,
}: {
  title: string;
  icon: string | null;
  trashedAt: number | null;
  subpages: number;
  onOpen: () => void;
  /** Absents pour un lecteur. */
  onRestore: (() => void) | undefined;
  onPurge: (() => void) | undefined;
}) {
  const [confirming, setConfirming] = useState(false);
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
      <button
        type="button"
        onClick={onOpen}
        className="flex min-w-0 flex-1 items-center gap-2 rounded px-1 py-1 text-left hover:bg-bg-hover"
      >
        {icon ? (
          <span className="w-4 text-center">{icon}</span>
        ) : (
          <FileText className="size-4 shrink-0 text-fg-muted" />
        )}
        <span className="truncate font-medium">{title}</span>
        <span className="shrink-0 text-[12px] text-fg-faint">
          {subpages > 0 && `${subpages} sous-page${subpages > 1 ? "s" : ""} · `}
          {trashedAt !== null && dateFormat.format(trashedAt)}
        </span>
      </button>
      {onRestore && onPurge && (
        <div className="flex items-center gap-1">
          {confirming ? (
            <>
              <Button size="sm" className="border-danger text-danger" onClick={onPurge}>
                Oui, supprimer
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setConfirming(false)}>
                Annuler
              </Button>
            </>
          ) : (
            <>
              <Button size="sm" variant="ghost" onClick={onRestore}>
                <RotateCcw className="size-3.5" />
                Restaurer
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setConfirming(true)}>
                Supprimer définitivement
              </Button>
            </>
          )}
        </div>
      )}
    </li>
  );
}
