import type { ButtonHTMLAttributes } from "react";
import { cn } from "../cn.ts";

type Variant = "primary" | "secondary" | "ghost";
type Size = "sm" | "md" | "icon";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: Size;
}

const variants: Record<Variant, string> = {
  primary: "bg-accent text-accent-fg hover:bg-accent-hover",
  secondary: "border border-border bg-bg text-fg hover:bg-bg-hover",
  ghost: "text-fg-muted hover:bg-bg-hover hover:text-fg",
};

const sizes: Record<Size, string> = {
  sm: "h-7 px-2.5 text-[13px]",
  md: "h-8 px-3 text-sm",
  icon: "h-7 w-7 justify-center",
};

/** A size of its own (`size-5`, `h-6`, `w-6`…) set through `className`. */
const OWN_SIZE = /(^|\s)(size|h|w)-/;

/**
 * The size classes of a button. An icon button keeps the size given in
 * `className` instead of its own: `cn` does not merge conflicting classes, and
 * the stylesheet order, not the class order, would decide otherwise.
 */
export function sizeClasses(size: Size, className?: string): string {
  if (size === "icon" && className && OWN_SIZE.test(className)) return "justify-center";
  return sizes[size];
}

export function Button({
  variant = "secondary",
  size = "md",
  className,
  type = "button",
  ...props
}: ButtonProps) {
  return (
    <button
      type={type}
      className={cn(
        "inline-flex select-none items-center gap-1.5 rounded-md font-medium transition-colors duration-150 disabled:pointer-events-none disabled:opacity-50",
        variants[variant],
        sizeClasses(size, className),
        className,
      )}
      {...props}
    />
  );
}
