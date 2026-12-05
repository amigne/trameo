import { t } from "./i18n.ts";
/** Name shown for an item whose title may be empty. */
export function pageLabel(title: string): string {
  return title.trim() || t("Untitled");
}
