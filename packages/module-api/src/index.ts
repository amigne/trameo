/**
 * The module API of Trameo's client (#226, ADR 0048): the only door into Trameo for the
 * client side of an extension module.
 *
 * A module imports from here, never from `@trameo/editor` or another package of Trameo:
 * what is exported here follows semantic versioning (`MODULE_API_VERSION`); the rest may
 * change at any release. A module declares the range it was written for (`api: "^1.0"`
 * in `defineModule`, and in its manifest); Trameo refuses it outside that range.
 *
 * Shared libraries: the TipTap pieces a block needs are exported here too, so that a
 * module uses the editor's own instances instead of bundling its copy. React comes from
 * Trameo as well (a peer dependency, never bundled).
 *
 * Deprecation: a name to be removed stays at least one minor version with a warning, and
 * goes only with the next major version.
 */

export {
  Extension,
  InputRule,
  Mark,
  mergeAttributes,
  Node,
  nodeInputRule,
  textblockTypeInputRule,
  wrappingInputRule,
} from "@tiptap/core";
export type { NodeViewProps } from "@tiptap/react";
export { NodeViewContent, NodeViewWrapper } from "@tiptap/react";
export {
  type AutomationAction,
  type AutomationCondition,
  type AutomationContributions,
  type AutomationEntry,
  type AutomationLocalContext,
  type AutomationSetting,
  type AutomationTrigger,
  apiRefusal,
  type BlockDefinition,
  type BlockNode,
  type ContextToolbar,
  defineModule,
  type Editor,
  exportPath,
  fileHostOf,
  type IconComponent,
  type MarkDefinition,
  type MarkdownContext,
  type MarkNode,
  MODULE_API_VERSION,
  msg,
  /** TipTap's, with the view inside an error boundary (#573). */
  nodeView as ReactNodeViewRenderer,
  type SlashItem,
  storedVersion,
  supportsApi,
  type ToolbarItem,
  type ToolbarPanelProps,
  type TrameoModule,
  useFile,
  useT,
  VERSION_ATTR,
} from "@trameo/editor";
export {
  type Contributions,
  MANIFEST_FILE,
  type Manifest,
  ManifestError,
  PERMISSIONS,
  parseManifest,
} from "./manifest.ts";
