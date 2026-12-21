/**
 * Databases proposed by the assistant (#278, ADR 0042): their preview in a proposal, their
 * summary in a chat answer, and their creation in the page when the person accepts.
 */
import type { Schemas } from "@trameo/api-client";
import {
  createDatabase,
  draftFormulas,
  type FormulaResult,
  fillDatabase,
  formulaText,
  isNumberFormat,
  TAG_COLORS,
  type TagColor,
} from "@trameo/workspace";
import { Table2, TriangleAlert } from "lucide-react";
import { useMemo } from "react";
import type * as Y from "yjs";
import { formulaErrorMessage } from "./formula.tsx";
import { t } from "./i18n.ts";
import { formatNumber } from "./numbers.ts";
import { TypeIcon } from "./properties.tsx";
import { holdDocument } from "./sync.ts";
import { tagStyle } from "./tags.tsx";

type DatabaseSpec = Schemas["DatabaseSpec"];

const VIEW_NAME: Record<DatabaseSpec["view"]["type"], () => string> = {
  table: () => t("Table"),
  list: () => t("List"),
  board: () => t("Kanban"),
  gallery: () => t("Gallery"),
  calendar: () => t("Calendar"),
};

/**
 * Creates a proposed database as a child of the page, filled, and returns the block that
 * shows it in the page.
 */
export async function createProposedDatabase(
  root: Y.Doc,
  pageId: string,
  spec: DatabaseSpec,
): Promise<{ type: "databaseView"; attrs: { databaseId: string; viewId: string | null } }> {
  const databaseId = createDatabase(root, { parent: pageId, title: spec.name });
  const document = await holdDocument(databaseId, 0);
  try {
    const viewId = fillDatabase(root, document.doc, databaseId, spec);
    return { type: "databaseView", attrs: { databaseId, viewId } };
  } finally {
    document.release();
  }
}

function color(name: string): TagColor {
  return (TAG_COLORS as readonly string[]).includes(name) ? (name as TagColor) : "gray";
}

function Cell({ column, value }: { column: DatabaseSpec["columns"][number]; value: unknown }) {
  if (value === undefined || value === null) return null;
  if (column.type === "select" || column.type === "multiSelect") {
    const names = Array.isArray(value) ? value : [value];
    return (
      <span className="flex flex-wrap gap-1">
        {names.map((name) => {
          const option = column.options?.find((o) => o.name === name);
          return (
            <span
              key={String(name)}
              className="rounded px-1.5 text-[11px] font-medium"
              style={tagStyle(color(option?.color ?? "gray"))}
            >
              {String(name)}
            </span>
          );
        })}
      </span>
    );
  }
  if (column.type === "checkbox") {
    return <input type="checkbox" checked={value === true} disabled readOnly aria-hidden />;
  }
  if (column.type === "date" && typeof value === "object") {
    const { start, end } = value as { start?: string; end?: string };
    return <>{end ? `${start} → ${end}` : start}</>;
  }
  if (column.type === "number" && typeof value === "number") {
    return <>{formatNumber(value, isNumberFormat(column.format) ? column.format : "plain")}</>;
  }
  return <>{String(value)}</>;
}

/** The result of a formula in a sample row (#284), or its error as in the table. */
function FormulaCell({ result }: { result: FormulaResult | undefined }) {
  if (!result) return null;
  if ("error" in result) {
    const message = formulaErrorMessage(result.error);
    return (
      <span className="inline-flex items-center gap-1 text-danger" title={message}>
        <TriangleAlert className="size-3.5" aria-hidden />
        {t("Error")}
        <span className="sr-only">{message}</span>
      </span>
    );
  }
  return <>{formulaText(result.value)}</>;
}

/** The preview of a proposed database: its name, view, columns and rows. */
export function DatabasePreview({ spec }: { spec: DatabaseSpec }) {
  const view = spec.view.group ?? spec.view.date;
  const formulas = useMemo(() => draftFormulas(spec), [spec]);
  return (
    <div className="flex flex-col gap-2 text-fg">
      <div className="flex items-center gap-2">
        <Table2 className="size-4 text-fg-muted" aria-hidden />
        <span className="font-medium">{spec.name || t("Untitled")}</span>
        <span className="text-[12px] text-fg-faint">
          ·{" "}
          {view
            ? t("{{view}} view by “{{column}}”", {
                view: VIEW_NAME[spec.view.type](),
                column: view,
              })
            : t("{{view}} view", { view: VIEW_NAME[spec.view.type]() })}
        </span>
      </div>
      <div className="overflow-x-auto rounded-md border border-border bg-bg">
        <table className="w-full text-[12px]">
          <thead>
            <tr className="border-b border-border text-left text-fg-muted">
              <th className="px-2 py-1.5 font-medium">{t("Name")}</th>
              {spec.columns.map((column) => (
                <th key={column.name} className="px-2 py-1.5 font-medium whitespace-nowrap">
                  <span className="inline-flex items-center gap-1">
                    <TypeIcon type={column.type} className="size-3" />
                    {column.name}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {spec.rows.map((row, index) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: rows of a fixed proposal.
              <tr key={index} className="border-b border-border last:border-0">
                <td className="px-2 py-1.5 font-medium">{row.title}</td>
                {spec.columns.map((column) => (
                  <td key={column.name} className="px-2 py-1.5 align-top">
                    {column.type === "formula" ? (
                      <FormulaCell result={formulas[index]?.[column.name]} />
                    ) : (
                      <Cell column={column} value={row.values?.[column.name]} />
                    )}
                  </td>
                ))}
              </tr>
            ))}
            {spec.rows.length === 0 && (
              <tr>
                <td
                  colSpan={spec.columns.length + 1}
                  className="px-2 py-1.5 text-center text-fg-faint"
                >
                  {t("No rows yet")}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
