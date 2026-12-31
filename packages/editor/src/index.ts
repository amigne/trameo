export type { Editor, JSONContent } from "@tiptap/react";
/** Marks an English text of a module entry; translated when shown (ADR 0027). */
export { msg, translator, useT } from "@trameo/i18n";
export { revealAnchor } from "./anchors.ts";
export {
  AutomationCatalog,
  CORE_MODULE,
  EXTERNAL_PREFIX,
  type Owned,
} from "./automations.ts";
export {
  BLOCK_ID_ATTR,
  BlockIds,
  canHaveBlockId,
  duplicateIds,
  ensureBlockId,
  findBlock,
  newBlockId,
} from "./block-ids.ts";
export { ErrorBoundary, guardedNodeView, nodeView } from "./boundary.tsx";
export {
  type ButtonAutomation,
  type ButtonHost,
  type ButtonOutcome,
  type ButtonState,
  ButtonSupport,
  buttonHostOf,
} from "./buttons.ts";
export { CommentComposer, type CommentComposerProps } from "./CommentComposer.tsx";
export {
  type AnchoredThread,
  anchorRange,
  type CommentHost,
  CommentSupport,
  commentHostOf,
  commentsKey,
  type PassageAnchor,
  selectionAnchor,
} from "./comments.ts";
export { contextMenuPoint } from "./context-menu.ts";
export {
  type AutomationAction,
  type AutomationCondition,
  type AutomationContributions,
  type AutomationEntry,
  type AutomationLocalContext,
  type AutomationSetting,
  type AutomationTrigger,
  type BlockDefinition,
  type BlockNode,
  type ContextToolbar,
  defineModule,
  type IconComponent,
  type MarkDefinition,
  type MarkdownContext,
  type MarkdownOptions,
  type MarkNode,
  type SlashItem,
  type ToolbarItem,
  type ToolbarPanelProps,
  type TrameoModule,
} from "./contract.ts";
export { DateFieldFormat, DateInput, plausibleDateInput } from "./DateInput.tsx";
export {
  type BlockViewsChange,
  type DatabaseEmbedProps,
  type DatabaseHost,
  type DatabaseRef,
  DatabaseSupport,
  databaseHostOf,
  pageDocOf,
} from "./databases.ts";
export {
  DATE_FORMATS,
  type DateFormat,
  type DateHost,
  type DateSettings,
  DateSupport,
  type DateValue,
  DEFAULT_DATE_SETTINGS,
  dateHostOf,
  dateTimeValue,
  dateValue,
  foldText,
  formatDateRange,
  formatDateValue,
  neutralDate,
  neutralRange,
  parseDateValue,
  parseTypedDate,
  todayValue,
  useDateSettings,
} from "./dates.ts";
export { EDITABLE_META, useEditable } from "./editable.ts";
export { shown } from "./entries.ts";
export { CONTENT_FIELD, editorExtensions } from "./extensions.ts";
export {
  collectFileIds,
  EXPORT_DIR,
  exportPath,
  FILE_ATTR,
  type FileHost,
  type FileRecord,
  type FileStatus,
  FileSupport,
  type FileView,
  fileHostOf,
  fileIdOf,
  formatSize,
  useFile,
} from "./files.ts";
export { insertBelow, isListItem, LIST_ITEM_TYPES, NESTED_HANDLE } from "./handle.ts";
export { type HistoryMark, HistoryMarks } from "./history-marks.ts";
export {
  fileIcon,
  ICON_COLORS,
  type IconColor,
  IconFilesProvider,
  IconGlyph,
  iconColor,
  NATIVE_ICONS,
  nativeIcon,
  type ParsedIcon,
  parseIcon,
  useIconFiles,
} from "./icons.tsx";
export {
  closeLinkMenu,
  hasLinkScheme,
  LinkClick,
  linkMenuOpen,
  openHref,
  safeLinkHref,
} from "./links.ts";
export {
  type ListLine,
  type ListPlace,
  levelRange,
  listLines,
  listPlace,
  listRootAt,
  moveListItem,
} from "./list-drop.ts";
export { escapeLineStart, escapeMarkdown, indentLines, stableJson } from "./markdown.ts";
export { insertable } from "./marks.ts";
export {
  migrateFragment,
  migrateTree,
  storedVersion,
  VERSION_ATTR,
  type Versioned,
} from "./migrations.ts";
export { apiRefusal, MODULE_API_VERSION, supportsApi } from "./module-api-version.ts";
export { PageEditor, type PageEditorProps } from "./PageEditor.tsx";
export {
  anchorOf,
  headingsOf,
  instancePageTarget,
  linkText,
  type PageHeading,
  type PageHost,
  type PageListAttrs,
  type PageListProps,
  type PageRef,
  PageSupport,
  pageHostOf,
  usePage,
} from "./pages.ts";
export {
  type PeopleHost,
  PeopleSupport,
  type PersonRef,
  type PersonState,
  peopleHostOf,
  usePerson,
} from "./people.ts";
export {
  type PresenceAwareness,
  type PresenceHost,
  presenceColor,
  presenceUser,
  RemoteCursors,
} from "./presence.ts";
export {
  EMPTY_UNKNOWN,
  knownSchema,
  preservingExtensions,
  scanUnknown,
  type UnknownContent,
  watchUnknown,
} from "./preserve.ts";
export {
  acceptProposal,
  clearProposal,
  type EditHost,
  type EditScope,
  type EditTarget,
  editTarget,
  imageTarget,
  type ProposalStatus,
  proposalTarget,
  showProposal,
} from "./proposals.ts";
export { BlockRegistry } from "./registry.ts";
export { hidesContent, repairFragment, restoreContent } from "./repair.ts";
export {
  type RowTemplateEmbedProps,
  type RowTemplateHost,
  RowTemplateSupport,
  rowTemplateHostOf,
  TEMPLATE_CONTENT,
} from "./row-template.ts";
export { templateHostOf } from "./slash.tsx";
export { type MenuHandle, suggestionMenu, useSuggestionMenu } from "./suggestion-menu.tsx";
export {
  canTurnIntoSynced,
  collectSyncedIds,
  SYNC_ATTR,
  SYNCED_BLOCK,
  type SyncedEmbedProps,
  type SyncedHost,
  type SyncedLocation,
  SyncedSupport,
  syncedHostOf,
  syncedRange,
  turnIntoSynced,
} from "./synced.ts";
export { type TemplateHost, type TemplateRef, templateSlashItems } from "./templates.ts";
export { newUuid } from "./uuid.ts";
