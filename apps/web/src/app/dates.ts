/**
 * Dates côté application : l'hôte qui donne à l'éditeur le format choisi par le compte
 * (préférences enregistrées sur le serveur, issue #6).
 */
import {
  DATE_FORMATS,
  type DateFormat,
  type DateHost,
  type DateSettings,
  DEFAULT_DATE_SETTINGS,
} from "@trameo/editor";
import { useEffect, useMemo, useRef } from "react";
import { useUser } from "./session.tsx";

/** Locale of the interface until I18N (#13) makes it an account preference. */
export const APP_LOCALE = "fr-FR";

export const dateFormatLabel: Record<DateFormat, string> = {
  medium: "3 sept. 2026",
  numeric: "03/09/2026",
  iso: "2026-09-03",
  long: "jeudi 3 septembre 2026",
};

/** Préférences du compte connecté (valeurs par défaut pour un compte en cache ancien). */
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

/** L'hôte reste le même objet : un nouvel hôte recréerait l'éditeur. */
export function useDateHost(): DateHost {
  const settings = useDateSettings();
  const current = useRef(settings);
  current.current = settings;
  const listeners = useRef(new Set<() => void>());

  // biome-ignore lint/correctness/useExhaustiveDependencies: on prévient les dates à chaque changement.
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
