/** What the device keeps in `localStorage`, and what an account switch erases (#171). */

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
