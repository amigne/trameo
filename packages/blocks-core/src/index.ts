/**
 * Trameo's core blocks. A module like any other: it follows the `@trameo/editor` contract
 * and has no privilege over third-party modules.
 */
import { defineModule } from "@trameo/editor";
import { alignToolbar } from "./align.tsx";
import { coreBlocks, coreExtensions } from "./blocks.tsx";
import { messages } from "./i18n.ts";
import { coreMarks } from "./marks.ts";
import { turnIntoSyncedToolbar } from "./synced.tsx";

export const coreModule = defineModule({
  id: "core",
  name: "Core blocks",
  messages,
  blocks: coreBlocks,
  marks: coreMarks,
  extensions: coreExtensions,
  toolbar: [alignToolbar, turnIntoSyncedToolbar],
});

export { ALIGNMENTS, type Alignment } from "./align.tsx";
export { CALLOUT_TONES, type CalloutFold, type CalloutTone } from "./callout.tsx";
export { copyText } from "./clipboard.ts";
export { LANGUAGES, languageOf } from "./code.tsx";
export { COLOR_NAMES, COLORS, type ColorName } from "./colors.tsx";
export { insertFiles, type MediaKind, mediaKindOf, pickFiles } from "./media.tsx";
export { pageHref } from "./pagelink.tsx";
export { coreBlocks, coreMarks };
