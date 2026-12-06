/**
 * Notifications (ADR 0031): mentioned in a comment, reply in a thread one is in. Listed in
 * a window opened from the sidebar; reading them needs the network.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { Schemas } from "@trameo/api-client";
import { currentFormats, dateTimeFormat, useFormats } from "@trameo/i18n";
import { cn, Popover, PopoverContent, PopoverTrigger } from "@trameo/ui";
import { AtSign, Bell, MessageSquare, Sparkles } from "lucide-react";
import { useState } from "react";
import { api } from "./api.ts";
import { t } from "./i18n.ts";
import { navigateToPage } from "./navigation.ts";
import { requestThread } from "./ui-state.ts";
import { pageLabel, useWorkspace } from "./workspace.tsx";

type Notification = Schemas["NotificationOut"];

const KEY = ["notifications"] as const;

function useNotifications() {
  return useQuery({
    queryKey: KEY,
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/notifications");
      if (error || !data) throw new Error("notifications unavailable");
      return data;
    },
    refetchInterval: 60_000,
    refetchOnWindowFocus: true,
    retry: false,
  });
}

function sentence(item: Notification): string {
  if (item.kind === "ai_key_order") {
    return t("An administrator changed the order in which AI keys are used");
  }
  const name = item.actor_name ?? t("Former member");
  const page = pageLabel(item.page_title);
  return item.kind === "mention"
    ? t("{{name}} mentioned you in “{{page}}”", { name, page })
    : t("{{name}} replied in “{{page}}”", { name, page });
}

/** The sidebar entry: a bell, the unread count, and the list. */
export function NotificationsButton({ className }: { className?: string }) {
  const [open, setOpen] = useState(false);
  const query = useNotifications();
  const queryClient = useQueryClient();
  const { info, select } = useWorkspace();
  useFormats();
  const unread = query.data?.unread ?? 0;

  const markRead = async (ids: number[] | null) => {
    await api.POST("/api/v1/notifications/read", { body: { ids } });
    await queryClient.invalidateQueries({ queryKey: KEY });
  };

  const openItem = (item: Notification) => {
    setOpen(false);
    if (!item.read) void markRead([item.id]);
    // About no page (ADR 0032): read, nothing to open.
    if (!item.page_id || !item.workspace_id) return;
    if (item.workspace_id !== info?.id) select(item.workspace_id);
    if (item.thread_id) requestThread(item.page_id, item.thread_id);
    navigateToPage(item.page_id);
  };

  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (next) void query.refetch();
      }}
    >
      <PopoverTrigger asChild>
        <button
          type="button"
          className={cn(
            "flex h-7 w-full items-center gap-2 rounded-md px-2 text-left text-[13px] text-fg-muted transition-colors duration-150 hover:bg-bg-hover hover:text-fg",
            className,
          )}
        >
          <Bell className="size-4 shrink-0" />
          <span className="truncate">{t("Notifications")}</span>
          {unread > 0 && (
            <span
              className="ml-auto rounded-full bg-accent px-1.5 text-[11px] font-medium text-accent-fg tabular-nums"
              title={t("{{count}} unread", { count: unread })}
            >
              <span aria-hidden>{unread > 99 ? "99+" : unread}</span>
              <span className="sr-only">{t("{{count}} unread", { count: unread })}</span>
            </span>
          )}
        </button>
      </PopoverTrigger>
      <PopoverContent side="right" align="start" className="w-96 p-0">
        <div className="flex items-center gap-2 border-b border-border px-3 py-2">
          <h2 className="text-[13px] font-medium">{t("Notifications")}</h2>
          {unread > 0 && (
            <button
              type="button"
              className="ml-auto rounded px-1.5 py-0.5 text-[12px] text-accent hover:bg-bg-hover"
              onClick={() => void markRead(null)}
            >
              {t("Mark all as read")}
            </button>
          )}
        </div>
        <div className="max-h-[60vh] overflow-y-auto p-1">
          {query.isError && !query.data ? (
            <p className="px-2 py-3 text-fg-muted">
              {t("Notifications need the network. Try again when it is back.")}
            </p>
          ) : !query.data ? (
            <p className="px-2 py-3 text-fg-faint">{t("Loading…")}</p>
          ) : query.data.items.length === 0 ? (
            <p className="px-2 py-3 text-fg-faint">
              {t(
                "Nothing yet. You will be told here when someone mentions you or replies to you in a comment.",
              )}
            </p>
          ) : (
            query.data.items.map((item) => {
              const Icon =
                item.kind === "mention"
                  ? AtSign
                  : item.kind === "ai_key_order"
                    ? Sparkles
                    : MessageSquare;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => openItem(item)}
                  className="flex w-full gap-2 rounded-md px-2 py-2 text-left hover:bg-bg-hover"
                >
                  <Icon className="mt-0.5 size-4 shrink-0 text-fg-muted" aria-hidden />
                  <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                    <span className={cn("text-[13px]", !item.read && "font-medium")}>
                      {sentence(item)}
                    </span>
                    {item.excerpt && (
                      <span className="line-clamp-2 text-[12px] text-fg-muted">{item.excerpt}</span>
                    )}
                    <span className="text-[11px] text-fg-faint">
                      {dateTimeFormat(currentFormats(), {
                        dateStyle: "medium",
                        timeStyle: "short",
                      }).format(new Date(item.created_at))}
                    </span>
                  </span>
                  {!item.read && (
                    <span className="mt-1.5 size-2 shrink-0 rounded-full bg-accent">
                      <span className="sr-only">{t("Unread")}</span>
                    </span>
                  )}
                </button>
              );
            })
          )}
        </div>
      </PopoverContent>
    </Popover>
  );
}
