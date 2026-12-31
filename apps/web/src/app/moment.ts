/**
 * When formulas are to be computed again although no value changed (#1053): `today()` when the
 * day changes, `now()` too when the window is shown again.
 */
import { localDay, localMinute } from "@trameo/workspace";
import { useSyncExternalStore } from "react";

/** A computer that sleeps delays its timers: the day is looked at more often than it changes. */
const CHECK_MS = 60 * 60_000;

let moment = localMinute(new Date());
const listeners = new Set<() => void>();
let timer: ReturnType<typeof setTimeout> | undefined;

function renew(): void {
  const now = localMinute(new Date());
  if (now === moment) return;
  moment = now;
  for (const listener of listeners) listener();
}

function wait(): void {
  const now = new Date();
  const tomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
  timer = setTimeout(
    () => {
      if (!moment.startsWith(localDay())) renew();
      wait();
    },
    Math.min(tomorrow.getTime() - now.getTime(), CHECK_MS),
  );
}

function shownAgain(): void {
  if (document.visibilityState === "visible") renew();
}

function subscribe(listener: () => void): () => void {
  if (listeners.size === 0) {
    wait();
    document.addEventListener("visibilitychange", shownAgain);
  }
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
    if (listeners.size > 0) return;
    clearTimeout(timer);
    document.removeEventListener("visibilitychange", shownAgain);
  };
}

/** Changes when the formulas shown must be computed again: a dependency of what reads them. */
export function useMoment(): string {
  return useSyncExternalStore(subscribe, () => moment);
}
