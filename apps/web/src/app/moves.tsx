/**
 * Moves that change where a page's custom values live (#4, #17 slice 6): into a database,
 * out of one, or from one database to another. The values follow by property id; a match by
 * name, a value that would be lost or a required column with no value is asked in a window
 * before the page moves. Several pages move together with one question (#17).
 */
import { Button, Dialog, Select } from "@trameo/ui";
import {
  type BatchPlan,
  clearSource,
  DATABASE_KIND,
  databaseOf,
  decisionsFor,
  fileNote,
  isSilent,
  type MoveDecisions,
  type MovePlan,
  type MoveTarget,
  mergePlans,
  missingAfter,
  movePage,
  movePages,
  type PageRecord,
  type PropertyRecord,
  type PropertySnapshot,
  type PropertyValue,
  planMove,
  readProperties,
  readTree,
  selectionRoots,
  type TreeSnapshot,
  valuesIn,
  writeDestination,
} from "@trameo/workspace";
import { useState, useSyncExternalStore } from "react";
import type * as Y from "yjs";
import { api } from "./api.ts";
import { serverMessage } from "./errors.ts";
import { ItemIcon } from "./ItemList.tsx";
import { t } from "./i18n.ts";
import { navigateToPage, pagePath } from "./navigation.ts";
import { ValueDisplay, ValueEditor } from "./properties.tsx";
import { holdDocument, useConnectionStatus, useDocument } from "./sync.ts";
import { notify } from "./toasts.tsx";
import { canWrite, pageLabel, useTree, useWorkspace, type WorkspaceInfo } from "./workspace.tsx";

interface Question {
  /** "Title" of the page, or "3 items". */
  page: string;
  /** Number of pages moving (1 for a single page). */
  count: number;
  /** Name of the destination: a database title, or null for a page outside databases. */
  destination: string | null;
  plan: BatchPlan;
  properties: PropertySnapshot;
  doc: Y.Doc;
  answer: (decisions: MoveDecisions | null) => void;
}

let question: Question | null = null;
const listeners = new Set<() => void>();

function setQuestion(next: Question | null): void {
  question = next;
  for (const listener of listeners) listener();
}

function ask(q: Omit<Question, "answer">): Promise<MoveDecisions | null> {
  // A new question cancels one left open (two drops in a row).
  question?.answer(null);
  return new Promise((resolve) => {
    setQuestion({
      ...q,
      answer: (decisions) => {
        setQuestion(null);
        resolve(decisions);
      },
    });
  });
}

/**
 * Moves a page, carrying its custom values when their source changes. Resolves to false
 * when the move was refused or cancelled.
 */
export async function movePageWithValues(
  root: Y.Doc,
  pageId: string,
  target: MoveTarget,
): Promise<boolean> {
  return (await movePagesWithValues(root, [pageId], target)) > 0;
}

/**
 * Moves pages to one place, one after the other, carrying their custom values when their
 * source changes, with one question for all. `target.index` counts the siblings without
 * the moved pages. A page whose parent moves too goes with it. Resolves to the number of
 * pages moved (0 when cancelled).
 */
export async function movePagesWithValues(
  root: Y.Doc,
  pageIds: readonly string[],
  target: MoveTarget,
): Promise<number> {
  const tree = readTree(root);
  const parent = target.parent === null ? null : tree.get(target.parent);
  const to = parent?.kind === DATABASE_KIND ? parent.id : null;
  let ids = selectionRoots(tree, pageIds).filter(
    (id) => target.parent === null || !tree.isWithin(target.parent, id),
  );
  // Only pages become rows: a folder or a database dropped on a database stays outside.
  if (to !== null) {
    const pages = ids.filter((id) => tree.get(id)?.kind === "page");
    if (pages.length < ids.length) {
      notify(
        pages.length === 0
          ? t("Only pages can become rows of a database.")
          : t("Only pages become rows: folders and databases stay in place."),
      );
    }
    ids = pages;
  }
  if (ids.length === 0) return 0;
  const sources = new Map(ids.map((id) => [id, databaseOf(tree, id)]));
  if (ids.every((id) => sources.get(id) === to)) {
    return movePages(root, ids, target).length;
  }

  const wanted = [...new Set([...sources.values(), to].filter((id): id is string => id !== null))];
  const held = new Map<string, Awaited<ReturnType<typeof holdDocument>>>();
  try {
    for (const id of wanted) held.set(id, await holdDocument(id));
    const docOf = (id: string | null) => (id === null ? root : (held.get(id)?.doc ?? root));
    const destination = docOf(to);
    const properties = readProperties(destination);
    const plans = new Map<string, MovePlan>();
    for (const id of ids) {
      const from = sources.get(id) ?? null;
      if (from === to) continue;
      const source = docOf(from);
      plans.set(id, planMove(readProperties(source), valuesIn(source, id), properties));
    }
    const batch = mergePlans([...plans.values()]);
    let decisions: MoveDecisions = {};
    if (!isSilent(batch)) {
      const answer = await ask({
        page:
          ids.length === 1
            ? t("“{{title}}”", { title: pageLabel(tree.get(ids[0] ?? "")?.title ?? "") })
            : t("{{count}} items", { count: ids.length }),
        count: plans.size,
        destination: to ? pageLabel(tree.get(to)?.title ?? "") : null,
        plan: batch,
        properties,
        doc: destination,
      });
      if (answer === null) return 0;
      decisions = answer;
    }
    return movePages(root, ids, target, (id, place) => {
      const plan = plans.get(id);
      if (!plan) return movePage(root, id, place);
      const source = docOf(sources.get(id) ?? null);
      // Destination first, then the parent, then the source (#4, point 6).
      writeDestination(
        source,
        destination,
        id,
        plan,
        decisionsFor(plan, properties, decisions),
        to ? "always" : "filled",
      );
      if (!movePage(root, id, place)) return false;
      clearSource(source, id);
      return true;
    }).length;
  } catch (error) {
    notify(
      t("Move impossible: {{error}}", { error: error instanceof Error ? error.message : error }),
      "error",
    );
    return 0;
  } finally {
    for (const document of held.values()) document?.release();
  }
}

function useQuestion(): Question | null {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => question,
  );
}

/** The window of the questions of a move, mounted once in the application. */
export function MoveDialog() {
  const q = useQuestion();
  return q ? <MoveQuestions key={q.page + q.plan.losses.length} question={q} /> : null;
}

function MoveQuestions({ question: q }: { question: Question }) {
  const [refused, setRefused] = useState<ReadonlySet<string>>(new Set());
  // A value with no equivalent is kept (created in the destination) unless dropped.
  const [dropped, setDropped] = useState<ReadonlySet<string>>(new Set());
  const [values, setValues] = useState<ReadonlyMap<string, PropertyValue>>(new Map());
  const created = new Set(q.plan.losses.map((l) => l.property.id).filter((id) => !dropped.has(id)));
  const decisions: MoveDecisions = { refused, created, values };
  const missing = missingAfter(q.plan, q.properties, decisions);
  const toggle = (set: ReadonlySet<string>, id: string, on: boolean) => {
    const next = new Set(set);
    if (on) next.add(id);
    else next.delete(id);
    return next;
  };
  const kind = q.destination ? t("column") : t("workspace property");
  // Several pages: how many each line concerns instead of the value of one.
  const shown = (id: string, property: PropertyRecord, value: PropertyValue) => {
    const n = q.plan.counts.get(id) ?? 1;
    return q.count > 1 ? (
      <span>{n === 1 ? t("1 page") : t("{{count}} pages", { count: n })}</span>
    ) : (
      <ValueDisplay property={property} value={value} />
    );
  };
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && q.answer(null)}
      title={t("Move {{page}}", { page: q.page })}
      description={
        q.destination
          ? t("To the database “{{database}}”: the values of the pages follow them.", {
              database: q.destination,
              count: q.count,
            })
          : t("Out of the database: the values of the pages follow them.", { count: q.count })
      }
    >
      <div className="flex flex-col gap-4">
        {q.plan.matches.length > 0 && (
          <section aria-label={t("Matches")} className="flex flex-col gap-1.5">
            <h3 className="font-medium text-fg">{t("Matches by name")}</h3>
            {q.plan.matches.map((m) => (
              <label key={m.from.id} className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={!refused.has(m.from.id)}
                  onChange={(event) =>
                    setRefused((s) => toggle(s, m.from.id, !event.target.checked))
                  }
                />
                <span>
                  {t("“{{from}}” to the {{kind}} “{{to}}”", {
                    from: m.from.name,
                    kind,
                    to: m.to.name,
                  })}
                </span>
                <span className="ml-auto truncate text-fg-muted">
                  {shown(m.from.id, m.from, m.value)}
                </span>
              </label>
            ))}
          </section>
        )}
        {q.plan.losses.length > 0 && (
          <section aria-label={t("Values with no match")} className="flex flex-col gap-2">
            <h3 className="font-medium text-fg">{t("No match")}</h3>
            {q.plan.losses.map((l) => (
              <fieldset key={l.property.id} className="flex flex-col gap-1">
                <legend className="flex w-full items-center gap-2">
                  {t("“{{title}}”", { title: l.property.name })}
                  <span className="ml-auto truncate text-fg-muted">
                    {shown(l.property.id, l.property, l.value)}
                  </span>
                </legend>
                <label className="flex items-center gap-2 pl-2">
                  <input
                    type="radio"
                    name={`loss-${l.property.id}`}
                    checked={!dropped.has(l.property.id)}
                    onChange={() => setDropped((s) => toggle(s, l.property.id, false))}
                  />
                  {t("Create the {{kind}} “{{name}}”", { kind, name: l.property.name })}
                </label>
                <label className="flex items-center gap-2 pl-2 text-danger">
                  <input
                    type="radio"
                    name={`loss-${l.property.id}`}
                    checked={dropped.has(l.property.id)}
                    onChange={() => setDropped((s) => toggle(s, l.property.id, true))}
                  />
                  {t("Drop the value")}
                </label>
              </fieldset>
            ))}
          </section>
        )}
        {q.plan.missing.length > 0 && (
          <section aria-label={t("Required columns")} className="flex flex-col gap-1.5">
            <h3 className="font-medium text-fg">{t("Required columns")}</h3>
            {q.plan.missing.map((column) => {
              const filled = !missing.some((m) => m.id === column.id);
              return (
                <div key={column.id} className="grid grid-cols-[9rem_1fr] items-center gap-2">
                  <span className={filled ? "text-fg-muted" : "text-danger"}>
                    {column.name} *
                    {q.count > 1 && (
                      <span className="block text-[11px] text-fg-faint">
                        {(() => {
                          const n = q.plan.missingCounts.get(column.id) ?? 1;
                          return n === 1 ? t("for 1 page") : t("for {{count}} pages", { count: n });
                        })()}
                      </span>
                    )}
                  </span>
                  <ValueEditor
                    doc={q.doc}
                    property={readProperties(q.doc).get(column.id) ?? column}
                    value={values.get(column.id)}
                    editable
                    onChange={(value) =>
                      setValues((m) => {
                        const next = new Map(m);
                        if (value === undefined) next.delete(column.id);
                        else next.set(column.id, value);
                        return next;
                      })
                    }
                  />
                </div>
              );
            })}
          </section>
        )}
        <div className="flex justify-end gap-2">
          <Button onClick={() => q.answer(null)}>{t("Cancel")}</Button>
          <Button
            variant="primary"
            disabled={missing.length > 0}
            onClick={() => q.answer(decisions)}
          >
            {t("Move")}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

function fold(text: string): string {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

/** Every visible item under `parent`, depth first, with its path for display. */
function walk(tree: TreeSnapshot, parent: string | null, path: string[], out: Destination[]) {
  for (const item of tree.children(parent)) {
    const title = pageLabel(item.title);
    out.push({ item, path: path.join(" / ") });
    // Rows are not destinations of their own: a database is a leaf here.
    if (item.kind !== DATABASE_KIND) walk(tree, item.id, [...path, title], out);
  }
}

interface Destination {
  item: PageRecord;
  path: string;
}

/**
 * "Move to…" from the page menu, or for a selection (sidebar, database rows): the way out
 * of a database, whose rows the sidebar hides. Another workspace the account can write to
 * may be chosen (#414): the pages are then moved or copied there by the server.
 */
export function MoveToDialog({
  root,
  pageIds,
  open,
  onOpenChange,
  onMoved,
  filing = false,
}: {
  root: Y.Doc;
  pageIds: readonly string[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onMoved?: (count: number) => void;
  /** Scratchpad notes (#413): filed as ordinary pages, never copied, not into a database. */
  filing?: boolean;
}) {
  const { info, workspaces, canWrite: writable } = useWorkspace();
  const [query, setQuery] = useState("");
  const [target, setTarget] = useState<string | null>(null);
  const [pending, setPending] = useState<PendingTransfer | null>(null);
  const others = workspaces.filter((w) => w.id !== info?.id && canWrite(w.role));
  const elsewhere = others.find((w) => w.id === target) ?? null;
  const remote = useDocument(open && elsewhere ? elsewhere.root_doc_id : null);
  const remoteTree = useTree(remote.document?.doc ?? null);
  const connection = useConnectionStatus();
  if (!open) return null;
  const tree = readTree(root);
  const pages = pageIds.map((id) => tree.get(id)).filter((p): p is PageRecord => !!p);
  const [page] = pages;
  if (!page) return null;
  const close = (next: boolean) => {
    if (!next) {
      setQuery("");
      setTarget(null);
      setPending(null);
    }
    onOpenChange(next);
  };
  const title =
    pages.length === 1
      ? t("Move “{{name}}”", { name: pageLabel(page.title) })
      : t("Move {{count}} items", { count: pages.length });
  if (pending && elsewhere) {
    return (
      <Dialog open onOpenChange={close} title={title}>
        <TransferConfirm
          pending={pending}
          workspace={elsewhere}
          count={pages.length}
          name={pageLabel(page.title)}
          online={connection === "online"}
          onBack={() => setPending(null)}
          onDone={(n) => {
            close(false);
            onMoved?.(n);
          }}
          sourceId={info?.id ?? ""}
          pageIds={pageIds}
          filing={filing}
        />
      </Dialog>
    );
  }
  const all: Destination[] = [];
  const wanted = fold(query.trim());
  let found: Destination[];
  if (elsewhere) {
    walk(remoteTree, null, [], all);
    found = all.filter(({ item }) => item.kind !== DATABASE_KIND && !remoteTree.isInTrash(item.id));
  } else {
    walk(tree, null, [], all);
    const onlyPages = pages.some((p) => p.kind === "page");
    found = all.filter(
      ({ item }) =>
        !pages.every((p) => p.parent === item.id) &&
        !pages.some((p) => tree.isWithin(item.id, p.id)) &&
        (item.kind !== DATABASE_KIND || (onlyPages && !filing)),
    );
  }
  found = found
    .filter(({ item, path }) => fold(`${path} ${pageLabel(item.title)}`).includes(wanted))
    .slice(0, 50);
  const go = (parent: string | null, label: string) => {
    if (elsewhere) {
      setPending({ parent, label });
      return;
    }
    close(false);
    const moving = new Set(pageIds);
    const index = tree.children(parent).filter((p) => !moving.has(p.id)).length;
    if (filing) {
      const filed = pageIds.filter((id, i) => fileNote(root, id, { parent, index: index + i }));
      if (filed.length > 0) notify(t("Filed: it is now an ordinary page."));
      onMoved?.(filed.length);
      return;
    }
    void movePagesWithValues(root, pageIds, { parent, index }).then((n) => onMoved?.(n));
  };
  const showRoot = elsewhere || filing ? true : pages.some((p) => p.parent !== null);
  return (
    <Dialog
      open
      onOpenChange={close}
      title={title}
      description={t("Choose the destination page, folder or database.")}
    >
      <div className="flex flex-col gap-2">
        {writable && others.length > 0 && (
          <Select
            aria-label={t("Workspace")}
            value={target ?? ""}
            onChange={(event) => {
              setTarget(event.target.value || null);
              setQuery("");
            }}
          >
            <option value="">{info?.name ?? ""}</option>
            {others.map((w) => (
              <option key={w.id} value={w.id}>
                {w.name}
              </option>
            ))}
          </Select>
        )}
        <input
          autoFocus
          aria-label={t("Search a destination")}
          placeholder={t("Search…")}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          className="h-8 rounded-md border border-border bg-bg px-2 outline-none focus:border-accent"
        />
        {/* biome-ignore lint/a11y/noRedundantRoles: Safari drops the list role of unstyled lists */}
        <ul role="list" aria-label={t("Destinations")} className="flex flex-col">
          {showRoot && wanted === "" && (
            <li>
              <button
                type="button"
                className="flex h-8 w-full items-center gap-2 rounded-md px-2 text-left hover:bg-bg-hover"
                onClick={() => go(null, elsewhere?.name ?? "")}
              >
                {t("Root of the workspace")}
              </button>
            </li>
          )}
          {found.map(({ item, path }) => (
            <li key={item.id}>
              <button
                type="button"
                className="flex h-8 w-full items-center gap-2 rounded-md px-2 text-left hover:bg-bg-hover"
                onClick={() => go(item.id, pageLabel(item.title))}
              >
                <ItemIcon item={item} className="shrink-0 text-fg-faint" />
                <span className="truncate">{pageLabel(item.title)}</span>
                {path && <span className="ml-auto truncate text-[12px] text-fg-faint">{path}</span>}
              </button>
            </li>
          ))}
          {found.length === 0 && (
            <li className="px-2 py-1 text-fg-faint">{t("No destination.")}</li>
          )}
        </ul>
      </div>
    </Dialog>
  );
}

interface PendingTransfer {
  /** Destination page or folder, null for the root. */
  parent: string | null;
  /** Its title, or the workspace's name for the root. */
  label: string;
}

/** Moves or copies pages to another workspace through the server (#414). */
export async function transferPages(
  sourceId: string,
  pageIds: readonly string[],
  workspaceId: string,
  parent: string | null,
  mode: "move" | "copy",
): Promise<Record<string, string> | null> {
  try {
    const { data, error } = await api.POST("/api/v1/workspaces/{workspace_id}/transfers", {
      params: { path: { workspace_id: sourceId } },
      body: {
        page_ids: [...pageIds],
        destination_workspace_id: workspaceId,
        parent_id: parent,
        mode,
      },
    });
    if (error || !data) {
      const failure = (error ?? {}) as { code?: unknown; params?: unknown; detail?: string };
      const message = serverMessage(failure.code, failure.params, failure.detail);
      notify(t("Move impossible: {{error}}", { error: message ?? t("server error") }), "error");
      return null;
    }
    return data.ids;
  } catch {
    notify(t("Moving to another workspace needs a connection to the server."), "error");
    return null;
  }
}

function TransferConfirm({
  pending,
  workspace,
  count,
  name,
  online,
  onBack,
  onDone,
  sourceId,
  pageIds,
  filing,
}: {
  pending: PendingTransfer;
  workspace: WorkspaceInfo;
  count: number;
  name: string;
  online: boolean;
  onBack: () => void;
  onDone: (count: number) => void;
  sourceId: string;
  pageIds: readonly string[];
  filing: boolean;
}) {
  const [busy, setBusy] = useState(false);
  const run = async (mode: "move" | "copy") => {
    setBusy(true);
    const ids = await transferPages(sourceId, pageIds, workspace.id, pending.parent, mode);
    setBusy(false);
    if (!ids) return;
    notify(
      mode === "move"
        ? t("Moved to {{workspace}}.", { workspace: workspace.name })
        : t("Copied to {{workspace}}.", { workspace: workspace.name }),
    );
    onDone(Object.keys(ids).length);
    // The page shown moved away: open its copy, in the other workspace.
    const shown = Object.entries(ids).find(([id]) => location.pathname === pagePath(id));
    if (mode === "move" && shown) navigateToPage(shown[1], { replace: true });
  };
  const where =
    pending.parent === null
      ? t("to the root of {{workspace}}", { workspace: workspace.name })
      : t("under “{{page}}” in {{workspace}}", {
          page: pending.label,
          workspace: workspace.name,
        });
  return (
    <div className="flex flex-col gap-3 text-[13px]">
      <p>
        {count === 1
          ? t("“{{name}}” and its subpages go {{where}}.", { name, where })
          : t("{{count}} items and their subpages go {{where}}.", { count, where })}
      </p>
      {!filing && (
        <ul className="list-disc pl-5 text-fg-muted">
          <li>{t("Content, properties, tags, attachments and database rows follow.")}</li>
          <li>{t("On a move, comments and the review date follow too.")}</li>
          <li>
            {t(
              "Page history, watchers and automations do not follow. Synced blocks are no longer synced with the pages left behind.",
            )}
          </li>
          <li>{t("The pages get today as their creation date.")}</li>
          <li>{t("A move deletes the pages from this workspace; links to them follow.")}</li>
        </ul>
      )}
      {!online && (
        <p role="alert" className="text-danger">
          {t("Moving to another workspace needs a connection to the server.")}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <Button onClick={onBack} disabled={busy}>
          {t("Back")}
        </Button>
        {!filing && (
          <Button onClick={() => void run("copy")} disabled={busy || !online}>
            {t("Copy")}
          </Button>
        )}
        <Button variant="primary" onClick={() => void run("move")} disabled={busy || !online}>
          {t("Move")}
        </Button>
      </div>
    </div>
  );
}
