/**
 * The reading list (#889, ADR 0060): web pages saved in the personal workspace, reached from
 * the sidebar whichever workspace is open. The server writes them; here they are read,
 * marked as read, moved (they become ordinary pages) or deleted.
 */
import { currentFormats, dateTimeFormat, useFormats } from "@trameo/i18n";
import { Button, cn } from "@trameo/ui";
import { type PageRecord, setItemRead, siteOf } from "@trameo/workspace";
import {
  BookOpen,
  BookOpenCheck,
  Check,
  ExternalLink,
  FolderInput,
  type LucideIcon,
  RotateCcw,
  Trash2,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import type * as Y from "yjs";
import { deleteItems } from "./delete-items.ts";
import { useDocumentTitle } from "./document-title.ts";
import { Header } from "./Header.tsx";
import { t } from "./i18n.ts";
import { personalWorkspace } from "./journal.tsx";
import { pageLabel } from "./labels.ts";
import { MoveToDialog } from "./moves.tsx";
import { navigate, navigateToPage, READ_PATH, READING_PATH } from "./navigation.ts";
import { useWorkspace } from "./workspace.tsx";

/** Opens the reading list, in the personal workspace; null without one. */
export function useOpenReadingList(): (() => void) | null {
  const { info, workspaces, select } = useWorkspace();
  const personal = personalWorkspace(workspaces);
  const open = useCallback(() => {
    navigate(READING_PATH);
    if (personal && info?.id !== personal.id) select(personal.id);
  }, [personal, info, select]);
  return personal ? open : null;
}

export function ReadingListView({
  read,
  onExpand,
}: {
  read: boolean;
  onExpand?: (() => void) | undefined;
}) {
  useFormats();
  const { info, workspaces, doc, tree, settled, canWrite, select } = useWorkspace();
  const personal = personalWorkspace(workspaces);
  const here = personal !== undefined && info?.id === personal.id;
  useDocumentTitle(t("Reading list"));
  // The list belongs to the personal workspace.
  useEffect(() => {
    if (personal && !here) select(personal.id);
  }, [personal, here, select]);

  const all = here ? tree.reading : [];
  const items = all.filter((item) => (item.saved?.readAt !== null) === read);
  const views = [
    { path: READING_PATH, label: t("To read"), shown: !read },
    { path: READ_PATH, label: t("Read"), shown: read },
  ];
  return (
    <>
      <Header
        onExpand={onExpand}
        crumbs={[{ id: "reading-list", label: t("Reading list") }]}
        synced={settled}
      />
      <main data-tab-scroll className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[760px] px-6 pt-16 pb-32 sm:px-12">
          <h1 className="mb-2 text-[32px] leading-tight font-semibold tracking-tight">
            {t("Reading list")}
          </h1>
          <p className="mb-4 text-[13px] text-fg-muted">
            {t("Web pages saved to read later. Only you see them.")}
          </p>
          <nav aria-label={t("Reading list")} className="mb-3 flex gap-1 border-b border-border">
            {views.map((view) => (
              <button
                key={view.path}
                type="button"
                aria-current={view.shown ? "page" : undefined}
                onClick={() => navigate(view.path)}
                className={cn(
                  "-mb-px border-b-2 px-2 py-1 text-[13px]",
                  view.shown
                    ? "border-accent font-medium text-fg"
                    : "border-transparent text-fg-muted hover:text-fg",
                )}
              >
                {view.label}
              </button>
            ))}
          </nav>
          {items.length === 0 ? (
            <p className="text-[13px] text-fg-faint">
              {read ? t("Nothing read yet.") : t("Nothing to read.")}
            </p>
          ) : (
            // biome-ignore lint/a11y/noRedundantRoles: Safari drops the list role of unstyled lists
            <ul role="list" aria-label={t("Saved pages")} className="flex flex-col">
              {items.map((item) => (
                <li
                  key={item.id}
                  className="flex items-center gap-2 rounded-md px-2 py-1.5 hover:bg-bg-hover"
                >
                  <button
                    type="button"
                    className="min-w-0 flex-1 text-left"
                    onClick={() => navigateToPage(item.id)}
                  >
                    <span className="block truncate text-[14px]">{pageLabel(item.title)}</span>
                    <span className="block truncate text-[12px] text-fg-muted">
                      <ItemOrigin item={item} />
                    </span>
                  </button>
                  {doc && canWrite && <ItemActions root={doc} item={item} compact />}
                </li>
              ))}
            </ul>
          )}
        </div>
      </main>
    </>
  );
}

/** Where an item comes from, and when it was saved. */
function ItemOrigin({ item }: { item: PageRecord }) {
  if (!item.saved) return null;
  const date = dateTimeFormat(currentFormats(), { dateStyle: "medium" }).format(item.saved.at);
  return <>{`${siteOf(item.saved.url)} · ${t("Saved on {{date}}", { date })}`}</>;
}

/** Read or to read, Move…, Delete: on an item of the list, and above an open one. */
function ItemActions({
  root,
  item,
  compact = false,
}: {
  root: Y.Doc;
  item: PageRecord;
  compact?: boolean;
}) {
  const [moving, setMoving] = useState(false);
  const label = pageLabel(item.title);
  const isRead = item.saved?.readAt !== null;
  const buttons: { icon: LucideIcon; text: string; onClick: () => void; danger?: boolean }[] = [
    {
      icon: isRead ? RotateCcw : Check,
      text: isRead ? t("Mark as to read") : t("Mark as read"),
      onClick: () => void setItemRead(root, item.id, !isRead),
    },
    { icon: FolderInput, text: t("Move to…"), onClick: () => setMoving(true) },
    { icon: Trash2, text: t("Delete"), onClick: () => deleteItems(root, [item.id]), danger: true },
  ];
  return (
    <span className="flex flex-wrap items-center gap-1">
      {buttons.map(({ icon: Icon, text, onClick, danger }) => (
        <Button
          key={text}
          size={compact ? "icon" : "sm"}
          {...(compact
            ? {
                variant: "ghost" as const,
                className: "size-7",
                title: text,
                "aria-label": `${text} ${label}`,
              }
            : {})}
          onClick={onClick}
        >
          <Icon className={danger ? "size-3.5 text-danger" : "size-3.5"} />
          {!compact && text}
        </Button>
      ))}
      <MoveToDialog root={root} pageIds={[item.id]} open={moving} onOpenChange={setMoving} filing />
    </span>
  );
}

/** Above an open item: the web page it comes from, and its actions. */
export function ReadingBanner({
  root,
  item,
  canWrite,
}: {
  root: Y.Doc;
  item: PageRecord;
  canWrite: boolean;
}) {
  useFormats();
  if (!item.saved) return null;
  const Icon = item.saved.readAt === null ? BookOpen : BookOpenCheck;
  return (
    <div
      role="note"
      className="mb-4 flex flex-wrap items-center gap-2 print:hidden rounded-md border border-border bg-bg-subtle px-3 py-2 text-[13px]"
    >
      <Icon className="size-4 shrink-0 text-fg-muted" />
      <span className="min-w-0 flex-1">
        <a
          href={item.saved.url}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-1 text-accent hover:underline"
        >
          {t("Original page")}
          <ExternalLink className="size-3" aria-hidden />
        </a>
        <span className="block text-[12px] text-fg-muted">
          <ItemOrigin item={item} />
        </span>
      </span>
      {canWrite && <ItemActions root={root} item={item} />}
    </div>
  );
}
