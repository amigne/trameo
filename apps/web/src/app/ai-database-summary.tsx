/**
 * The database block of an assistant's answer (#278, ADR 0042), summed up while it streams
 * and in the chat. Kept apart from `ai-database.tsx`, which creates databases: the
 * Markdown of answers stays free of the sync client.
 */
import { Table2 } from "lucide-react";
import { t } from "./i18n.ts";

export const DATABASE_FENCE = "trameo-database";

interface Draft {
  name?: unknown;
  columns?: unknown;
  rows?: unknown;
}

function readDraft(text: string): Draft | null {
  try {
    const parsed: unknown = JSON.parse(text);
    return parsed !== null && typeof parsed === "object" ? (parsed as Draft) : null;
  } catch {
    return null;
  }
}

/**
 * A database block of an answer, as it streams or in the chat: its name and columns once
 * readable, else a placeholder. The checked preview comes on inserting.
 */
export function DatabaseSummary({ text }: { text: string }) {
  const draft = readDraft(text);
  if (!draft) {
    return (
      <p className="flex animate-pulse items-center gap-1.5 text-[13px] text-fg-faint">
        <Table2 className="size-3.5" aria-hidden />
        {t("Preparing a database…")}
      </p>
    );
  }
  const columns = Array.isArray(draft.columns)
    ? draft.columns
        .map((c) => (c && typeof c === "object" ? (c as { name?: unknown }).name : null))
        .filter((name): name is string => typeof name === "string")
    : [];
  const rows = Array.isArray(draft.rows) ? draft.rows.length : 0;
  return (
    <div className="flex flex-col gap-1 rounded-md border border-border bg-bg p-2 text-[12px]">
      <span className="flex items-center gap-1.5 font-medium text-fg">
        <Table2 className="size-3.5 text-fg-muted" aria-hidden />
        {typeof draft.name === "string" && draft.name ? draft.name : t("Database")}
      </span>
      <span className="text-fg-muted">{columns.join(" · ")}</span>
      <span className="text-fg-faint">{t("{{count}} sample rows", { count: rows })}</span>
    </div>
  );
}
