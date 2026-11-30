import * as RadixPopover from "@radix-ui/react-popover";
import type { ComponentProps } from "react";
import { cn } from "../cn.ts";

/** Fenêtre flottante accessible (Radix) : focus, Échap et clic extérieur gérés. */
export const Popover = RadixPopover.Root;
export const PopoverTrigger = RadixPopover.Trigger;
/** Ancre la fenêtre sur un autre élément que le déclencheur (une ligne de l'arbre). */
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
