/**
 * A database as a table (#17, slice 1): a title column and the property columns of the
 * database document, cells edited in place, rows opened as pages.
 */
import { IconGlyph } from "@trameo/editor";
import { Button, cn, Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from "@trameo/ui";
import {
  createColumn,
  createRow,
  databaseRows,
  ensureRow,
  type PageRecord,
  type PropertySnapshot,
  pagesOf,
  purgePage,
  rawValues,
  replaceText,
  restorePage,
  setIcon,
  setPropertyValue,
  titleText,
  trashPage,
} from "@trameo/workspace";
import { FileText, Maximize2, MoreHorizontal, Plus, Table2, Trash2 } from "lucide-react";
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import * as Y from "yjs";
import { useInstance } from "./api.ts";
import { useFileHost } from "./files.ts";
import { Header } from "./Header.tsx";
import { navigateToPage } from "./navigation.ts";
import { AddCoverButton, CoverBanner } from "./PageCover.tsx";
import { IconHeader } from "./PageIcon.tsx";
import { AddProperty, PropertyName, ValueEditor } from "./properties.tsx";
import { useDocument } from "./sync.ts";
import { TitleInput } from "./TitleInput.tsx";
import { TrashBanner } from "./TrashBanner.tsx";
import { consumeTitleFocus } from "./ui-state.ts";
import { pageLabel, useProperties, useWorkspace } from "./workspace.tsx";

type RowValues = ReadonlyMap<string, Readonly<Record<string, unknown>>>;
const NO_ROWS: RowValues = new Map();

/** Row values of a database document, updated as they change. */
export function useRowValues(db: Y.Doc | null): RowValues {
  const store = useMemo(() => {
    const read = (): RowValues => {
      if (!db) return NO_ROWS;
      const values = new Map<string, Record<string, unknown>>();
      pagesOf(db).forEach((entry, id) => {
        if (entry instanceof Y.Map) values.set(id, rawValues(entry));
      });
      return values;
    };
    let snapshot = read();
    return {
      subscribe(onChange: () => void) {
        if (!db) return () => {};
        const rows = pagesOf(db);
        const refresh = () => {
          snapshot = read();
          onChange();
        };
        rows.observeDeep(refresh);
        refresh();
        return () => rows.unobserveDeep(refresh);
      },
      get: () => snapshot,
    };
  }, [db]);
  return useSyncExternalStore(store.subscribe, store.get);
}

/** Title of a row, edited in its cell (each keystroke is a minimal change of the Y.Text). */
function RowTitle({
  root,
  row,
  editable,
  autoFocus,
  onEnter,
}: {
  root: Y.Doc;
  row: PageRecord;
  editable: boolean;
  autoFocus: boolean;
  onEnter: () => void;
}) {
  const [value, setValue] = useState(row.title);
  const focused = useRef(false);
  useEffect(() => {
    if (!focused.current) setValue(row.title);
  }, [row.title]);
  if (!editable) {
    return (
      <span className={cn("truncate px-1.5", !row.title.trim() && "text-fg-faint")}>
        {pageLabel(row.title)}
      </span>
    );
  }
  return (
    <input
      // biome-ignore lint/a11y/noAutofocus: a new row is named right away
      autoFocus={autoFocus}
      aria-label="Nom de la ligne"
      value={value}
      placeholder="Sans titre"
      onFocus={() => {
        focused.current = true;
      }}
      onBlur={() => {
        focused.current = false;
      }}
      onChange={(event) => {
        setValue(event.target.value);
        const text = titleText(root, row.id);
        if (text) replaceText(text, event.target.value);
      }}
      onKeyDown={(event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          onEnter();
        }
      }}
      className="h-7 w-full min-w-0 rounded-md border border-transparent bg-transparent px-1.5 font-medium outline-none placeholder:font-normal placeholder:text-fg-faint hover:bg-bg-hover focus:border-accent focus:bg-bg"
    />
  );
}

function DatabaseTable({
  root,
  db,
  databaseId,
  rows,
  columns,
  values,
  editable,
}: {
  root: Y.Doc;
  db: Y.Doc;
  databaseId: string;
  rows: readonly PageRecord[];
  columns: PropertySnapshot;
  values: RowValues;
  editable: boolean;
}) {
  const [focusRow, setFocusRow] = useState<string | null>(null);
  const addRow = () => setFocusRow(createRow(root, db, databaseId));
  const shown = useMemo(() => new Set(columns.properties.map((p) => p.id)), [columns]);

  return (
    <div className="overflow-x-auto pb-2">
      <table className="w-max min-w-full border-collapse text-[13px]" aria-label="Lignes">
        <thead>
          <tr className="border-b border-border text-left text-fg-muted">
            <th scope="col" className="w-[280px] min-w-[200px] px-1 py-1 font-normal">
              <span className="flex h-7 items-center gap-1.5 px-1.5">
                <FileText className="size-3.5 text-fg-faint" />
                Nom
              </span>
            </th>
            {columns.properties.map((property) => (
              <th
                key={property.id}
                scope="col"
                data-column={property.name}
                className="w-[200px] min-w-[160px] border-l border-border px-1 py-1 font-normal"
              >
                <PropertyName doc={db} property={property} editable={editable} onHide={() => {}} />
              </th>
            ))}
            {editable && (
              <th
                scope="col"
                className="min-w-[170px] border-l border-border px-1 py-1 font-normal whitespace-nowrap"
              >
                <AddProperty
                  doc={db}
                  properties={columns}
                  shown={shown}
                  onAdd={() => {}}
                  label="Ajouter une colonne"
                  create={createColumn}
                />
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const rowValues = columns.values(values.get(row.id) ?? {});
            return (
              <tr
                key={row.id}
                data-row={pageLabel(row.title)}
                className="group/row border-b border-border hover:bg-bg-subtle"
              >
                <td className="px-1 py-0.5">
                  <div className="flex items-center gap-1">
                    {row.icon && (
                      <span className="shrink-0 pl-1 text-[15px] leading-none">
                        <IconGlyph icon={row.icon} size={15} />
                      </span>
                    )}
                    <RowTitle
                      root={root}
                      row={row}
                      editable={editable}
                      autoFocus={focusRow === row.id}
                      onEnter={addRow}
                    />
                    <button
                      type="button"
                      aria-label={`Ouvrir ${pageLabel(row.title)}`}
                      title="Ouvrir en page"
                      onClick={() => navigateToPage(row.id)}
                      className="flex h-6 shrink-0 items-center gap-1 rounded border border-border bg-bg px-1.5 text-[11px] font-medium text-fg-muted opacity-0 transition-opacity group-hover/row:opacity-100 focus-visible:opacity-100 hover:text-fg [@media(hover:none)]:opacity-100"
                    >
                      <Maximize2 className="size-3" />
                      Ouvrir
                    </button>
                    {editable && (
                      <button
                        type="button"
                        aria-label={`Mettre ${pageLabel(row.title)} à la corbeille`}
                        title="Mettre à la corbeille"
                        onClick={() => trashPage(root, row.id)}
                        className="grid size-6 shrink-0 place-items-center rounded text-fg-faint opacity-0 transition-opacity group-hover/row:opacity-100 focus-visible:opacity-100 hover:bg-bg-hover hover:text-fg [@media(hover:none)]:opacity-100"
                      >
                        <Trash2 className="size-3.5" />
                      </button>
                    )}
                  </div>
                </td>
                {columns.properties.map((property) => (
                  <td key={property.id} className="border-l border-border px-1 py-0.5 align-top">
                    <ValueEditor
                      doc={db}
                      property={property}
                      value={rowValues.get(property.id)}
                      editable={editable}
                      onChange={(value) => {
                        ensureRow(db, row.id);
                        setPropertyValue(db, row.id, property.id, value);
                      }}
                    />
                  </td>
                ))}
                {editable && <td className="border-l border-border" />}
              </tr>
            );
          })}
        </tbody>
      </table>
      {rows.length === 0 && <p className="px-2 py-3 text-fg-faint">Aucune ligne pour l'instant.</p>}
      {editable && (
        <button
          type="button"
          onClick={addRow}
          className="mt-1 flex h-8 items-center gap-1.5 rounded-md px-2 text-[13px] text-fg-faint hover:bg-bg-hover hover:text-fg"
        >
          <Plus className="size-3.5" />
          Nouvelle ligne
        </button>
      )}
    </div>
  );
}

export function DatabaseView({
  databaseId,
  onExpand,
}: {
  databaseId: string;
  onExpand?: (() => void) | undefined;
}) {
  const workspace = useWorkspace();
  const { doc: root, tree, canWrite, synced } = workspace;
  const record = tree.get(databaseId);
  const database = useDocument(record ? databaseId : null);
  const db = database.document?.doc ?? null;
  const columns = useProperties(db);
  const values = useRowValues(db);
  const [focusTitle] = useState(() => consumeTitleFocus(databaseId));
  const instance = useInstance();
  const inTrash = tree.isInTrash(databaseId);
  const editable = canWrite && !inTrash;
  const files = useFileHost(
    workspace.info?.id ?? null,
    editable,
    instance.data?.max_upload_bytes ?? null,
  );
  const label = record ? pageLabel(record.title) : "";

  useEffect(() => {
    document.title = `${label} · Trameo`;
  }, [label]);

  if (!record || !root) return null;
  const text = titleText(root, databaseId);
  const rows = databaseRows(tree, databaseId);
  const crumbs = [...tree.ancestors(databaseId), record].map((p) => ({
    id: p.id,
    label: pageLabel(p.title),
  }));

  return (
    <>
      <Header
        onExpand={onExpand}
        crumbs={crumbs}
        synced={synced && database.synced}
        actions={
          editable ? (
            <Menu>
              <MenuTrigger asChild>
                <Button variant="ghost" size="icon" aria-label="Actions sur la base">
                  <MoreHorizontal className="size-4" />
                </Button>
              </MenuTrigger>
              <MenuContent align="end">
                <MenuItem
                  icon={Plus}
                  onSelect={() => db && navigateToPage(createRow(root, db, databaseId))}
                >
                  Nouvelle ligne en page
                </MenuItem>
                <MenuSeparator />
                <MenuItem icon={Trash2} danger onSelect={() => trashPage(root, databaseId)}>
                  Mettre à la corbeille
                </MenuItem>
              </MenuContent>
            </Menu>
          ) : undefined
        }
      />
      {!canWrite && (
        <div className="border-y border-border bg-bg-subtle px-4 py-1.5 text-center text-[12px] text-fg-muted">
          Lecture seule : votre rôle dans cet espace ne permet pas de modifier les pages.
        </div>
      )}
      {inTrash && canWrite && (
        <TrashBanner
          what="Cette base"
          onRestore={() => restorePage(root, databaseId)}
          onPurge={() => {
            purgePage(root, databaseId);
            window.history.back();
          }}
        />
      )}
      <main className="flex-1 overflow-y-auto">
        {record.cover && (
          <CoverBanner
            doc={root}
            pageId={databaseId}
            cover={record.cover}
            files={files}
            editable={editable}
          />
        )}
        <div
          className={cn(
            "mx-auto max-w-[1200px] px-6 pb-32 sm:px-12",
            record.cover ? (record.icon ? "pt-0" : "pt-8") : "pt-16",
          )}
        >
          <IconHeader
            icon={record.icon}
            editable={editable}
            onChange={(icon) => setIcon(root, databaseId, icon)}
            fallback={<Table2 className="size-12" strokeWidth={1.5} />}
            label={label}
            overlap={record.cover !== null}
            actions={
              !record.cover && editable ? (
                <AddCoverButton doc={root} pageId={databaseId} files={files} />
              ) : undefined
            }
          />
          {text && (
            <TitleInput
              text={text}
              autoFocus={focusTitle && editable}
              readOnly={!editable}
              placeholder="Base sans titre"
              label="Titre de la base"
              onSubmit={() => {
                if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
              }}
            />
          )}
          <p className="mb-3 text-[13px] text-fg-muted">
            Base de données ·{" "}
            {rows.length === 0 ? "vide" : `${rows.length} ligne${rows.length > 1 ? "s" : ""}`}
          </p>
          {db && database.loaded ? (
            <DatabaseTable
              root={root}
              db={db}
              databaseId={databaseId}
              rows={rows}
              columns={columns}
              values={values}
              editable={editable && database.denied === null}
            />
          ) : (
            <p className="text-fg-faint">Chargement…</p>
          )}
        </div>
      </main>
    </>
  );
}
