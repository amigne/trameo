/**
 * Reading a CSV file (#100): its encoding, its separator, its columns, the type each column
 * looks like, and its cells as values. Nothing is written here (see `csv-import.ts`).
 */
import { currentFormats, formatNumber, readNumber, zonedInstant } from "@trameo/i18n";
import { utcMinute } from "./days.ts";
import { isDate, type KnownPropertyType, MAX_MULTI, MAX_TEXT_VALUE } from "./properties.ts";
import { EMAIL, FALSE, fold, type Person, TRUE, URL } from "./retype.ts";

export const CSV_ENCODINGS = [
  "utf-8",
  "utf-16le",
  "utf-16be",
  "windows-1252",
  "iso-8859-15",
  "macintosh",
] as const;
export type CsvEncoding = (typeof CSV_ENCODINGS)[number];

export const CSV_SEPARATORS = [",", ";", "\t", "|"] as const;
export type CsvSeparator = (typeof CSV_SEPARATORS)[number];

/** The types a column of a file can become. */
export const CSV_TYPES = [
  "text",
  "number",
  "checkbox",
  "date",
  "select",
  "multiSelect",
  "url",
  "email",
  "person",
] as const satisfies readonly KnownPropertyType[];
export type CsvType = (typeof CSV_TYPES)[number];

export const MAX_CSV_BYTES = 20 * 1024 * 1024;
export const MAX_CSV_ROWS = 5000;

export interface CsvColumn {
  /** Its name in the header, empty when it has none. */
  readonly name: string;
  readonly cells: readonly string[];
  /** The type its cells look like. */
  readonly type: CsvType;
}

export interface CsvTable {
  readonly columns: readonly CsvColumn[];
  readonly rows: number;
}

/** The encoding of a file: its mark, else UTF-8 when it reads as such. */
export function detectEncoding(bytes: Uint8Array): CsvEncoding {
  if (bytes[0] === 0xff && bytes[1] === 0xfe) return "utf-16le";
  if (bytes[0] === 0xfe && bytes[1] === 0xff) return "utf-16be";
  try {
    new TextDecoder("utf-8", { fatal: true }).decode(bytes);
    return "utf-8";
  } catch {
    return "windows-1252";
  }
}

/** Records of a CSV text (RFC 4180), at most `limit`. A quote only opens a cell at its start. */
export function parseCsv(text: string, separator: CsvSeparator, limit = Infinity): string[][] {
  const records: string[][] = [];
  let record: string[] = [];
  let at = 0;
  const end = text.length;
  while (at < end && records.length < limit) {
    let cell = "";
    if (text[at] === '"') {
      at += 1;
      for (;;) {
        const quote = text.indexOf('"', at);
        if (quote === -1) {
          cell += text.slice(at);
          at = end;
          break;
        }
        cell += text.slice(at, quote);
        at = quote + 1;
        if (text[at] !== '"') break;
        cell += '"';
        at += 1;
      }
    }
    const start = at;
    while (at < end && text[at] !== separator && text[at] !== "\n" && text[at] !== "\r") at += 1;
    record.push(cell + text.slice(start, at));
    if (text[at] === separator) {
      at += 1;
      // A separator that ends the file is followed by an empty cell.
      if (at < end) continue;
      record.push("");
    }
    if (text[at] === "\r" && text[at + 1] === "\n") at += 1;
    at += 1;
    records.push(record);
    record = [];
  }
  return records;
}

const blank = (record: readonly string[]) => record.every((cell) => cell.trim() === "");

/** The separator that cuts the first lines into the most even columns. */
export function detectSeparator(text: string): CsvSeparator {
  let best: CsvSeparator = ",";
  let score = 0;
  for (const separator of CSV_SEPARATORS) {
    const records = parseCsv(text, separator, 50).filter((record) => !blank(record));
    const width = records[0]?.length ?? 0;
    if (width < 2) continue;
    const even = records.filter((record) => record.length === width).length / records.length;
    // Evenness first: a comma inside texts cuts them unevenly.
    const value = even * 1000 + Math.min(width, 100);
    if (value > score) {
      best = separator;
      score = value;
    }
  }
  return best;
}

/** A spreadsheet shows a cell starting with these as a formula: exports put a `'` before. */
const NEUTRALIZED = /^'(?=[=+\-@\t\r])/;

/** The columns of a file, the first line being their names. */
export function readCsv(text: string, separator: CsvSeparator): CsvTable {
  const records = parseCsv(text, separator).filter((record) => !blank(record));
  const [header = [], ...rows] = records;
  const width = records.reduce((most, record) => Math.max(most, record.length), 0);
  const columns: CsvColumn[] = [];
  for (let n = 0; n < width; n++) {
    const clean = (cell: string | undefined) => (cell ?? "").trim().replace(NEUTRALIZED, "");
    const name = clean(header[n]);
    const cells = rows.map((row) => clean(row[n]));
    // Lines ending with a separator make a column without name nor value.
    if (name === "" && cells.every((cell) => cell === "")) continue;
    columns.push({ name, cells, type: guessType(cells) });
  }
  return { columns, rows: rows.length };
}

// --- Numbers and dates: written one way in a whole column ---------------------------------

type Reader<T> = (text: string) => T | null;

function grouped(thousands: string, decimal: string): Reader<number> {
  // `0.567` has no group: a number does not start with `0` thousands (#1208).
  const shape = new RegExp(
    `^[-+]?(?:\\d{1,3}|[1-9]\\d{0,2}(?:[${thousands}]\\d{3})+)(?:[${decimal}]\\d+)?$`,
  );
  return (text) => {
    if (!shape.test(text)) return null;
    const whole = text.replace(new RegExp(`[${thousands}]`, "g"), "").replace(decimal, ".");
    return Number(whole);
  };
}

function plain(decimal: string): Reader<number> {
  const shape = new RegExp(`^[-+]?\\d+(?:[${decimal}]\\d+)?(?:e[-+]?\\d+)?$`, "i");
  return (text) => (shape.test(text) ? Number(text.replace(decimal, ".")) : null);
}

const SPACES = " \u00a0\u202f\u2009";
const NUMBERS = [
  plain("."),
  plain(","),
  grouped(SPACES, ","),
  grouped(SPACES, "."),
  grouped("'’", "."),
  grouped(",", "."),
  grouped(".", ","),
];

/** The way of writing that reads the most cells; the first one, between equals. */
function best<T>(readers: readonly Reader<T>[], cells: readonly string[]): Reader<T> {
  let found = readers[0] as Reader<T>;
  let most = -1;
  for (const reader of readers) {
    const count = cells.reduce((n, cell) => n + (reader(cell) === null ? 0 : 1), 0);
    if (count > most) {
      found = reader;
      most = count;
    }
  }
  return found;
}

function numberReader(cells: readonly string[]): Reader<number> {
  const formats = currentFormats();
  // The person's own way comes first: `1,234` is a thousand or a decimal, as they write it.
  // `readNumber` gives no answer for `1.234` when their `.` separates thousands: a whole
  // column written so has one (#1170).
  const dotted = formatNumber(1234567, formats, { useGrouping: true }).at(1) === ".";
  const own = dotted ? [grouped(".", ",")] : [];
  const read = best<number>([(text) => readNumber(text, formats), ...own, ...NUMBERS], cells);
  return (text) => {
    const value = read(text);
    return value !== null && Number.isFinite(value) ? value : null;
  };
}

/** A code (leading zeros, or more digits than a number keeps) is a text, not a number. */
const CODE = /^[-+]?0\d|^\+|\d{16}/;

interface DateValue {
  start: string;
  end?: string;
}

const TIME = "(?:[T ,]+(\\d{1,2}):(\\d{2})(?::\\d{2}(?:[.,]\\d+)?)?\\s*(Z|[-+]\\d{2}:?\\d{2})?)?";
const YEAR_FIRST = new RegExp(`^(\\d{4})[-/.](\\d{1,2})[-/.](\\d{1,2})${TIME}$`);
const YEAR_LAST = new RegExp(`^(\\d{1,2})[-/.](\\d{1,2})[-/.](\\d{4})${TIME}$`);
const two = (text: string | undefined) => (text ?? "").padStart(2, "0");

function dateOf(
  [y, m, d]: readonly [string | undefined, string | undefined, string | undefined],
  [hour, minute, zone]: readonly (string | undefined)[],
): string | null {
  const day = `${y}-${two(m)}-${two(d)}`;
  if (!isDate(day)) return null;
  if (hour === undefined) return day;
  if (Number(hour) > 23 || Number(minute) > 59) return null;
  const offset =
    zone && zone !== "Z" && !zone.includes(":") ? `${zone.slice(0, 3)}:${zone.slice(3)}` : zone;
  // Without a zone, the time is that of the person, as shown (#1206).
  const time = `${day}T${two(hour)}:${minute}`;
  const at = new Date(
    offset ? `${time}:00${offset}` : (zonedInstant(time, currentFormats().timeZone) ?? Number.NaN),
  );
  const value = Number.isNaN(at.getTime()) ? null : utcMinute(at);
  return isDate(value) ? value : null;
}

function yearFirst(text: string): string | null {
  const found = YEAR_FIRST.exec(text);
  return found ? dateOf([found[1], found[2], found[3]], found.slice(4)) : null;
}

const dayFirst: Reader<string> = (text) => {
  const found = YEAR_LAST.exec(text);
  return found ? dateOf([found[3], found[2], found[1]], found.slice(4)) : null;
};

const monthFirst: Reader<string> = (text) => {
  const found = YEAR_LAST.exec(text);
  return found ? dateOf([found[3], found[1], found[2]], found.slice(4)) : null;
};

/** Dates of a column: a day, a day and a time, or a period (`start/end`, as in an export). */
function dateReader(cells: readonly string[]): Reader<DateValue> {
  const orders = [dayFirst, monthFirst];
  if (currentFormats().locale === "en-US") orders.reverse();
  const last = best(orders, cells);
  return (text) => {
    const start = yearFirst(text) ?? last(text);
    if (start !== null) return { start };
    const period = /^(\d{4}-[^/]+)\/(\d{4}-[^/]+)$/.exec(text);
    if (!period) return null;
    const [from, to] = [yearFirst(period[1] ?? ""), yearFirst(period[2] ?? "")];
    return from !== null && to !== null ? { start: from, end: to } : null;
  };
}

// --- Types --------------------------------------------------------------------------------

const MAX_CHOICES = 20;
const MAX_CHOICE_LENGTH = 50;
const NOT_WORDS = new Set(["x", "1", "0", "✓", ""]);

function parts(text: string): string[] {
  return text
    .split(",")
    .map((part) => part.trim())
    .filter(Boolean);
}

/** A few short values that come back often. */
function choices(values: readonly string[]): boolean {
  const distinct = new Set(values.map((value) => value.toLowerCase()));
  return (
    distinct.size <= MAX_CHOICES &&
    values.length >= distinct.size * 2 &&
    values.every((value) => value.length <= MAX_CHOICE_LENGTH && !value.includes("\n"))
  );
}

/** The type the cells of a column look like: every one must fit, empty ones aside. */
export function guessType(cells: readonly string[]): CsvType {
  const values = cells.filter((cell) => cell !== "");
  if (values.length === 0) return "text";
  const word = (value: string) => {
    const key = value.toLowerCase();
    return !NOT_WORDS.has(key) && (TRUE.has(key) || FALSE.has(key));
  };
  if (values.every(word)) return "checkbox";
  if (!values.some((value) => CODE.test(value))) {
    const read = numberReader(values);
    if (values.every((value) => read(value) !== null)) return "number";
  }
  const date = dateReader(values);
  if (values.every((value) => date(value) !== null)) return "date";
  if (values.every((value) => URL.test(value))) return "url";
  if (values.every((value) => EMAIL.test(value))) return "email";
  if (choices(values)) return "select";
  if (values.some((value) => parts(value).length > 1) && choices(values.flatMap(parts))) {
    return "multiSelect";
  }
  return "text";
}

/** A cell read for a type: a value, names (of choices), or nothing that fits. */
export type CsvValue =
  | { readonly value: unknown; readonly partial?: boolean }
  | { readonly names: readonly string[]; readonly partial?: boolean }
  | null;

/**
 * How the cells of a column become values of `type`. `titles` finds the page of a title, for
 * a relation; `people` are the members of the workspace.
 */
export function cellReader(
  type: KnownPropertyType,
  cells: readonly string[],
  people: readonly Person[] = [],
  titles: (title: string) => string | null = () => null,
): (text: string) => CsvValue {
  const values = cells.filter((cell) => cell !== "");
  const wrap =
    <T>(read: Reader<T>) =>
    (text: string) => {
      const value = read(text);
      return value === null ? null : { value };
    };
  const ids = (find: (name: string) => string | null) => (text: string) => {
    // A name may hold a comma.
    const whole = find(text);
    if (whole) return { value: [whole] };
    const names = parts(text);
    const found = [...new Set(names.map(find).filter((id): id is string => id !== null))];
    if (found.length === 0) return null;
    return { value: found.slice(0, MAX_MULTI), partial: found.length < names.length };
  };
  switch (type) {
    case "text":
      return (text) => ({ value: text, partial: text.length > MAX_TEXT_VALUE });
    case "number":
      return wrap(numberReader(values));
    case "date":
      return wrap(dateReader(values));
    case "checkbox":
      return (text) => {
        const key = text.toLowerCase();
        if (TRUE.has(key)) return { value: true };
        return FALSE.has(key) ? { value: false } : null;
      };
    case "url":
      return (text) => (URL.test(text) ? { value: text } : null);
    case "email":
      return (text) => (EMAIL.test(text) ? { value: text } : null);
    case "select":
      return (text) => ({ names: [text] });
    case "multiSelect":
      return (text) => {
        const names = parts(text);
        if (names.length === 0) return null;
        return { names: names.slice(0, MAX_MULTI), partial: names.length > MAX_MULTI };
      };
    case "person": {
      const byName = new Map(people.map((person) => [fold(person.name), person.id]));
      return ids((name) => byName.get(fold(name)) ?? null);
    }
    case "relation":
      return ids(titles);
    default:
      // Files, and the columns that are computed.
      return () => null;
  }
}
