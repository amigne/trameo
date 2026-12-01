/** Vue d'un dossier (son contenu), et d'un élément d'un type inconnu de cette version. */
import { IconGlyph } from "@trameo/editor";
import { Button, Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from "@trameo/ui";
import { purgePage, restorePage, titleText, trashPage } from "@trameo/workspace";
import { FilePlus, Folder, FolderPlus, MoreHorizontal, Puzzle, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Header } from "./Header.tsx";
import { ItemList } from "./ItemList.tsx";
import { navigate } from "./navigation.ts";
import { createAndOpen, createFolderAndOpen } from "./PageTree.tsx";
import { TitleInput } from "./TitleInput.tsx";
import { TrashBanner } from "./TrashBanner.tsx";
import { consumeTitleFocus } from "./ui-state.ts";
import { pageLabel, useWorkspace } from "./workspace.tsx";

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
  const { doc: root, tree, tags, canWrite, synced } = useWorkspace();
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
  const items = tree.children(folderId);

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
          <div aria-hidden className="mb-3 text-[48px] leading-none text-fg-faint">
            {record.icon ? (
              <IconGlyph icon={record.icon} size={48} strokeWidth={1.5} />
            ) : (
              <Folder className="size-12" strokeWidth={1.5} />
            )}
          </div>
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
              {items.length === 0
                ? "vide"
                : `${items.length} élément${items.length > 1 ? "s" : ""}`}
            </p>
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
          {items.length === 0 ? (
            <p className="border-t border-border pt-4 text-fg-faint">Ce dossier est vide.</p>
          ) : (
            <ItemList items={items} tree={tree} tags={tags} label={`Contenu du dossier ${label}`} />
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
