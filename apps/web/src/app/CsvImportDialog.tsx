/**
 * Import of a CSV file (#100), into a new database or an existing one. The file is read and
 * written in the browser: nothing is sent to the server but the rows, as when they are typed.
 */
import { formatSize } from "@trameo/editor";
import { Button, Dialog } from "@trameo/ui";
import {
  CSV_ENCODINGS,
  CSV_SEPARATORS,
  CSV_TYPES,
  type CsvEncoding,
  type CsvSeparator,
  type CsvTable,
  type CsvTarget,
  cellReader,
  columnsFit,
  createDatabase,
  databaseRows,
  detectEncoding,
  detectSeparator,
  importCsv,
  isFillable,
  type KnownPropertyType,
  MAX_CSV_BYTES,
  MAX_CSV_ROWS,
  type PropertyRecord,
  proposeTargets,
  readCsv,
  readProperties,
  readTree,
  type TreeSnapshot,
} from "@trameo/workspace";
import { FileSpreadsheet, TriangleAlert, Upload } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import type * as Y from "yjs";
import { t } from "./i18n.ts";
import { navigateToPage } from "./navigation.ts";
import { formatNumber } from "./numbers.ts";
import { useMembers } from "./people.ts";
import { PROPERTY_TYPE_LABEL } from "./properties.tsx";
import { holdDocument } from "./sync.ts";
import { notify } from "./toasts.tsx";
import { useWorkspace } from "./workspace.tsx";

const ENCODING_LABEL: Record<CsvEncoding, string> = {
  "utf-8": "UTF-8",
  "utf-16le": "UTF-16 LE",
  "utf-16be": "UTF-16 BE",
  "windows-1252": "Windows-1252",
  "iso-8859-15": "ISO-8859-15",
  macintosh: "Mac OS Roman",
};

const SEPARATOR_LABEL: Record<CsvSeparator, () => string> = {
  ",": () => t("Comma"),
  ";": () => t("Semicolon"),
  "\t": () => t("Tab"),
  "|": () => t("Vertical bar"),
};

const FIELD =
  "h-8 min-w-0 rounded-md border border-border bg-bg px-1.5 text-fg outline-none focus:border-accent";

interface Source {
  readonly name: string;
  readonly bytes: Uint8Array;
  readonly encoding: CsvEncoding;
  readonly separator: CsvSeparator;
  readonly table: CsvTable;
}

/** The database rows go into; none: a new one. */
export interface CsvDestination {
  readonly id: string;
  readonly title: string;
  readonly doc: Y.Doc;
}

function read(
  name: string,
  bytes: Uint8Array,
  encoding: CsvEncoding,
  separator?: CsvSeparator,
): Source {
  const text = new TextDecoder(encoding).decode(bytes);
  const used = separator ?? detectSeparator(text);
  return { name, bytes, encoding, separator: used, table: readCsv(text, used) };
}

function encode(target: CsvTarget): string {
  if (target.to === "new") return `new:${target.type}`;
  return target.to === "column" ? `column:${target.id}` : target.to;
}

function decode(value: string): CsvTarget {
  const [to, rest = ""] = value.split(":");
  const type = CSV_TYPES.find((known) => known === rest);
  if (to === "new" && type) return { to, type };
  if (to === "column") return { to, id: rest };
  return { to: to === "title" ? "title" : "none" };
}

/** The page a title names, among those a column of relations can link; none when several do. */
function titleFinder(tree: TreeSnapshot) {
  const found = new Map<string | null, Map<string, string | null>>();
  return (property: PropertyRecord, title: string): string | null => {
    const source = property.relationTo ?? null;
    let titles = found.get(source);
    if (!titles) {
      titles = new Map();
      const pages = source
        ? databaseRows(tree, source)
        : [...tree.pages.values()].filter(
            (page) => page.kind === "page" && !page.isTemplate && !tree.isInTrash(page.id),
          );
      for (const page of pages) {
        const key = page.title.trim().toLowerCase();
        if (key !== "") titles.set(key, titles.has(key) ? null : page.id);
      }
      found.set(source, titles);
    }
    return titles.get(title.trim().toLowerCase()) ?? null;
  };
}

function rowCount(count: number): string {
  return t("{{count}} rows", { count });
}

export function CsvImportDialog({
  destination = null,
  onClose,
}: {
  destination?: CsvDestination | null;
  onClose: () => void;
}) {
  const { info, doc: shownRoot, tree } = useWorkspace();
  const { people } = useMembers();
  const input = useRef<HTMLInputElement>(null);
  const [source, setSource] = useState<Source | null>(null);
  const [targets, setTargets] = useState<readonly CsvTarget[]>([]);
  const [title, setTitle] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<number | null>(null);
  const database = destination?.doc ?? null;
  const existing = useMemo(() => (database ? readProperties(database).properties : []), [database]);
  const titles = useMemo(() => titleFinder(tree), [tree]);

  function show(next: Source) {
    setSource(next);
    setTargets(proposeTargets(next.table, existing));
    setError(null);
  }

  async function choose(file: File) {
    if (file.size > MAX_CSV_BYTES) {
      setError(t("This file is larger than {{size}}.", { size: formatSize(MAX_CSV_BYTES) }));
      return;
    }
    try {
      const bytes = new Uint8Array(await file.arrayBuffer());
      setTitle(file.name.replace(/\.[^.]+$/, ""));
      show(read(file.name, bytes, detectEncoding(bytes)));
    } catch {
      setError(t("This file could not be read."));
    }
  }

  function retarget(n: number, target: CsvTarget) {
    // The names and each column of the database take a single column of the file.
    const only = target.to === "title" || target.to === "column" ? encode(target) : null;
    setTargets(
      targets.map((other, at) => {
        if (at === n) return target;
        return only !== null && encode(other) === only ? { to: "none" } : other;
      }),
    );
  }

  const table = source?.table;
  const problem = !table
    ? null
    : table.rows === 0
      ? t("This file has no rows: its first line only names the columns.")
      : table.rows > MAX_CSV_ROWS
        ? t("This file has {{rows}}: an import takes {{max}} at most. Split it.", {
            rows: rowCount(table.rows),
            max: formatNumber(MAX_CSV_ROWS, "plain"),
          })
        : !columnsFit(targets, existing.length)
          ? t("Too many columns for a database: leave some out.")
          : null;

  async function run() {
    if (!info || !shownRoot || !table || problem) return;
    setDone(0);
    setError(null);
    const from = location.pathname;
    let id = destination?.id ?? null;
    // Both documents stay open until the end: the person may leave the page (#1153).
    const held: Awaited<ReturnType<typeof holdDocument>>[] = [];
    const hold = async (docId: string) => {
      const document = await holdDocument(docId, 0);
      held.push(document);
      return document.doc;
    };
    let root = shownRoot;
    try {
      const [workspaceDoc, rowsDoc] = await Promise.all([
        hold(info.root_doc_id),
        destination ? hold(destination.id) : null,
      ]);
      root = workspaceDoc;
      id ??= createDatabase(root, { title: title.trim() });
      const result = await importCsv(root, rowsDoc ?? (await hold(id)), id, table, targets, {
        people,
        titles,
        progress: async (count) => {
          setDone(count);
          // Lets the page draw, and the rows leave, between two batches.
          await new Promise((resolve) => window.setTimeout(resolve, 0));
        },
      });
      notify(
        result.lost > 0
          ? t("Import done: {{rows}}. Values left out or cut: {{lost}}.", {
              rows: rowCount(result.rows),
              lost: formatNumber(result.lost, "plain"),
            })
          : t("Import done: {{rows}}.", { rows: rowCount(result.rows) }),
      );
      onClose();
      if (location.pathname === from) navigateToPage(id);
    } catch {
      const written = id ? databaseRows(readTree(root), id).length : 0;
      const message =
        written > 0
          ? t("The import stopped before its end: check the rows of the database.")
          : t("The import failed.");
      setDone(null);
      setError(message);
      // The window may be gone with its page.
      if (location.pathname !== from) notify(message);
    } finally {
      for (const document of held) document.release();
    }
  }

  const running = done !== null;
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && !running && onClose()}
      title={t("Import a CSV file")}
      {...(destination ? { description: destination.title } : {})}
      className="w-[min(640px,calc(100vw-2rem))]"
    >
      <div className="flex min-h-0 flex-col gap-4">
        <input
          ref={input}
          type="file"
          accept=".csv,.tsv,.txt,text/csv"
          aria-label={t("CSV file")}
          className="hidden"
          onChange={(event) => {
            const file = event.target.files?.[0];
            event.target.value = "";
            if (file) void choose(file);
          }}
        />
        {!source && (
          <p className="text-fg-muted">
            {destination
              ? t(
                  "Each line of the file becomes a new row of this database. The first line names the columns. No existing row is changed.",
                )
              : t(
                  "Each line of the file becomes a row of a new database. The first line names the columns. Spreadsheets save their sheets as CSV.",
                )}
          </p>
        )}
        {source && table && (
          <>
            <p className="flex flex-wrap items-center gap-x-2 text-fg-muted">
              <FileSpreadsheet className="size-4" aria-hidden />
              <span className="font-medium break-all text-fg">{source.name}</span>
              <span>{rowCount(table.rows)}</span>
            </p>
            <div className="flex flex-wrap gap-3">
              {!destination && (
                <label className="flex min-w-48 flex-1 flex-col gap-1 text-fg-muted">
                  {t("Name of the database")}
                  <input
                    className={FIELD}
                    value={title}
                    disabled={running}
                    onChange={(event) => setTitle(event.target.value)}
                  />
                </label>
              )}
              <label className="flex flex-col gap-1 text-fg-muted">
                {t("Separator")}
                <select
                  className={FIELD}
                  value={source.separator}
                  disabled={running}
                  onChange={(event) =>
                    show(
                      read(
                        source.name,
                        source.bytes,
                        source.encoding,
                        event.target.value as CsvSeparator,
                      ),
                    )
                  }
                >
                  {CSV_SEPARATORS.map((separator) => (
                    <option key={separator} value={separator}>
                      {SEPARATOR_LABEL[separator]()}
                    </option>
                  ))}
                </select>
              </label>
              <label className="flex flex-col gap-1 text-fg-muted">
                {t("Encoding")}
                <select
                  className={FIELD}
                  value={source.encoding}
                  disabled={running}
                  onChange={(event) =>
                    show(
                      read(
                        source.name,
                        source.bytes,
                        event.target.value as CsvEncoding,
                        source.separator,
                      ),
                    )
                  }
                >
                  {CSV_ENCODINGS.map((encoding) => (
                    <option key={encoding} value={encoding}>
                      {ENCODING_LABEL[encoding]}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <ul
              className="max-h-[45vh] divide-y divide-border overflow-y-auto rounded-md border border-border"
              aria-label={t("Columns of the file")}
            >
              {table.columns.map((column, n) => (
                <ColumnRow
                  // biome-ignore lint/suspicious/noArrayIndexKey: a column is its place in the file.
                  key={n}
                  name={column.name || t("Column {{n}}", { n: n + 1 })}
                  cells={column.cells}
                  target={targets[n] ?? { to: "none" }}
                  existing={existing}
                  people={people}
                  titles={titles}
                  disabled={running}
                  onChange={(target) => retarget(n, target)}
                />
              ))}
            </ul>
          </>
        )}
        {(error ?? problem) && (
          <p role="alert" className="text-danger">
            {error ?? problem}
          </p>
        )}
        <div className="flex flex-wrap items-center justify-end gap-2">
          {running && table && (
            <p className="mr-auto text-fg-muted" aria-live="polite">
              {t("Importing… {{percent}} %", { percent: Math.round((done / table.rows) * 100) })}
            </p>
          )}
          <Button
            variant={source ? "ghost" : "primary"}
            disabled={running}
            onClick={() => input.current?.click()}
          >
            <Upload className="size-3.5" />
            {source ? t("Choose another file…") : t("Choose a file…")}
          </Button>
          {source && (
            <Button
              variant="primary"
              disabled={running || problem !== null || !info || !shownRoot}
              onClick={() => void run()}
            >
              {t("Import")}
            </Button>
          )}
        </div>
      </div>
    </Dialog>
  );
}

/** One column of the file: a few of its values, where it goes, and what would not fit there. */
function ColumnRow({
  name,
  cells,
  target,
  existing,
  people,
  titles,
  disabled,
  onChange,
}: {
  name: string;
  cells: readonly string[];
  target: CsvTarget;
  existing: readonly PropertyRecord[];
  people: Parameters<typeof cellReader>[2];
  titles: (property: PropertyRecord, title: string) => string | null;
  disabled: boolean;
  onChange: (target: CsvTarget) => void;
}) {
  const samples = useMemo(
    () => [...new Set(cells.filter(Boolean).slice(0, 50))].slice(0, 3),
    [cells],
  );
  const lost = useMemo(() => {
    const property = target.to === "column" ? existing.find((p) => p.id === target.id) : undefined;
    const type = target.to === "new" ? target.type : property?.type;
    if (!type) return 0;
    const read = cellReader(type as KnownPropertyType, cells, people, (title) =>
      property ? titles(property, title) : null,
    );
    return cells.filter((cell) => {
      if (cell === "") return false;
      const value = read(cell);
      return value === null || value.partial === true;
    }).length;
  }, [cells, target, existing, people, titles]);
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2">
      <div className="min-w-40 flex-1">
        <p className="font-medium break-words">{name}</p>
        <p className="truncate text-[12px] text-fg-faint">{samples.join(" · ") || t("Empty")}</p>
      </div>
      <select
        aria-label={t("Destination of “{{name}}”", { name })}
        className={`${FIELD} w-52`}
        value={encode(target)}
        disabled={disabled}
        onChange={(event) => onChange(decode(event.target.value))}
      >
        <option value="none">{t("Do not import")}</option>
        <option value="title">{t("Name of the row")}</option>
        {existing.some(isFillable) && (
          <optgroup label={t("Columns of the database")}>
            {existing.filter(isFillable).map((property) => (
              <option key={property.id} value={`column:${property.id}`}>
                {property.name}
              </option>
            ))}
          </optgroup>
        )}
        <optgroup label={t("New column")}>
          {CSV_TYPES.map((type) => (
            <option key={type} value={`new:${type}`}>
              {PROPERTY_TYPE_LABEL[type]}
            </option>
          ))}
        </optgroup>
      </select>
      {lost > 0 && (
        <p className="flex w-full items-center gap-1 text-[12px] text-danger">
          <TriangleAlert className="size-3.5 shrink-0" aria-hidden />
          {t("Values that do not fit and will be left out or cut: {{lost}}", {
            lost: formatNumber(lost, "plain"),
          })}
        </p>
      )}
    </li>
  );
}
