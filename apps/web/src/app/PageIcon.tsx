/**
 * Icon above the title of a page or folder (#16), with the hover bar that adds what the
 * page does not have yet ("Add an icon", and the cover of #15).
 */
import { IconGlyph } from "@trameo/editor";
import { cn, Popover, PopoverAnchor, PopoverContent } from "@trameo/ui";
import { SmilePlus } from "lucide-react";
import { type ReactNode, useState } from "react";
import { IconPicker } from "./IconPicker.tsx";
import { t } from "./i18n.ts";

export function IconHeader({
  icon,
  editable,
  onChange,
  fallback,
  actions,
  label,
  overlap = false,
}: {
  icon: string | null;
  editable: boolean;
  onChange: (icon: string | null) => void;
  /** Shown when there is no icon (the folder glyph); none for pages. */
  fallback?: ReactNode;
  /** More buttons for the hover bar (add a cover…). */
  actions?: ReactNode;
  /** Name of the page or folder, for screen readers. */
  label: string;
  /** Under a cover: the icon straddles its lower edge. */
  overlap?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const shown = icon ? <IconGlyph icon={icon} size={48} strokeWidth={1.5} /> : fallback;
  return (
    <Popover open={open} onOpenChange={setOpen}>
      {/* Over the cover, only the icon and the bar take the pointer: the cover buttons
          under the free width stay clickable. */}
      <div
        className={cn(
          "group/icon relative",
          overlap && shown && "pointer-events-none -mt-10 *:pointer-events-auto",
        )}
      >
        <PopoverAnchor asChild>
          <div className="w-fit">
            {shown &&
              (editable ? (
                <button
                  type="button"
                  aria-label={t("Change the icon of {{name}}", { name: label })}
                  title={t("Change the icon")}
                  onClick={() => setOpen(true)}
                  className="mb-3 -ml-1 grid min-h-14 min-w-14 place-items-center rounded-md p-1 text-[48px] leading-none text-fg-faint transition-colors hover:bg-bg-hover"
                >
                  {shown}
                </button>
              ) : (
                <div aria-hidden className="mb-3 text-[48px] leading-none text-fg-faint">
                  {shown}
                </div>
              ))}
          </div>
        </PopoverAnchor>
        {editable && (!shown || actions) && (
          <div
            className={cn(
              "-ml-2 mb-1 flex h-7 items-center gap-1 text-[13px] text-fg-faint opacity-0 transition-opacity print:hidden",
              "group-hover/icon:opacity-100 focus-within:opacity-100 [@media(hover:none)]:opacity-100",
              open && "opacity-100",
            )}
          >
            {!shown && (
              <button
                type="button"
                onClick={() => setOpen(true)}
                className="flex items-center gap-1.5 rounded px-2 py-1 hover:bg-bg-hover hover:text-fg"
              >
                <SmilePlus className="size-4" />
                {t("Add an icon")}
              </button>
            )}
            {actions}
          </div>
        )}
      </div>
      <PopoverContent
        className="w-auto p-2"
        aria-label={t("Icon of {{name}}", { name: label })}
        onKeyDown={(event) => event.stopPropagation()}
      >
        <IconPicker
          value={icon}
          onChange={(next) => {
            onChange(next);
            setOpen(false);
          }}
        />
      </PopoverContent>
    </Popover>
  );
}
