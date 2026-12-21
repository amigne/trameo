import {
  CREATED_COLUMN,
  KIND_COLUMN,
  type PropertySnapshot,
  TAGS_COLUMN,
  TITLE_COLUMN,
} from "@trameo/workspace";
import { t } from "./i18n.ts";

const BUILT_IN_NAMES: Record<string, string> = {
  get [TITLE_COLUMN]() {
    return t("Title");
  },
  get [KIND_COLUMN]() {
    return t("Type");
  },
  get [TAGS_COLUMN]() {
    return t("Tags");
  },
  get [CREATED_COLUMN]() {
    return t("Created");
  },
};

/** Name of a column of a list view: a built-in one or a workspace property. */
export function listColumnName(id: string, properties: PropertySnapshot | null): string {
  // The id comes from the synced view: only the table's own keys (#541).
  const builtIn = Object.hasOwn(BUILT_IN_NAMES, id) ? BUILT_IN_NAMES[id] : undefined;
  return builtIn ?? properties?.get(id)?.name ?? id;
}
