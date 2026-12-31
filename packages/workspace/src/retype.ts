/**
 * Changing the type of a property (ADR 0017, slice 4). Every value is converted when it
 * can be (a number written as text, an option name, a date…); a value that cannot is
 * emptied, and the page keeps the property (`null`). `planRetype` counts both before the
 * user confirms; `retype` applies. Works on the root document and on a database document.
 * Person values (#23) convert through names: `people` gives the members of the workspace.
 * Relation values (#318) convert through the pages' titles (`titles`).
 */
import { currentFormats, readNumber } from "@trameo/i18n";
import * as Y from "yjs";
import { t } from "./i18n.ts";
import {
  addOption,
  cleanPropertyName,
  type FileValue,
  isComputedType,
  isDate,
  type KnownPropertyType,
  MAX_OPTIONS,
  MAX_TEXT_VALUE,
  normalizeValue,
  PROP_PREFIX,
  type PropertyRecord,
  type PropertyValue,
  propertiesOf,
  readProperties,
} from "./properties.ts";
import { pagesOf } from "./schema.ts";

export interface RetypePlan {
  /** Pages whose value converts. */
  readonly converted: number;
  /** Pages carrying the property empty (they stay so). */
  readonly empty: number;
  /** Pages whose value cannot convert: emptied. */
  readonly lost: number;
  /** Values only partly kept (several choices into a single one). */
  readonly partial: number;
}

export const TRUE = new Set(["oui", "vrai", "true", "yes", "x", "1", "✓"]);
export const FALSE = new Set(["non", "faux", "false", "no", "0", ""]);
export const URL = /^https?:\/\/\S+$/;
// No dot inside a part of the domain: a long text is read once.
export const EMAIL = /^[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+$/;
const FR_DATE = /^(\d{1,2})[./](\d{1,2})[./](\d{4})$/;

/** A member of the workspace, for person values. */
export interface Person {
  readonly id: string;
  readonly name: string;
}

/** A name to compare: accents and case ignored. */
export function fold(text: string): string {
  return text
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase()
    .trim();
}

function isSelect(type: string): boolean {
  return type === "select" || type === "multiSelect";
}

/** A value as text: option names, `start/end` for a period, "Oui"/"Non", people's names. */
export function valueText(
  property: PropertyRecord,
  value: PropertyValue,
  people: readonly Person[] = [],
  titles: (id: string) => string = () => "",
): string {
  const name = (id: string) => property.options.find((o) => o.id === id)?.name ?? "";
  switch (property.type) {
    case "checkbox":
      return value === true ? t("Yes") : t("No");
    case "date": {
      const range = value as { start: string; end?: string };
      return range.end ? `${range.start}/${range.end}` : range.start;
    }
    case "select":
      return name(value as string);
    case "multiSelect":
      return (value as readonly string[]).map(name).filter(Boolean).join(", ");
    case "person":
      return (value as readonly string[])
        .map((id) => people.find((p) => p.id === id)?.name ?? "")
        .filter(Boolean)
        .join(", ");
    case "relation":
      return (value as readonly string[])
        .map((id) => titles(id))
        .filter(Boolean)
        .join(", ");
    case "files":
      return (value as readonly FileValue[]).map((f) => f.name).join(", ");
    default:
      return String(value);
  }
}

/** A date written as text; none for a day that does not exist, such as 31/02 (#967). */
function parseDate(text: string): { start: string } | undefined {
  if (isDate(text)) return { start: text };
  const fr = FR_DATE.exec(text);
  if (!fr) return undefined;
  const [, d, m, y] = fr;
  const start = `${y}-${(m ?? "").padStart(2, "0")}-${(d ?? "").padStart(2, "0")}`;
  return isDate(start) ? { start } : undefined;
}

type Converted =
  | { kind: "value"; value: unknown; partial?: boolean }
  | { kind: "names"; names: string[]; partial?: boolean }
  | { kind: "lost" };

/** Conversion of one valid value to the new type (option names resolved on write). */
function convert(
  from: PropertyRecord,
  value: PropertyValue,
  to: KnownPropertyType,
  people: readonly Person[],
  titles: (id: string) => string,
): Converted {
  if (from.type === "select" && to === "multiSelect") return { kind: "value", value: [value] };
  if (from.type === "multiSelect" && to === "select") {
    const ids = value as readonly string[];
    return { kind: "value", value: ids[0], partial: ids.length > 1 };
  }
  if (from.type === "number" && to === "checkbox") return { kind: "value", value: value !== 0 };
  if (from.type === "checkbox" && to === "number") return { kind: "value", value: value ? 1 : 0 };
  const text = valueText(from, value, people, titles).trim();
  switch (to) {
    case "text":
      // Nothing left to write (an account that left, a deleted choice): emptied.
      return text === ""
        ? { kind: "lost" }
        : { kind: "value", value: text.slice(0, MAX_TEXT_VALUE) };
    case "url":
      return URL.test(text) ? { kind: "value", value: text } : { kind: "lost" };
    case "email":
      return EMAIL.test(text) ? { kind: "value", value: text } : { kind: "lost" };
    case "number": {
      const n = readNumber(text, currentFormats());
      return n === null ? { kind: "lost" } : { kind: "value", value: n };
    }
    case "checkbox": {
      const key = text.toLowerCase();
      if (TRUE.has(key)) return { kind: "value", value: true };
      return FALSE.has(key) ? { kind: "value", value: false } : { kind: "lost" };
    }
    case "date": {
      const date = from.type === "date" ? value : parseDate(text);
      return date ? { kind: "value", value: date } : { kind: "lost" };
    }
    case "select": {
      const names = text
        .split(",")
        .map((n) => n.trim())
        .filter(Boolean);
      return names.length > 0
        ? { kind: "names", names: names.slice(0, 1), partial: names.length > 1 }
        : { kind: "lost" };
    }
    case "multiSelect": {
      const names = text
        .split(",")
        .map((n) => n.trim())
        .filter(Boolean);
      return names.length > 0 ? { kind: "names", names } : { kind: "lost" };
    }
    case "files":
    case "relation":
      // Nothing becomes a file (#24) nor a relation (#318).
      return { kind: "lost" };
    case "person": {
      // Names matched to members (accents and case ignored); others are dropped.
      const names = text
        .split(",")
        .map((n) => fold(n))
        .filter(Boolean);
      const ids = [
        ...new Set(
          names
            .map((n) => people.find((p) => fold(p.name) === n)?.id)
            .filter((id): id is string => id !== undefined),
        ),
      ];
      if (ids.length === 0) return { kind: "lost" };
      return { kind: "value", value: ids, partial: ids.length < new Set(names).size };
    }
    default:
      // Computed types store no value (refused before).
      return { kind: "lost" };
  }
}

/** Titles of the pages of a document, for relation values: by default, a database
 * document's rows have none here, and the caller gives the root document's. */
function pageTitles(doc: Y.Doc): (id: string) => string {
  return (id) => {
    const entry = pagesOf(doc).get(id);
    const title = entry instanceof Y.Map ? entry.get("title") : undefined;
    return title instanceof Y.Text ? title.toString().trim() : "";
  };
}

function entries(doc: Y.Doc, id: string): [Y.Map<unknown>, unknown][] {
  const key = PROP_PREFIX + id;
  const out: [Y.Map<unknown>, unknown][] = [];
  pagesOf(doc).forEach((entry) => {
    if (entry instanceof Y.Map && entry.has(key)) out.push([entry, entry.get(key)]);
  });
  return out;
}

/** Each value converted, null when empty. The names past the most choices a property may
 * have are left out here (#1169): writing them would fail halfway. */
function conversions(
  doc: Y.Doc,
  id: string,
  to: KnownPropertyType,
  people: readonly Person[],
  titles: (id: string) => string,
): { from: PropertyRecord; values: [Y.Map<unknown>, Converted | null][] } {
  const from = readProperties(doc).get(id);
  if (!from) throw new Error(`unknown property: ${id}`);
  if (isComputedType(from.type) || isComputedType(to)) {
    throw new Error(`a computed property is never retyped: ${id}`);
  }
  const choices = new Set(from.options.map((option) => option.name.toLowerCase()));
  const fits = (name: string) => {
    const key = cleanPropertyName(name).toLowerCase();
    if (key === "") return false;
    if (choices.size < MAX_OPTIONS) choices.add(key);
    return choices.has(key);
  };
  const values = entries(doc, id).map(([entry, raw]): [Y.Map<unknown>, Converted | null] => {
    const value = normalizeValue(from, raw);
    if (value === undefined) return [entry, null];
    const result = convert(from, value, to, people, titles);
    if (result.kind !== "names") return [entry, result];
    const names = result.names.filter(fits);
    if (names.length === 0) return [entry, { kind: "lost" }];
    return [
      entry,
      { ...result, names, partial: result.partial || names.length < result.names.length },
    ];
  });
  return { from, values };
}

function count(values: readonly [unknown, Converted | null][]): RetypePlan {
  let converted = 0;
  let empty = 0;
  let lost = 0;
  let partial = 0;
  for (const [, result] of values) {
    if (result === null) empty += 1;
    else if (result.kind === "lost") lost += 1;
    else {
      converted += 1;
      if (result.partial) partial += 1;
    }
  }
  return { converted, empty, lost, partial };
}

/** What a type change would do to the values. */
export function planRetype(
  doc: Y.Doc,
  id: string,
  to: KnownPropertyType,
  people: readonly Person[] = [],
  titles: (id: string) => string = pageTitles(doc),
): RetypePlan {
  return count(conversions(doc, id, to, people, titles).values);
}

/** Changes the type of a property and converts its values (see `planRetype`). */
export function retype(
  doc: Y.Doc,
  id: string,
  to: KnownPropertyType,
  people: readonly Person[] = [],
  titles: (id: string) => string = pageTitles(doc),
): RetypePlan {
  const { from, values } = conversions(doc, id, to, people, titles);
  if (from.type === to) return { converted: 0, empty: 0, lost: 0, partial: 0 };
  const key = PROP_PREFIX + id;
  doc.transact(() => {
    const definition = propertiesOf(doc).get(id);
    if (!definition) return;
    definition.set("type", to);
    if (to !== "number") definition.delete("numberFormat");
    if (to !== "person" && to !== "relation") definition.delete("single");
    if (to !== "relation") {
      definition.delete("relationTo");
      definition.delete("relationFilters");
    }
    if (!isSelect(to)) definition.delete("options");
    else if (!(definition.get("options") instanceof Y.Map)) definition.set("options", new Y.Map());
    for (const [entry, result] of values) {
      if (result === null || result.kind === "lost") {
        entry.set(key, null);
      } else if (result.kind === "names") {
        const ids = result.names.map((name) => addOption(doc, id, name));
        entry.set(key, to === "select" ? (ids[0] ?? null) : ids);
      } else {
        const value = result.value;
        entry.set(key, Array.isArray(value) ? [...value] : (value as never));
      }
    }
  });
  return count(values);
}
