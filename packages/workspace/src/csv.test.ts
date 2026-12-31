import { DEFAULT_FORMATS, setFormats } from "@trameo/i18n";
import { afterEach, describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  cellReader,
  detectEncoding,
  detectSeparator,
  guessType,
  parseCsv,
  readCsv,
} from "./csv.ts";
import { type CsvTarget, importCsv, proposeTargets } from "./csv-import.ts";
import { createColumn, createDatabase, createRow, databaseRows } from "./database.ts";
import { MAX_PROPERTIES, rawValues, readProperties, setSingle } from "./properties.ts";
import { pagesOf } from "./schema.ts";
import { readTree } from "./tree.ts";

afterEach(() => setFormats(DEFAULT_FORMATS));
const FRENCH = { ...DEFAULT_FORMATS, locale: "fr-FR" as const };

describe("reading a CSV", () => {
  it("cuts quoted cells, their quotes, separators and lines", () => {
    expect(parseCsv('a,"b ""x"", c\nd",\r\n1,2,3', ",")).toEqual([
      ["a", 'b "x", c\nd', ""],
      ["1", "2", "3"],
    ]);
    expect(parseCsv('a,"open', ",")).toEqual([["a", "open"]]);
    expect(parseCsv("a,", ",")).toEqual([["a", ""]]);
    expect(parseCsv("", ",")).toEqual([]);
  });

  it.each([
    ["Nom;Prix\nCafé;1,50\nThé;2,00", ";"],
    ["a,b,c\n1,2;3,4", ","],
    ["a\tb\nHello, you\t2", "\t"],
    ["a|b\n1|2", "|"],
    ["alone\n1", ","],
  ])("finds the separator of %j", (text, separator) => {
    expect(detectSeparator(text)).toBe(separator);
  });

  it("finds the encoding", () => {
    const bytes = (...values: number[]) => new Uint8Array(values);
    expect(detectEncoding(new TextEncoder().encode("é"))).toBe("utf-8");
    expect(detectEncoding(bytes(0x63, 0x61, 0x66, 0xe9))).toBe("windows-1252");
    expect(detectEncoding(bytes(0xff, 0xfe, 0x61, 0))).toBe("utf-16le");
    expect(detectEncoding(bytes(0xfe, 0xff, 0, 0x61))).toBe("utf-16be");
  });

  it("drops empty lines and columns, fills short lines, undoes the `'` of an export", () => {
    const table = readCsv("Name,B,\n\n'=1+1,'-x,\n'quoted,\n", ",");
    expect(table.rows).toBe(2);
    expect(table.columns.map((c) => [c.name, ...c.cells])).toEqual([
      ["Name", "=1+1", "'quoted"],
      ["B", "-x", ""],
    ]);
  });
});

describe("types of the columns", () => {
  it.each([
    ["number", ["1", "-2.5", "", "1e3"]],
    ["number", ["1 234,5", "12"]],
    ["number", ["1.234,50", "7,00"]],
    ["text", ["01200", "75001"]],
    ["text", ["+41791234567"]],
    ["text", ["1234567890123456789"]],
    ["checkbox", ["Yes", "no"]],
    ["checkbox", ["Oui", "Non"]],
    ["date", ["2026-05-10", "2026-05-11T10:30:00Z", "2026-05-10/2026-05-12"]],
    ["date", ["31.12.2026", "01.02.2026 08:15"]],
    ["text", ["31.02.2026"]],
    ["url", ["https://example.org/a"]],
    ["email", ["a@example.org", "a.b@mail.example.co.uk"]],
    ["text", ["a@example", "a@example..org", "b@example.org."]],
    ["select", ["To do", "Done", "To do", "Done"]],
    ["multiSelect", ["red, blue", "blue", "red"]],
    ["text", ["one", "two", "three"]],
    ["text", []],
  ])("reads %s in %j", (type, cells) => {
    expect(guessType(cells)).toBe(type);
  });

  it("reads a long text that is almost an address at once", () => {
    const start = performance.now();
    expect(guessType([`!@!.${"!.".repeat(100_000)}@`])).toBe("text");
    expect(performance.now() - start).toBeLessThan(2000);
  });

  const values = (type: Parameters<typeof cellReader>[0], cells: string[]) => {
    const read = cellReader(type, cells);
    return cells.map((cell) => {
      const found = read(cell);
      return found && "value" in found ? found.value : null;
    });
  };

  it("reads a whole column the same way", () => {
    // The day comes first as soon as one date can only be read so.
    setFormats(DEFAULT_FORMATS);
    expect(values("date", ["03/04/2026"])).toEqual([{ start: "2026-03-04" }]);
    expect(values("date", ["03/04/2026", "25/04/2026"])).toEqual([
      { start: "2026-04-03" },
      { start: "2026-04-25" },
    ]);
    expect(values("number", ["1,234"])).toEqual([1234]);
    setFormats(FRENCH);
    expect(values("date", ["03/04/2026"])).toEqual([{ start: "2026-04-03" }]);
    expect(values("number", ["1,234"])).toEqual([1.234]);
    expect(values("number", ["1,234.50", "12"])).toEqual([1234.5, 12]);
  });

  it("reads thousands written with a dot by who writes them so (#1170)", () => {
    const cells = ["1.234", "950", "12.500"];
    expect(values("number", cells)).toEqual([1.234, 950, 12.5]);
    setFormats({ ...FRENCH, numberStyle: "1.234,5" });
    expect(values("number", cells)).toEqual([1234, 950, 12500]);
    expect(values("number", ["1.234", "950,5"])).toEqual([1234, 950.5]);
    expect(values("number", ["0.567", "0.125"])).toEqual([0.567, 0.125]);
    expect(values("number", ["0.567", "12.500"])).toEqual([0.567, 12.5]);
    setFormats(DEFAULT_FORMATS);
    expect(values("number", ["0,567", "0,125"])).toEqual([0.567, 0.125]);
    setFormats({ ...FRENCH, numberStyle: "1.234,5" });
    // Here a dot can only write decimals.
    expect(values("number", ["1.234", "950.5"])).toEqual([1.234, 950.5]);
  });

  it("reads a time without a zone in the one of the person (#1206)", () => {
    setFormats({ ...DEFAULT_FORMATS, timeZone: "Asia/Tokyo" });
    expect(values("date", ["2026-05-10 08:30"])).toEqual([{ start: "2026-05-09T23:30Z" }]);
  });

  it("reads the time of a zone", () => {
    expect(values("date", ["2026-05-10 14:30:00+02:00", "2026-05-10T14:30:00+0200"])).toEqual([
      { start: "2026-05-10T12:30Z" },
      { start: "2026-05-10T12:30Z" },
    ]);
  });
});

function workspace() {
  const root = new Y.Doc();
  const db = new Y.Doc();
  return { root, db, id: createDatabase(root) };
}

function content({ root, db, id }: ReturnType<typeof workspace>) {
  const properties = readProperties(db);
  return databaseRows(readTree(root), id).map((row) => {
    const values: Record<string, unknown> = { title: row.title };
    for (const [key, value] of Object.entries(
      rawValues(pagesOf(db).get(row.id) as Y.Map<unknown>),
    )) {
      const property = properties.get(key);
      const name = (v: unknown) => property?.options.find((o) => o.id === v)?.name ?? v;
      values[property?.name ?? key] = Array.isArray(value) ? value.map(name) : name(value);
    }
    return values;
  });
}

describe("importing", () => {
  const FILE =
    'Ref,Titre,Statut,Tags,Prix,Prix\n1,Café,À faire,"a, b",3,x\n2,Thé,fait,b,4,y\n3,Eau,à faire,a,,\n4,Lait,Fait,a,5,';

  it("creates a database: columns of the header, one row per line, in order", async () => {
    const made = workspace();
    const table = readCsv(FILE, ",");
    const targets = proposeTargets(table);
    expect(targets[1]).toEqual({ to: "title" });
    const result = await importCsv(made.root, made.db, made.id, table, targets);
    expect(result).toEqual({ rows: 4, lost: 0 });
    expect(content(made)).toEqual([
      { title: "Café", Ref: 1, Statut: "À faire", Tags: ["a", "b"], Prix: 3, "Prix (2)": "x" },
      { title: "Thé", Ref: 2, Statut: "fait", Tags: ["b"], Prix: 4, "Prix (2)": "y" },
      { title: "Eau", Ref: 3, Statut: "À faire", Tags: ["a"] },
      { title: "Lait", Ref: 4, Statut: "fait", Tags: ["a"], Prix: 5 },
    ]);
  });

  it("adds to a database: its columns by name, its choices kept, what does not fit counted", async () => {
    const made = workspace();
    const { root, db, id } = made;
    createRow(root, db, id, { title: "Before" });
    const state = createColumn(db, "statut", "select");
    const price = createColumn(db, "Prix", "number");
    createColumn(db, "Ref", "formula");
    const who = createColumn(db, "Qui", "person");
    const link = createColumn(db, "Lien", "relation");
    setSingle(db, link, true);
    const table = readCsv(
      'Nom,Statut,Prix,Ref,Qui,Lien\nA,x,beaucoup,1,"ana, Zoé","P, 1"\nB,X,2,2,Bob,"Q, R"',
      ",",
    );
    const targets = proposeTargets(table, readProperties(db).properties);
    expect(targets).toEqual([
      { to: "title" },
      { to: "column", id: state },
      { to: "column", id: price },
      { to: "new", type: "number" },
      { to: "column", id: who },
      { to: "column", id: link },
    ]);
    const [ana, page, other] = [1, 2, 3].map((n) => `11111111-1111-4111-8111-11111111111${n}`);
    const pages: Record<string, string | undefined> = { "P, 1": page, Q: page, R: other };
    const skipped = targets.map((t): CsvTarget => (t.to === "new" ? { to: "none" } : t));
    const result = await importCsv(root, db, id, table, skipped, {
      people: [{ id: ana ?? "", name: "Ana" }],
      titles: (_, title) => pages[title] ?? null,
    });
    expect(content(made)).toEqual([
      { title: "Before" },
      { title: "A", statut: "x", Qui: [ana], Lien: [page] },
      { title: "B", statut: "x", Prix: 2, Lien: [page] },
    ]);
    // The price in words, a person of two, a person, a page of two.
    expect(result).toEqual({ rows: 2, lost: 4 });
  });

  it("refuses more columns than a database holds, before writing", async () => {
    const { root, db, id } = workspace();
    const names = Array.from({ length: MAX_PROPERTIES + 2 }, (_, n) => `c${n}`);
    const table = readCsv(`${names.join()}\n${names.join()}`, ",");
    await expect(importCsv(root, db, id, table, proposeTargets(table))).rejects.toThrow("too many");
    expect(readProperties(db).properties).toEqual([]);
  });

  it("imports thousands of rows in a moment, batch by batch", async () => {
    const made = workspace();
    const lines = Array.from({ length: 5000 }, (_, n) => `Row ${n},${n},c${n % 9},2026-05-10`);
    const table = readCsv(`Name,N,Choice,Day\n${lines.join("\n")}`, ",");
    const done: number[] = [];
    await importCsv(made.root, made.db, made.id, table, proposeTargets(table), {
      progress: (n) => void done.push(n),
    });
    expect(done).toHaveLength(20);
    const rows = databaseRows(readTree(made.root), made.id);
    expect(rows).toHaveLength(5000);
    expect(rows[4999]?.title).toBe("Row 4999");
  });
});
