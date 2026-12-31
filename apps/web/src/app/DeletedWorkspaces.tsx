/** Deleted workspaces (#42), restorable by an administrator until they are erased. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { currentFormats, dateTimeFormat } from "@trameo/i18n";
import { Button, FormError } from "@trameo/ui";
import { Undo2 } from "lucide-react";
import { useState } from "react";
import { api } from "./api.ts";
import { t } from "./i18n.ts";
import { errorMessage } from "./session.tsx";
import { useRefreshWorkspaces } from "./workspace.tsx";

export const deletedWorkspacesKey = ["admin", "deleted-workspaces"] as const;

const dateFormat = {
  format: (date: Date | number) =>
    dateTimeFormat(currentFormats(), { dateStyle: "medium" }).format(date),
};

/** In place of a list without entries: nothing there, or not known (#989). */
export function EmptyList({ failed, pending }: { failed: boolean; pending: boolean }) {
  if (failed) return <FormError>{t("The list could not be loaded.")}</FormError>;
  return <p className="text-fg-faint">{pending ? t("Loading…") : t("None.")}</p>;
}

export function DeletedWorkspacesSection({ open }: { open: boolean }) {
  const queryClient = useQueryClient();
  const refreshWorkspaces = useRefreshWorkspaces();
  const deleted = useQuery({
    queryKey: deletedWorkspacesKey,
    enabled: open,
    // A workspace may have been deleted from another window or device just before.
    refetchOnMount: "always",
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/deleted-workspaces");
      if (!data) throw new Error(errorMessage(error));
      return data;
    },
  });
  const [error, setError] = useState<string | null>(null);
  const restore = useMutation({
    mutationFn: async (id: string) => {
      const { error } = await api.POST("/api/v1/deleted-workspaces/{workspace_id}/restore", {
        params: { path: { workspace_id: id } },
      });
      if (error) throw new Error(errorMessage(error));
    },
    onSuccess: async () => {
      setError(null);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: deletedWorkspacesKey }),
        // The administrator may have become its owner.
        refreshWorkspaces(),
      ]);
    },
    onError: (e) => setError(e.message),
  });

  const list = deleted.data ?? [];
  return (
    <div className="flex flex-col gap-2">
      {list.length ? (
        <ul className="flex flex-col divide-y divide-border">
          {list.map((workspace) => (
            <li key={workspace.id} className="flex items-center gap-2 py-1.5">
              <div className="min-w-0 flex-1">
                <p className="truncate">{workspace.name}</p>
                <p className="text-[12px] text-fg-faint">
                  {workspace.deleted_by
                    ? t("Deleted by {{name}} on {{date}}", {
                        name: workspace.deleted_by.name,
                        date: dateFormat.format(new Date(workspace.deleted_at)),
                      })
                    : t("Deleted on {{date}}", {
                        date: dateFormat.format(new Date(workspace.deleted_at)),
                      })}
                  {" · "}
                  {t("erased for good on {{date}}", {
                    date: dateFormat.format(new Date(workspace.erased_at)),
                  })}
                </p>
              </div>
              <Button
                size="sm"
                disabled={restore.isPending}
                aria-label={t("Restore {{name}}", { name: workspace.name })}
                onClick={() => restore.mutate(workspace.id)}
              >
                <Undo2 className="size-3.5" />
                {t("Restore")}
              </Button>
            </li>
          ))}
        </ul>
      ) : (
        <EmptyList failed={deleted.isError} pending={deleted.isPending} />
      )}
      <p className="text-[12px] text-fg-faint">
        {t(
          "A restored workspace comes back with its pages and its members. If none of its owners has an account any more, you become its owner.",
        )}
      </p>
      <FormError>{error}</FormError>
    </div>
  );
}
