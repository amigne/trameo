/**
 * What this device holds that the server has not received (#860): the documents changed
 * offline, by account, and the files waiting to be uploaded. A session that ends without
 * "Sign out" keeps the local copies while something waits; it is sent once the same account
 * signs in again.
 */
import { pendingFileNames } from "./files.ts";

const PREFIX = "trameo.unsent.";
const ENDED = "trameo.session-ended";

function read(account: string): Set<string> {
  try {
    const ids: unknown = JSON.parse(localStorage.getItem(PREFIX + account) ?? "[]");
    return new Set(Array.isArray(ids) ? ids.filter((id) => typeof id === "string") : []);
  } catch {
    return new Set();
  }
}

/** Records that a document holds changes to send, or none any more. */
export function setUnsent(account: string, docId: string, unsent: boolean): void {
  const ids = read(account);
  if (ids.has(docId) === unsent) return;
  if (unsent) ids.add(docId);
  else ids.delete(docId);
  try {
    if (ids.size > 0) localStorage.setItem(PREFIX + account, JSON.stringify([...ids]));
    else localStorage.removeItem(PREFIX + account);
  } catch {
    // Storage unavailable (private browsing): do without.
  }
}

export function unsentDocuments(account: string): string[] {
  return [...read(account)];
}

export async function hasUnsent(account: string): Promise<boolean> {
  return read(account).size > 0 || (await pendingFileNames(account)).length > 0;
}

/** The session of the account the device remembers has ended, its copies kept. */
export function markEnded(ended: boolean): void {
  try {
    if (ended) localStorage.setItem(ENDED, "1");
    else localStorage.removeItem(ENDED);
  } catch {
    // Idem.
  }
}

export function hasEnded(): boolean {
  try {
    return localStorage.getItem(ENDED) !== null;
  } catch {
    return false;
  }
}

/** The keys to erase at the end of a session whose changes wait: not those of the account. */
export function keysOfEndedSession(
  keys: readonly string[],
  account: string,
  userKey: string,
): string[] {
  return keys.filter(
    (key) =>
      key.startsWith("trameo.") &&
      key !== "trameo.theme" &&
      key !== userKey &&
      key !== ENDED &&
      !key.includes(account),
  );
}
