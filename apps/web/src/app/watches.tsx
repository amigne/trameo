/**
 * Watched pages (#89): watch a page (with or without its subpages) from its menu, the
 * whole workspace and the list of what one watches in the notification settings.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { Button, MenuItem } from "@trameo/ui";
import { Eye, EyeOff } from "lucide-react";
import { api } from "./api.ts";
import { t } from "./i18n.ts";
import { navigateToPage } from "./navigation.ts";
import { useWorkspace } from "./workspace.tsx";

const watchKey = (pageId: string) => ["watch", pageId];
const WATCHES_KEY = ["watches"];

/** The watch items of a page's menu; nothing without a network. */
export function PageWatchItems({ pageId, hasSubpages }: { pageId: string; hasSubpages: boolean }) {
  const queryClient = useQueryClient();
  const { data } = useQuery({
    queryKey: watchKey(pageId),
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/pages/{page_id}/watch", {
        params: { path: { page_id: pageId } },
      });
      if (error || !data) throw new Error("watch unavailable");
      return data;
    },
  });
  if (!data) return null;
  const set = async (watch: boolean, subpages = false) => {
    const params = { params: { path: { page_id: pageId } } };
    const { data: next } = watch
      ? await api.PUT("/api/v1/pages/{page_id}/watch", { ...params, body: { subpages } })
      : await api.DELETE("/api/v1/pages/{page_id}/watch", params);
    if (next) queryClient.setQueryData(watchKey(pageId), next);
    void queryClient.invalidateQueries({ queryKey: WATCHES_KEY });
  };
  if (data.watching) {
    return (
      <MenuItem icon={EyeOff} onSelect={() => void set(false)}>
        {data.subpages ? t("Stop watching (with its subpages)") : t("Stop watching")}
      </MenuItem>
    );
  }
  if (data.via_page_id) {
    return (
      <MenuItem icon={Eye} disabled>
        {t("Watched with “{{title}}”", { title: data.via_page_title ?? "" })}
      </MenuItem>
    );
  }
  if (data.via_workspace) {
    return (
      <MenuItem icon={Eye} disabled>
        {t("Watched with the workspace")}
      </MenuItem>
    );
  }
  return (
    <>
      <MenuItem icon={Eye} onSelect={() => void set(true)}>
        {t("Watch")}
      </MenuItem>
      {hasSubpages && (
        <MenuItem icon={Eye} onSelect={() => void set(true, true)}>
          {t("Watch with its subpages")}
        </MenuItem>
      )}
    </>
  );
}

/** What one watches, and the current workspace as a whole. */
export function WatchedSection() {
  const queryClient = useQueryClient();
  const { info } = useWorkspace();
  const { data: watches } = useQuery({
    queryKey: WATCHES_KEY,
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/watches");
      if (error || !data) throw new Error("watches unavailable");
      return data;
    },
  });
  if (!watches) return null;
  const reread = () => {
    void queryClient.invalidateQueries({ queryKey: WATCHES_KEY });
    void queryClient.invalidateQueries({ queryKey: ["watch"] });
  };
  const workspaceWatched = info
    ? watches.some((w) => w.workspace_id === info.id && !w.page_id)
    : false;
  const setWorkspace = async (watch: boolean) => {
    if (!info) return;
    const params = { params: { path: { workspace_id: info.id } } };
    if (watch) await api.PUT("/api/v1/workspaces/{workspace_id}/watch", params);
    else await api.DELETE("/api/v1/workspaces/{workspace_id}/watch", params);
    reread();
  };
  const stop = async (pageId: string) => {
    await api.DELETE("/api/v1/pages/{page_id}/watch", { params: { path: { page_id: pageId } } });
    reread();
  };
  const pages = watches.filter((w) => w.page_id);
  return (
    <section className="flex flex-col gap-2">
      <h3 className="text-[13px] font-medium">{t("Watched pages")}</h3>
      <p className="text-[12px] text-fg-faint">
        {t("You are told when someone else changes a page you watch.")}
      </p>
      {info && (
        <label className="flex items-center gap-2 text-[13px]">
          <input
            type="checkbox"
            checked={workspaceWatched}
            onChange={(event) => void setWorkspace(event.target.checked)}
          />
          {t("Watch the whole workspace “{{name}}”", { name: info.name })}
        </label>
      )}
      {watches
        .filter((w) => !w.page_id && w.workspace_id !== info?.id)
        .map((w) => (
          <div key={w.workspace_id} className="flex items-center gap-2 text-[13px]">
            <span className="flex-1">{t("Workspace “{{name}}”", { name: w.workspace_name })}</span>
          </div>
        ))}
      {pages.length === 0 ? (
        <p className="text-[13px] text-fg-muted">{t("You watch no page.")}</p>
      ) : (
        <ul className="flex flex-col gap-1">
          {pages.map((w) => (
            <li key={w.page_id} className="flex items-center gap-2 text-[13px]">
              <button
                type="button"
                className="flex-1 truncate text-left hover:underline"
                onClick={() => w.page_id && navigateToPage(w.page_id)}
              >
                {w.title || t("Untitled")}
                <span className="text-fg-faint">
                  {" · "}
                  {w.workspace_name}
                  {w.subpages ? ` · ${t("with its subpages")}` : ""}
                </span>
              </button>
              <Button variant="ghost" size="sm" onClick={() => w.page_id && void stop(w.page_id)}>
                {t("Stop watching")}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
