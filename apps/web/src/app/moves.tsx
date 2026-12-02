/**
 * Moves that change where a page's custom values live (#4, #17 slice 6): into a database,
 * out of one, or from one database to another. The values follow by property id; a match by
 * name, a value that would be lost or a required column with no value is asked in a window
 * before the page moves.
 */
import { Button, Dialog } from "@trameo/ui";
import {
  clearSource,
  DATABASE_KIND,
  databaseOf,
  isSilent,
  type MoveDecisions,
  type MovePlan,
  type MoveTarget,
  missingAfter,
  movePage,
  type PageRecord,
  type PropertySnapshot,
  type PropertyValue,
  planMove,
  readProperties,
  readTree,
  type TreeSnapshot,
  valuesIn,
  writeDestination,
} from "@trameo/workspace";
import { useState, useSyncExternalStore } from "react";
import type * as Y from "yjs";
import { ItemIcon } from "./ItemList.tsx";
import { ValueDisplay, ValueEditor } from "./properties.tsx";
import { holdDocument } from "./sync.ts";
import { notify } from "./toasts.tsx";
import { pageLabel } from "./workspace.tsx";

interface Question {
  page: string;
  /** Name of the destination: a database title, or null for a page outside databases. */
  destination: string | null;
  plan: MovePlan;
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
  const tree = readTree(root);
  const from = databaseOf(tree, pageId);
  const parent = target.parent === null ? null : tree.get(target.parent);
  const to = parent?.kind === DATABASE_KIND ? parent.id : null;
  // Only pages become rows: a folder or a database dropped on a database stays outside.
  if (to !== null && tree.get(pageId)?.kind !== "page") {
    notify("Seules des pages peuvent devenir des lignes d'une base.");
    return false;
  }
  if (from === to) return movePage(root, pageId, target);

  const held = await Promise.all([from, to].map((id) => (id ? holdDocument(id) : null)));
  try {
    const source = held[0]?.doc ?? root;
    const destination = held[1]?.doc ?? root;
    const properties = readProperties(destination);
    const plan = planMove(readProperties(source), valuesIn(source, pageId), properties);
    let decisions: MoveDecisions = {};
    if (!isSilent(plan)) {
      const answer = await ask({
        page: pageLabel(tree.get(pageId)?.title ?? ""),
        destination: to ? pageLabel(tree.get(to)?.title ?? "") : null,
        plan,
        properties,
        doc: destination,
      });
      if (answer === null) return false;
      decisions = answer;
    }
    // Destination first, then the parent, then the source (#4, point 6).
    writeDestination(source, destination, pageId, plan, decisions, to ? "always" : "filled");
    if (!movePage(root, pageId, target)) return false;
    clearSource(source, pageId);
    return true;
  } catch (error) {
    notify(`Déplacement impossible : ${error instanceof Error ? error.message : error}`, "error");
    return false;
  } finally {
    for (const document of held) document?.release();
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
  const kind = q.destination ? "colonne" : "propriété de l'espace";
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && q.answer(null)}
      title={`Déplacer « ${q.page} »`}
      description={
        q.destination
          ? `Vers la base « ${q.destination} » : les valeurs de la page la suivent.`
          : "Hors de la base : les valeurs de la page la suivent."
      }
    >
      <div className="flex flex-col gap-4">
        {q.plan.matches.length > 0 && (
          <section aria-label="Correspondances" className="flex flex-col gap-1.5">
            <h3 className="font-medium text-fg">Correspondances par nom</h3>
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
                  « {m.from.name} » vers la {kind} « {m.to.name} »
                </span>
                <span className="ml-auto truncate text-fg-muted">
                  <ValueDisplay property={m.from} value={m.value} />
                </span>
              </label>
            ))}
          </section>
        )}
        {q.plan.losses.length > 0 && (
          <section aria-label="Valeurs sans équivalent" className="flex flex-col gap-2">
            <h3 className="font-medium text-fg">Sans équivalent</h3>
            {q.plan.losses.map((l) => (
              <fieldset key={l.property.id} className="flex flex-col gap-1">
                <legend className="flex w-full items-center gap-2">
                  « {l.property.name} »
                  <span className="ml-auto truncate text-fg-muted">
                    <ValueDisplay property={l.property} value={l.value} />
                  </span>
                </legend>
                <label className="flex items-center gap-2 pl-2">
                  <input
                    type="radio"
                    name={`loss-${l.property.id}`}
                    checked={!dropped.has(l.property.id)}
                    onChange={() => setDropped((s) => toggle(s, l.property.id, false))}
                  />
                  Créer la {kind} « {l.property.name} »
                </label>
                <label className="flex items-center gap-2 pl-2 text-danger">
                  <input
                    type="radio"
                    name={`loss-${l.property.id}`}
                    checked={dropped.has(l.property.id)}
                    onChange={() => setDropped((s) => toggle(s, l.property.id, true))}
                  />
                  Abandonner la valeur
                </label>
              </fieldset>
            ))}
          </section>
        )}
        {q.plan.missing.length > 0 && (
          <section aria-label="Colonnes obligatoires" className="flex flex-col gap-1.5">
            <h3 className="font-medium text-fg">Colonnes obligatoires</h3>
            {q.plan.missing.map((column) => {
              const filled = !missing.some((m) => m.id === column.id);
              return (
                <div key={column.id} className="grid grid-cols-[9rem_1fr] items-center gap-2">
                  <span className={filled ? "text-fg-muted" : "text-danger"}>{column.name} *</span>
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
          <Button onClick={() => q.answer(null)}>Annuler</Button>
          <Button
            variant="primary"
            disabled={missing.length > 0}
            onClick={() => q.answer(decisions)}
          >
            Déplacer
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

/** "Move to…" from the page menu: the way out of a database, whose rows the sidebar hides. */
export function MoveToDialog({
  root,
  pageId,
  open,
  onOpenChange,
}: {
  root: Y.Doc;
  pageId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const [query, setQuery] = useState("");
  if (!open) return null;
  const tree = readTree(root);
  const page = tree.get(pageId);
  if (!page) return null;
  const all: Destination[] = [];
  walk(tree, null, [], all);
  const wanted = fold(query.trim());
  const found = all
    .filter(
      ({ item }) =>
        item.id !== page.parent &&
        !tree.isWithin(item.id, pageId) &&
        (item.kind !== DATABASE_KIND || page.kind === "page"),
    )
    .filter(({ item, path }) => fold(`${path} ${pageLabel(item.title)}`).includes(wanted))
    .slice(0, 50);
  const go = (parent: string | null) => {
    onOpenChange(false);
    setQuery("");
    void movePageWithValues(root, pageId, { parent, index: tree.children(parent).length });
  };
  return (
    <Dialog
      open
      onOpenChange={onOpenChange}
      title={`Déplacer « ${pageLabel(page.title)} »`}
      description="Choisissez la page, le dossier ou la base de destination."
    >
      <div className="flex flex-col gap-2">
        <input
          autoFocus
          aria-label="Rechercher une destination"
          placeholder="Rechercher…"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          className="h-8 rounded-md border border-border bg-bg px-2 outline-none focus:border-accent"
        />
        {/* biome-ignore lint/a11y/noRedundantRoles: Safari drops the list role of unstyled lists */}
        <ul role="list" aria-label="Destinations" className="flex flex-col">
          {page.parent !== null && wanted === "" && (
            <li>
              <button
                type="button"
                className="flex h-8 w-full items-center gap-2 rounded-md px-2 text-left hover:bg-bg-hover"
                onClick={() => go(null)}
              >
                Racine de l'espace
              </button>
            </li>
          )}
          {found.map(({ item, path }) => (
            <li key={item.id}>
              <button
                type="button"
                className="flex h-8 w-full items-center gap-2 rounded-md px-2 text-left hover:bg-bg-hover"
                onClick={() => go(item.id)}
              >
                <ItemIcon item={item} className="shrink-0 text-fg-faint" />
                <span className="truncate">{pageLabel(item.title)}</span>
                {path && <span className="ml-auto truncate text-[12px] text-fg-faint">{path}</span>}
              </button>
            </li>
          ))}
          {found.length === 0 && <li className="px-2 py-1 text-fg-faint">Aucune destination.</li>}
        </ul>
      </div>
    </Dialog>
  );
}
