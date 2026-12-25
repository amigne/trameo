/**
 * A sign-out the server has not received (offline): its session is still open in the cookie
 * of this browser. It is closed before anything else is asked of the server, so that whoever
 * comes next does not enter the account.
 */
export const PENDING_LOGOUT = "trameo.pendingLogout";

function isPending(): boolean {
  try {
    return localStorage.getItem(PENDING_LOGOUT) !== null;
  } catch {
    return false;
  }
}

function setPending(pending: boolean): void {
  try {
    if (pending) localStorage.setItem(PENDING_LOGOUT, "1");
    else localStorage.removeItem(PENDING_LOGOUT);
  } catch {
    // Storage unavailable (private browsing): do without.
  }
}

async function send(): Promise<void> {
  const response = await fetch("/api/v1/auth/logout", {
    method: "POST",
    credentials: "same-origin",
  });
  // The server failed: the session may still be open.
  if (response.status >= 500) throw new Error("sign-out not received");
  setPending(false);
}

/** Signs out, now or as soon as the server answers. */
export async function signOut(): Promise<void> {
  setPending(true);
  await send().catch(() => undefined);
}

let finishing: Promise<void> | null = null;

/** Finishes an earlier sign-out; fails as long as the server has not received it. */
export async function finishSignOut(): Promise<void> {
  if (!isPending()) return;
  finishing ??= send().finally(() => {
    finishing = null;
  });
  await finishing;
}
