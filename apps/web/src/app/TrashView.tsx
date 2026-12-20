import { currentFormats, dateTimeFormat } from "@trameo/i18n";
import { Button } from "@trameo/ui";
import { emptyTrash, type PageRecord, purgePage, restorePage } from "@trameo/workspace";
import { RotateCcw, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { useErasing } from "./delete-items.ts";
import { useDocumentTitle } from "./document-title.ts";
import { Header } from "./Header.tsx";
import { ItemIcon } from "./ItemList.tsx";
import { t } from "./i18n.ts";
import { navigateToPage } from "./navigation.ts";
import { pageLabel, useWorkspace } from "./workspace.tsx";

const dateFormat = {
  format: (date: Date | number) =>
    dateTimeFormat(currentFormats(), { dateStyle: "medium", timeStyle: "short" }).format(date),
};

export function TrashView({ onExpand }: { onExpand?: (() => void) | undefined }) {
  const { doc, tree, settled, canWrite } = useWorkspace();
  const [confirmEmpty, setConfirmEmpty] = useState(false);
  const erasing = useErasing();
  const pages = tree.trash.filter((page) => !erasing.has(page.id));

  useDocumentTitle(t("Trash"));

  return (
    <>
      <Header onExpand={onExpand} crumbs={[{ id: "trash", label: t("Trash") }]} synced={settled} />
      <main data-tab-scroll className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[760px] px-6 pt-16 pb-32 sm:px-12">
          <div className="mb-6 flex flex-wrap items-center gap-3">
            <h1 className="text-[32px] leading-tight font-semibold tracking-tight">{t("Trash")}</h1>
            {doc && canWrite && pages.length > 0 && (
              <div className="ml-auto flex items-center gap-2">
                {confirmEmpty ? (
                  <>
                    <span className="text-[13px] text-fg-muted">
                      {t("Delete {{count}} items for good?", { count: pages.length })}
                    </span>
                    <Button
                      size="sm"
                      className="border-danger text-danger"
                      onClick={() => {
                        emptyTrash(doc);
                        setConfirmEmpty(false);
                      }}
                    >
                      {t("Yes, empty")}
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => setConfirmEmpty(false)}>
                      {t("Cancel")}
                    </Button>
                  </>
                ) : (
                  <Button size="sm" onClick={() => setConfirmEmpty(true)}>
                    <Trash2 className="size-3.5" />
                    {t("Empty the trash")}
                  </Button>
                )}
              </div>
            )}
          </div>
          {pages.length === 0 ? (
            <p className="text-fg-muted">{t("The trash is empty.")}</p>
          ) : (
            <ul className="flex flex-col divide-y divide-border border-y border-border">
              {pages.map((page) => (
                <TrashRow
                  key={page.id}
                  title={pageLabel(page.title)}
                  item={page}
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
  item,
  trashedAt,
  subpages,
  onOpen,
  onRestore,
  onPurge,
}: {
  title: string;
  item: PageRecord;
  trashedAt: number | null;
  subpages: number;
  onOpen: () => void;
  /** Missing for a reader. */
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
        <ItemIcon item={item} className="text-fg-muted" />
        <span className="truncate font-medium">{title}</span>
        <span className="shrink-0 text-[12px] text-fg-faint">
          {subpages > 0 && t("{{count}} items inside · ", { count: subpages })}
          {trashedAt !== null && dateFormat.format(trashedAt)}
        </span>
      </button>
      {onRestore && onPurge && (
        <div className="flex items-center gap-1">
          {confirming ? (
            <>
              <Button size="sm" className="border-danger text-danger" onClick={onPurge}>
                {t("Yes, delete")}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setConfirming(false)}>
                {t("Cancel")}
              </Button>
            </>
          ) : (
            <>
              <Button size="sm" variant="ghost" onClick={onRestore}>
                <RotateCcw className="size-3.5" />
                {t("Restore")}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setConfirming(true)}>
                {t("Delete for good")}
              </Button>
            </>
          )}
        </div>
      )}
    </li>
  );
}
