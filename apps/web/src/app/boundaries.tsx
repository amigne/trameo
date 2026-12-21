/**
 * Error boundaries of the panes and rows of the window (#573): what fails to draw shows a
 * short notice in its place, and the rest of the window stays usable. `CrashBoundary`
 * (crash.tsx) stays the last resort around everything.
 */
import { ErrorBoundary } from "@trameo/editor";
import { Button } from "@trameo/ui";
import type { ReactNode } from "react";
import { t } from "./i18n.ts";

/** A main pane (page, folder, database, trash…) or the sidebar; `resetKey`: the route. */
export function PaneBoundary({
  children,
  resetKey,
  label,
  className = "flex-1",
}: {
  children: ReactNode;
  resetKey?: unknown;
  label: string;
  /** Where the notice goes: the pane's own place in the window. */
  className?: string;
}) {
  return (
    <ErrorBoundary
      label={label}
      resetKey={resetKey}
      fallback={(error, retry) => (
        <div role="alert" className={`grid place-items-center p-6 text-[13px] ${className}`}>
          <div className="flex max-w-md flex-col gap-3">
            <p className="font-medium text-fg">{t("This part of Trameo could not be shown.")}</p>
            <p className="text-fg-muted">
              {t("The rest of the window still works. Try again, or open another page.")}
            </p>
            <pre className="max-h-24 overflow-auto rounded-md bg-bg-subtle p-2 text-[12px] whitespace-pre-wrap text-fg-faint">
              {error.message}
            </pre>
            <div>
              <Button onClick={retry}>{t("Try again")}</Button>
            </div>
          </div>
        </div>
      )}
    >
      {children}
    </ErrorBoundary>
  );
}

function RowNotice() {
  return (
    <span role="alert" className="text-[12px] text-fg-faint">
      {t("This item could not be shown.")}
    </span>
  );
}

/**
 * One item of a list (row, card, comment, notification); `columns`: the row of a table,
 * of that many cells. `resetKey`: the item, drawn again when it changes.
 */
export function RowBoundary({
  children,
  resetKey,
  columns,
}: {
  children: ReactNode;
  resetKey?: unknown;
  columns?: number;
}) {
  return (
    <ErrorBoundary
      label="an item of a list"
      resetKey={resetKey}
      fallback={() =>
        columns ? (
          <tr className="border-b border-border">
            <td colSpan={columns} className="py-1.5 pr-3">
              <RowNotice />
            </td>
          </tr>
        ) : (
          <div className="px-2 py-1.5">
            <RowNotice />
          </div>
        )
      }
    >
      {children}
    </ErrorBoundary>
  );
}
