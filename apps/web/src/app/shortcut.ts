/** Keyboard shortcuts as the reader's system writes them (#557): ⌘ on Apple systems. */

interface PlatformNavigator {
  readonly platform?: string;
  readonly userAgent?: string;
  readonly userAgentData?: { readonly platform?: string };
}

function currentPlatform(): string {
  if (typeof navigator === "undefined") return "";
  const nav = navigator as PlatformNavigator;
  return nav.userAgentData?.platform || nav.platform || nav.userAgent || "";
}

/** True on macOS, iOS and iPadOS, where the shortcuts use ⌘ rather than Ctrl. */
export function isApple(platform: string = currentPlatform()): boolean {
  return /mac|iphone|ipad|ipod/i.test(platform);
}

/** `Ctrl K` (or `Ctrl+K` with `joiner`), `⌘K` on Apple systems. */
export function shortcut(key: string, joiner = " ", platform?: string): string {
  return isApple(platform) ? `⌘${key}` : `Ctrl${joiner}${key}`;
}
