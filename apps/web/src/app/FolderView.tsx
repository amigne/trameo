/** View of a folder (its content), and of an item of a kind this version does not know. */
import {
  Button,
  cn,
  Menu,
  MenuContent,
  MenuItem,
  MenuRadioGroup,
  MenuRadioItem,
  MenuSeparator,
  MenuSub,
  MenuSubContent,
  MenuSubTrigger,
  MenuTrigger,
} from "@trameo/ui";
import {
  listColumns,
  listItems,
  type PageRecord,
  purgePage,
  restorePage,
  setDefaultTemplate,
  setIcon,
  setListView,
  titleText,
  trashPage,
} from "@trameo/workspace";
import {
  FileCode,
  FilePlus,
  Folder,
  FolderPlus,
  LayoutTemplate,
  Link,
  MoreHorizontal,
  Puzzle,
  Trash2,
} from "lucide-react";
import { useState } from "react";
import { AiAccessChoice } from "./ai-access.tsx";
import { copyPageLink } from "./copy-link.ts";
import { deleteItems } from "./delete-items.ts";
import { useDocumentTitle } from "./document-title.ts";
import { ExportDialog } from "./ExportDialog.tsx";
import { FolderListBar } from "./FolderListBar.tsx";
import { Header } from "./Header.tsx";
import { ItemList } from "./ItemList.tsx";
import { t } from "./i18n.ts";
import { JournalCalendar } from "./journal.tsx";
import { useMoment } from "./moment.ts";
import { navigate, TRASH_PATH } from "./navigation.ts";
import { IconHeader } from "./PageIcon.tsx";
import { createAndOpen, createFolderAndOpen } from "./PageTree.tsx";
import { useMembers } from "./people.ts";
import { TitleInput } from "./TitleInput.tsx";
import { TrashBanner } from "./TrashBanner.tsx";
import { titleFocused, wantsTitleFocus } from "./ui-state.ts";
import { PageWatchItems } from "./watches.tsx";
import { pageLabel, useWorkspace } from "./workspace.tsx";

function pageLabelOr(template: PageRecord | undefined): string {
  return template ? pageLabel(template.title) : t("none");
}

function useCrumbs(id: string) {
  const { tree } = useWorkspace();
  const record = tree.get(id);
  if (!record) return [];
  return [...tree.ancestors(id), record].map((p) => ({ id: p.id, label: pageLabel(p.title) }));
}

function ReadOnlyNotice() {
  return (
    <div className="border-y border-border bg-bg-subtle px-4 py-1.5 text-center text-[12px] text-fg-muted">
      {t("Read only: your role in this workspace does not allow changing pages.")}
    </div>
  );
}

export function FolderView({
  folderId,
  onExpand,
}: {
  folderId: string;
  onExpand?: (() => void) | undefined;
}) {
  const { doc: root, tree, tags, properties, canWrite, synced, info } = useWorkspace();
  const members = useMembers();
  const record = tree.get(folderId);
  const crumbs = useCrumbs(folderId);
  const [focusTitle] = useState(() => wantsTitleFocus(folderId));
  const label = record ? pageLabel(record.title) : "";

  useDocumentTitle(label);
  // Filters and sorts may read `today()`.
  useMoment();

  const [exporting, setExporting] = useState(false);
  if (!record || !root) return null;
  const inTrash = tree.isInTrash(folderId);
  const editable = canWrite && !inTrash;
  const text = titleText(root, folderId);
  // The journal of the personal workspace is a calendar (#174): its days are not listed.
  const calendar = record.journalHome && info?.personal === true;
  const children = tree.children(folderId).filter((child) => !calendar || !child.journal);
  const view = record.listView;
  const items = listItems(children, view, properties, tags, members.name);
  const columns = listColumns(view, properties);

  const writable = canWrite && !inTrash;

  return (
    <>
      <Header
        onExpand={onExpand}
        crumbs={crumbs}
        synced={synced}
        actions={
          <Menu>
            <MenuTrigger asChild>
              <Button variant="ghost" size="icon" aria-label={t("Folder actions")}>
                <MoreHorizontal className="size-4" />
              </Button>
            </MenuTrigger>
            <MenuContent align="end">
              {writable && (
                <>
                  {/* The journal's pages are made from its calendar (#174). */}
                  {!calendar && (
                    <>
                      <MenuItem icon={FilePlus} onSelect={() => createAndOpen(root, folderId)}>
                        {t("New page in this folder")}
                      </MenuItem>
                      <MenuItem
                        icon={FolderPlus}
                        onSelect={() => createFolderAndOpen(root, folderId)}
                      >
                        {t("New subfolder")}
                      </MenuItem>
                      <MenuSeparator />
                    </>
                  )}
                  <MenuSub>
                    <MenuSubTrigger icon={LayoutTemplate}>
                      {t("Template of new pages: {{template}}", {
                        template: pageLabelOr(
                          tree.templates.find((t) => t.id === record?.defaultTemplate),
                        ),
                      })}
                    </MenuSubTrigger>
                    <MenuSubContent aria-label={t("Template of new pages")}>
                      <MenuRadioGroup
                        value={record?.defaultTemplate ?? ""}
                        onValueChange={(value) =>
                          root && setDefaultTemplate(root, folderId, value === "" ? null : value)
                        }
                      >
                        <MenuRadioItem value="">{t("None")}</MenuRadioItem>
                        {tree.templates.map((template) => (
                          <MenuRadioItem key={template.id} value={template.id}>
                            {pageLabel(template.title)}
                          </MenuRadioItem>
                        ))}
                      </MenuRadioGroup>
                    </MenuSubContent>
                  </MenuSub>
                  {root && <AiAccessChoice doc={root} tree={tree} id={folderId} />}
                  <MenuSeparator />
                </>
              )}
              {!inTrash && <PageWatchItems pageId={folderId} hasSubpages />}
              <MenuItem icon={Link} onSelect={() => void copyPageLink(folderId)}>
                {t("Copy link")}
              </MenuItem>
              {!inTrash && info && (
                <MenuItem icon={FileCode} onSelect={() => setExporting(true)}>
                  {t("Export as HTML…")}
                </MenuItem>
              )}
              {writable && (
                <>
                  <MenuSeparator />
                  <MenuItem icon={Trash2} danger onSelect={() => deleteItems(root, [folderId])}>
                    {t("Move to the trash")}
                  </MenuItem>
                </>
              )}
            </MenuContent>
          </Menu>
        }
      />
      {info && (
        <ExportDialog
          workspaceId={info.id}
          workspaceName={info.name}
          format="html"
          page={{ id: folderId, title: label, choice: false }}
          open={exporting}
          onOpenChange={setExporting}
        />
      )}
      {!canWrite && <ReadOnlyNotice />}
      {inTrash && canWrite && (
        <TrashBanner
          id={folderId}
          what={t("This folder")}
          onRestore={() => restorePage(root, folderId)}
          onPurge={() => {
            purgePage(root, folderId);
            navigate(TRASH_PATH);
          }}
        />
      )}
      <main data-tab-scroll className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[960px] px-6 pt-16 pb-32 sm:px-12">
          <IconHeader
            icon={record.icon}
            editable={editable}
            onChange={(icon) => setIcon(root, folderId, icon)}
            fallback={<Folder className="size-12" strokeWidth={1.5} />}
            label={label}
          />
          {text && (
            <TitleInput
              text={text}
              autoFocus={focusTitle && editable}
              onFocused={() => titleFocused(folderId)}
              readOnly={!editable}
              placeholder={t("Untitled folder")}
              label={t("Folder title")}
              onSubmit={() => {
                if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
              }}
            />
          )}
          {calendar && <JournalCalendar doc={root} tree={tree} editable={editable} />}
          <div className="mb-4 flex flex-wrap items-center gap-2">
            <p
              className={cn(
                "text-[13px] text-fg-muted",
                calendar && children.length === 0 && "hidden",
              )}
            >
              {t("Folder ·")}{" "}
              {children.length === 0
                ? t("empty")
                : t("{{count}} items", { count: children.length })}
              {items.length !== children.length && t(" · {{count}} shown", { count: items.length })}
            </p>
            {editable && children.length > 0 && (
              <FolderListBar
                doc={root}
                folderId={folderId}
                view={view}
                properties={properties}
                tags={tags}
              />
            )}
            {editable && !calendar && (
              <div className="ml-auto flex gap-2">
                <Button size="sm" onClick={() => createAndOpen(root, folderId)}>
                  <FilePlus className="size-3.5" />
                  {t("New page")}
                </Button>
                <Button size="sm" onClick={() => createFolderAndOpen(root, folderId)}>
                  <FolderPlus className="size-3.5" />
                  {t("New folder")}
                </Button>
              </div>
            )}
          </div>
          {children.length === 0 ? (
            calendar ? null : (
              <p className="border-t border-border pt-4 text-fg-faint">
                {t("This folder is empty.")}
              </p>
            )
          ) : items.length === 0 ? (
            <p className="border-t border-border pt-4 text-fg-faint">
              {t("No item meets the filters.")}
            </p>
          ) : (
            <ItemList
              items={items}
              tree={tree}
              tags={tags}
              label={t("Content of the folder {{name}}", { name: label })}
              columns={columns}
              properties={properties}
              sort={view.sort}
              onSort={
                editable ? (sort) => setListView(root, folderId, { ...view, sort }) : undefined
              }
            />
          )}
        </div>
      </main>
    </>
  );
}

/** Item created by a newer version: shown and kept intact. */
export function UnsupportedView({
  itemId,
  onExpand,
}: {
  itemId: string;
  onExpand?: (() => void) | undefined;
}) {
  const { doc: root, tree, canWrite, synced } = useWorkspace();
  const record = tree.get(itemId);
  const crumbs = useCrumbs(itemId);
  if (!record || !root) return null;
  const inTrash = tree.isInTrash(itemId);
  return (
    <>
      <Header onExpand={onExpand} crumbs={crumbs} synced={synced} />
      {inTrash && canWrite && (
        <TrashBanner
          id={itemId}
          what={t("This item")}
          onRestore={() => restorePage(root, itemId)}
          onPurge={() => {
            purgePage(root, itemId);
            navigate(TRASH_PATH);
          }}
        />
      )}
      <main className="flex flex-1 flex-col items-center justify-center gap-3 px-6 text-center text-fg-muted">
        <Puzzle className="size-10 text-fg-faint" strokeWidth={1.5} />
        <h1 className="text-[18px] font-semibold text-fg">{pageLabel(record.title)}</h1>
        <p className="max-w-md">
          {t(
            "This item is of type “{{kind}}”, which this version of Trameo cannot show. It is kept as it is: update Trameo to open it.",
            { kind: record.kind },
          )}
        </p>
        {canWrite && !inTrash && (
          <Button onClick={() => trashPage(root, itemId)}>
            <Trash2 className="size-3.5" />
            {t("Move to the trash")}
          </Button>
        )}
      </main>
    </>
  );
}
