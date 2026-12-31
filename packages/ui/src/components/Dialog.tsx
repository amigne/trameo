import * as RadixDialog from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "../cn.ts";
import { useUiT } from "../i18n.ts";

/**
 * Accessible modal window (Radix): trapped focus, Escape to close, announced title.
 *
 * `size="wide"` is the settings window (`SettingsDialog`): wider, of a fixed height, and
 * its body lays out its own scrolling. `closable={false}`: no close button, for a window
 * whose caller ignores `onOpenChange`.
 */
export function Dialog({
  open,
  onOpenChange,
  title,
  description,
  children,
  className,
  size = "default",
  closable = true,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: string;
  children: ReactNode;
  className?: string;
  size?: "default" | "wide";
  closable?: boolean;
}) {
  const wide = size === "wide";
  const t = useUiT();
  return (
    <RadixDialog.Root open={open} onOpenChange={onOpenChange}>
      <RadixDialog.Portal>
        <RadixDialog.Overlay className="fixed inset-0 z-40 bg-black/30" />
        <RadixDialog.Content
          className={cn(
            "fixed left-1/2 z-50 flex -translate-x-1/2 flex-col rounded-xl border border-border bg-bg text-[13px] shadow-pop outline-none",
            wide
              ? "top-[max(1rem,6vh)] h-[min(680px,calc(100dvh-2rem),88vh)] w-[min(880px,calc(100vw-2rem))] overflow-hidden"
              : "top-[12vh] max-h-[76vh] w-[min(520px,calc(100vw-2rem))]",
            className,
          )}
          {...(description ? {} : { "aria-describedby": undefined })}
        >
          <div className="flex items-start gap-3 px-5 pt-4 pb-2">
            <div className="min-w-0 flex-1">
              <RadixDialog.Title className="text-[15px] font-semibold text-fg">
                {title}
              </RadixDialog.Title>
              {description && (
                <RadixDialog.Description className="mt-1 text-fg-muted">
                  {description}
                </RadixDialog.Description>
              )}
            </div>
            {closable && (
              <RadixDialog.Close
                aria-label={t("Close")}
                className="-mr-2 grid size-7 shrink-0 place-items-center rounded-md text-fg-muted hover:bg-bg-hover hover:text-fg"
              >
                <X className="size-4" />
              </RadixDialog.Close>
            )}
          </div>
          <div
            className={
              wide
                ? "flex min-h-0 flex-1 flex-col border-t border-border"
                : "min-h-0 overflow-y-auto px-5 pt-2 pb-5"
            }
          >
            {children}
          </div>
        </RadixDialog.Content>
      </RadixDialog.Portal>
    </RadixDialog.Root>
  );
}
