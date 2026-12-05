/** "Copy link" of a page, confirmed by a toast. */
import { copyText } from "@trameo/blocks-core";
import { t } from "./i18n.ts";
import { pageUrl } from "./navigation.ts";
import { notify } from "./toasts.tsx";

export async function copyPageLink(id: string): Promise<void> {
  if (await copyText(pageUrl(id))) notify(t("Link copied"));
  else notify(t("The link could not be copied."), "error");
}
