/**
 * Dates in the application: the host that gives the editor the format chosen by the
 * account (preferences stored on the server, issue #6).
 */
import {
  DATE_FORMATS,
  type DateHost,
  type DateSettings,
  DEFAULT_DATE_SETTINGS,
} from "@trameo/editor";
import { useEffect, useMemo, useRef } from "react";
import { useUser } from "./session.tsx";

/** Preferences of the signed-in account (default values for an old cached account). */
export function useDateSettings(): DateSettings {
  const prefs = useUser().preferences;
  const format = prefs?.date_format;
  const relative = prefs?.relative_dates ?? DEFAULT_DATE_SETTINGS.relative;
  return useMemo(
    () => ({
      format: format && DATE_FORMATS.includes(format) ? format : DEFAULT_DATE_SETTINGS.format,
      relative,
    }),
    [format, relative],
  );
}

/** The host stays the same object: a new host would create the editor again. */
export function useDateHost(): DateHost {
  const settings = useDateSettings();
  const current = useRef(settings);
  current.current = settings;
  const listeners = useRef(new Set<() => void>());

  // biome-ignore lint/correctness/useExhaustiveDependencies: dates are notified on every change.
  useEffect(() => {
    for (const listener of listeners.current) listener();
  }, [settings]);

  return useMemo<DateHost>(
    () => ({
      settings: () => current.current,
      subscribe(listener) {
        listeners.current.add(listener);
        return () => listeners.current.delete(listener);
      },
    }),
    [],
  );
}
