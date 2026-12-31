/** Display width of a page or a database opened as a page (#198): narrow, wide, full. */
import { MenuLabel, MenuRadioGroup, MenuRadioItem } from "@trameo/ui";
import {
  isPageWidth,
  PAGE_WIDTHS,
  type PageRecord,
  type PageWidth,
  setPageWidth,
  workspacePageWidth,
} from "@trameo/workspace";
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

/** Width a page is shown with: a template without one shows the workspace's (#1039). */
export function shownWidth(doc: Y.Doc, record: PageRecord): PageWidth {
  return record.isTemplate && !record.hasWidth ? workspacePageWidth(doc) : record.width;
}

/** No choice, in the menu of a template. */
const UNSET = "default";

/**
 * "Page width" in an actions menu, the current choice marked. A template may choose none:
 * its pages then take the width set for the workspace, or by the person (#1039).
 */
export function PageWidthChoice({ doc, record }: { doc: Y.Doc; record: PageRecord }) {
  return (
    <>
      <MenuLabel>{t("Page width")}</MenuLabel>
      <MenuRadioGroup
        value={record.isTemplate && !record.hasWidth ? UNSET : record.width}
        onValueChange={(value) => {
          if (isPageWidth(value)) setPageWidth(doc, record.id, value);
          else if (value === UNSET) setPageWidth(doc, record.id, null);
        }}
      >
        {record.isTemplate && <MenuRadioItem value={UNSET}>{t("Default width")}</MenuRadioItem>}
        {PAGE_WIDTHS.map((choice) => (
          <MenuRadioItem key={choice} value={choice}>
            {widthLabel[choice]}
          </MenuRadioItem>
        ))}
      </MenuRadioGroup>
    </>
  );
}
