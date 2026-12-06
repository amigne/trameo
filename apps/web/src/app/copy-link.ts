/** "Copy link" of a page or of a block of a page (#61), confirmed by a toast. */
import { copyText } from "@trameo/blocks-core";
import { t } from "./i18n.ts";
import { pageUrl } from "./navigation.ts";
import { notify } from "./toasts.tsx";

export async function copyPageLink(id: string, blockId?: string): Promise<void> {
  const url = pageUrl(id) + (blockId ? `#${encodeURIComponent(blockId)}` : "");
  if (await copyText(url)) notify(t("Link copied"));
  else notify(t("The link could not be copied."), "error");
}
