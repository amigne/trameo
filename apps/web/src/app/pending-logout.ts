/**
 * A sign-out the server has not received (offline): its session is still open in the cookie
 * of this browser. It is closed before anything else is asked of the server, so that whoever
 * comes next does not enter the account.
 */
export const PENDING_LOGOUT = "trameo.pendingLogout";

// When the storage is full or unavailable: known to this tab only.
let unsaved = false;

function isPending(): boolean {
  if (unsaved) return true;
  try {
    return localStorage.getItem(PENDING_LOGOUT) !== null;
  } catch {
    return false;
  }
}

function setPending(pending: boolean): void {
  try {
    unsaved = false;
    if (pending) localStorage.setItem(PENDING_LOGOUT, "1");
    else localStorage.removeItem(PENDING_LOGOUT);
  } catch {
    unsaved = pending;
  }
}

async function send(): Promise<void> {
  // Another tab may have done it while this one waited its turn.
  if (!isPending()) return;
  const response = await fetch("/api/v1/auth/logout", {
    method: "POST",
    credentials: "same-origin",
  });
  // Refused or answered on the way, or failed: the session may still be open.
  if (response.status !== 204) throw new Error("sign-out not received");
  setPending(false);
}

/** One tab at a time: a late answer would sign out whoever signed in since in another one. */
function inTurn(work: () => Promise<void>): Promise<void> {
  // Absent outside HTTPS.
  const locks = globalThis.navigator?.locks as LockManager | undefined;
  return locks ? locks.request("trameo.logout", work) : work();
}

let finishing: Promise<void> | null = null;

/** Finishes an earlier sign-out; fails as long as the server has not received it. */
export async function finishSignOut(): Promise<void> {
  if (!isPending()) return;
  finishing ??= inTurn(send).finally(() => {
    finishing = null;
  });
  await finishing;
}

/** Once the storage has room again: what only this tab knew is lost with it. */
export function keepSignOut(): void {
  if (unsaved) setPending(true);
}

/** Signs out, now or as soon as the server answers. */
export async function signOut(): Promise<void> {
  setPending(true);
  await finishSignOut().catch(() => undefined);
}
