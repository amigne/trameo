/** What the device keeps in `localStorage`, and what an account switch erases (#171). */

/** The account the device remembers (`session.tsx`). */
export const USER_KEY = "trameo.user";

/** The module list kept for a start without network (#108, `extensions.ts`). */
export const MODULES_KEY = "trameo.extensions";

/** The formats of the account signed in, for the next start (`formats.ts`). Under
 * `trameo.`, so a sign-out or an account switch erases them like the account's other keys
 * (#557). */
export const FORMATS_KEY = "trameo.formats";

/**
 * The keys to erase when another account signs in on this device: those of the previous
 * account, never the theme, the account now signed in, nor the module list. The list was
 * written last by a fetch made with the new account's credentials (its sign-in, the start
 * of a tab with its session), and erasing it would leave the next start without network
 * without modules (#379).
 */
export function keysOfPreviousAccount(
  keys: readonly string[],
  current: string,
  userKey: string,
): string[] {
  return keys.filter(
    (key) =>
      key.startsWith("trameo.") &&
      key !== "trameo.theme" &&
      key !== userKey &&
      key !== MODULES_KEY &&
      !key.includes(current),
  );
}

/** Keys named after the account they belong to: those of several accounts live together. */
const OWNED = ["trameo.unsent.", "trameo.generation."];

/**
 * The keys to erase with the local copies of an account after a restore: its own, and the
 * state of the application when it is the account of the device. Never those of another
 * account, such as its marks of unsent changes (#1058).
 */
export function keysToStartOver(
  keys: readonly string[],
  account: string,
  deviceAccount: string | null,
): string[] {
  const kept = ["trameo.theme", USER_KEY, "trameo.pendingLogout", "trameo.session-ended"];
  return keys.filter(
    (key) =>
      key.startsWith("trameo.") &&
      !kept.includes(key) &&
      (key.includes(account) ||
        (deviceAccount === account && !OWNED.some((prefix) => key.startsWith(prefix)))),
  );
}
