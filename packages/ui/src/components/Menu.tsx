import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { Check, ChevronRight } from "lucide-react";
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

/** Titre d'une rubrique du menu. */
export function MenuLabel({ children }: { children: ReactNode }) {
  return (
    <DropdownMenu.Label className="px-2 pt-1.5 pb-1 text-[11px] font-medium text-fg-faint">
      {children}
    </DropdownMenu.Label>
  );
}

/** Choix exclusif dans le menu (largeur de page…). */
export const MenuRadioGroup = DropdownMenu.RadioGroup;

export function MenuRadioItem({
  children,
  className,
  ...props
}: Omit<ComponentProps<typeof DropdownMenu.RadioItem>, "children"> & { children: ReactNode }) {
  return (
    <DropdownMenu.RadioItem
      className={cn(
        "flex h-7 cursor-default items-center gap-2 rounded-md px-2 text-fg outline-none select-none",
        "data-[disabled]:opacity-50 data-[highlighted]:bg-bg-hover",
        className,
      )}
      {...props}
    >
      <span className="flex size-4 shrink-0 items-center justify-center">
        <DropdownMenu.ItemIndicator>
          <Check className="size-4 opacity-80" />
        </DropdownMenu.ItemIndicator>
      </span>
      {children}
    </DropdownMenu.RadioItem>
  );
}

/** Sub-menu (number formats…). */
export const MenuSub = DropdownMenu.Sub;

export function MenuSubTrigger({
  icon: Icon,
  children,
  className,
  ...props
}: Omit<ComponentProps<typeof DropdownMenu.SubTrigger>, "children"> & {
  icon?: ComponentType<{ className?: string }>;
  children: ReactNode;
}) {
  return (
    <DropdownMenu.SubTrigger
      className={cn(
        "flex h-7 cursor-default items-center gap-2 rounded-md px-2 text-fg outline-none select-none",
        "data-[highlighted]:bg-bg-hover data-[state=open]:bg-bg-hover",
        className,
      )}
      {...props}
    >
      {Icon && <Icon className="size-4 shrink-0 opacity-80" />}
      {children}
      <ChevronRight className="ml-auto size-3.5 opacity-60" />
    </DropdownMenu.SubTrigger>
  );
}

export function MenuSubContent({
  className,
  ...props
}: ComponentProps<typeof DropdownMenu.SubContent>) {
  return (
    <DropdownMenu.Portal>
      <DropdownMenu.SubContent
        sideOffset={4}
        className={cn(
          "z-50 max-h-[min(24rem,var(--radix-dropdown-menu-content-available-height))] min-w-48 overflow-y-auto rounded-lg border border-border bg-bg p-1 text-[13px] shadow-pop",
          className,
        )}
        {...props}
      />
    </DropdownMenu.Portal>
  );
}
