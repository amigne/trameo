import * as RadixPopover from "@radix-ui/react-popover";
import type { ComponentProps } from "react";
import { cn } from "../cn.ts";

/** Accessible floating window (Radix): focus, Escape and outside click handled. */
export const Popover = RadixPopover.Root;
export const PopoverTrigger = RadixPopover.Trigger;
/** Anchors the window on another element than the trigger (a row of the tree). */
export const PopoverAnchor = RadixPopover.Anchor;

export function PopoverContent({
  className,
  align = "start",
  sideOffset = 4,
  ...props
}: ComponentProps<typeof RadixPopover.Content>) {
  return (
    <RadixPopover.Portal>
      <RadixPopover.Content
        align={align}
        sideOffset={sideOffset}
        collisionPadding={8}
        className={cn(
          "z-50 w-64 rounded-lg border border-border bg-bg p-1 text-[13px] shadow-pop outline-none",
          className,
        )}
        {...props}
      />
    </RadixPopover.Portal>
  );
}
