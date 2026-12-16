/**
 * The Android application (#393) keeps the page out of the status and navigation bars; the
 * areas behind them get the colour the page gives here, the background of the theme in use,
 * and their icons a contrast that suits it. Elsewhere there is no `TrameoSystemBars`.
 */
declare global {
  interface Window {
    TrameoSystemBars?: { setColor(color: string): void };
  }
}

const HEX = /^#[0-9a-f]{6}$/i;

/** The background of the theme in use, as `#rrggbb`, or null when it is not one. */
export function themeBackground(root: HTMLElement): string | null {
  const color = getComputedStyle(root).getPropertyValue("--tr-bg").trim();
  return HEX.test(color) ? color : null;
}

/** Gives the system bars the colour of the theme now, and again whenever it changes. */
export function followSystemBars(): void {
  const bars = window.TrameoSystemBars;
  if (!bars) return;
  const root = document.documentElement;
  let last: string | null = null;
  const sync = () => {
    const color = themeBackground(root);
    if (color === null || color === last) return;
    last = color;
    bars.setColor(color);
  };
  sync();
  new MutationObserver(sync).observe(root, { attributes: true, attributeFilter: ["data-theme"] });
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", sync);
}
