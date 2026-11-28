import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import type { ComponentProps, ComponentType, ReactNode } from "react";
import { cn } from "../cn.ts";

/** Menu déroulant accessible (Radix) : clavier, focus et lecteurs d'écran gérés. */
export const Menu = DropdownMenu.Root;
export const MenuTrigger = DropdownMenu.Trigger;

export function MenuContent({
  className,
  align = "start",
  sideOffset = 4,
  ...props
}: ComponentProps<typeof DropdownMenu.Content>) {
  return (
    <DropdownMenu.Portal>
      <DropdownMenu.Content
        align={align}
        sideOffset={sideOffset}
        className={cn(
          "z-50 min-w-48 rounded-lg border border-border bg-bg p-1 text-[13px] shadow-pop",
          className,
        )}
        {...props}
      />
    </DropdownMenu.Portal>
  );
}

export function MenuItem({
  icon: Icon,
  children,
  danger = false,
  className,
  ...props
}: Omit<ComponentProps<typeof DropdownMenu.Item>, "children"> & {
  icon?: ComponentType<{ className?: string }>;
  children: ReactNode;
  danger?: boolean;
}) {
  return (
    <DropdownMenu.Item
      className={cn(
        "flex h-7 cursor-default items-center gap-2 rounded-md px-2 outline-none select-none",
        "data-[disabled]:opacity-50 data-[highlighted]:bg-bg-hover",
        danger ? "text-danger" : "text-fg",
        className,
      )}
      {...props}
    >
      {Icon && <Icon className="size-4 shrink-0 opacity-80" />}
      {children}
    </DropdownMenu.Item>
  );
}

export function MenuSeparator() {
  return <DropdownMenu.Separator className="my-1 h-px bg-border" />;
}
