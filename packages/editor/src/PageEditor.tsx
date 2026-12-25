import { type Editor, EditorContent, useEditor } from "@tiptap/react";
import { i18n } from "@trameo/i18n";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type * as Y from "yjs";
import { focusOnOpening } from "./autofocus.ts";
import { BlockHandle } from "./BlockHandle.tsx";
import { BubbleToolbar, LinkBubble } from "./BubbleToolbar.tsx";
import type { ButtonHost } from "./buttons.ts";
import { CommentBubble } from "./CommentBubble.tsx";
import { ContextToolbars } from "./ContextToolbars.tsx";
import { type CommentHost, commentToolbarItem } from "./comments.ts";
import type { DatabaseHost } from "./databases.ts";
import type { DateHost } from "./dates.ts";
import { EDITABLE_META } from "./editable.ts";
import { ownerOf } from "./entries.ts";
import { CONTENT_FIELD, editorExtensions } from "./extensions.ts";
import type { FileHost } from "./files.ts";
import type { HistoryMark } from "./history-marks.ts";
import { t, useEditorT } from "./i18n.ts";
import type { PageHost } from "./pages.ts";
import type { PeopleHost } from "./people.ts";
import type { PresenceHost } from "./presence.ts";
import { scanUnknown, type UnknownContent, watchUnknown } from "./preserve.ts";
import { type EditHost, editSlashItem, editToolbarItem, imageSlashItem } from "./proposals.ts";
import type { BlockRegistry } from "./registry.ts";
import type { RowTemplateHost } from "./row-template.ts";
import { SlashCommand } from "./slash.tsx";
import type { SyncedHost } from "./synced.ts";
import type { TemplateHost } from "./templates.ts";

export interface PageEditorProps {
  /** The page's Yjs document; the editor's content lives in its `content` fragment. */
  doc: Y.Doc;
  /** Blocks of the installed modules. */
  registry: BlockRegistry;
  placeholder?: string;
  autofocus?: boolean;
  editable?: boolean;
  /** Attached files: upload and addresses. */
  files?: FileHost | null;
  /** Liens entre pages. */
  pages?: PageHost | null;
  /** Members of the workspace, for mentions. */
  people?: PeopleHost | null;
  /** The reader's preferences for showing dates. */
  dates?: DateHost | null;
  /** Databases shown inside the page (#17). */
  databases?: DatabaseHost | null;
  /** Template content of database rows (#347). */
  rowTemplate?: RowTemplateHost | null;
  /** Templates inserted from the slash menu (#19). */
  templates?: TemplateHost | null;
  /** Synced blocks (ADR 0028). */
  synced?: SyncedHost | null;
  /** Buttons that run an automation (#250). */
  buttons?: ButtonHost | null;
  /** Copies the link of a block of the page, given its identifier (#61). */
  copyBlockLink?: ((blockId: string) => void) | null;
  /** Comments on passages (ADR 0031). */
  comments?: CommentHost | null;
  /** Edits by the assistant, shown as proposals (#79). */
  assistant?: EditHost | null;
  /** Blocks a past version changed, in its read-only preview (#87). */
  historyMarks?: readonly HistoryMark[] | null;
  /** Other members on the page: their cursors and selections (#88). */
  presence?: PresenceHost | null;
  /** Label of the editable area, for assistive technologies. */
  label?: string;
  /**
   * Modules whose entries ("/" menu, formatting toolbar) are hidden here: extension
   * modules limited to other workspaces (#108). Their blocks still show.
   */
  hiddenModules?: readonly string[];
  /** Receives the editor once created (to give it the focus, for example), then null. */
  onEditor?: (editor: Editor | null) => void;
}

/** Content unknown to the schema, updated when a block of a missing module arrives. */
function useUnknownContent(doc: Y.Doc, registry: BlockRegistry): UnknownContent {
  const fragment = useMemo(() => doc.getXmlFragment(CONTENT_FIELD), [doc]);
  // Blocks of an older module version are migrated before the editor reads them (#227);
  // migrating again changes nothing.
  useMemo(() => registry.migrateContent(fragment), [fragment, registry]);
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
    const stopMigrations = registry.watchContent(fragment);
    const stopUnknown = watchUnknown(fragment, registry.known, () => latest.current, update);
    return () => {
      stopMigrations();
      stopUnknown();
    };
  }, [fragment, registry]);
  return unknown;
}

export function PageEditor({
  doc,
  registry,
  placeholder = t("Start writing, or type “/”…"),
  autofocus = false,
  editable = true,
  files = null,
  pages = null,
  people = null,
  dates = null,
  databases = null,
  rowTemplate = null,
  templates = null,
  synced = null,
  buttons = null,
  copyBlockLink = null,
  comments = null,
  assistant = null,
  historyMarks = null,
  presence = null,
  label,
  onEditor,
  hiddenModules,
}: PageEditorProps) {
  const hiddenKey = hiddenModules?.length ? [...hiddenModules].sort().join("\n") : "";
  const visible = useCallback(
    <T extends object>(items: readonly T[]): readonly T[] => {
      if (!hiddenKey) return items;
      const hidden = new Set(hiddenKey.split("\n"));
      return items.filter((item) => !hidden.has(ownerOf(item) ?? ""));
    },
    [hiddenKey],
  );
  // A new language rebuilds the editor: node views, menus and placeholders take it.
  useEditorT();
  const language = i18n.language;
  const unknown = useUnknownContent(doc, registry);
  const signature = unknown.signature;
  // biome-ignore lint/correctness/useExhaustiveDependencies: the signature describes `unknown`; the language rebuilds the editor.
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
        rowTemplate,
        synced,
        buttons,
        comments,
        assistant,
        historyMarks,
        presence,
        extra: [
          SlashCommand.configure({
            items: assistant
              ? [
                  ...visible(registry.slashItems),
                  editSlashItem(assistant),
                  imageSlashItem(assistant),
                ]
              : visible(registry.slashItems),
            templates,
          }),
        ],
      }),
    [
      registry,
      doc,
      signature,
      placeholder,
      files,
      pages,
      people,
      dates,
      databases,
      rowTemplate,
      synced,
      buttons,
      comments,
      assistant,
      historyMarks,
      presence,
      templates,
      language,
      visible,
    ],
  );
  const toolbarItems = useMemo(
    () => [
      ...visible(registry.toolbarItems),
      ...(comments ? [commentToolbarItem(comments)] : []),
      ...(assistant ? [editToolbarItem(assistant)] : []),
    ],
    [registry, comments, assistant, visible],
  );
  // Content that even the completed schema cannot show: turn read-only rather than risk
  // overwriting it.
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
      onCreate: ({ editor: e }) => {
        if (autofocus) focusOnOpening(e);
      },
      editorProps: {
        attributes: {
          class: "trameo-prose",
          "aria-label": label ?? t("Page content"),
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
          {t(
            "This page contains content this version of Trameo cannot show. It stays read-only so nothing is lost.",
          )}
        </p>
      )}
      {editor && editable && !broken && (
        <>
          <BlockHandle editor={editor} />
          <BubbleToolbar editor={editor} items={toolbarItems} copyBlockLink={copyBlockLink} />
          <LinkBubble editor={editor} />
          <ContextToolbars editor={editor} toolbars={registry.contextToolbars} />
        </>
      )}
      {editor && !editable && comments && <CommentBubble editor={editor} host={comments} />}
      <EditorContent editor={editor} />
    </div>
  );
}
