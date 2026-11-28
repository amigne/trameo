import type { ReactNode } from "react";

/** Raccourci clavier affiché dans l'interface. */
export function Kbd({ children }: { children: ReactNode }) {
  return (
    <kbd className="rounded border border-border bg-bg px-1 font-sans text-[11px] text-fg-faint">
      {children}
    </kbd>
  );
}
