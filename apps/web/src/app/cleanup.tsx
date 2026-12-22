/**
 * Cleanup of a workspace (#114): pages that look like duplicates (merged into one, or
 * dismissed), links to pages that are gone or in the trash, and pages at the root that
 * nothing links to. Each item opens, gets fixed, or is dismissed for every member.
 */

import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { Schemas } from "@trameo/api-client";
import { Button, Dialog } from "@trameo/ui";
import { restorePage, trashPage } from "@trameo/workspace";
import { useState } from "react";
import { api } from "./api.ts";
import { t } from "./i18n.ts";
import { pageLabel } from "./labels.ts";
import { navigateToPage } from "./navigation.ts";
import { errorMessage } from "./session.tsx";
import { useWorkspace } from "./workspace.tsx";

type Cleanup = Schemas["CleanupOut"];

function Section({
  title,
  hint,
  empty,
  children,
}: {
  title: string;
  hint: string;
  empty: boolean;
  children: React.ReactNode;
}) {
  return (
    <section className="flex flex-col gap-1.5" aria-label={title}>
      <h3 className="text-[13px] font-semibold">{title}</h3>
      <p className="text-[12px] text-fg-faint">{hint}</p>
      {empty ? <p className="text-[12px] text-fg-muted">{t("Nothing to clean up.")}</p> : children}
    </section>
  );
}

export function CleanupDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const { info, doc, tree } = useWorkspace();
  const queryClient = useQueryClient();
  const workspaceId = info?.id ?? "";
  const key = ["cleanup", workspaceId];
  const [error, setError] = useState<string | null>(null);
  const [kept, setKept] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const found = useQuery({
    queryKey: key,
    enabled: open && workspaceId !== "",
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/workspaces/{workspace_id}/cleanup", {
        params: { path: { workspace_id: workspaceId } },
      });
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
  });
  const refresh = () => queryClient.invalidateQueries({ queryKey: key });
  const run = async (call: () => Promise<{ error?: unknown }>) => {
    setBusy(true);
    const result = await call();
    setBusy(false);
    setError(result.error ? errorMessage(result.error) : null);
    await refresh();
  };
  const dismiss = (item: string) =>
    run(() =>
      api.POST("/api/v1/workspaces/{workspace_id}/cleanup/dismiss", {
        params: { path: { workspace_id: workspaceId } },
        body: { key: item },
      }),
    );
  const open_ = (pageId: string) => {
    onOpenChange(false);
    navigateToPage(pageId);
  };
  const where = (parentId: string | null | undefined) => {
    const parent = parentId ? tree.get(parentId) : undefined;
    return parent ? t("in {{name}}", { name: pageLabel(parent.title) }) : t("at the root");
  };
  const data: Cleanup | undefined = found.data;

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={t("Clean up the workspace")}
      description={t(
        "Duplicates, dead links and forgotten pages. Dismissed items are hidden for every member.",
      )}
      className="max-w-2xl"
    >
      {error && (
        <p role="alert" className="text-[12px] text-danger">
          {error}
        </p>
      )}
      {!data ? (
        <p className="text-fg-muted">{found.isError ? String(found.error) : t("Loading…")}</p>
      ) : (
        <div className="flex max-h-[70vh] flex-col gap-5 overflow-y-auto pr-1">
          <Section
            title={t("Possible duplicates")}
            hint={t(
              "Pages with the same title. Merging adds the content of the others at the end of the page kept, makes their links lead to it, and puts them in the trash.",
            )}
            empty={data.duplicates.length === 0}
          >
            <ul className="flex flex-col gap-2">
              {data.duplicates.map((group) => {
                const chosen = kept[group.key] ?? group.pages[0]?.page_id ?? "";
                return (
                  <li
                    key={group.key}
                    className="flex flex-col gap-1 rounded-md border border-border p-2"
                  >
                    {group.pages.map((page) => (
                      <label key={page.page_id} className="flex items-center gap-2 text-[13px]">
                        <input
                          type="radio"
                          name={group.key}
                          checked={chosen === page.page_id}
                          onChange={() => setKept({ ...kept, [group.key]: page.page_id })}
                          aria-label={t("Keep {{name}}", { name: pageLabel(page.title) })}
                        />
                        <button
                          type="button"
                          className="min-w-0 truncate text-left hover:underline"
                          onClick={() => open_(page.page_id)}
                        >
                          {page.icon ? `${page.icon} ` : ""}
                          {pageLabel(page.title)}
                        </button>
                        <span className="shrink-0 text-[12px] text-fg-faint">
                          {where(page.parent_id)}
                        </span>
                      </label>
                    ))}
                    <div className="flex gap-2 pt-1">
                      <Button
                        size="sm"
                        variant="primary"
                        disabled={busy}
                        onClick={() =>
                          void run(async () => {
                            for (const page of group.pages) {
                              if (page.page_id === chosen) continue;
                              const result = await api.POST("/api/v1/pages/{page_id}/merge", {
                                params: { path: { page_id: chosen } },
                                body: { page_id: page.page_id },
                              });
                              if (result.error) return result;
                            }
                            return {};
                          })
                        }
                      >
                        {t("Merge into the page kept")}
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={busy}
                        onClick={() => void dismiss(group.key)}
                      >
                        {t("Not duplicates")}
                      </Button>
                    </div>
                  </li>
                );
              })}
            </ul>
          </Section>
          <Section
            title={t("Dead links")}
            hint={t("Links to a page that was deleted or is in the trash.")}
            empty={data.dead_links.length === 0}
          >
            <ul className="flex flex-col divide-y divide-border">
              {data.dead_links.map((link) => (
                <li key={link.key} className="flex items-center gap-2 py-1.5 text-[13px]">
                  <div className="min-w-0 flex-1">
                    <button
                      type="button"
                      className="truncate text-left font-medium hover:underline"
                      onClick={() => open_(link.source.page_id)}
                    >
                      {pageLabel(link.source.title)}
                    </button>
                    <p className="truncate text-[12px] text-fg-muted">
                      {link.target_title === null
                        ? t("Links to a deleted page")
                        : t("Links to “{{name}}”, in the trash", {
                            name: pageLabel(link.target_title),
                          })}
                      {link.excerpt ? ` · ${link.excerpt}` : ""}
                    </p>
                  </div>
                  {link.target_title !== null && doc && (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => {
                        restorePage(doc, link.target_id);
                        void refresh();
                      }}
                    >
                      {t("Restore the page")}
                    </Button>
                  )}
                  <Button size="sm" variant="ghost" onClick={() => open_(link.source.page_id)}>
                    {t("Open")}
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={busy}
                    onClick={() => void dismiss(link.key)}
                  >
                    {t("Dismiss")}
                  </Button>
                </li>
              ))}
            </ul>
          </Section>
          <Section
            title={t("Orphan pages")}
            hint={t("Pages at the root, without subpages, that no page links to.")}
            empty={data.orphans.length === 0}
          >
            <ul className="flex flex-col divide-y divide-border">
              {data.orphans.map((orphan) => (
                <li key={orphan.key} className="flex items-center gap-2 py-1.5 text-[13px]">
                  <button
                    type="button"
                    className="min-w-0 flex-1 truncate text-left hover:underline"
                    onClick={() => open_(orphan.page.page_id)}
                  >
                    {orphan.page.icon ? `${orphan.page.icon} ` : ""}
                    {pageLabel(orphan.page.title)}
                  </button>
                  {doc && (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => {
                        trashPage(doc, orphan.page.page_id);
                        void refresh();
                      }}
                    >
                      {t("Move to the trash")}
                    </Button>
                  )}
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={busy}
                    onClick={() => void dismiss(orphan.key)}
                  >
                    {t("Dismiss")}
                  </Button>
                </li>
              ))}
            </ul>
          </Section>
          <div>
            <Button
              size="sm"
              variant="ghost"
              disabled={busy}
              onClick={() =>
                void run(() =>
                  api.DELETE("/api/v1/workspaces/{workspace_id}/cleanup/dismiss", {
                    params: { path: { workspace_id: workspaceId } },
                  }),
                )
              }
            >
              {t("Show dismissed items again")}
            </Button>
          </div>
        </div>
      )}
    </Dialog>
  );
}
