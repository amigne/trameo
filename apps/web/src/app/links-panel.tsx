/**
 * Linked pages (#98, ADR 0056): beside the open page, the pages that link to it and the
 * pages it links to, by their content or by a relation column. The last lists received
 * are kept on the device, so the panel shows them offline.
 */

import { useQuery } from "@tanstack/react-query";
import type { components } from "@trameo/api-client";
import { Button, cn } from "@trameo/ui";
import { Link2, X } from "lucide-react";
import { useState } from "react";
import { api } from "./api.ts";
import { ItemIcon } from "./ItemList.tsx";
import { t } from "./i18n.ts";
import { pageLabel } from "./labels.ts";
import { navigateToPage } from "./navigation.ts";
import { errorMessage } from "./session.tsx";
import { useWorkspace } from "./workspace.tsx";

type PageLinks = components["schemas"]["PageLinksOut"];
type LinkedPage = components["schemas"]["LinkedPageOut"];

const CACHE_PREFIX = "trameo.links.";
const RELATIONS_KEY = "trameo.links.relations";

function cached(pageId: string): PageLinks | undefined {
  try {
    const raw = localStorage.getItem(CACHE_PREFIX + pageId);
    return raw ? (JSON.parse(raw) as PageLinks) : undefined;
  } catch {
    return undefined;
  }
}

function keep(pageId: string, links: PageLinks): void {
  try {
    localStorage.setItem(CACHE_PREFIX + pageId, JSON.stringify(links));
  } catch {
    // Storage full or unavailable: the panel needs the network next time.
  }
}

function relationsShown(): boolean {
  try {
    return localStorage.getItem(RELATIONS_KEY) !== "0";
  } catch {
    return true;
  }
}

/** The links of a page: from the server, else the last lists kept on the device. */
function usePageLinks(pageId: string) {
  return useQuery({
    queryKey: ["page-links", pageId],
    staleTime: 0,
    placeholderData: () => cached(pageId),
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/pages/{page_id}/links", {
        params: { path: { page_id: pageId } },
      });
      if (error || !data) {
        const known = cached(pageId);
        if (known) return known;
        throw new Error(errorMessage(error));
      }
      keep(pageId, data);
      return data;
    },
  });
}

export function LinksPanel({ pageId, onClose }: { pageId: string; onClose: () => void }) {
  const links = usePageLinks(pageId);
  const { tree } = useWorkspace();
  const [relations, setRelations] = useState(relationsShown);
  // The tree knows the current titles and icons, and the pages in the trash.
  const visible = (list: readonly LinkedPage[]) => {
    const seen = new Set<string>();
    return list.filter((link) => {
      if (!relations && link.kind === "relation") return false;
      if (tree.get(link.page_id) && tree.isInTrash(link.page_id)) return false;
      if (seen.has(link.page_id)) return false;
      seen.add(link.page_id);
      return true;
    });
  };
  const incoming = visible(links.data?.incoming ?? []);
  const outgoing = visible(links.data?.outgoing ?? []);

  const item = (link: LinkedPage) => {
    const record = tree.get(link.page_id);
    const title = pageLabel(record?.title ?? link.title);
    return (
      <li key={`${link.page_id}:${link.kind}`}>
        <button
          type="button"
          onClick={() => navigateToPage(link.page_id)}
          className="flex w-full flex-col gap-0.5 rounded-md px-2 py-1.5 text-left hover:bg-bg-hover"
        >
          <span className="flex min-w-0 items-center gap-1.5 text-[13px]">
            <ItemIcon
              item={{ kind: record?.kind ?? "page", icon: record?.icon ?? link.icon ?? null }}
            />
            <span className="truncate">{title}</span>
            {link.kind === "relation" && (
              <span className="ml-auto shrink-0 text-[11px] text-fg-faint">{t("relation")}</span>
            )}
            {link.synced && (
              <span className="ml-auto shrink-0 text-[11px] text-fg-faint">
                {t("in a synced block")}
              </span>
            )}
          </span>
          {link.excerpt && (
            <span className="line-clamp-2 pl-5.5 text-[12px] text-fg-muted">{link.excerpt}</span>
          )}
        </button>
      </li>
    );
  };

  return (
    <aside
      aria-label={t("Linked pages")}
      className="flex w-80 shrink-0 flex-col border-l border-border bg-bg-subtle print:hidden"
    >
      <div className="flex h-11 shrink-0 items-center gap-2 border-b border-border px-3">
        <Link2 className="size-4 text-fg-muted" aria-hidden />
        <h2 className="text-[13px] font-medium">{t("Linked pages")}</h2>
        <Button
          variant="ghost"
          size="icon"
          className="ml-auto"
          aria-label={t("Close the linked pages")}
          onClick={onClose}
        >
          <X className="size-4" />
        </Button>
      </div>
      <label className="flex items-center gap-2 border-b border-border px-3 py-2 text-[12px] text-fg-muted">
        <input
          type="checkbox"
          checked={relations}
          onChange={(event) => {
            setRelations(event.target.checked);
            try {
              localStorage.setItem(RELATIONS_KEY, event.target.checked ? "1" : "0");
            } catch {
              // Not kept: shown again next time.
            }
          }}
        />
        {t("Include relation columns")}
      </label>
      <div className="min-h-0 flex-1 overflow-y-auto p-2">
        {links.isPending ? (
          <p className="px-2 py-1 text-[12px] text-fg-faint">{t("Loading…")}</p>
        ) : links.isError ? (
          <p role="alert" className="px-2 py-1 text-[12px] text-danger">
            {links.error.message}
          </p>
        ) : (
          <>
            <section aria-label={t("Linked from")} className="mb-3">
              <h3 className="px-2 pb-1 text-[12px] font-medium text-fg-faint">
                {t("Linked from")} <span className="tabular-nums">({incoming.length})</span>
              </h3>
              {incoming.length === 0 ? (
                <p className="px-2 text-[12px] text-fg-faint">{t("No page links here.")}</p>
              ) : (
                <ul className="flex flex-col gap-0.5">{incoming.map(item)}</ul>
              )}
            </section>
            <section aria-label={t("Links to")}>
              <h3 className="px-2 pb-1 text-[12px] font-medium text-fg-faint">
                {t("Links to")} <span className="tabular-nums">({outgoing.length})</span>
              </h3>
              {outgoing.length === 0 ? (
                <p className={cn("px-2 text-[12px] text-fg-faint")}>
                  {t("This page links to no page.")}
                </p>
              ) : (
                <ul className="flex flex-col gap-0.5">{outgoing.map(item)}</ul>
              )}
            </section>
          </>
        )}
      </div>
    </aside>
  );
}
