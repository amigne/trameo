/** Vue d'un dossier (son contenu), et d'un élément d'un type inconnu de cette version. */
import {
  Button,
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
  FilePlus,
  Folder,
  FolderPlus,
  LayoutTemplate,
  MoreHorizontal,
  Puzzle,
  Trash2,
} from "lucide-react";
import { useEffect, useState } from "react";
import { FolderListBar } from "./FolderListBar.tsx";
import { Header } from "./Header.tsx";
import { ItemList } from "./ItemList.tsx";
import { navigate } from "./navigation.ts";
import { IconHeader } from "./PageIcon.tsx";
import { createAndOpen, createFolderAndOpen } from "./PageTree.tsx";
import { useMembers } from "./people.ts";
import { TitleInput } from "./TitleInput.tsx";
import { TrashBanner } from "./TrashBanner.tsx";
import { consumeTitleFocus } from "./ui-state.ts";
import { pageLabel, useWorkspace } from "./workspace.tsx";

function pageLabelOr(template: PageRecord | undefined): string {
  return template ? pageLabel(template.title) : "aucun";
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
      Lecture seule : votre rôle dans cet espace ne permet pas de modifier les pages.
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
  const { doc: root, tree, tags, properties, canWrite, synced } = useWorkspace();
  const members = useMembers();
  const record = tree.get(folderId);
  const crumbs = useCrumbs(folderId);
  const [focusTitle] = useState(() => consumeTitleFocus(folderId));
  const label = record ? pageLabel(record.title) : "";

  useEffect(() => {
    document.title = `${label} · Trameo`;
  }, [label]);

  if (!record || !root) return null;
  const inTrash = tree.isInTrash(folderId);
  const editable = canWrite && !inTrash;
  const text = titleText(root, folderId);
  const children = tree.children(folderId);
  const view = record.listView;
  const items = listItems(children, view, properties, tags, members.name);
  const columns = listColumns(view, properties);

  return (
    <>
      <Header
        onExpand={onExpand}
        crumbs={crumbs}
        synced={synced}
        actions={
          canWrite && !inTrash ? (
            <Menu>
              <MenuTrigger asChild>
                <Button variant="ghost" size="icon" aria-label="Actions sur le dossier">
                  <MoreHorizontal className="size-4" />
                </Button>
              </MenuTrigger>
              <MenuContent align="end">
                <MenuItem icon={FilePlus} onSelect={() => createAndOpen(root, folderId)}>
                  Nouvelle page dans ce dossier
                </MenuItem>
                <MenuItem icon={FolderPlus} onSelect={() => createFolderAndOpen(root, folderId)}>
                  Nouveau sous-dossier
                </MenuItem>
                <MenuSeparator />
                <MenuSub>
                  <MenuSubTrigger icon={LayoutTemplate}>
                    Modèle des nouvelles pages :{" "}
                    {pageLabelOr(tree.templates.find((t) => t.id === record?.defaultTemplate))}
                  </MenuSubTrigger>
                  <MenuSubContent aria-label="Modèle des nouvelles pages">
                    <MenuRadioGroup
                      value={record?.defaultTemplate ?? ""}
                      onValueChange={(value) =>
                        root && setDefaultTemplate(root, folderId, value === "" ? null : value)
                      }
                    >
                      <MenuRadioItem value="">Aucun</MenuRadioItem>
                      {tree.templates.map((template) => (
                        <MenuRadioItem key={template.id} value={template.id}>
                          {pageLabel(template.title)}
                        </MenuRadioItem>
                      ))}
                    </MenuRadioGroup>
                  </MenuSubContent>
                </MenuSub>
                <MenuSeparator />
                <MenuItem icon={Trash2} danger onSelect={() => trashPage(root, folderId)}>
                  Mettre à la corbeille
                </MenuItem>
              </MenuContent>
            </Menu>
          ) : undefined
        }
      />
      {!canWrite && <ReadOnlyNotice />}
      {inTrash && canWrite && (
        <TrashBanner
          what="Ce dossier"
          onRestore={() => restorePage(root, folderId)}
          onPurge={() => {
            purgePage(root, folderId);
            navigate("/corbeille");
          }}
        />
      )}
      <main className="flex-1 overflow-y-auto">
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
              readOnly={!editable}
              placeholder="Dossier sans titre"
              label="Titre du dossier"
              onSubmit={() => {
                if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
              }}
            />
          )}
          <div className="mb-4 flex flex-wrap items-center gap-2">
            <p className="text-[13px] text-fg-muted">
              Dossier ·{" "}
              {children.length === 0
                ? "vide"
                : `${children.length} élément${children.length > 1 ? "s" : ""}`}
              {items.length !== children.length &&
                ` · ${items.length} affiché${items.length > 1 ? "s" : ""}`}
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
            {editable && (
              <div className="ml-auto flex gap-2">
                <Button size="sm" onClick={() => createAndOpen(root, folderId)}>
                  <FilePlus className="size-3.5" />
                  Nouvelle page
                </Button>
                <Button size="sm" onClick={() => createFolderAndOpen(root, folderId)}>
                  <FolderPlus className="size-3.5" />
                  Nouveau dossier
                </Button>
              </div>
            )}
          </div>
          {children.length === 0 ? (
            <p className="border-t border-border pt-4 text-fg-faint">Ce dossier est vide.</p>
          ) : items.length === 0 ? (
            <p className="border-t border-border pt-4 text-fg-faint">
              Aucun élément ne remplit les filtres.
            </p>
          ) : (
            <ItemList
              items={items}
              tree={tree}
              tags={tags}
              label={`Contenu du dossier ${label}`}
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

/** Élément créé par une version plus récente : on le montre et on le conserve intact. */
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
          what="Cet élément"
          onRestore={() => restorePage(root, itemId)}
          onPurge={() => {
            purgePage(root, itemId);
            navigate("/corbeille");
          }}
        />
      )}
      <main className="flex flex-1 flex-col items-center justify-center gap-3 px-6 text-center text-fg-muted">
        <Puzzle className="size-10 text-fg-faint" strokeWidth={1.5} />
        <h1 className="text-[18px] font-semibold text-fg">{pageLabel(record.title)}</h1>
        <p className="max-w-md">
          Cet élément est de type « {record.kind} », que cette version de Trameo ne sait pas
          afficher. Il est conservé tel quel : mettez Trameo à jour pour l'ouvrir.
        </p>
        {canWrite && !inTrash && (
          <Button onClick={() => trashPage(root, itemId)}>
            <Trash2 className="size-3.5" />
            Mettre à la corbeille
          </Button>
        )}
      </main>
    </>
  );
}
