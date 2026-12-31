/**
 * Rollup columns (#417, ADR 0055): the window to choose what a rollup reads and computes,
 * and the messages of its errors (shown in the cells).
 */

import { Button, Dialog } from "@trameo/ui";
import {
  columnValueType,
  linkedDatabase,
  type PropertyRecord,
  type PropertySnapshot,
  ROLLUP_FUNCTIONS,
  type RollupFunction,
  rollupType,
  setRollup,
} from "@trameo/workspace";
import { useState } from "react";
import type * as Y from "yjs";
import { t } from "./i18n.ts";
import { useDocument } from "./sync.ts";
import { useProperties } from "./workspace.tsx";

const ROLLUP_FUNCTION_LABEL: Record<RollupFunction, string> = {
  get count() {
    return t("Count all");
  },
  get countFilled() {
    return t("Count filled");
  },
  get countEmpty() {
    return t("Count empty");
  },
  get countUnique() {
    return t("Count unique values");
  },
  get percentChecked() {
    return t("Percent checked");
  },
  get percentUnchecked() {
    return t("Percent unchecked");
  },
  get sum() {
    return t("Sum");
  },
  get average() {
    return t("Average");
  },
  get min() {
    return t("Minimum");
  },
  get max() {
    return t("Maximum");
  },
  get range() {
    return t("Earliest to latest");
  },
  get list() {
    return t("List of values");
  },
};

/** Message of a rollup error, for the reader. */
export function rollupErrorMessage(code: string): string {
  switch (code) {
    case "relation":
      return t("The relation of this rollup is missing or links to any page");
    case "column":
      return t("The column this rollup reads is missing");
    case "type":
      return t("This function does not apply to the type of the column");
    case "cycle":
      return t("A rollup cannot read another rollup, nor a formula that reads one");
    case "length":
      return t("The formula of a linked row is too long, or past the limit of a view");
    default:
      return t("Choose what this rollup computes");
  }
}

/** The window to set what a rollup reads: a relation, a column of its database, a function. */
export function RollupDialog({
  doc,
  property,
  columns,
  onClose,
}: {
  doc: Y.Doc;
  property: PropertyRecord;
  /** Columns of the database, its reverse relations included. */
  columns: PropertySnapshot;
  onClose: () => void;
}) {
  const relations = columns.properties.filter((p) => linkedDatabase(p) !== null);
  const [relation, setRelation] = useState(property.rollup?.relation ?? relations[0]?.id ?? "");
  const linked = linkedDatabase(columns.get(relation));
  const opened = useDocument(linked);
  const linkedColumns = useProperties(opened.document?.doc ?? null);
  const readable = linkedColumns.properties.filter((p) => p.type !== "rollup");
  const [column, setColumn] = useState(property.rollup?.column ?? "");
  const read = linkedColumns.get(column) ?? readable[0];
  const offered = read
    ? ROLLUP_FUNCTIONS.filter((fn) => typeof rollupType(fn, columnValueType(read)) === "string")
    : [];
  const [fn, setFn] = useState<string>(property.rollup?.fn ?? "count");
  const chosen = (offered as readonly string[]).includes(fn) ? (fn as RollupFunction) : offered[0];
  const selectClass =
    "h-8 w-full rounded-md border border-border bg-bg px-2 outline-none focus:border-accent";

  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={t("Rollup “{{name}}”", { name: property.name })}
      description={t("Computed over the rows linked by a relation.")}
    >
      <form
        className="flex flex-col gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (!relation || !read || !chosen) return;
          setRollup(doc, property.id, { relation, column: read.id, fn: chosen });
          onClose();
        }}
      >
        {relations.length === 0 ? (
          <p className="text-fg-muted">
            {t("Add a relation to the rows of another database first.")}
          </p>
        ) : (
          <>
            <label className="flex flex-col gap-1">
              <span className="text-[12px] text-fg-faint">{t("Relation")}</span>
              <select
                className={selectClass}
                value={relation}
                onChange={(event) => {
                  setRelation(event.target.value);
                  setColumn("");
                }}
              >
                {relations.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-[12px] text-fg-faint">{t("Column")}</span>
              <select
                className={selectClass}
                value={read?.id ?? ""}
                disabled={!opened.loaded}
                onChange={(event) => setColumn(event.target.value)}
              >
                {readable.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-[12px] text-fg-faint">{t("Function")}</span>
              <select
                className={selectClass}
                value={chosen ?? ""}
                disabled={offered.length === 0}
                onChange={(event) => setFn(event.target.value)}
              >
                {offered.map((f) => (
                  <option key={f} value={f}>
                    {ROLLUP_FUNCTION_LABEL[f]}
                  </option>
                ))}
              </select>
            </label>
          </>
        )}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>
            {t("Cancel")}
          </Button>
          <Button type="submit" disabled={!relation || !read || !chosen}>
            {t("Save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
