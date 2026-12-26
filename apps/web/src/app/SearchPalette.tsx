/**
 * Search palette (Ctrl K, ADR 0021): titles of the open workspace at once, then the
 * full-text hits of the server (content, properties, tags, database rows) as they come,
 * then, once typing pauses, the pages found by meaning (ADR 0033) when the instance has an
 * index. Offline, only the titles are searched.
 */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Kbd, Palette } from "@trameo/ui";
import { Search } from "lucide-react";
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api.ts";
import { ItemIcon } from "./ItemList.tsx";
import { t } from "./i18n.ts";
import { navigateToPage } from "./navigation.ts";
import { meaningResults, mergeResults, type SearchResult } from "./search-results.ts";
import { openPageInNewTab } from "./tabs.tsx";
import { useWorkspace } from "./workspace.tsx";

const DEBOUNCE_MS = 180;
// Searching by meaning costs a request to the AI provider: only once typing pauses.
const MEANING_DEBOUNCE_MS = 700;
const MEANING_MIN_CHARS = 3;
const NO_MARKS = { start: "\u0002", end: "\u0003" };

function useDebounced<T>(value: T, delay: number): T {
  const [current, setCurrent] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setCurrent(value), delay);
    return () => window.clearTimeout(timer);
  }, [value, delay]);
  return current;
}

export function SearchPalette({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  return (
    <Palette open={open} onOpenChange={onOpenChange} label={t("Search")}>
      {open && <SearchBody onClose={() => onOpenChange(false)} />}
    </Palette>
  );
}

function SearchBody({ onClose }: { onClose: () => void }) {
  const { info, tree } = useWorkspace();
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const list = useRef<HTMLDivElement>(null);
  const wanted = useDebounced(query.trim(), DEBOUNCE_MS);
  const workspaceId = info?.id ?? null;

  const server = useQuery({
    queryKey: ["search", workspaceId, wanted],
    enabled: workspaceId !== null && wanted !== "",
    placeholderData: keepPreviousData,
    staleTime: 5_000,
    retry: false,
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/search", {
        params: { query: { q: wanted, workspace_id: workspaceId, limit: 20 } },
      });
      if (error || !data) throw new Error("search unavailable");
      return data;
    },
  });

  const pause = useDebounced(query.trim(), MEANING_DEBOUNCE_MS);
  const meaning = useQuery({
    queryKey: ["search", "meaning", workspaceId, pause],
    enabled: workspaceId !== null && pause.length >= MEANING_MIN_CHARS && !server.isError,
    staleTime: 60_000,
    retry: false,
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/search/semantic", {
        params: { query: { q: pause, workspace_id: workspaceId, limit: 8 } },
      });
      if (error || !data) throw new Error("search unavailable");
      return data;
    },
  });

  const results = useMemo<SearchResult[]>(() => {
    if (query.trim() === "") return [];
    const data = wanted !== "" ? server.data : undefined;
    const lexical = mergeResults(
      tree,
      query,
      data?.hits ?? null,
      data ? { start: data.mark_start, end: data.mark_end } : NO_MARKS,
    );
    // Only the answer to what is typed now: a stale one would jump in after an edit.
    const current = pause === query.trim() ? meaning.data?.hits : undefined;
    return [...lexical, ...meaningResults(tree, current ?? null, lexical)];
  }, [tree, query, wanted, server.data, pause, meaning.data]);

  // biome-ignore lint/correctness/useExhaustiveDependencies: back to the first result for each new query.
  useEffect(() => setActive(0), [query]);
  useEffect(() => {
    list.current
      ?.querySelector<HTMLElement>(`[data-index="${active}"]`)
      ?.scrollIntoView({ block: "nearest" });
  }, [active]);

  /** Opens a result; in a new tab (#186) with Ctrl/⌘ or the middle button. */
  const open = (result: SearchResult | undefined, newTab = false) => {
    if (!result) return;
    onClose();
    if (newTab) openPageInNewTab(result.id);
    else navigateToPage(result.id);
  };

  const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive((i) => Math.min(i + 1, Math.max(results.length - 1, 0)));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((i) => Math.max(i - 1, 0));
    } else if (event.key === "Enter" && !event.nativeEvent.isComposing) {
      event.preventDefault();
      open(results[active], event.ctrlKey || event.metaKey);
    }
  };

  const offline = server.isError;
  const searching = (server.isFetching && wanted !== "") || meaning.isFetching;
  return (
    <>
      <div className="flex items-center gap-2 border-b border-border px-4">
        <Search aria-hidden className="size-4 shrink-0 text-fg-faint" />
        <input
          // biome-ignore lint/a11y/noAutofocus: the palette exists to type a search.
          autoFocus
          role="combobox"
          aria-expanded={results.length > 0}
          aria-controls="trameo-search-results"
          aria-activedescendant={results[active] ? `trameo-search-${active}` : undefined}
          aria-label={t("Search the workspace")}
          placeholder={t("Search pages, their content, their properties…")}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          onKeyDown={onKeyDown}
          className="h-12 min-w-0 flex-1 bg-transparent text-[15px] text-fg outline-none placeholder:text-fg-faint"
        />
        {searching && <span className="text-[12px] text-fg-faint">{t("Searching…")}</span>}
      </div>
      <div
        ref={list}
        id="trameo-search-results"
        role="listbox"
        aria-label={t("Results")}
        className="min-h-0 flex-1 overflow-y-auto p-1.5"
      >
        {query.trim().toLowerCase() === "trameo" && (
          <p className="px-2.5 py-1.5 text-[12px] text-fg-muted italic">Vous y êtes déjà.</p>
        )}
        {results.map((result, index) => (
          <Fragment key={result.id}>
            {result.byMeaning && !results[index - 1]?.byMeaning && (
              <p className="px-2.5 pt-3 pb-1 text-[11px] font-medium tracking-wide text-fg-faint uppercase">
                {t("Found by meaning")}
              </p>
            )}
            <div
              tabIndex={-1}
              id={`trameo-search-${index}`}
              data-index={index}
              role="option"
              aria-selected={index === active}
              className={
                index === active
                  ? "flex cursor-pointer gap-2.5 rounded-md bg-bg-active px-2.5 py-2"
                  : "flex cursor-pointer gap-2.5 rounded-md px-2.5 py-2 hover:bg-bg-hover"
              }
              onMouseMove={() => setActive(index)}
              onClick={(event) => open(result, event.ctrlKey || event.metaKey)}
              onAuxClick={(event) => {
                if (event.button === 1) open(result, true);
              }}
              onKeyDown={() => {}}
            >
              <ItemIcon item={result} className="mt-0.5 text-fg-faint" />
              <div className="min-w-0 flex-1">
                <div className="flex min-w-0 items-baseline gap-2">
                  <span className="truncate font-medium text-fg">{result.title}</span>
                  {result.path && (
                    <span className="truncate text-[12px] text-fg-faint">{result.path}</span>
                  )}
                </div>
                {result.snippet.length > 0 && (
                  <p className="mt-0.5 line-clamp-2 text-[12px] text-fg-muted">
                    {result.snippet.map((piece, i) =>
                      piece.mark ? (
                        // biome-ignore lint/suspicious/noArrayIndexKey: pieces never move.
                        <mark key={i} className="rounded-sm bg-accent-subtle px-0.5 text-fg">
                          {piece.text}
                        </mark>
                      ) : (
                        // biome-ignore lint/suspicious/noArrayIndexKey: pieces never move.
                        <span key={i}>{piece.text}</span>
                      ),
                    )}
                  </p>
                )}
              </div>
            </div>
          </Fragment>
        ))}
        {query.trim() !== "" && results.length === 0 && !searching && (
          <p className="px-2.5 py-6 text-center text-fg-faint">{t("No results.")}</p>
        )}
        {query.trim() === "" && (
          <p className="px-2.5 py-6 text-center text-fg-faint">
            {t("Titles, page content, properties, tags and database rows.")}
          </p>
        )}
      </div>
      <div className="flex items-center gap-3 border-t border-border px-4 py-2 text-[12px] text-fg-faint">
        <span>
          <Kbd>↑</Kbd> <Kbd>↓</Kbd> {t("navigate")}
        </span>
        <span>
          <Kbd>{t("Enter")}</Kbd> {t("open")}
        </span>
        <span>
          <Kbd>{t("Esc")}</Kbd> {t("close")}
        </span>
        {offline && <span className="ml-auto">{t("Offline: titles only")}</span>}
      </div>
    </>
  );
}
