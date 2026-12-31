import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type Editor, type JSONContent, PageEditor, restoreContent } from "@trameo/editor";
import { Button, cn, Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from "@trameo/ui";
import {
  copyTemplateChain,
  databaseOf,
  ensureRow,
  isKnownKind,
  purgePage,
  readTree,
  restoreEntry,
  restorePage,
  setAliases,
  setDescription,
  setIcon,
  setLocked,
  titleText,
} from "@trameo/workspace";
import {
  CalendarClock,
  Copy,
  CopyPlus,
  FileArchive,
  FileCode,
  FileDown,
  FilePlus,
  FolderInput,
  FolderPlus,
  History,
  Languages,
  LayoutTemplate,
  Link,
  Link2,
  Lock,
  LockOpen,
  MessageSquare,
  MoreHorizontal,
  PanelTop,
  Printer,
  Sparkles,
  Tags,
  Trash2,
  Waypoints,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { hiddenModules, registry } from "../modules.ts";
import { AliasesBar } from "./AliasesBar.tsx";
import { AssistantPanel } from "./ai.tsx";
import { AiAccessChoice } from "./ai-access.tsx";
import { createProposedDatabase } from "./ai-database.tsx";
import { useAssistantEdits } from "./ai-edit.tsx";
import { insertBlocks, ProposalView, useWriter, WriteDialog, WriteStarter } from "./ai-write.tsx";
import { api, useInstance } from "./api.ts";
import { useButtonHost } from "./buttons.ts";
import { CollectionSub } from "./collections.tsx";
import {
  CommentsPanel,
  type CommentUi,
  openThreadCount,
  revealThread,
  useCommentHost,
  usePageComments,
} from "./comments.tsx";
import { copyPageLink } from "./copy-link.ts";
import { DatabaseView, useDatabaseHost, useRowValues } from "./DatabaseView.tsx";
import { DescriptionInput } from "./DescriptionInput.tsx";
import { useDateHost } from "./dates.ts";
import { deleteItems } from "./delete-items.ts";
import { useDocumentTitle } from "./document-title.ts";
import { duplicateAndOpen } from "./duplicate.ts";
import { ExportDialog } from "./ExportDialog.tsx";
import { FolderView, UnsupportedView } from "./FolderView.tsx";
import { useFileHost } from "./files.ts";
import { CenteredMessage, Header } from "./Header.tsx";
import {
  consumeChangesRequest,
  HistoryPanel,
  type HistoryTarget,
  onChangesRequest,
  type VersionEntry,
  VersionPreview,
} from "./history.tsx";
import { t } from "./i18n.ts";
import { JournalActivity, JournalBar } from "./journal.tsx";
import { LinksPanel } from "./links-panel.tsx";
import { MoveToDialog } from "./moves.tsx";
import { native, saveFrom } from "./native.ts";
import {
  graphPath,
  navigate,
  navigateToPage,
  READING_PATH,
  TEMPLATES_PATH,
  TRASH_PATH,
} from "./navigation.ts";
import { AddCoverButton, CoverBanner } from "./PageCover.tsx";
import { IconHeader } from "./PageIcon.tsx";
import { createAndOpen, createFolderAndOpen } from "./PageTree.tsx";
import {
  TranslateDialog,
  TranslatedPage,
  type Translation,
  useTranslationOffered,
} from "./page-translation.tsx";
import { PageWidthChoice, shownWidth, widthClass } from "./page-width.tsx";
import { useAnchorScroll, usePageHost } from "./pagelinks.ts";
import { usePeopleHost } from "./people.ts";
import { PresenceAvatars, usePresence } from "./presence.tsx";
import { downloadPdf, PrintNotes, usePrintTitle } from "./print.tsx";
import { PropertiesPanel } from "./properties.tsx";
import { ReadingBanner } from "./reading-list.tsx";
import { useReverseColumns } from "./reverse-columns.ts";
import { dayLabel, ReviewBanner, ReviewDialog } from "./reviews.tsx";
import { useRowTemplateHost } from "./row-template.tsx";
import { contentTemplateOf } from "./row-template-model.ts";
import { SCRATCHPAD_PATH, ScratchpadBanner } from "./scratchpad.tsx";
import { errorMessage } from "./session.tsx";
import { useDocument } from "./sync.ts";
import { useSyncedHost } from "./synced.tsx";
import { TitleInput } from "./TitleInput.tsx";
import { TrashBanner } from "./TrashBanner.tsx";
import { openPageInNewTab } from "./tabs.tsx";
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
import {
  consumeThreadRequest,
  consumeWriter,
  onThreadRequest,
  titleFocused,
  wantsTitleFocus,
} from "./ui-state.ts";
import { PageWatchItems } from "./watches.tsx";
import { pageLabel, useProperties, useWorkspace } from "./workspace.tsx";

const NO_VALUES: Readonly<Record<string, unknown>> = {};

const PANEL_KEY = "trameo.comments.open";
const ASSISTANT_KEY = "trameo.assistant.open";

/** Whether a side panel was left open on this device. */
function panelPreference(key = PANEL_KEY): boolean {
  try {
    return localStorage.getItem(key) === "1";
  } catch {
    return false;
  }
}

function savePanelPreference(open: boolean, key = PANEL_KEY): void {
  try {
    localStorage.setItem(key, open ? "1" : "0");
  } catch {
    // storage unavailable: the panel is closed next time
  }
}

/** An item of the tree: page, folder, or a kind this version does not support. */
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
  const { doc: root, tree, tags, properties, canWrite, canComment, canManage } = workspace;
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
  // The page's document is only opened (and created) if the tree knows the page.
  const page = useDocument(record?.kind === "page" ? pageId : null);
  // A row of a database reads its properties from the database document.
  const rowOf = record ? databaseOf(tree, pageId) : null;
  const row = useDocument(rowOf);
  // Reverse relations (ADR 0054) show on the row page too.
  const { columns, values: rowValues } = useReverseColumns(
    rowOf ?? "",
    useProperties(row.document?.doc ?? null),
    useRowValues(row.document?.doc ?? null),
  );
  const [focusTitle] = useState(() => wantsTitleFocus(pageId));
  const instance = useInstance();
  const files = useFileHost(
    workspace.info?.id ?? null,
    canWrite && !(record && tree.isInTrash(pageId)),
    instance.data?.max_upload_bytes ?? null,
  );
  const pages = usePageHost(pageId);
  const people = usePeopleHost();
  const presence = usePresence(page.document);
  const dates = useDateHost();
  const templateHost = useTemplateHost(pageId);
  const databases = useDatabaseHost(pageId, canWrite && !(record && tree.isInTrash(pageId)));
  const synced = useSyncedHost(canWrite && !(record && tree.isInTrash(pageId)));
  // A row of a database showing a template (#347): its "Template content" block.
  const rowTemplate = useRowTemplateHost(pageId);
  const showsTemplate =
    rowOf !== null && !record?.isTemplate && contentTemplateOf(tree, rowOf) !== null;
  const buttons = useButtonHost(pageId, workspace.info?.id ?? null, canWrite, workspace.doc);
  const editorRef = useRef<Editor | null>(null);
  const [editor, setEditor] = useState<Editor | null>(null);
  const [moving, setMoving] = useState(false);
  const [applying, setApplying] = useState(false);
  const [addingAlias, setAddingAlias] = useState(false);
  const [reviewing, setReviewing] = useState(false);
  // Revealed once the menu has closed, or it would take the focus back from the field.
  const revealAlias = useRef(false);
  useAnchorScroll(editor);
  const copyBlockLink = useCallback(
    (blockId: string) => void copyPageLink(pageId, blockId),
    [pageId],
  );
  // Comments (ADR 0031): the panel, the thread shown, the passage being commented.
  const comments = usePageComments(record?.kind === "page" ? pageId : null);
  const [requested] = useState(() => consumeThreadRequest(pageId));
  const [panelOpen, setPanelOpen] = useState(() => requested !== null || panelPreference());
  const [commentUi, setCommentUi] = useState<CommentUi>({ active: requested, draft: null });
  const mayComment = canComment && !(record && tree.isInTrash(pageId));
  // The assistant (ADR 0032) shares the side of the page with the comments: one at a time.
  const [assistantOpen, setAssistantOpen] = useState(
    () => requested === null && !panelPreference() && panelPreference(ASSISTANT_KEY),
  );
  // Page history (#87): its panel takes the side of the page too; a version shown takes
  // the place of the page, read-only.
  const [historyTarget, setHistoryTarget] = useState<HistoryTarget | null>(() =>
    consumeChangesRequest(pageId),
  );
  const [historyOpen, setHistoryOpen] = useState(() => historyTarget !== null);
  // Linked pages (#98): their panel takes the side of the page like the others.
  const [linksOpen, setLinksOpen] = useState(false);
  // A translation (#1017) takes the place of the page too, read-only.
  const [translation, setTranslation] = useState<Translation | null>(null);
  const [translating, setTranslating] = useState(false);
  const [exporting, setExporting] = useState(false);
  const offersTranslation = useTranslationOffered(
    record?.kind === "page" ? (workspace.info?.id ?? null) : null,
    pageId,
  );
  const queryClient = useQueryClient();
  const showAssistant = useCallback((open: boolean) => {
    setAssistantOpen(open);
    savePanelPreference(open, ASSISTANT_KEY);
    if (open) {
      setPanelOpen(false);
      savePanelPreference(false);
      setHistoryOpen(false);
      setHistoryTarget(null);
      setLinksOpen(false);
    }
  }, []);
  const showPanel = useCallback((open: boolean) => {
    setPanelOpen(open);
    savePanelPreference(open);
    if (!open) setCommentUi({ active: null, draft: null });
    else {
      setAssistantOpen(false);
      savePanelPreference(false, ASSISTANT_KEY);
      setHistoryOpen(false);
      setHistoryTarget(null);
      setLinksOpen(false);
    }
  }, []);
  const showHistory = useCallback(
    (open: boolean) => {
      setHistoryOpen(open);
      if (!open) {
        setHistoryTarget(null);
        return;
      }
      showPanel(false);
      setAssistantOpen(false);
      setLinksOpen(false);
    },
    [showPanel],
  );
  const showLinks = useCallback(
    (open: boolean) => {
      setLinksOpen(open);
      if (!open) return;
      showPanel(false);
      setAssistantOpen(false);
      savePanelPreference(false, ASSISTANT_KEY);
      setHistoryOpen(false);
      setHistoryTarget(null);
    },
    [showPanel],
  );
  useEffect(
    () =>
      onChangesRequest(() => {
        const target = consumeChangesRequest(pageId);
        if (!target) return;
        showHistory(true);
        setHistoryTarget(target);
      }),
    [pageId, showHistory],
  );
  const commentHost = useCommentHost(comments.threads, commentUi, mayComment, {
    start: (anchor) => {
      setCommentUi({ active: null, draft: anchor });
      showPanel(true);
    },
    open: (threadId) => {
      setCommentUi((ui) => ({ ...ui, active: threadId }));
      showPanel(true);
    },
  });
  // From a notification: the thread's passage, once the page and its comments are shown.
  const [toReveal, setToReveal] = useState(requested);
  useEffect(
    () =>
      onThreadRequest(() => {
        const threadId = consumeThreadRequest(pageId);
        if (!threadId) return;
        setCommentUi({ active: threadId, draft: null });
        showPanel(true);
        setToReveal(threadId);
      }),
    [pageId, showPanel],
  );
  useEffect(() => {
    if (!toReveal || !editor) return;
    const thread = comments.threads.find((t) => t.id === toReveal);
    if (!thread) return;
    setToReveal(null);
    window.setTimeout(() => revealThread(editor, thread), 100);
  }, [toReveal, editor, comments.threads]);
  const contentEmpty = useEditorEmpty(editor);
  const writer = useWriter();
  const [writing, setWriting] = useState(() => consumeWriter(pageId));
  // Where the caret last was in the page: an answer of the chat is inserted there (#132).
  const lastCaret = useRef<number | null>(null);
  useEffect(() => {
    if (!editor) return;
    lastCaret.current = null;
    const remember = () => {
      if (editor.isFocused) lastCaret.current = editor.state.selection.to;
    };
    editor.on("selectionUpdate", remember);
    editor.on("focus", remember);
    return () => {
      editor.off("selectionUpdate", remember);
      editor.off("focus", remember);
    };
  }, [editor]);
  // Enter in the title before the editor is ready: it gets the focus when it arrives.
  const pendingFocus = useRef(false);
  // Content of a restored version (#87): the page's editor is not there during the
  // preview, it gets the content when it comes back.
  const pendingContent = useRef<JSONContent | null>(null);
  const onEditor = useCallback((next: Editor | null) => {
    editorRef.current = next;
    setEditor(next);
    if (next && pendingFocus.current) {
      pendingFocus.current = false;
      focusEditorStart(next);
    }
    const content = pendingContent.current;
    if (next && content) {
      pendingContent.current = null;
      // After the collaboration binding has drawn the document (on the next turn).
      window.setTimeout(() => {
        if (!next.isDestroyed) restoreContent(next, content);
      }, 0);
    }
  }, []);
  const enterContent = useCallback(() => {
    if (editorRef.current) {
      focusEditorStart(editorRef.current);
      return;
    }
    // Without this, the rest of the typing would go on in the title.
    pendingFocus.current = true;
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
  }, []);

  const edits = useAssistantEdits({
    workspaceId: workspace.info?.id ?? null,
    pageId,
    editor,
    editable:
      canWrite &&
      record?.kind === "page" &&
      !tree.isInTrash(pageId) &&
      !record.locked &&
      page.denied === null,
    pageTitle: (id) => {
      const item = tree.get(id);
      return item ? pageLabel(item.title) : null;
    },
    aiAccess: (id) => tree.aiAccess(id),
  });

  const label = record ? pageLabel(record.title) : t("Page not found");
  useDocumentTitle(record || workspace.settled ? label : t("Loading…"));
  usePrintTitle(label);

  if (!record || !root) {
    return (
      <>
        <Header onExpand={onExpand} crumbs={[]} synced={workspace.settled} />
        <CenteredMessage>
          {elsewhere === "searching" ? (
            <p>{t("Loading…")}</p>
          ) : workspace.settled ? (
            <>
              <p>{t("This page does not exist, or it was deleted for good.")}</p>
              <Button onClick={() => navigate("/")}>{t("Back to home")}</Button>
            </>
          ) : (
            <p>{t("Loading…")}</p>
          )}
        </CenteredMessage>
      </>
    );
  }

  const inTrash = tree.isInTrash(pageId);
  const text = titleText(root, pageId);
  const isTemplate = record.isTemplate;
  // A scratchpad note (#413): no comments, history, watchers, review date or subpages.
  const isNote = record.scratchpad !== null && record.parent === null;
  // Nor for a page of the reading list (ADR 0060).
  const isSaved = record.saved !== null && record.parent === null;
  const aside = isNote || isSaved;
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
  // Restoring a version (#87): its content and its entries written back as a new change.
  const restoreVersion = (content: JSONContent, entries: VersionEntry[]) => {
    if (!editable) return;
    if (page.denied === null) pendingContent.current = content;
    for (const entry of entries) {
      if (!entry.values) continue;
      const doc = entry.kind === "root" ? root : entry.doc_id === rowOf ? row.document?.doc : null;
      if (doc) restoreEntry(doc, pageId, entry.values);
    }
    // The content is written by the editor, which a translation replaces (#1152).
    setTranslation(null);
    setHistoryTarget(null);
    // The restore is a version of its own: the list shows it once the server has it.
    window.setTimeout(
      () => void queryClient.invalidateQueries({ queryKey: ["history", pageId] }),
      1500,
    );
  };
  const lockLabel = record.locked ? t("Page locked — unlock it") : t("Page unlocked — lock it");
  const crumbs = [
    ...(isTemplate ? [{ id: "templates", label: t("Templates"), href: TEMPLATES_PATH }] : []),
    ...(isNote ? [{ id: "scratchpad", label: t("Scratchpad"), href: SCRATCHPAD_PATH }] : []),
    ...(isSaved ? [{ id: "reading-list", label: t("Reading list"), href: READING_PATH }] : []),
    ...[...tree.ancestors(pageId), record].map((p) => ({ id: p.id, label: pageLabel(p.title) })),
  ];

  return (
    <>
      <Header
        onExpand={onExpand}
        crumbs={crumbs}
        synced={page.synced && workspace.synced}
        actions={
          <>
            <PresenceAvatars present={presence.present} />
            {/* Lock / unlock in one click (#182); readers only see that the page is locked. */}
            {canWrite && !inTrash ? (
              <LockButton
                locked={record.locked}
                label={lockLabel}
                onClick={() => setLocked(root, pageId, !record.locked)}
              />
            ) : (
              record.locked &&
              !inTrash && (
                <span
                  role="img"
                  aria-label={t("Page locked")}
                  title={t("Page locked")}
                  className="flex size-7 items-center justify-center text-fg-muted"
                >
                  <Lock className="size-4" />
                </span>
              )
            )}
            {record.kind === "page" && (
              <Button
                variant="ghost"
                size="icon"
                aria-label={t("Assistant")}
                aria-pressed={assistantOpen}
                title={t("Assistant")}
                onClick={() => showAssistant(!assistantOpen)}
                className={cn(assistantOpen && "bg-bg-active")}
              >
                <Sparkles className="size-4" />
              </Button>
            )}
            {record.kind === "page" && !aside && (
              <Button
                variant="ghost"
                size="icon"
                aria-label={t("History")}
                aria-pressed={historyOpen}
                title={t("History")}
                onClick={() => showHistory(!historyOpen)}
                className={cn(historyOpen && "bg-bg-active")}
              >
                <History className="size-4" />
              </Button>
            )}
            {record.kind === "page" && (
              <Button
                variant="ghost"
                size="icon"
                aria-label={t("Linked pages")}
                aria-pressed={linksOpen}
                title={t("Linked pages")}
                onClick={() => showLinks(!linksOpen)}
                className={cn(linksOpen && "bg-bg-active")}
              >
                <Link2 className="size-4" />
              </Button>
            )}
            {!aside && (
              <Button
                variant="ghost"
                size="sm"
                aria-label={t("Comments")}
                aria-pressed={panelOpen}
                title={t("Comments")}
                onClick={() => showPanel(!panelOpen)}
                className={cn("gap-1.5 px-2", panelOpen && "bg-bg-active")}
              >
                <MessageSquare className="size-4" />
                {openThreadCount(comments.threads) > 0 && (
                  <span className="text-[12px] tabular-nums">
                    {openThreadCount(comments.threads)}
                  </span>
                )}
              </Button>
            )}
            <Menu>
              <MenuTrigger asChild>
                <Button variant="ghost" size="icon" aria-label={t("Page actions")}>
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
                {canWrite && !isTemplate && !aside && (
                  <MenuItem icon={FilePlus} onSelect={() => createAndOpen(root, pageId)}>
                    {t("Add a subpage")}
                  </MenuItem>
                )}
                {canWrite && !isTemplate && !aside && (
                  <MenuItem icon={FolderPlus} onSelect={() => createFolderAndOpen(root, pageId)}>
                    {t("Add a subfolder")}
                  </MenuItem>
                )}
                {canWrite && !inTrash && (
                  <>
                    <MenuSeparator />
                    <PageWidthChoice doc={root} record={record} />
                    <MenuSeparator />
                  </>
                )}
                {canWrite && !inTrash && (
                  <>
                    <MenuItem
                      icon={record.locked ? LockOpen : Lock}
                      onSelect={() => setLocked(root, pageId, !record.locked)}
                    >
                      {record.locked ? t("Unlock the page") : t("Lock the page")}
                    </MenuItem>
                    <AiAccessChoice doc={root} tree={tree} id={pageId} />
                    {!isTemplate && !aside && (
                      <MenuItem icon={CalendarClock} onSelect={() => setReviewing(true)}>
                        {record.review
                          ? t("Review date: {{date}}…", { date: dayLabel(record.review.at) })
                          : t("Set a review date…")}
                      </MenuItem>
                    )}
                    {editable && (
                      <MenuItem
                        icon={Tags}
                        onSelect={() => {
                          revealAlias.current = true;
                        }}
                      >
                        {t("Add an alias")}
                      </MenuItem>
                    )}
                    {editable && edits.host.canEdit() && !contentEmpty && (
                      <MenuItem icon={Sparkles} onSelect={() => edits.host.edit("page")}>
                        {t("Edit the page with the assistant…")}
                      </MenuItem>
                    )}
                    <MenuSeparator />
                  </>
                )}
                {!inTrash && record.kind === "page" && offersTranslation && (
                  <>
                    <MenuItem icon={Languages} onSelect={() => setTranslating(true)}>
                      {t("Translate the page…")}
                    </MenuItem>
                    <MenuSeparator />
                  </>
                )}
                {!inTrash && !aside && (
                  <PageWatchItems
                    pageId={pageId}
                    hasSubpages={record.kind === "folder" || tree.children(pageId).length > 0}
                  />
                )}
                <MenuItem icon={Link} onSelect={() => void copyPageLink(pageId)}>
                  {t("Copy link")}
                </MenuItem>
                <MenuItem icon={PanelTop} onSelect={() => openPageInNewTab(pageId)}>
                  {t("Open in a new tab")}
                </MenuItem>
                {(record.kind === "page" || record.kind === "database") &&
                  !isTemplate &&
                  !aside && (
                    <MenuItem icon={Waypoints} onSelect={() => navigate(graphPath(pageId))}>
                      {t("Show in the graph")}
                    </MenuItem>
                  )}
                <MenuSeparator />
                <MenuItem
                  icon={FileDown}
                  onSelect={() => {
                    const path = `/api/v1/pages/${pageId}/markdown`;
                    if (native) void saveFrom(path, `${label || "page"}.md`);
                    else window.open(path, "_blank", "noopener");
                  }}
                >
                  {t("Export as Markdown")}
                </MenuItem>
                <MenuItem
                  icon={FileArchive}
                  onSelect={() => window.location.assign(`/api/v1/pages/${pageId}/archive`)}
                >
                  {t("Export with the files (.zip)")}
                </MenuItem>
                {!inTrash && workspace.info && (
                  <MenuItem icon={FileCode} onSelect={() => setExporting(true)}>
                    {t("Export as HTML…")}
                  </MenuItem>
                )}
                {instance.data?.pdf_export === "server" ? (
                  <MenuItem icon={Printer} onSelect={() => void downloadPdf(pageId, label)}>
                    {t("Export as PDF")}
                  </MenuItem>
                ) : (
                  <MenuItem
                    icon={Printer}
                    onSelect={() => {
                      // An export is of the page itself.
                      setTranslation(null);
                      window.setTimeout(() => window.print(), 0);
                    }}
                  >
                    {t("Export as PDF (print)")}
                  </MenuItem>
                )}
                {!inTrash && canWrite && (
                  <>
                    <MenuSeparator />
                    {isTemplate ? (
                      <MenuItem icon={FilePlus} onSelect={startFromTemplate}>
                        {t("New page from this template")}
                      </MenuItem>
                    ) : (
                      <>
                        {!record.locked && (
                          <MenuItem icon={LayoutTemplate} onSelect={() => setApplying(true)}>
                            {t("Apply a template…")}
                          </MenuItem>
                        )}
                        <MenuItem
                          icon={LayoutTemplate}
                          onSelect={() => void saveAsTemplate(root, pageId)}
                        >
                          {t("Save as template")}
                        </MenuItem>
                        <MenuItem icon={FolderInput} onSelect={() => setMoving(true)}>
                          {t("Move to…")}
                        </MenuItem>
                        {record?.kind === "page" && !aside && <CollectionSub pageId={pageId} />}
                      </>
                    )}
                    <MenuItem icon={Copy} onSelect={() => void duplicateAndOpen(root, pageId)}>
                      {t("Duplicate")}
                    </MenuItem>
                    {tree.children(pageId).length > 0 && (
                      <MenuItem
                        icon={CopyPlus}
                        onSelect={() => void duplicateAndOpen(root, pageId, true)}
                      >
                        {t("Duplicate with subpages")}
                      </MenuItem>
                    )}
                    <MenuItem icon={Trash2} danger onSelect={() => deleteItems(root, [pageId])}>
                      {t("Move to the trash")}
                    </MenuItem>
                  </>
                )}
              </MenuContent>
            </Menu>
          </>
        }
      />
      <MoveToDialog
        root={root}
        pageIds={[pageId]}
        open={moving}
        onOpenChange={setMoving}
        filing={aside}
      />
      {workspace.info && (
        <ExportDialog
          workspaceId={workspace.info.id}
          workspaceName={workspace.info.name}
          format="html"
          page={{ id: pageId, title: label, choice: tree.children(pageId).length > 0 }}
          open={exporting}
          onOpenChange={setExporting}
        />
      )}
      {workspace.info && (
        <TranslateDialog
          workspaceId={workspace.info.id}
          pageId={pageId}
          open={translating}
          language={translation?.language ?? null}
          onOpenChange={setTranslating}
          onTranslated={(made) => {
            setTranslating(false);
            setHistoryTarget(null);
            setTranslation(made);
          }}
        />
      )}
      <ApplyTemplateDialog root={root} pageId={pageId} open={applying} onOpenChange={setApplying} />
      {isTemplate && !inTrash && (
        <div
          role="note"
          className="flex flex-wrap items-center justify-center gap-2 border-y border-border bg-bg-subtle px-4 py-1.5 text-[12px] text-fg-muted print:hidden"
        >
          {rowDatabase
            ? t("Row template of “{{database}}”: rows made from it receive a copy.", {
                database: pageLabel(tree.get(rowDatabase)?.title ?? ""),
              })
            : t("Template: pages made from it receive a copy.")}
          <button
            type="button"
            className="rounded-md px-1.5 py-0.5 font-medium text-accent hover:bg-bg-hover"
            onClick={startFromTemplate}
          >
            {rowDatabase ? t("New row from this template") : t("New page from this template")}
          </button>
        </div>
      )}
      {!canWrite && (
        <div className="border-y border-border bg-bg-subtle px-4 py-1.5 text-center text-[12px] text-fg-muted print:hidden">
          {canComment
            ? t("Read only: you can comment on pages, select some text to comment on it.")
            : t("Read only: your role in this workspace does not allow changing pages.")}
        </div>
      )}
      {reviewing && (
        <ReviewDialog
          root={root}
          pageId={pageId}
          record={record}
          open
          onOpenChange={setReviewing}
        />
      )}
      {inTrash && canWrite && (
        <TrashBanner
          id={pageId}
          onRestore={() => restorePage(root, pageId)}
          onPurge={() => {
            purgePage(root, pageId);
            navigate(TRASH_PATH);
          }}
        />
      )}
      <div className="flex min-h-0 flex-1 print:block">
        <main data-tab-scroll className="min-w-0 flex-1 overflow-y-auto print:overflow-visible">
          {historyTarget ? (
            <VersionPreview
              pageId={pageId}
              target={historyTarget}
              hosts={{ files, pages, people, dates, databases, synced }}
              properties={properties}
              widthClass={widthClass[shownWidth(root, record)]}
              canRestore={editable && page.denied === null}
              onRestore={restoreVersion}
              onClose={() => setHistoryTarget(null)}
            />
          ) : translation && workspace.info ? (
            <TranslatedPage
              workspaceId={workspace.info.id}
              pageId={pageId}
              translation={translation}
              title={`${record.title}\n${record.description}`}
              icon={
                record.icon && (
                  <IconHeader
                    icon={record.icon}
                    editable={false}
                    onChange={() => {}}
                    label={label}
                    overlap={false}
                  />
                )
              }
              hosts={{ files, pages, people, dates, databases }}
              widthClass={widthClass[record.width]}
              onAgain={() => setTranslating(true)}
              onClose={() => setTranslation(null)}
            />
          ) : (
            <>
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
                data-page-width={shownWidth(root, record)}
                className={cn(
                  "mx-auto px-6 pb-32 sm:px-12 print:max-w-none print:p-0",
                  record.cover ? (record.icon ? "pt-0" : "pt-8") : "pt-16",
                  widthClass[shownWidth(root, record)],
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
                    onFocused={() => titleFocused(pageId)}
                    readOnly={!editable}
                    onSubmit={enterContent}
                  />
                )}
                {!inTrash && isNote && (
                  <ScratchpadBanner root={root} note={record} canWrite={canWrite} />
                )}
                {!inTrash && isSaved && (
                  <ReadingBanner root={root} item={record} canWrite={canWrite} />
                )}
                {!inTrash && !isTemplate && !aside && (
                  <div className="print:hidden">
                    <ReviewBanner root={root} pageId={pageId} record={record} canWrite={canWrite} />
                  </div>
                )}
                <DescriptionInput
                  value={record.description}
                  editable={editable}
                  label={t("Page description")}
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
                {isTemplate && (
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
                  <p className="text-fg-muted">
                    {t("You do not have access to the content of this page.")}
                  </p>
                ) : page.document && page.loaded ? (
                  // While a proposal is shown, the empty editor takes no room above it.
                  <div className={writer.proposal ? "trameo-proposing" : undefined}>
                    <PageEditor
                      doc={page.document.doc}
                      registry={registry}
                      hiddenModules={[...hiddenModules(workspace.info?.id)]}
                      editable={editable && page.denied === null}
                      autofocus={!focusTitle && editable}
                      onEditor={onEditor}
                      files={files}
                      pages={pages}
                      people={people}
                      dates={dates}
                      databases={databases}
                      templates={templateHost}
                      synced={synced}
                      rowTemplate={showsTemplate ? rowTemplate : null}
                      buttons={buttons}
                      comments={commentHost}
                      assistant={edits.host}
                      copyBlockLink={copyBlockLink}
                      presence={presence.host}
                    />
                  </div>
                ) : (
                  <p className="text-fg-faint">{t("Loading…")}</p>
                )}
                {editable &&
                  contentEmpty &&
                  page.denied === null &&
                  !writer.proposal &&
                  workspace.info &&
                  record.kind === "page" && (
                    <WriteStarter
                      workspaceId={workspace.info.id}
                      pageId={pageId}
                      onWrite={() => setWriting(true)}
                    />
                  )}
                {editable &&
                  !isTemplate &&
                  contentEmpty &&
                  page.denied === null &&
                  !writer.proposal && (
                    <TemplateStarter root={root} pageId={pageId} onMore={() => setApplying(true)} />
                  )}
                {record.journal && workspace.info?.personal && page.denied === null && (
                  <JournalActivity pageId={pageId} day={record.journal} />
                )}
                {edits.proposal}
                {edits.dialog}
                {writer.proposal && (
                  <ProposalView
                    proposal={writer.proposal}
                    onStop={writer.stop}
                    onReject={writer.clear}
                    onRefine={writer.proposal.fromChat ? undefined : writer.refine}
                    onShow={writer.show}
                    onAccept={async () => {
                      let blocks = writer.proposal?.blocks;
                      const database = writer.proposal?.database ?? null;
                      if (!editor || !blocks || !editable) return;
                      const at = writer.proposal?.fromChat ? lastCaret.current : null;
                      // A proposed database (#278) is created under the page and shown in it.
                      if (database) {
                        if (!editor.schema.nodes.databaseView) {
                          writer.fail("insert_failed");
                          return;
                        }
                        try {
                          blocks = [await createProposedDatabase(root, pageId, database)];
                        } catch {
                          writer.fail("insert_failed");
                          return;
                        }
                      }
                      if (!insertBlocks(editor, blocks, at)) {
                        writer.fail("insert_failed");
                        return;
                      }
                      // A page written from the template of its location takes its attributes,
                      // as if it had been made from it (ADR 0033).
                      const template = writer.proposal?.template;
                      if (template && readTree(root).get(template)?.isTemplate) {
                        copyTemplateChain(root, readTree(root), template, pageId, true);
                      }
                      writer.clear();
                    }}
                  />
                )}
                {workspace.info && editable && (
                  <WriteDialog
                    open={writing}
                    onOpenChange={setWriting}
                    workspaceId={workspace.info.id}
                    pageId={pageId}
                    onStart={(body) => void writer.start({ path: "/api/v1/ai/write", body })}
                  />
                )}
                <PrintNotes editor={editor} />
              </div>
            </>
          )}
        </main>
        {linksOpen && <LinksPanel pageId={pageId} onClose={() => showLinks(false)} />}
        {historyOpen && (
          <HistoryPanel
            pageId={pageId}
            selected={historyTarget}
            properties={properties}
            onSelect={setHistoryTarget}
            onClose={() => showHistory(false)}
          />
        )}
        {panelOpen && (
          <CommentsPanel
            comments={comments}
            editor={editor}
            people={people}
            canComment={mayComment}
            canManage={canManage}
            ui={commentUi}
            onActive={(active) => setCommentUi((ui) => ({ ...ui, active }))}
            onDraft={(draft) => setCommentUi((ui) => ({ ...ui, draft }))}
            onClose={() => showPanel(false)}
          />
        )}
        {assistantOpen && !panelOpen && workspace.info && record.kind === "page" && (
          <AssistantPanel
            workspaceId={workspace.info.id}
            pageId={pageId}
            onClose={() => showAssistant(false)}
            onInsert={
              editable && editor
                ? async (markdown) => {
                    const workspaceId = workspace.info?.id;
                    if (!workspaceId) return null;
                    try {
                      const { data, error } = await api.POST("/api/v1/ai/answer-blocks", {
                        body: { workspace_id: workspaceId, page_id: pageId, markdown },
                      });
                      if (error || !data) return errorMessage(error);
                      writer.offer(markdown, data.blocks, data.database ?? null, "");
                      return null;
                    } catch {
                      return t("Cannot reach the server.");
                    }
                  }
                : undefined
            }
          />
        )}
      </div>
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
 * Moves from the title to the start of the content. TipTap's `commands.focus` is deferred
 * by one frame: the focus is given at once, otherwise the first letter typed would land in
 * the title.
 */
function focusEditorStart(editor: Editor): void {
  editor.view.dom.focus();
  editor.commands.focus("start");
}

/**
 * Page missing from the current workspace (a shared link, for example): if it belongs to
 * another workspace of the account, switch to that one.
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

/**
 * The padlock of a page that can be edited (#182). Typing in a locked page does nothing:
 * the closed padlock lights up a moment, so the reason stays easy to find (#203).
 */
function LockButton({
  locked,
  label,
  onClick,
}: {
  locked: boolean;
  label: string;
  onClick: () => void;
}) {
  const [nudged, setNudged] = useState(false);
  useEffect(() => {
    if (!locked) return;
    let timer: number | undefined;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key.length !== 1 || event.ctrlKey || event.metaKey || event.altKey) return;
      const target = event.target;
      if (
        target instanceof HTMLElement &&
        target.closest("input, textarea, [contenteditable=true]")
      )
        return;
      // Keys typed in the page (or with nothing focused), not in the sidebar or a dialog.
      const inPage =
        target === document.body ||
        (target instanceof Node && document.querySelector("main")?.contains(target));
      if (!inPage) return;
      setNudged(true);
      window.clearTimeout(timer);
      timer = window.setTimeout(() => setNudged(false), 1200);
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      window.clearTimeout(timer);
    };
  }, [locked]);
  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label={label}
      title={label}
      onClick={onClick}
      className={cn("transition-shadow", nudged && "text-accent ring-2 ring-accent")}
    >
      {locked ? <Lock className="size-4" /> : <LockOpen className="size-4" />}
    </Button>
  );
}
