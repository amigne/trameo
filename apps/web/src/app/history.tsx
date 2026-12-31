/**
 * Page history (#87, ADR 0035): the versions of a page in a side panel, a time line to
 * move through them, and the page as it was in a read-only preview, with the blocks the
 * version changed marked. A version can be restored (as a new change) or copied.
 *
 * The same preview shows the changes one person made to the page on a given day (the
 * journal's activity, #174): `requestChanges` before opening the page.
 */
import { useQuery } from "@tanstack/react-query";
import type { components } from "@trameo/api-client";
import {
  type DatabaseHost,
  type DateHost,
  type Editor,
  type FileHost,
  type JSONContent,
  PageEditor,
  type PageHost,
  type PeopleHost,
  type SyncedHost,
} from "@trameo/editor";
import { currentFormats, dateTimeFormat, useFormats } from "@trameo/i18n";
import { Button, cn } from "@trameo/ui";
import type { PropertySnapshot } from "@trameo/workspace";
import { Copy, History, RotateCcw, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import * as Y from "yjs";
import { registry } from "../modules.ts";
import { api } from "./api.ts";
import { t } from "./i18n.ts";
import { pageLabel } from "./labels.ts";
import { errorMessage } from "./session.tsx";

type Version = components["schemas"]["VersionOut"];
type VersionState = components["schemas"]["VersionStateOut"];
export type VersionEntry = components["schemas"]["EntryOut"];

/** What the preview shows: one version, or one person's changes during a day. */
export type HistoryTarget =
  | { kind: "version"; id: number }
  | { kind: "changes"; author: string; name: string; day: string; start: string; end: string };

// --- Requests from elsewhere (the journal) --------------------------------------------

let changesRequest: { pageId: string; target: HistoryTarget } | null = null;
const requestListeners = new Set<() => void>();

/** Opens the next display of `pageId` on one person's changes of a day (#174). */
export function requestChanges(
  pageId: string,
  target: Extract<HistoryTarget, { kind: "changes" }>,
): void {
  changesRequest = { pageId, target };
  for (const listener of requestListeners) listener();
}

export function consumeChangesRequest(pageId: string): HistoryTarget | null {
  if (changesRequest?.pageId !== pageId) return null;
  const { target } = changesRequest;
  changesRequest = null;
  return target;
}

export function onChangesRequest(listener: () => void): () => void {
  requestListeners.add(listener);
  return () => requestListeners.delete(listener);
}

// --- Labels ---------------------------------------------------------------------------

function when(iso: string): string {
  return dateTimeFormat(currentFormats(), { dateStyle: "medium", timeStyle: "short" }).format(
    new Date(iso),
  );
}

function authorName(version: Version): string {
  if (!version.author) return t("Unknown author");
  const person = version.author.name || t("Former member");
  if (!version.automation) return person;
  return t("Automation “{{automation}}”, triggered by {{name}}", {
    automation: version.automation.name || t("Deleted automation"),
    name: person,
  });
}

/** Short description of what a version changed, in the reader's words. */
function summary(version: Version, properties: PropertySnapshot): string {
  const parts: string[] = [];
  const fields = new Set(version.fields);
  if (fields.has("*")) parts.push(t("Page created"));
  if (fields.has("title")) parts.push(t("Title changed"));
  const props = version.fields
    .filter((f) => f.startsWith("prop:"))
    .map((f) => properties.get(f.slice(5))?.name)
    .filter((name): name is string => Boolean(name));
  // The order of the properties in the page (#396).
  const ordered = fields.has("propOrder");
  if (props.length) parts.push(t("Properties: {{names}}", { names: props.join(", ") }));
  else if (ordered || version.fields.some((f) => f.startsWith("prop:")))
    parts.push(t("Properties changed"));
  if (version.fields.some((f) => f.startsWith("tag:"))) parts.push(t("Tags changed"));
  if (["icon", "cover", "description", "aliases", "width"].some((f) => fields.has(f)))
    parts.push(t("Appearance changed"));
  if (fields.has("trashedAt")) parts.push(t("Moved to the trash or restored"));
  if (fields.has("parent") || fields.has("order")) parts.push(t("Moved"));
  const { added, edited, removed } = version.blocks;
  if (added) parts.push(t("{{count}} blocks added", { count: added }));
  if (edited) parts.push(t("{{count}} blocks edited", { count: edited }));
  if (removed) parts.push(t("{{count}} blocks removed", { count: removed }));
  if (!parts.length && version.content) parts.push(t("Content changed"));
  return parts.join(" · ") || t("Other changes");
}

// --- Panel ----------------------------------------------------------------------------

function useHistory(pageId: string, enabled: boolean) {
  return useQuery({
    queryKey: ["history", pageId],
    enabled,
    staleTime: 0,
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/pages/{page_id}/history", {
        params: { path: { page_id: pageId } },
      });
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
  });
}

export function HistoryPanel({
  pageId,
  selected,
  properties,
  onSelect,
  onClose,
}: {
  pageId: string;
  selected: HistoryTarget | null;
  properties: PropertySnapshot;
  onSelect: (target: HistoryTarget | null) => void;
  onClose: () => void;
}) {
  useFormats();
  const history = useHistory(pageId, true);
  const versions = history.data?.versions ?? [];
  // The time line runs from the oldest version (left) to the latest (right).
  const oldestFirst = useMemo(() => [...versions].reverse(), [versions]);
  const selectedId = selected?.kind === "version" ? selected.id : null;
  const position = oldestFirst.findIndex((v) => v.id === selectedId);

  return (
    <aside
      aria-label={t("History")}
      className="flex w-80 shrink-0 flex-col border-l border-border bg-bg-subtle print:hidden"
    >
      <div className="flex h-11 shrink-0 items-center gap-2 border-b border-border px-3">
        <History className="size-4 text-fg-muted" aria-hidden />
        <h2 className="text-[13px] font-medium">{t("History")}</h2>
        <Button
          variant="ghost"
          size="icon"
          className="ml-auto"
          aria-label={t("Close the history")}
          onClick={onClose}
        >
          <X className="size-4" />
        </Button>
      </div>
      {oldestFirst.length > 1 && (
        <div className="border-b border-border px-3 py-2.5">
          <label className="flex flex-col gap-1.5 text-[12px] text-fg-muted">
            {t("Move through time")}
            <input
              type="range"
              min={0}
              max={oldestFirst.length - 1}
              step={1}
              value={position >= 0 ? position : oldestFirst.length - 1}
              aria-valuetext={
                position >= 0 ? when(oldestFirst[position]?.ended_at ?? "") : t("Current version")
              }
              onChange={(event) => {
                const version = oldestFirst[Number(event.target.value)];
                if (version) onSelect({ kind: "version", id: version.id });
              }}
              className="w-full accent-[var(--tr-accent)]"
            />
          </label>
        </div>
      )}
      <div className="min-h-0 flex-1 overflow-y-auto p-2">
        {history.isPending ? (
          <p className="px-2 py-1 text-[12px] text-fg-faint">{t("Loading…")}</p>
        ) : history.isError ? (
          <p role="alert" className="px-2 py-1 text-[12px] text-danger">
            {history.error.message}
          </p>
        ) : versions.length === 0 ? (
          <p className="px-2 py-1 text-[12px] text-fg-faint">{t("No version yet.")}</p>
        ) : (
          <ol className="flex flex-col gap-0.5">
            {versions.map((version, index) => {
              const current = version.id === selectedId;
              return (
                <li key={version.id}>
                  <button
                    type="button"
                    aria-current={current ? "true" : undefined}
                    onClick={() => onSelect(current ? null : { kind: "version", id: version.id })}
                    className={cn(
                      "flex w-full flex-col items-start gap-0.5 rounded-md px-2 py-1.5 text-left",
                      current ? "bg-bg-active" : "hover:bg-bg-hover",
                    )}
                  >
                    <span className="flex w-full items-baseline gap-1.5 text-[13px]">
                      <span className="font-medium">{when(version.ended_at)}</span>
                      {index === 0 && (
                        <span className="text-[11px] text-fg-faint">{t("latest")}</span>
                      )}
                    </span>
                    <span className="text-[12px] text-fg-muted">{authorName(version)}</span>
                    <span className="text-[12px] text-fg-faint">
                      {summary(version, properties)}
                    </span>
                  </button>
                </li>
              );
            })}
          </ol>
        )}
        {history.data?.truncated && (
          <p className="px-2 py-2 text-[12px] text-fg-faint">
            {t("Only the most recent versions are listed.")}
          </p>
        )}
      </div>
    </aside>
  );
}

// --- Preview --------------------------------------------------------------------------

function useVersionState(pageId: string, target: HistoryTarget) {
  return useQuery({
    queryKey: ["history", pageId, target],
    staleTime: Number.POSITIVE_INFINITY,
    queryFn: async (): Promise<VersionState> => {
      const path = { page_id: pageId };
      const result =
        target.kind === "version"
          ? await api.GET("/api/v1/pages/{page_id}/history/versions/{version_id}", {
              params: { path: { ...path, version_id: target.id } },
            })
          : await api.GET("/api/v1/pages/{page_id}/history/changes", {
              params: {
                path,
                query: { author: target.author, start: target.start, end: target.end },
              },
            });
      if (result.error || !result.data) throw new Error(errorMessage(result.error));
      return result.data;
    },
  });
}

export function base64Bytes(text: string): Uint8Array {
  const binary = atob(text);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

interface PreviewHosts {
  files: FileHost | null;
  pages: PageHost | null;
  people: PeopleHost | null;
  dates: DateHost | null;
  databases: DatabaseHost | null;
  synced: SyncedHost | null;
}

export function VersionPreview({
  pageId,
  target,
  hosts,
  properties,
  widthClass,
  canRestore,
  onRestore,
  onClose,
}: {
  pageId: string;
  target: HistoryTarget;
  hosts: PreviewHosts;
  properties: PropertySnapshot;
  widthClass: string;
  canRestore: boolean;
  onRestore: (content: JSONContent, entries: VersionEntry[]) => void;
  onClose: () => void;
}) {
  useFormats();
  const state = useVersionState(pageId, target);
  const [editor, setEditor] = useState<Editor | null>(null);
  // The copy status of the version shown, not of another one shown before.
  const [copiedState, setCopied] = useState<{
    of: HistoryTarget;
    result: "done" | "failed";
  } | null>(null);
  const copied = copiedState?.of === target ? copiedState.result : null;
  const doc = useMemo(() => {
    if (!state.data) return null;
    const next = new Y.Doc();
    Y.applyUpdate(next, base64Bytes(state.data.content));
    return next;
  }, [state.data]);
  useEffect(() => () => doc?.destroy(), [doc]);

  const root = state.data?.entries.find((e) => e.kind === "root")?.values ?? null;
  const title = typeof root?.title === "string" ? root.title : "";
  const icon =
    typeof root?.icon === "string" && !/^(icon|file):/.test(root.icon) ? root.icon : null;
  const versions = state.data?.versions ?? [];
  const last = versions[versions.length - 1];
  const heading =
    target.kind === "changes"
      ? t("Changes by {{name}} on {{day}}", { name: target.name, day: target.day })
      : last
        ? t("Version of {{date}}", { date: when(last.ended_at) })
        : t("Version");

  const copy = async () => {
    if (!editor) return;
    const html = editor.getHTML();
    const text = editor.getText({ blockSeparator: "\n\n" });
    try {
      if (typeof ClipboardItem !== "undefined" && navigator.clipboard.write) {
        await navigator.clipboard.write([
          new ClipboardItem({
            "text/html": new Blob([html], { type: "text/html" }),
            "text/plain": new Blob([text], { type: "text/plain" }),
          }),
        ]);
      } else {
        await navigator.clipboard.writeText(text);
      }
      setCopied({ of: target, result: "done" });
    } catch {
      setCopied({ of: target, result: "failed" });
    }
  };

  return (
    <div className="flex min-h-full flex-col">
      <section
        aria-label={heading}
        className="sticky top-0 z-10 flex flex-wrap items-center gap-x-3 gap-y-1.5 border-b border-border bg-bg-subtle px-4 py-2 text-[12px] print:hidden"
      >
        <History className="size-4 shrink-0 text-fg-muted" aria-hidden />
        <div className="min-w-0 flex-1">
          <p className="font-medium text-fg">{heading}</p>
          {last && (
            <p className="text-fg-muted">
              {target.kind === "version" && `${authorName(last)} · `}
              {versions.map((v) => summary(v, properties)).join(" · ")}
            </p>
          )}
        </div>
        <span className="flex items-center gap-2 text-fg-faint">
          <span className="trameo-history-chip trameo-history-chip-added">{t("Added")}</span>
          <span className="trameo-history-chip trameo-history-chip-edited">{t("Edited")}</span>
        </span>
        <div className="flex items-center gap-1">
          {canRestore && target.kind === "version" && (
            <Button
              size="sm"
              variant="primary"
              disabled={!editor || !state.data}
              onClick={() =>
                editor && state.data && onRestore(editor.getJSON(), state.data.entries)
              }
            >
              <RotateCcw className="size-3.5" />
              {t("Restore this version")}
            </Button>
          )}
          <Button size="sm" disabled={!editor} onClick={() => void copy()}>
            <Copy className="size-3.5" />
            {t("Copy")}
          </Button>
          <Button size="sm" variant="ghost" onClick={onClose}>
            {t("Back to the current page")}
          </Button>
        </div>
        {copied && (
          <p role="status" className="w-full text-fg-muted">
            {copied === "done"
              ? t("The content of this version was copied.")
              : t("Copy failed: select the text and press Ctrl+C (⌘C).")}
          </p>
        )}
      </section>
      <div className={cn("mx-auto w-full px-6 pt-10 pb-32 sm:px-12", widthClass)}>
        {state.isPending ? (
          <p className="text-fg-faint">{t("Loading…")}</p>
        ) : state.isError ? (
          <p role="alert" className="text-danger">
            {state.error.message}
          </p>
        ) : (
          doc && (
            <>
              {icon && (
                <p className="mb-2 text-[40px] leading-none" aria-hidden>
                  {icon}
                </p>
              )}
              <h1 className="mb-4 text-[32px] font-bold tracking-tight">{pageLabel(title)}</h1>
              <PageEditor
                key={state.data?.upto}
                doc={doc}
                registry={registry}
                editable={false}
                files={hosts.files}
                pages={hosts.pages}
                people={hosts.people}
                dates={hosts.dates}
                databases={hosts.databases}
                synced={hosts.synced}
                historyMarks={state.data?.marks ?? null}
                label={heading}
                onEditor={setEditor}
              />
            </>
          )
        )}
      </div>
    </div>
  );
}
