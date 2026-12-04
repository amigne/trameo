import { useQuery } from "@tanstack/react-query";
import { type Editor, PageEditor } from "@trameo/editor";
import {
  Button,
  cn,
  Menu,
  MenuContent,
  MenuItem,
  MenuLabel,
  MenuRadioGroup,
  MenuRadioItem,
  MenuSeparator,
  MenuTrigger,
} from "@trameo/ui";
import {
  databaseOf,
  ensureRow,
  isKnownKind,
  isPageWidth,
  PAGE_WIDTHS,
  type PageWidth,
  purgePage,
  restorePage,
  setAliases,
  setDescription,
  setIcon,
  setLocked,
  setPageWidth,
  titleText,
  trashPage,
} from "@trameo/workspace";
import {
  FileArchive,
  FileDown,
  FilePlus,
  FolderInput,
  FolderPlus,
  LayoutTemplate,
  Lock,
  LockOpen,
  MoreHorizontal,
  Printer,
  Tags,
  Trash2,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { registry } from "../modules.ts";
import { AliasesBar } from "./AliasesBar.tsx";
import { api, useInstance } from "./api.ts";
import { CollectionSub } from "./collections.tsx";
import { DatabaseView, useDatabaseHost, useRowValues } from "./DatabaseView.tsx";
import { DescriptionInput } from "./DescriptionInput.tsx";
import { useDateHost } from "./dates.ts";
import { FolderView, UnsupportedView } from "./FolderView.tsx";
import { useFileHost } from "./files.ts";
import { CenteredMessage, Header } from "./Header.tsx";
import { JournalBar } from "./journal.tsx";
import { MoveToDialog } from "./moves.tsx";
import { navigate, navigateToPage } from "./navigation.ts";
import { AddCoverButton, CoverBanner } from "./PageCover.tsx";
import { IconHeader } from "./PageIcon.tsx";
import { createAndOpen, createFolderAndOpen } from "./PageTree.tsx";
import { useAnchorScroll, usePageHost } from "./pagelinks.ts";
import { usePeopleHost } from "./people.ts";
import { PrintNotes, usePrintTitle } from "./print.tsx";
import { PropertiesPanel } from "./properties.tsx";
import { useDocument } from "./sync.ts";
import { TitleInput } from "./TitleInput.tsx";
import { TrashBanner } from "./TrashBanner.tsx";
import { TagBar } from "./tags.tsx";
import {
  ApplyTemplateDialog,
  createFromTemplateAndOpen,
  newRow,
  saveAsTemplate,
  TemplateParentBar,
  TemplateStarter,
  useTemplateHost,
} from "./templates.tsx";
import { consumeTitleFocus } from "./ui-state.ts";
import { pageLabel, useProperties, useWorkspace } from "./workspace.tsx";

const NO_VALUES: Readonly<Record<string, unknown>> = {};

/** Largeur maximale du contenu pour chaque largeur de page. */
const widthClass: Record<PageWidth, string> = {
  narrow: "max-w-[760px]",
  wide: "max-w-[1160px]",
  full: "max-w-none",
};

const widthLabel: Record<PageWidth, string> = {
  narrow: "Étroite",
  wide: "Large",
  full: "Pleine largeur",
};

/** Un élément de l'arbre : page, dossier, ou type non pris en charge par cette version. */
export function PageView({
  pageId,
  onExpand,
}: {
  pageId: string;
  onExpand?: (() => void) | undefined;
}) {
  const workspace = useWorkspace();
  const record = workspace.tree.get(pageId);
  if (record?.kind === "folder") return <FolderView folderId={pageId} onExpand={onExpand} />;
  if (record?.kind === "database") {
    return <DatabaseView databaseId={pageId} onExpand={onExpand} />;
  }
  if (record && !isKnownKind(record.kind)) {
    return <UnsupportedView itemId={pageId} onExpand={onExpand} />;
  }
  return <PageContent pageId={pageId} onExpand={onExpand} />;
}

function PageContent({
  pageId,
  onExpand,
}: {
  pageId: string;
  onExpand?: (() => void) | undefined;
}) {
  const workspace = useWorkspace();
  const { doc: root, tree, tags, properties, canWrite } = workspace;
  const record = tree.get(pageId);
  // Uses of each property, to offer the most used first (ADR 0017).
  const usage = useMemo(() => {
    const out = new Map<string, number>();
    for (const page of tree.pages.values()) {
      for (const id of Object.keys(page.props)) out.set(id, (out.get(id) ?? 0) + 1);
    }
    return out;
  }, [tree]);
  const elsewhere = usePageElsewhere(pageId, !record && workspace.settled);
  // On n'ouvre (et ne crée) le document de la page que si l'arbre la connaît.
  const page = useDocument(record?.kind === "page" ? pageId : null);
  // A row of a database reads its properties from the database document.
  const rowOf = record ? databaseOf(tree, pageId) : null;
  const row = useDocument(rowOf);
  const columns = useProperties(row.document?.doc ?? null);
  const rowValues = useRowValues(row.document?.doc ?? null);
  const [focusTitle] = useState(() => consumeTitleFocus(pageId));
  const instance = useInstance();
  const files = useFileHost(
    workspace.info?.id ?? null,
    canWrite && !(record && tree.isInTrash(pageId)),
    instance.data?.max_upload_bytes ?? null,
  );
  const pages = usePageHost();
  const people = usePeopleHost();
  const dates = useDateHost();
  const templateHost = useTemplateHost(pageId);
  const databases = useDatabaseHost(pageId, canWrite && !(record && tree.isInTrash(pageId)));
  const editorRef = useRef<Editor | null>(null);
  const [editor, setEditor] = useState<Editor | null>(null);
  const [moving, setMoving] = useState(false);
  const [applying, setApplying] = useState(false);
  const [addingAlias, setAddingAlias] = useState(false);
  // Revealed once the menu has closed, or it would take the focus back from the field.
  const revealAlias = useRef(false);
  useAnchorScroll(editor);
  const contentEmpty = useEditorEmpty(editor);
  // Entrée dans le titre avant que l'éditeur soit prêt : le focus lui sera donné à son arrivée.
  const pendingFocus = useRef(false);
  const onEditor = useCallback((next: Editor | null) => {
    editorRef.current = next;
    setEditor(next);
    if (next && pendingFocus.current) {
      pendingFocus.current = false;
      focusEditorStart(next);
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
  usePrintTitle(label);

  if (!record || !root) {
    return (
      <>
        <Header onExpand={onExpand} crumbs={[]} synced={workspace.settled} />
        <CenteredMessage>
          {elsewhere === "searching" ? (
            <p>Chargement…</p>
          ) : workspace.settled ? (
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
  const isTemplate = record.isTemplate;
  // A row template of a database (#19): its new rows, not new pages, come from it.
  const rowDatabase = isTemplate ? rowOf : null;
  const startFromTemplate = () => {
    if (rowDatabase && row.document) {
      navigateToPage(newRow(root, row.document.doc, rowDatabase, pageId));
    } else {
      void createFromTemplateAndOpen(root, pageId, null);
    }
  };
  // A locked page keeps its content from accidental edits (#4); it can still be moved.
  const editable = canWrite && !inTrash && !record.locked;
  const crumbs = [
    ...(isTemplate ? [{ id: "templates", label: "Modèles", href: "/modeles" }] : []),
    ...[...tree.ancestors(pageId), record].map((p) => ({ id: p.id, label: pageLabel(p.title) })),
  ];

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
            <MenuContent
              align="end"
              onCloseAutoFocus={(event) => {
                if (!revealAlias.current) return;
                revealAlias.current = false;
                event.preventDefault();
                setAddingAlias(true);
              }}
            >
              {canWrite && !isTemplate && (
                <MenuItem icon={FilePlus} onSelect={() => createAndOpen(root, pageId)}>
                  Ajouter une sous-page
                </MenuItem>
              )}
              {canWrite && !isTemplate && (
                <MenuItem icon={FolderPlus} onSelect={() => createFolderAndOpen(root, pageId)}>
                  Ajouter un sous-dossier
                </MenuItem>
              )}
              {canWrite && !inTrash && (
                <>
                  <MenuSeparator />
                  <MenuLabel>Largeur de la page</MenuLabel>
                  <MenuRadioGroup
                    value={record.width}
                    onValueChange={(value) => {
                      if (isPageWidth(value)) setPageWidth(root, pageId, value);
                    }}
                  >
                    {PAGE_WIDTHS.map((width) => (
                      <MenuRadioItem key={width} value={width}>
                        {widthLabel[width]}
                      </MenuRadioItem>
                    ))}
                  </MenuRadioGroup>
                  <MenuSeparator />
                </>
              )}
              {canWrite && !inTrash && (
                <>
                  <MenuItem
                    icon={record.locked ? LockOpen : Lock}
                    onSelect={() => setLocked(root, pageId, !record.locked)}
                  >
                    {record.locked ? "Déverrouiller la page" : "Verrouiller la page"}
                  </MenuItem>
                  {editable && (
                    <MenuItem
                      icon={Tags}
                      onSelect={() => {
                        revealAlias.current = true;
                      }}
                    >
                      Ajouter un alias
                    </MenuItem>
                  )}
                  <MenuSeparator />
                </>
              )}
              <MenuItem
                icon={FileDown}
                onSelect={() =>
                  window.open(`/api/v1/pages/${pageId}/markdown`, "_blank", "noopener")
                }
              >
                Exporter en Markdown
              </MenuItem>
              <MenuItem
                icon={FileArchive}
                onSelect={() => window.location.assign(`/api/v1/pages/${pageId}/archive`)}
              >
                Exporter avec les fichiers (.zip)
              </MenuItem>
              <MenuItem icon={Printer} onSelect={() => window.setTimeout(() => window.print(), 0)}>
                Exporter en PDF (impression)
              </MenuItem>
              {!inTrash && canWrite && (
                <>
                  <MenuSeparator />
                  {isTemplate ? (
                    <MenuItem icon={FilePlus} onSelect={startFromTemplate}>
                      Nouvelle page depuis ce modèle
                    </MenuItem>
                  ) : (
                    <>
                      {!record.locked && (
                        <MenuItem icon={LayoutTemplate} onSelect={() => setApplying(true)}>
                          Appliquer un modèle…
                        </MenuItem>
                      )}
                      <MenuItem
                        icon={LayoutTemplate}
                        onSelect={() => void saveAsTemplate(root, pageId)}
                      >
                        Enregistrer comme modèle
                      </MenuItem>
                      <MenuItem icon={FolderInput} onSelect={() => setMoving(true)}>
                        Déplacer vers…
                      </MenuItem>
                      {record?.kind === "page" && <CollectionSub pageId={pageId} />}
                    </>
                  )}
                  <MenuItem icon={Trash2} danger onSelect={() => trashPage(root, pageId)}>
                    Mettre à la corbeille
                  </MenuItem>
                </>
              )}
            </MenuContent>
          </Menu>
        }
      />
      <MoveToDialog root={root} pageIds={[pageId]} open={moving} onOpenChange={setMoving} />
      <ApplyTemplateDialog root={root} pageId={pageId} open={applying} onOpenChange={setApplying} />
      {isTemplate && !inTrash && (
        <div
          role="note"
          className="flex flex-wrap items-center justify-center gap-2 border-y border-border bg-bg-subtle px-4 py-1.5 text-[12px] text-fg-muted print:hidden"
        >
          {rowDatabase
            ? `Modèle de ligne de « ${pageLabel(tree.get(rowDatabase)?.title ?? "")} » : les lignes créées depuis lui en reçoivent une copie.`
            : "Modèle : les pages créées depuis lui en reçoivent une copie."}
          <button
            type="button"
            className="rounded-md px-1.5 py-0.5 font-medium text-accent hover:bg-bg-hover"
            onClick={startFromTemplate}
          >
            {rowDatabase ? "Nouvelle ligne depuis ce modèle" : "Nouvelle page depuis ce modèle"}
          </button>
        </div>
      )}
      {!canWrite && (
        <div className="border-y border-border bg-bg-subtle px-4 py-1.5 text-center text-[12px] text-fg-muted print:hidden">
          Lecture seule : votre rôle dans cet espace ne permet pas de modifier les pages.
        </div>
      )}
      {inTrash && canWrite && (
        <TrashBanner
          onRestore={() => restorePage(root, pageId)}
          onPurge={() => {
            purgePage(root, pageId);
            navigate("/corbeille");
          }}
        />
      )}
      {record.locked && !inTrash && (
        <div
          role="note"
          className="flex flex-wrap items-center justify-center gap-2 border-y border-border bg-bg-subtle px-4 py-1.5 text-[12px] text-fg-muted print:hidden"
        >
          <Lock className="size-3.5" aria-hidden />
          Page verrouillée : son contenu ne se modifie pas par erreur.
          {canWrite && (
            <button
              type="button"
              className="rounded-md px-1.5 py-0.5 font-medium text-accent hover:bg-bg-hover"
              onClick={() => setLocked(root, pageId, false)}
            >
              Déverrouiller
            </button>
          )}
        </div>
      )}
      <main className="flex-1 overflow-y-auto print:overflow-visible">
        {record.cover && (
          <CoverBanner
            doc={root}
            pageId={pageId}
            cover={record.cover}
            files={files}
            editable={editable}
          />
        )}
        <div
          data-page-width={record.width}
          className={cn(
            "mx-auto px-6 pb-32 sm:px-12 print:max-w-none print:p-0",
            record.cover ? (record.icon ? "pt-0" : "pt-8") : "pt-16",
            widthClass[record.width],
          )}
        >
          <IconHeader
            icon={record.icon}
            editable={editable}
            onChange={(icon) => setIcon(root, pageId, icon)}
            label={label}
            overlap={record.cover !== null}
            actions={
              !record.cover && editable ? (
                <AddCoverButton doc={root} pageId={pageId} files={files} />
              ) : undefined
            }
          />
          <h1 className="trameo-print-title hidden print:block">{label}</h1>
          {text && (
            <TitleInput
              text={text}
              autoFocus={focusTitle && editable}
              readOnly={!editable}
              onSubmit={enterContent}
            />
          )}
          <DescriptionInput
            value={record.description}
            editable={editable}
            label="Description de la page"
            onChange={(description) => setDescription(root, pageId, description)}
          />
          {record.journal && (
            <JournalBar
              doc={root}
              tree={tree}
              pageId={pageId}
              day={record.journal}
              editable={editable}
            />
          )}
          {isTemplate && !rowDatabase && (
            <TemplateParentBar root={root} templateId={pageId} editable={editable} />
          )}
          <AliasesBar
            aliases={record.aliases}
            editable={editable}
            adding={addingAlias}
            onAddingChange={setAddingAlias}
            onChange={(aliases) => setAliases(root, pageId, aliases)}
          />
          <TagBar
            doc={root}
            pageId={pageId}
            pageTags={record.tags}
            tags={tags}
            editable={editable}
          />
          {rowOf ? (
            // A database row: its properties are the columns of the database (#4).
            row.document && row.loaded ? (
              <PropertiesPanel
                doc={row.document.doc}
                pageId={pageId}
                raw={rowValues.get(pageId) ?? NO_VALUES}
                page={record}
                properties={columns}
                editable={editable && row.denied === null}
                prepare={() => row.document && ensureRow(row.document.doc, pageId)}
              />
            ) : null
          ) : (
            <PropertiesPanel
              doc={root}
              pageId={pageId}
              raw={record.props}
              page={record}
              properties={properties}
              editable={editable}
              usage={usage}
            />
          )}
          {page.denied === "read" ? (
            <p className="text-fg-muted">Vous n'avez pas accès au contenu de cette page.</p>
          ) : page.document && page.loaded ? (
            <PageEditor
              doc={page.document.doc}
              registry={registry}
              editable={editable && page.denied === null}
              autofocus={!focusTitle && editable}
              onEditor={onEditor}
              files={files}
              pages={pages}
              people={people}
              dates={dates}
              databases={databases}
              templates={templateHost}
            />
          ) : (
            <p className="text-fg-faint">Chargement…</p>
          )}
          {editable && !isTemplate && contentEmpty && page.denied === null && (
            <TemplateStarter root={root} pageId={pageId} onMore={() => setApplying(true)} />
          )}
          <PrintNotes editor={editor} />
        </div>
      </main>
    </>
  );
}

/** Whether the editor has no content yet (a new page), kept current. */
function useEditorEmpty(editor: Editor | null): boolean {
  const subscribe = useCallback(
    (listener: () => void) => {
      if (!editor) return () => {};
      editor.on("update", listener);
      editor.on("transaction", listener);
      return () => {
        editor.off("update", listener);
        editor.off("transaction", listener);
      };
    },
    [editor],
  );
  return useSyncExternalStore(subscribe, () =>
    editor && !editor.isDestroyed ? editor.isEmpty : false,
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

/**
 * Page absente de l'espace courant (lien partagé, par exemple) : si elle appartient à un
 * autre espace du compte, on bascule sur celui-ci.
 */
function usePageElsewhere(pageId: string, enabled: boolean): "searching" | "none" {
  const { info, workspaces, select } = useWorkspace();
  const query = useQuery({
    queryKey: ["page", pageId],
    enabled,
    retry: false,
    queryFn: async () =>
      (
        await api.GET("/api/v1/pages/{page_id}", {
          params: { path: { page_id: pageId } },
        })
      ).data ?? null,
  });
  const target = query.data?.workspace_id;
  const known = target !== undefined && workspaces.some((w) => w.id === target);
  useEffect(() => {
    if (known && target !== info?.id) select(target);
  }, [known, target, info?.id, select]);
  if (enabled && (query.isPending || (known && target !== info?.id))) return "searching";
  return "none";
}
