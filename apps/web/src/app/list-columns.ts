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
  return BUILT_IN_NAMES[id] ?? properties?.get(id)?.name ?? id;
}
