import { type ComponentProps, type ReactNode, type SelectHTMLAttributes, useId } from "react";
import { cn } from "../cn.ts";

const control =
  "h-8 rounded-md border border-border bg-bg px-2.5 text-[13px] text-fg outline-none transition-colors placeholder:text-fg-faint focus:border-accent focus:ring-2 focus:ring-accent/20 disabled:opacity-60";

// A width of its own in `className`: `w-auto`, `w-40`, `w-[12rem]`… (not `min-w-` or `max-w-`).
const OWN_WIDTH = /(?:^|\s)!?w-\S/;

/**
 * The width of a field: the whole line, unless `className` gives one. `cn` does not merge
 * conflicting classes, and the stylesheet order, not the class order, would decide: a
 * `w-auto` lost to `w-full` and a role menu took the whole row (#511).
 */
export function widthClass(className?: string): string {
  return className && OWN_WIDTH.test(className) ? "" : "w-full";
}

export function Input({ className, ...props }: ComponentProps<"input">) {
  return <input className={cn(control, widthClass(className), className)} {...props} />;
}

export function Select({ className, ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select className={cn(control, widthClass(className), "pr-7", className)} {...props} />;
}

/**
 * Label, field, help and error, linked for screen readers.
 *
 * `error` is shown under the field, marks it invalid and is announced when it appears.
 */
export function Field({
  label,
  hint,
  error,
  children,
}: {
  label: string;
  hint?: ReactNode;
  error?: ReactNode;
  children: (props: {
    id: string;
    "aria-describedby"?: string;
    "aria-invalid"?: true;
  }) => ReactNode;
}) {
  const id = useId();
  const hintId = `${id}-hint`;
  const errorId = `${id}-error`;
  const describedBy = [hint ? hintId : null, error ? errorId : null].filter(Boolean).join(" ");
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="text-[12px] font-medium text-fg-muted">
        {label}
      </label>
      {children({
        id,
        ...(describedBy ? { "aria-describedby": describedBy } : {}),
        ...(error ? { "aria-invalid": true as const } : {}),
      })}
      {hint && (
        <p id={hintId} className="text-[12px] text-fg-faint">
          {hint}
        </p>
      )}
      {/* Always rendered: a live region must exist before its text changes to be announced. */}
      <p id={errorId} aria-live="polite" className="text-[12px] text-danger empty:hidden">
        {error}
      </p>
    </div>
  );
}

/** Error message announced as soon as it appears. */
export function FormError({ children }: { children: ReactNode }) {
  if (!children) return null;
  return (
    <p role="alert" className="rounded-md bg-danger/10 px-2.5 py-1.5 text-[12px] text-danger">
      {children}
    </p>
  );
}
