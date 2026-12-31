/**
 * The windows that choose which rows of a database are offered: **Rows offered in links**
 * (#1010), from the actions of the database, and **Filter the rows offered** (#1011), from
 * the menu of a relation to it.
 */
import { Dialog } from "@trameo/ui";
import {
  databaseRows,
  type PageRecord,
  type PropertyRecord,
  type RowsOffered,
  setRelationFilters,
  setRowsOffered,
} from "@trameo/workspace";
import type * as Y from "yjs";
import { FilterList } from "./DatabaseViewBar.tsx";
import { t } from "./i18n.ts";
import { pageLabel } from "./labels.ts";
import { useLeftOut } from "./offered-rows.ts";
import { useReverseColumns } from "./reverse-columns.ts";
import { useDocument } from "./sync.ts";
import { useProperties, useWorkspace } from "./workspace.tsx";

const NO_VALUES: ReadonlyMap<string, Readonly<Record<string, unknown>>> = new Map();

export function RowsOfferedDialog({
  root,
  record,
  db,
  onClose,
}: {
  root: Y.Doc;
  record: PageRecord;
  db: Y.Doc;
  onClose: () => void;
}) {
  const { tree } = useWorkspace();
  const { columns } = useReverseColumns(record.id, useProperties(db), NO_VALUES);
  const { none, filters } = record.rowsOffered;
  const set = (next: Partial<RowsOffered>) =>
    setRowsOffered(root, record.id, { none, filters, ...next });
  const rows = databaseRows(tree, record.id);
  const { leftOut } = useLeftOut([{ database: record.id, filters }]);
  const offered = none ? 0 : rows.filter((row) => !leftOut().has(row.id)).length;
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={t("Rows offered in links")}
      description={t(
        "The rows of this database offered by the [[ search and by the relations to any page. The links already made do not change.",
      )}
    >
      <div className="flex flex-col gap-3">
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={none}
            onChange={(event) => set({ none: event.target.checked })}
          />
          {t("Offer no row")}
        </label>
        <fieldset
          disabled={none}
          aria-label={t("Filter")}
          className="flex flex-col gap-1.5 disabled:opacity-50"
        >
          <FilterList
            filters={filters}
            columns={columns}
            none={t("No filter: all rows are offered.")}
            onChange={(next) => set({ filters: next })}
          />
        </fieldset>
        <p role="status" className="text-fg-muted">
          {t("Rows offered: {{offered}} of {{total}}", { offered, total: rows.length })}
        </p>
      </div>
    </Dialog>
  );
}

/** Filters of the rows a relation offers, on the columns of the database it links to. */
export function RelationFilterDialog({
  doc,
  property,
  database,
  onClose,
}: {
  /** The document of the relation. */
  doc: Y.Doc;
  property: PropertyRecord;
  database: string;
  onClose: () => void;
}) {
  const { tree } = useWorkspace();
  const opened = useDocument(database);
  const linked = opened.loaded && opened.denied === null ? (opened.document?.doc ?? null) : null;
  const { columns } = useReverseColumns(database, useProperties(linked), NO_VALUES);
  const filters = property.relationFilters;
  const rows = databaseRows(tree, database);
  const { leftOut } = useLeftOut([{ database, filters }]);
  const offered = rows.filter((row) => !leftOut().has(row.id)).length;
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={t("Filter the rows offered")}
      description={t(
        "The rows of {{database}} that “{{name}}” offers. Those already chosen do not change.",
        { database: pageLabel(tree.get(database)?.title ?? ""), name: property.name },
      )}
    >
      {linked ? (
        <div className="flex flex-col gap-1.5">
          <FilterList
            filters={filters}
            columns={columns}
            none={t("No filter: all rows are offered.")}
            onChange={(next) => setRelationFilters(doc, property.id, next)}
          />
          <p role="status" className="mt-1.5 text-fg-muted">
            {t("Rows offered: {{offered}} of {{total}}", { offered, total: rows.length })}
          </p>
        </div>
      ) : (
        <p className="text-fg-muted">{t("This database is not on this device yet.")}</p>
      )}
    </Dialog>
  );
}
