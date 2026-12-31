/**
 * Collections (ADR 0020, #25): the sidebar section, the collection page (name, rules,
 * sort, pages) and the "Add to a collection" sub-menu of a page.
 */
import {
  Button,
  MenuItem,
  MenuSeparator,
  MenuSub,
  MenuSubContent,
  MenuSubTrigger,
} from "@trameo/ui";
import {
  addToCollection,
  type CollectionMatch,
  type CollectionRecord,
  CREATED_COLUMN,
  collectionPages,
  collectionsOf,
  createCollection,
  deleteCollection,
  MAX_COLLECTION_NAME,
  readCollections,
  removeFromCollection,
  renameCollection,
  setCollectionMatch,
  setCollectionRules,
  setCollectionSort,
  TAGS_COLUMN,
  TITLE_COLUMN,
  type ViewFilter,
} from "@trameo/workspace";
import { Layers, Plus, Trash2, X } from "lucide-react";
import { type FormEvent, useEffect, useMemo, useState, useSyncExternalStore } from "react";
import type * as Y from "yjs";
import { type ColumnChoice, columnChoices, FilterRow } from "./DatabaseViewBar.tsx";
import { useDocumentTitle } from "./document-title.ts";
import { CenteredMessage, Header } from "./Header.tsx";
import { ItemList } from "./ItemList.tsx";
import { t } from "./i18n.ts";
import { useMoment } from "./moment.ts";
import { navigate, navigateToPage } from "./navigation.ts";
import { useMembers } from "./people.ts";
import { pageLabel, useProperties, useWorkspace } from "./workspace.tsx";

export function collectionPath(id: string): string {
  return `/collections/${id}`;
}

const EMPTY: CollectionRecord[] = [];

/** Collections of the root document, kept up to date. */
export function useCollections(doc: Y.Doc | null): readonly CollectionRecord[] {
  const store = useMemo(() => {
    let snapshot = doc ? readCollections(doc) : EMPTY;
    return {
      subscribe(onChange: () => void) {
        if (!doc) return () => {};
        const map = collectionsOf(doc);
        const refresh = () => {
          snapshot = readCollections(doc);
          onChange();
        };
        map.observeDeep(refresh);
        refresh();
        return () => map.unobserveDeep(refresh);
      },
      get: () => snapshot,
    };
  }, [doc]);
  return useSyncExternalStore(store.subscribe, store.get);
}

export function createCollectionAndOpen(doc: Y.Doc) {
  const id = createCollection(doc, t("New collection"));
  navigate(collectionPath(id));
}

// --- Page menu ----------------------------------------------------------------------

/** "Add to a collection" sub-menu: the manual lists the page belongs to, checked. */
export function CollectionSub({ pageId }: { pageId: string }) {
  const { doc } = useWorkspace();
  const collections = useCollections(doc);
  if (!doc) return null;
  return (
    <MenuSub>
      <MenuSubTrigger icon={Layers}>{t("Add to a collection")}</MenuSubTrigger>
      <MenuSubContent aria-label={t("Collections")}>
        {collections.map((c) => {
          const inside = c.pages.has(pageId);
          return (
            <MenuItem
              key={c.id}
              aria-checked={inside}
              onSelect={() =>
                inside
                  ? removeFromCollection(doc, c.id, pageId)
                  : addToCollection(doc, c.id, pageId)
              }
            >
              <span className="flex-1">{c.name}</span>
              {inside && <span aria-hidden>✓</span>}
            </MenuItem>
          );
        })}
        {collections.length > 0 && <MenuSeparator />}
        <MenuItem
          icon={Plus}
          onSelect={() => {
            const id = createCollection(doc, t("New collection"), { pages: [pageId] });
            navigate(collectionPath(id));
          }}
        >
          {t("New collection…")}
        </MenuItem>
      </MenuSubContent>
    </MenuSub>
  );
}

// --- Collection page ----------------------------------------------------------------

const BUILT_IN: readonly ColumnChoice[] = [
  {
    id: TAGS_COLUMN,
    get name() {
      return t("Tags");
    },
    type: "tags",
  },
  {
    id: CREATED_COLUMN,
    get name() {
      return t("Created");
    },
    type: "date",
  },
];

const selectClass =
  "h-7 min-w-0 rounded-md border border-border bg-bg px-1.5 text-[13px] outline-none focus:border-accent";

export function CollectionView({
  collectionId,
  onExpand,
}: {
  collectionId: string;
  onExpand?: (() => void) | undefined;
}) {
  const { doc, tree, tags, canWrite, settled, synced } = useWorkspace();
  const collections = useCollections(doc);
  const properties = useProperties(doc);
  const members = useMembers();
  const collection = collections.find((c) => c.id === collectionId);
  const [name, setName] = useState(collection?.name ?? "");
  const [confirmDelete, setConfirmDelete] = useState(false);
  useEffect(() => {
    if (collection) setName(collection.name);
  }, [collection]);
  useDocumentTitle(collection?.name ?? t("Collection"));
  // Rules and sorts may read `today()`.
  useMoment();

  if (!collection || !doc) {
    return (
      <>
        <Header onExpand={onExpand} crumbs={[]} synced={settled} />
        <CenteredMessage>
          {settled ? (
            <>
              <p>{t("This collection does not exist, or it was deleted.")}</p>
              <Button onClick={() => navigate("/")}>{t("Back to home")}</Button>
            </>
          ) : (
            <p>{t("Loading…")}</p>
          )}
        </CenteredMessage>
      </>
    );
  }

  const pages = collectionPages(collection, tree, properties, tags, members.name);
  const manual = [...collection.pages]
    .map((id) => tree.get(id))
    .filter((p) => p !== undefined && p.kind === "page" && !tree.isInTrash(p.id));
  const rename = (event?: FormEvent) => {
    event?.preventDefault();
    renameCollection(doc, collection.id, name);
    if (!name.trim()) setName(collection.name);
  };
  const setRules = (rules: ViewFilter[]) => setCollectionRules(doc, collection.id, rules);
  const sortChoices = columnChoices(properties, [
    { id: CREATED_COLUMN, name: t("Created"), type: "date" },
  ]);
  const tagChoices = tags.tags.map((t) => ({ id: t.id, name: t.name }));

  return (
    <>
      <Header
        onExpand={onExpand}
        crumbs={[
          {
            id: `collection-${collection.id}`,
            label: t("Collection: {{name}}", { name: collection.name }),
          },
        ]}
        synced={synced}
      />
      <main data-tab-scroll className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[960px] px-6 pt-16 pb-32 sm:px-12">
          <div className="mb-2 flex items-center gap-2 text-[13px] text-fg-muted">
            <Layers className="size-4" />
            {t("Collection")}
          </div>
          {canWrite ? (
            <form onSubmit={rename} className="mb-4">
              <input
                aria-label={t("Collection name")}
                value={name}
                maxLength={MAX_COLLECTION_NAME}
                onChange={(event) => setName(event.target.value)}
                onBlur={() => rename()}
                className="w-full bg-transparent text-[32px] leading-tight font-semibold tracking-tight outline-none"
              />
            </form>
          ) : (
            <h1 className="mb-4 text-[32px] leading-tight font-semibold tracking-tight">
              {collection.name}
            </h1>
          )}

          <section
            aria-label={t("Collection rules")}
            className="mb-6 flex flex-col gap-1.5 rounded-lg border border-border p-3"
          >
            <div className="flex flex-wrap items-center gap-2 text-[13px] text-fg-muted">
              {collection.rules.length === 0 ? (
                <span>{t("No rule: only the pages added by hand are listed.")}</span>
              ) : (
                <>
                  <span>{t("Pages that meet")}</span>
                  <select
                    aria-label={t("Combination of the rules")}
                    className={selectClass}
                    disabled={!canWrite}
                    value={collection.match}
                    onChange={(event) =>
                      setCollectionMatch(doc, collection.id, event.target.value as CollectionMatch)
                    }
                  >
                    <option value="all">{t("all these rules")}</option>
                    <option value="any">{t("at least one of these rules")}</option>
                  </select>
                </>
              )}
            </div>
            {collection.rules.map((rule, index) =>
              canWrite ? (
                <FilterRow
                  // biome-ignore lint/suspicious/noArrayIndexKey: rules have no id; their place is their identity
                  key={index}
                  filter={rule}
                  columns={properties}
                  extra={BUILT_IN}
                  tags={tagChoices}
                  onChange={(next) =>
                    setRules(collection.rules.map((r, i) => (i === index ? next : r)))
                  }
                  onRemove={() => setRules(collection.rules.filter((_, i) => i !== index))}
                />
              ) : (
                // biome-ignore lint/suspicious/noArrayIndexKey: idem
                <code key={index} className="text-[12px] text-fg-muted">
                  {rule.property} {rule.op} {rule.value ?? ""}
                </code>
              ),
            )}
            {canWrite && (
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() =>
                    setRules([
                      ...collection.rules,
                      tagChoices[0]
                        ? { property: TAGS_COLUMN, op: "contains", value: tagChoices[0].id }
                        : { property: TITLE_COLUMN, op: "contains" },
                    ])
                  }
                >
                  <Plus className="size-3.5" />
                  {t("Add a rule")}
                </Button>
                <label className="ml-auto flex items-center gap-1.5 text-[13px] text-fg-muted">
                  {t("Sort by")}
                  <select
                    aria-label={t("Sort of the collection")}
                    className={selectClass}
                    value={collection.sort?.property ?? ""}
                    onChange={(event) => {
                      const property = event.target.value;
                      setCollectionSort(
                        doc,
                        collection.id,
                        property
                          ? { property, direction: collection.sort?.direction ?? "asc" }
                          : null,
                      );
                    }}
                  >
                    <option value="">{t("tree order")}</option>
                    {sortChoices.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                  </select>
                  {collection.sort && (
                    <select
                      aria-label={t("Sort direction")}
                      className={selectClass}
                      value={collection.sort.direction}
                      onChange={(event) =>
                        setCollectionSort(doc, collection.id, {
                          property: collection.sort?.property ?? TITLE_COLUMN,
                          direction: event.target.value === "desc" ? "desc" : "asc",
                        })
                      }
                    >
                      <option value="asc">{t("ascending")}</option>
                      <option value="desc">{t("descending")}</option>
                    </select>
                  )}
                </label>
              </div>
            )}
          </section>

          {pages.length === 0 ? (
            <p className="border-t border-border pt-4 text-fg-faint">{t("No pages.")}</p>
          ) : (
            <ItemList
              items={pages}
              tree={tree}
              tags={tags}
              showLocation
              label={t("Pages of the collection {{name}}", { name: collection.name })}
            />
          )}

          {manual.length > 0 && (
            <section aria-label={t("Added by hand")} className="mt-8">
              <h2 className="mb-2 text-[13px] font-medium text-fg-muted">{t("Added by hand")}</h2>
              <ul className="flex flex-col gap-px">
                {manual.map((page) =>
                  page ? (
                    <li key={page.id} className="flex items-center gap-2 text-[13px]">
                      <button
                        type="button"
                        className="min-w-0 truncate text-left hover:underline"
                        onClick={() => navigateToPage(page.id)}
                      >
                        {pageLabel(page.title)}
                      </button>
                      {canWrite && (
                        <button
                          type="button"
                          aria-label={t("Remove {{name}} from the collection", {
                            name: pageLabel(page.title),
                          })}
                          className="grid size-6 place-items-center rounded text-fg-faint hover:bg-bg-hover hover:text-fg"
                          onClick={() => removeFromCollection(doc, collection.id, page.id)}
                        >
                          <X className="size-3.5" />
                        </button>
                      )}
                    </li>
                  ) : null,
                )}
              </ul>
            </section>
          )}

          {canWrite && (
            <div className="mt-10 flex items-center gap-2 border-t border-border pt-4">
              {confirmDelete ? (
                <>
                  <span className="text-[13px] text-fg-muted">
                    {t("Delete this collection? Its pages stay where they are.")}
                  </span>
                  <Button
                    size="sm"
                    className="border-danger text-danger"
                    onClick={() => {
                      deleteCollection(doc, collection.id);
                      navigate("/");
                    }}
                  >
                    {t("Yes, delete")}
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => setConfirmDelete(false)}>
                    {t("Cancel")}
                  </Button>
                </>
              ) : (
                <Button size="sm" onClick={() => setConfirmDelete(true)}>
                  <Trash2 className="size-3.5" />
                  {t("Delete the collection")}
                </Button>
              )}
            </div>
          )}
        </div>
      </main>
    </>
  );
}
