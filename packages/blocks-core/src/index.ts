/**
 * Blocs de base de Trameo. Un module comme un autre : il suit le contrat de
 * `@trameo/editor` et n'a aucun privilège sur les modules tiers.
 */
import { defineModule } from "@trameo/editor";
import { alignToolbar } from "./align.tsx";
import { coreBlocks, coreExtensions } from "./blocks.tsx";
import { coreMarks } from "./marks.ts";

export const coreModule = defineModule({
  id: "core",
  name: "Blocs de base",
  blocks: coreBlocks,
  marks: coreMarks,
  extensions: coreExtensions,
  toolbar: [alignToolbar],
});

export { ALIGNMENTS, type Alignment } from "./align.tsx";
export { CALLOUT_TONES, type CalloutFold, type CalloutTone } from "./callout.tsx";
export { LANGUAGES, languageOf } from "./code.tsx";
export { COLOR_NAMES, COLORS, type ColorName } from "./colors.tsx";
export { insertFiles, type MediaKind, mediaKindOf, pickFiles } from "./media.tsx";
export { pageHref } from "./pagelink.tsx";
export { coreBlocks, coreMarks };
