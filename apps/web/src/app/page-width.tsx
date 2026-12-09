/** Display width of a page or a database opened as a page (#198): narrow, wide, full. */
import { MenuLabel, MenuRadioGroup, MenuRadioItem } from "@trameo/ui";
import { isPageWidth, PAGE_WIDTHS, type PageWidth, setPageWidth } from "@trameo/workspace";
import type * as Y from "yjs";
import { t } from "./i18n.ts";

/** Maximum content width for each width. */
export const widthClass: Record<PageWidth, string> = {
  narrow: "max-w-[760px]",
  wide: "max-w-[1160px]",
  full: "max-w-none",
};

export const widthLabel: Record<PageWidth, string> = {
  get narrow() {
    return t("Narrow");
  },
  get wide() {
    return t("Wide");
  },
  get full() {
    return t("Full width");
  },
};

/** "Page width" in an actions menu, the current choice marked. */
export function PageWidthChoice({ doc, id, width }: { doc: Y.Doc; id: string; width: PageWidth }) {
  return (
    <>
      <MenuLabel>{t("Page width")}</MenuLabel>
      <MenuRadioGroup
        value={width}
        onValueChange={(value) => {
          if (isPageWidth(value)) setPageWidth(doc, id, value);
        }}
      >
        {PAGE_WIDTHS.map((choice) => (
          <MenuRadioItem key={choice} value={choice}>
            {widthLabel[choice]}
          </MenuRadioItem>
        ))}
      </MenuRadioGroup>
    </>
  );
}
