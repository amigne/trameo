import type { AnyExtension } from "@tiptap/core";
import Collaboration from "@tiptap/extension-collaboration";
import { Dropcursor, Gapcursor, Placeholder, TrailingNode } from "@tiptap/extensions";
import type * as Y from "yjs";
import { AnchorFlash } from "./anchors.ts";
import { BlockIds } from "./block-ids.ts";
import { type ButtonHost, ButtonSupport } from "./buttons.ts";
import { type CommentHost, CommentSupport } from "./comments.ts";
import { type DatabaseHost, DatabaseSupport } from "./databases.ts";
import { type DateHost, DateSupport } from "./dates.ts";
import { type FileHost, FileSupport } from "./files.ts";
import { type HistoryMark, HistoryMarks } from "./history-marks.ts";
import { t } from "./i18n.ts";
import { LinkClick } from "./links.ts";
import { ListItemDrop } from "./list-drop.ts";
import { type PageHost, PageSupport } from "./pages.ts";
import { type PeopleHost, PeopleSupport } from "./people.ts";
import { type PresenceHost, RemoteCursors } from "./presence.ts";
import { preservingExtensions, type UnknownContent } from "./preserve.ts";
import { AiProposals, type EditHost } from "./proposals.ts";
import type { BlockRegistry } from "./registry.ts";
import { type RowTemplateHost, RowTemplateSupport } from "./row-template.ts";
import { type SyncedHost, SyncedSupport } from "./synced.ts";

/** Name of the Yjs fragment that holds the blocks of a page. */
export const CONTENT_FIELD = "content";

export interface EditorSetup {
  registry: BlockRegistry;
  doc: Y.Doc;
  unknown: UnknownContent;
  placeholder?: string;
  /** Attached files: upload and addresses (ADR 0008). Without a host, media blocks show empty. */
  files?: FileHost | null;
  /** Liens entre pages : recherche, titres, ouverture (ADR 0009). */
  pages?: PageHost | null;
  /** Members of the workspace, for people mentions. */
  people?: PeopleHost | null;
  /** The reader's preferences for showing dates. */
  dates?: DateHost | null;
  /** Databases shown inside pages (#17). */
  databases?: DatabaseHost | null;
  /** Template content of database rows (#347). */
  rowTemplate?: RowTemplateHost | null;
  /** Synced blocks (ADR 0028). */
  synced?: SyncedHost | null;
  /** Buttons that run an automation (#250). */
  buttons?: ButtonHost | null;
  /** Comments on passages (ADR 0031). */
  comments?: CommentHost | null;
  /** Edits by the assistant, shown as proposals (#79). */
  assistant?: EditHost | null;
  /** Blocks a past version changed, in its read-only preview (#87). */
  historyMarks?: readonly HistoryMark[] | null;
  /** Other members on the page: their cursors and selections (#88). */
  presence?: PresenceHost | null;
  extra?: readonly AnyExtension[];
}

/** All the extensions of a page editor, without the interface (menus, handle). */
export function editorExtensions({
  registry,
  doc,
  unknown,
  placeholder,
  files = null,
  pages = null,
  people = null,
  dates = null,
  databases = null,
  rowTemplate = null,
  synced = null,
  buttons = null,
  comments = null,
  assistant = null,
  historyMarks = null,
  presence = null,
  extra = [],
}: EditorSetup): AnyExtension[] {
  return [
    ...registry.extensions,
    ...preservingExtensions(unknown),
    // The undo history is Yjs's, given by Collaboration.
    Collaboration.configure({ document: doc, field: CONTENT_FIELD }),
    Dropcursor.configure({ color: "var(--tr-accent)", width: 2 }),
    ListItemDrop,
    Gapcursor,
    TrailingNode,
    FileSupport.configure({ host: files }),
    PageSupport.configure({ host: pages }),
    PeopleSupport.configure({ host: people }),
    DateSupport.configure({ host: dates }),
    DatabaseSupport.configure({ host: databases }),
    RowTemplateSupport.configure({ host: rowTemplate }),
    SyncedSupport.configure({ host: synced }),
    ButtonSupport.configure({ host: buttons }),
    BlockIds,
    CommentSupport.configure({ host: comments }),
    AiProposals.configure({ host: assistant }),
    AnchorFlash,
    ...(presence ? [RemoteCursors.configure({ host: presence })] : []),
    ...(historyMarks?.length ? [HistoryMarks.configure({ marks: historyMarks })] : []),
    LinkClick,
    Placeholder.configure({
      placeholder: ({ node, pos }) =>
        node.type.name === "heading"
          ? t("Heading")
          : node.type.name === "detailsSummary"
            ? t("Toggle block title")
            : isCaption(node.type.spec)
              ? t("Add a caption")
              : pos === 0 && placeholder
                ? placeholder
                : t("Type “/” to insert a block"),
      showOnlyCurrent: true,
      includeChildren: false,
    }),
    ...extra,
  ];
}

/** Media block whose text is a caption (image, video, audio). */
export function isCaption(spec: { attrs?: Record<string, unknown> | null | undefined }): boolean {
  return spec.attrs != null && "fileId" in spec.attrs;
}
