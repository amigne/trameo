import { t } from "./i18n.ts";
/** Name shown for an item whose title may be empty. */
export function pageLabel(title: string): string {
  return title.trim() || t("Untitled");
}

export const kindLabel: Record<string, string> = {
  get page() {
    return t("Page");
  },
  get folder() {
    return t("Folder");
  },
  get database() {
    return t("Database");
  },
};

export function itemKindLabel(kind: string): string {
  // The kind comes from the synced tree: only the table's own keys (#541).
  return Object.hasOwn(kindLabel, kind) ? (kindLabel[kind] as string) : t("Unsupported item");
}
