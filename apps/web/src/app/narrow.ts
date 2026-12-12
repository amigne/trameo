/**
 * Phone-sized screens (#92): below this width the sidebar becomes a drawer over the page,
 * and toolbars keep their essential buttons.
 */
import { useSyncExternalStore } from "react";

export const NARROW_QUERY = "(max-width: 767px)";

function query(): MediaQueryList | null {
  return typeof window !== "undefined" && window.matchMedia
    ? window.matchMedia(NARROW_QUERY)
    : null;
}

/** True on a screen narrower than a tablet, kept up to date when the window is resized. */
export function useNarrow(): boolean {
  return useSyncExternalStore(
    (onChange) => {
      const list = query();
      list?.addEventListener("change", onChange);
      return () => list?.removeEventListener("change", onChange);
    },
    () => query()?.matches ?? false,
    () => false,
  );
}
