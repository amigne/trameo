/** The title of the browser tab, which the name of the active tab in the tab bar follows. */
import { useEffect } from "react";
import { useAppT } from "./i18n.ts";

/**
 * Shows `title` as the tab title, " · Trameo" appended. The caller translates `title`
 * as it renders; this hook re-renders it when the language changes, so the tab title
 * follows the language even when the view opened before the account's language applied.
 */
export function useDocumentTitle(title: string): void {
  useAppT();
  useEffect(() => {
    document.title = `${title} · Trameo`;
  }, [title]);
}
