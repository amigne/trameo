import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { finishSignOut, PENDING_LOGOUT, signOut } from "./pending-logout.ts";

const stored = new Map<string, string>();
const answer = vi.fn<() => Promise<{ status: number }>>();

beforeEach(() => {
  stored.clear();
  answer.mockReset();
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => stored.get(key) ?? null,
    setItem: (key: string, value: string) => stored.set(key, value),
    removeItem: (key: string) => stored.delete(key),
  });
  vi.stubGlobal("fetch", answer);
});
afterEach(() => vi.unstubAllGlobals());

it("signs out at once when the server answers", async () => {
  answer.mockResolvedValue({ status: 204 });
  await signOut();
  expect(stored.has(PENDING_LOGOUT)).toBe(false);
  await finishSignOut();
  expect(answer).toHaveBeenCalledTimes(1);
});

it("keeps an offline sign-out until the server has received it", async () => {
  answer.mockRejectedValueOnce(new TypeError("offline"));
  await signOut();
  expect(stored.has(PENDING_LOGOUT)).toBe(true);
  // Nothing else is asked of the server before.
  answer.mockResolvedValueOnce({ status: 503 });
  await expect(finishSignOut()).rejects.toThrow();
  answer.mockResolvedValueOnce({ status: 204 });
  await Promise.all([finishSignOut(), finishSignOut()]);
  expect(answer).toHaveBeenCalledTimes(3);
  expect(stored.has(PENDING_LOGOUT)).toBe(false);
});
