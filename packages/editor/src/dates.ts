/**
 * Dates dans le texte (issue #6). Une date est enregistrée dans un format neutre, et chaque
 * lecteur la voit dans le format qu'il a choisi : l'éditeur reçoit un `DateHost` qui donne
 * les préférences du compte, comme le `PeopleHost` des mentions.
 *
 * Valeurs enregistrées :
 * - date seule : `AAAA-MM-JJ`, sans fuseau (le 3 septembre est le 3 septembre partout) ;
 * - date et heure : `AAAA-MM-JJTHH:MMZ`, un instant en UTC, affiché dans le fuseau du lecteur.
 */
import { type Editor, Extension } from "@tiptap/core";
import { useSyncExternalStore } from "react";

export type DateFormat = "medium" | "numeric" | "iso" | "long";

export const DATE_FORMATS: readonly DateFormat[] = ["medium", "numeric", "iso", "long"];

export interface DateSettings {
  readonly format: DateFormat;
  /** « aujourd'hui », « demain », « dans 3 jours » pour les dates proches. */
  readonly relative: boolean;
}

export const DEFAULT_DATE_SETTINGS: DateSettings = { format: "medium", relative: false };

export interface DateHost {
  settings(): DateSettings;
  /** Prévient quand les préférences changent. */
  subscribe(listener: () => void): () => void;
}

/** Valeur lue : un jour du calendrier, ou un instant. */
export type DateValue =
  | { readonly kind: "date"; readonly year: number; readonly month: number; readonly day: number }
  | { readonly kind: "datetime"; readonly time: number };

const DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;
const DATETIME_RE = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})Z$/;

function validDay(year: number, month: number, day: number): boolean {
  const d = new Date(Date.UTC(year, month - 1, day));
  return d.getUTCFullYear() === year && d.getUTCMonth() === month - 1 && d.getUTCDate() === day;
}

/** Lit une valeur enregistrée ; null si elle n'est pas au format attendu. */
export function parseDateValue(value: unknown): DateValue | null {
  if (typeof value !== "string") return null;
  let m = DATE_RE.exec(value);
  if (m) {
    const [year, month, day] = [Number(m[1]), Number(m[2]), Number(m[3])];
    return validDay(year, month, day) ? { kind: "date", year, month, day } : null;
  }
  m = DATETIME_RE.exec(value);
  if (m) {
    const [year, month, day, hour, minute] = m.slice(1).map(Number) as [
      number,
      number,
      number,
      number,
      number,
    ];
    if (!validDay(year, month, day) || hour > 23 || minute > 59) return null;
    return { kind: "datetime", time: Date.UTC(year, month - 1, day, hour, minute) };
  }
  return null;
}

const pad = (n: number, width = 2) => String(n).padStart(width, "0");

/** Jour du calendrier → valeur enregistrée (`AAAA-MM-JJ`). */
export function dateValue(year: number, month: number, day: number): string {
  return `${pad(year, 4)}-${pad(month)}-${pad(day)}`;
}

/** Instant → valeur enregistrée (`AAAA-MM-JJTHH:MMZ`, à la minute). */
export function dateTimeValue(time: Date | number): string {
  const d = new Date(time);
  return `${dateValue(d.getUTCFullYear(), d.getUTCMonth() + 1, d.getUTCDate())}T${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}Z`;
}

/** Jour local (celui du lecteur) d'une date. */
export function todayValue(now: Date = new Date()): string {
  return dateValue(now.getFullYear(), now.getMonth() + 1, now.getDate());
}

/** Date locale d'une valeur : minuit pour une date seule, l'instant sinon. */
function localDate(value: DateValue): Date {
  return value.kind === "date"
    ? new Date(value.year, value.month - 1, value.day)
    : new Date(value.time);
}

const LOCALE = "fr-FR";
const formats = {
  medium: new Intl.DateTimeFormat(LOCALE, { day: "numeric", month: "short", year: "numeric" }),
  numeric: new Intl.DateTimeFormat(LOCALE, { day: "2-digit", month: "2-digit", year: "numeric" }),
  long: new Intl.DateTimeFormat(LOCALE, {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
  }),
};
const timeFormat = new Intl.DateTimeFormat(LOCALE, { hour: "2-digit", minute: "2-digit" });
const relativeFormat = new Intl.RelativeTimeFormat("fr", { numeric: "auto" });

/** Nombre de jours du calendrier entre aujourd'hui et `date` (heure locale). */
function daysFrom(now: Date, date: Date): number {
  const a = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  const b = Date.UTC(date.getFullYear(), date.getMonth(), date.getDate());
  return Math.round((b - a) / 86_400_000);
}

function dayText(date: Date, format: DateFormat): string {
  if (format === "iso") return todayValue(date);
  return formats[format].format(date);
}

/** Une date dans le format du lecteur. */
export function formatDateValue(
  value: DateValue,
  settings: DateSettings = DEFAULT_DATE_SETTINGS,
  now: Date = new Date(),
): string {
  const date = localDate(value);
  const days = daysFrom(now, date);
  const day =
    settings.relative && Math.abs(days) < 7
      ? relativeFormat.format(days, "day")
      : dayText(date, settings.format);
  if (value.kind === "date") return day;
  const time = timeFormat.format(date);
  return settings.format === "numeric" || settings.format === "iso"
    ? `${day} ${time}`
    : `${day} à ${time}`;
}

/** Une date ou une plage (« 3 sept. 2026 → 5 sept. 2026 ») ; null si `start` est illisible. */
export function formatDateRange(
  start: unknown,
  end: unknown,
  settings: DateSettings = DEFAULT_DATE_SETTINGS,
  now: Date = new Date(),
): string | null {
  const from = parseDateValue(start);
  if (!from) return null;
  const to = parseDateValue(end);
  const first = formatDateValue(from, settings, now);
  return to ? `${first} → ${formatDateValue(to, settings, now)}` : first;
}

/** Texte neutre d'une valeur, pour l'export et la recherche : `2026-09-03`, `2026-09-03 12:00 UTC`. */
export function neutralDate(value: unknown): string | null {
  const parsed = parseDateValue(value);
  if (!parsed || typeof value !== "string") return null;
  return parsed.kind === "date" ? value : `${value.slice(0, 10)} ${value.slice(11, 16)} UTC`;
}

/** Texte neutre d'une date ou d'une plage (`2026-09-03 → 2026-09-05`). */
export function neutralRange(start: unknown, end: unknown): string {
  const from = neutralDate(start);
  if (!from) return "Date";
  const to = neutralDate(end);
  return to ? `${from} → ${to}` : from;
}

// --- Saisie ---------------------------------------------------------------------

const MONTHS = [
  "janvier",
  "fevrier",
  "mars",
  "avril",
  "mai",
  "juin",
  "juillet",
  "aout",
  "septembre",
  "octobre",
  "novembre",
  "decembre",
];

export function foldText(text: string): string {
  return text
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase()
    .trim();
}

function monthOf(word: string): number | null {
  const w = foldText(word).replace(/\.$/, "");
  if (w.length < 3) return null;
  // « juin » et « juillet » partagent « jui » : il faut au moins 4 lettres pour eux.
  const matches = MONTHS.map((name, i) => [name, i + 1] as const).filter(([name]) =>
    name.startsWith(w),
  );
  return matches.length === 1 ? (matches[0]?.[1] ?? null) : null;
}

/**
 * Date tapée par quelqu'un : `2026-09-03`, `3/9/2026`, `03.09.26`, `3/9`, `3 sept`,
 * `3 septembre 2026`. Sans année, la prochaine occurrence (aujourd'hui compris).
 */
export function parseTypedDate(text: string, now: Date = new Date()): string | null {
  const t = foldText(text);
  let m = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(t);
  if (m) return checked(Number(m[1]), Number(m[2]), Number(m[3]));
  m = /^(\d{1,2})[/.](\d{1,2})(?:[/.](\d{2}|\d{4}))?$/.exec(t);
  if (m) return withYear(Number(m[1]), Number(m[2]), m[3], now);
  m = /^(\d{1,2})(?:er)? ([a-z.]+)(?: (\d{4}))?$/.exec(t);
  if (m?.[2]) {
    const month = monthOf(m[2]);
    return month === null ? null : withYear(Number(m[1]), month, m[3], now);
  }
  return null;
}

function checked(year: number, month: number, day: number): string | null {
  return validDay(year, month, day) ? dateValue(year, month, day) : null;
}

function withYear(day: number, month: number, year: string | undefined, now: Date) {
  if (year !== undefined) {
    const y = year.length === 2 ? 2000 + Number(year) : Number(year);
    return checked(y, month, day);
  }
  const current = now.getFullYear();
  const candidate = checked(current, month, day);
  if (candidate && candidate >= todayValue(now)) return candidate;
  return checked(current + 1, month, day);
}

// --- Éditeur -------------------------------------------------------------------

declare module "@tiptap/core" {
  interface Storage {
    trameoDates: { host: DateHost | null };
  }
}

export const DateSupport = Extension.create<{ host: DateHost | null }>({
  name: "trameoDates",
  addOptions() {
    return { host: null };
  },
  addStorage() {
    return { host: this.options.host };
  },
});

export function dateHostOf(editor: Editor): DateHost | null {
  return editor.storage.trameoDates?.host ?? null;
}

const noop = () => {};

/** Préférences du lecteur, mises à jour quand il les change. */
export function useDateSettings(editor: Editor): DateSettings {
  const host = dateHostOf(editor);
  return useSyncExternalStore(
    (listener) => host?.subscribe(listener) ?? noop,
    () => host?.settings() ?? DEFAULT_DATE_SETTINGS,
  );
}
